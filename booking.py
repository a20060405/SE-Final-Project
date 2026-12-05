import secrets
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import List, Optional
from urllib.parse import quote

from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from psycopg.rows import dict_row

from database import get_db_connection

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

router = APIRouter()

STATUS_LABELS = {
    "pending": "待審核",
    "approved": "審核通過",
    "rejected": "已退件",
    "borrowed": "已借出",
    "returned": "已歸還",
}

VALID_TRANSITIONS = {
    "pending": {"approved", "rejected"},
    "approved": {"borrowed"},
    "borrowed": {"returned"},
    "rejected": set(),
    "returned": set(),
}

ACTIVE_CONFLICT_STATUSES = ("approved", "borrowed")


def get_or_create_csrf_token(request: Request) -> str:
    token = request.session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        request.session["csrf_token"] = token
    return token


def verify_csrf_token(request: Request, csrf_token: str) -> None:
    session_token = request.session.get("csrf_token")
    if not session_token or not csrf_token or not secrets.compare_digest(session_token, csrf_token):
        raise HTTPException(status_code=403, detail="CSRF 驗證失敗，請重新整理頁面後再試。")


def get_authenticated_user(request: Request) -> Optional[dict]:
    user_id = request.session.get("user_id")
    if not user_id:
        return None

    with get_db_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT id, username, full_name, role, status
                FROM users
                WHERE id = %s AND status = 'approved'
                """,
                (user_id,),
            )
            user = cur.fetchone()

    if not user:
        request.session.clear()
        return None
    return user


def require_user(request: Request) -> dict:
    user = get_authenticated_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="請先登入系統。")
    return user


def require_admin(request: Request) -> dict:
    user = require_user(request)
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="僅管理員可執行此操作。")
    return user


def get_week_bounds(week_str: Optional[str] = None):
    today = date.today()
    if week_str:
        try:
            target = date.fromisoformat(week_str)
        except ValueError:
            target = today
    else:
        target = today

    monday = target - timedelta(days=target.weekday())
    sunday = monday + timedelta(days=6)
    prev_week = (monday - timedelta(days=7)).isoformat()
    next_week = (monday + timedelta(days=7)).isoformat()
    this_week = (today - timedelta(days=today.weekday())).isoformat()
    days = [monday + timedelta(days=i) for i in range(7)]
    return {
        "monday": monday,
        "sunday": sunday,
        "prev_week": prev_week,
        "next_week": next_week,
        "this_week": this_week,
        "days": days,
    }


def check_schedule_conflict(cur, space_id: int, booking_date: date, start_t: time, end_t: time) -> Optional[str]:
    """
    預留與模組 3（排課系統）的衝突檢查介面。
    若資料庫中已建立 schedules 資料表，檢查該教室在指定日期/星期與時段是否已有排課。
    """
    cur.execute(
        """
        SELECT EXISTS (
            SELECT 1
            FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name = 'schedules'
        ) AS has_schedules
        """
    )
    row = cur.fetchone()
    if not row or not row["has_schedules"]:
        return None

    # 支援常見排課欄位：space_id, day_of_week (1=週一..7=週日), start_time, end_time
    day_of_week = booking_date.isoweekday()
    cur.execute(
        """
        SELECT course_name
        FROM schedules
        WHERE space_id = %s
          AND day_of_week = %s
          AND start_time < %s
          AND end_time > %s
        LIMIT 1
        """,
        (space_id, day_of_week, end_t, start_t),
    )
    conflict = cur.fetchone()
    if conflict:
        return f"該時段已有排課（{conflict.get('course_name', '課程')}），無法預約或核准。"
    return None


@router.get("/api/bookings/approved-slots")
def api_approved_slots(
    space_id: int = Query(...),
    start_date: date = Query(...),
    end_date: date = Query(...),
):
    """提供給模組 3（排課系統）查詢已核准／已借出時段以進行衝突檢查。"""
    with get_db_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT id, space_id, booking_date, start_time, end_time, status
                FROM bookings
                WHERE space_id = %s
                  AND booking_date BETWEEN %s AND %s
                  AND status IN ('approved', 'borrowed')
                ORDER BY booking_date, start_time
                """,
                (space_id, start_date, end_date),
            )
            rows = cur.fetchall()

    return JSONResponse(
        content=[
            {
                "id": r["id"],
                "space_id": r["space_id"],
                "booking_date": r["booking_date"].isoformat(),
                "start_time": r["start_time"].strftime("%H:%M"),
                "end_time": r["end_time"].strftime("%H:%M"),
                "status": r["status"],
            }
            for r in rows
        ]
    )


