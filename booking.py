import secrets
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import List, Optional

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