def fetch_booking_items_map(cur, booking_ids: List[int]) -> dict:
    if not booking_ids:
        return {}
    cur.execute(
        """
        SELECT bi.booking_id, i.id AS item_id, i.name, bi.quantity
        FROM booking_items bi
        JOIN items i ON i.id = bi.item_id
        WHERE bi.booking_id = ANY(%s)
        ORDER BY i.id
        """,
        (booking_ids,),
    )
    items_map = {}
    for row in cur.fetchall():
        items_map.setdefault(row["booking_id"], []).append(row)
    return items_map


@router.get("/bookings", response_class=HTMLResponse)
def bookings_page(
    request: Request,
    space_id: Optional[int] = Query(default=None),
    week: Optional[str] = Query(default=None),
    msg: Optional[str] = Query(default=None),
    err: Optional[str] = Query(default=None),
):
    user = get_authenticated_user(request)
    if not user:
        return RedirectResponse(url="/", status_code=303)

    csrf_token = get_or_create_csrf_token(request)
    week_info = get_week_bounds(week)

    with get_db_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT id, code, name, building, floor, capacity, space_type, description
                FROM spaces
                WHERE is_active = TRUE
                ORDER BY code
                """
            )
            spaces = cur.fetchall()

            cur.execute(
                """
                SELECT id, name, category, total_quantity, description
                FROM items
                WHERE is_active = TRUE
                ORDER BY id
                """
            )
            items = cur.fetchall()

            selected_space = None
            if spaces:
                if space_id is not None:
                    selected_space = next((s for s in spaces if s["id"] == space_id), None)
                if selected_space is None:
                    selected_space = spaces[0]

            calendar_events = {d.isoformat(): [] for d in week_info["days"]}
            if selected_space:
                cur.execute(
                    """
                    SELECT b.id, b.booking_date, b.start_time, b.end_time, b.status, b.purpose,
                           u.full_name AS applicant_name
                    FROM bookings b
                    JOIN users u ON u.id = b.user_id
                    WHERE b.space_id = %s
                      AND b.booking_date BETWEEN %s AND %s
                      AND b.status IN ('pending', 'approved', 'borrowed')
                    ORDER BY b.booking_date, b.start_time
                    """,
                    (selected_space["id"], week_info["monday"], week_info["sunday"]),
                )
                week_bookings = cur.fetchall()
                b_items_map = fetch_booking_items_map(cur, [b["id"] for b in week_bookings])
                for b in week_bookings:
                    b["items"] = b_items_map.get(b["id"], [])
                    b["status_label"] = STATUS_LABELS.get(b["status"], b["status"])
                    calendar_events[b["booking_date"].isoformat()].append(b)

            cur.execute(
                """
                SELECT b.*, s.code AS space_code, s.name AS space_name
                FROM bookings b
                JOIN spaces s ON s.id = b.space_id
                WHERE b.user_id = %s
                ORDER BY b.created_at DESC
                LIMIT 50
                """,
                (user["id"],),
            )
            my_bookings = cur.fetchall()
            my_items_map = fetch_booking_items_map(cur, [b["id"] for b in my_bookings])
            for b in my_bookings:
                b["items"] = my_items_map.get(b["id"], [])
                b["status_label"] = STATUS_LABELS.get(b["status"], b["status"])

    weekday_names = ["週一", "週二", "週三", "週四", "週五", "週六", "週日"]
    calendar_days = [
        {
            "date": d.isoformat(),
            "display": d.strftime("%m/%d"),
            "weekday": weekday_names[idx],
            "is_today": d == date.today(),
            "events": calendar_events.get(d.isoformat(), []),
        }
        for idx, d in enumerate(week_info["days"])
    ]

    return templates.TemplateResponse(
        request=request,
        name="bookings.html",
        context={
            "user": user,
            "csrf_token": csrf_token,
            "spaces": spaces,
            "selected_space": selected_space,
            "items": items,
            "week_info": week_info,
            "calendar_days": calendar_days,
            "my_bookings": my_bookings,
            "today_iso": date.today().isoformat(),
            "msg": msg or "",
            "err": err or "",
        },
    )


def check_space_conflict(
    cur,
    space_id: int,
    booking_date: date,
    start_t: time,
    end_t: time,
    exclude_booking_id: Optional[int] = None,
) -> Optional[str]:
    query = """
        SELECT id, start_time, end_time
        FROM bookings
        WHERE space_id = %s
          AND booking_date = %s
          AND status IN ('approved', 'borrowed')
          AND start_time < %s
          AND end_time > %s
    """
    params = [space_id, booking_date, end_t, start_t]
    if exclude_booking_id is not None:
        query += " AND id != %s"
        params.append(exclude_booking_id)
    query += " LIMIT 1"

    cur.execute(query, params)
    conflict = cur.fetchone()
    if conflict:
        return (
            f"該教室在 {booking_date.isoformat()} "
            f"{conflict['start_time'].strftime('%H:%M')}-{conflict['end_time'].strftime('%H:%M')} "
            f"已有核准或借出中的預約（#{conflict['id']}）。"
        )
    return None


def check_items_availability(
    cur,
    requested_items: List[tuple],
    booking_date: date,
    start_t: time,
    end_t: time,
    exclude_booking_id: Optional[int] = None,
) -> Optional[str]:
    """檢查每項物品在該日期與時段內的可用數量是否足夠。"""
    for item_id, qty in requested_items:
        cur.execute(
            """
            SELECT id, name, total_quantity, is_active
            FROM items
            WHERE id = %s
            FOR UPDATE
            """,
            (item_id,),
        )
        item = cur.fetchone()
        if not item or not item["is_active"]:
            return "所選物品不存在或已停用。"
        if qty <= 0:
            return f"物品「{item['name']}」的借用數量必須大於 0。"

        query = """
            SELECT COALESCE(SUM(bi.quantity), 0) AS used_qty
            FROM booking_items bi
            JOIN bookings b ON b.id = bi.booking_id
            WHERE bi.item_id = %s
              AND b.booking_date = %s
              AND b.status IN ('approved', 'borrowed')
              AND b.start_time < %s
              AND b.end_time > %s
        """
        params = [item_id, booking_date, end_t, start_t]
        if exclude_booking_id is not None:
            query += " AND b.id != %s"
            params.append(exclude_booking_id)

        cur.execute(query, params)
        used_qty = cur.fetchone()["used_qty"]
        available = item["total_quantity"] - used_qty
        if qty > available:
            return f"物品「{item['name']}」該時段僅剩 {max(available, 0)} 件可借用，無法借用 {qty} 件。"
    return None


@router.post("/bookings/create")
async def create_booking(request: Request):
    user = require_user(request)
    form = await request.form()

    verify_csrf_token(request, str(form.get("csrf_token", "")))

    try:
        space_id = int(form.get("space_id", 0))
        b_date = date.fromisoformat(str(form.get("booking_date", "")))
        start_t = time.fromisoformat(str(form.get("start_time", "")))
        end_t = time.fromisoformat(str(form.get("end_time", "")))
    except ValueError:
        return RedirectResponse(
            url=f"/bookings?err={quote('日期或時間格式不正確。')}",
            status_code=303,
        )

    purpose = str(form.get("purpose", "")).strip()
    if not purpose or len(purpose) > 200:
        return RedirectResponse(
            url=f"/bookings?space_id={space_id}&err={quote('請填寫借用用途（1 至 200 字）。')}",
            status_code=303,
        )

    if start_t >= end_t:
        return RedirectResponse(
            url=f"/bookings?space_id={space_id}&err={quote('開始時間必須早於結束時間。')}",
            status_code=303,
        )

    raw_item_ids = form.getlist("item_ids")
    requested_items = []
    for raw_id in raw_item_ids:
        try:
            iid = int(raw_id)
            qty = int(form.get(f"qty_{iid}", 1))
            requested_items.append((iid, qty))
        except ValueError:
            return RedirectResponse(
                url=f"/bookings?space_id={space_id}&err={quote('物品數量格式不正確。')}",
                status_code=303,
            )

    week_monday = (b_date - timedelta(days=b_date.weekday())).isoformat()

    with get_db_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            # 交易層級鎖定，避免多人同時送出造成競態條件
            lock_key = space_id * 100000 + int(b_date.strftime("%y%m%d"))
            cur.execute("SELECT pg_advisory_xact_lock(%s)", (lock_key,))

            cur.execute("SELECT id FROM spaces WHERE id = %s AND is_active = TRUE", (space_id,))
            if not cur.fetchone():
                return RedirectResponse(
                    url=f"/bookings?err={quote('所選空間不存在或已停用。')}",
                    status_code=303,
                )

            err_msg = (
                check_space_conflict(cur, space_id, b_date, start_t, end_t)
                or check_schedule_conflict(cur, space_id, b_date, start_t, end_t)
                or check_items_availability(cur, requested_items, b_date, start_t, end_t)
            )
            if err_msg:
                return RedirectResponse(
                    url=f"/bookings?space_id={space_id}&week={week_monday}&err={quote(err_msg)}",
                    status_code=303,
                )

            cur.execute(
                """
                INSERT INTO bookings (user_id, space_id, booking_date, start_time, end_time, purpose, status)
                VALUES (%s, %s, %s, %s, %s, %s, 'pending')
                RETURNING id
                """,
                (user["id"], space_id, b_date, start_t, end_t, purpose),
            )
            booking_id = cur.fetchone()["id"]

            for iid, qty in requested_items:
                cur.execute(
                    """
                    INSERT INTO booking_items (booking_id, item_id, quantity)
                    VALUES (%s, %s, %s)
                    """,
                    (booking_id, iid, qty),
                )

    return RedirectResponse(
        url=f"/bookings?space_id={space_id}&week={week_monday}&msg={quote(f'預約申請 #{booking_id} 已送出，請等待管理員審核。')}",
        status_code=303,
    )
