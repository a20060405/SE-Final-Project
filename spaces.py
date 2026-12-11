"""模組一：管院空間查詢。

用法：在 main.py 加上
    from spaces import router as spaces_router
    app.include_router(spaces_router)
"""
import re
import secrets
import uuid
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from psycopg.rows import dict_row

from database import get_db_connection

router = APIRouter()

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

PANORAMA_DIR = BASE_DIR / "static" / "panoramas"
FLOORPLAN_DIR = BASE_DIR / "static" / "floorplans"
PANORAMA_DIR.mkdir(parents=True, exist_ok=True)
FLOORPLAN_DIR.mkdir(parents=True, exist_ok=True)

PANORAMA_URL_PREFIX = "/static/panoramas/"
IMAGE_EXTS = (".jpg", ".jpeg", ".png")
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
FLOOR_PATTERN = re.compile(r"^[A-Za-z0-9]{1,10}$")

# 空間類型（存英文代碼，畫面顯示中文）
SPACE_TYPES = {
    "classroom": "教室",
    "meeting_room": "會議室",
    "lab": "電腦教室／實驗室",
    "other": "其他",
}

FLASH = {
    "saved": "已儲存。",
    "deleted": "已刪除。",
    "plan_saved": "平面圖已更新。",
}


# ==========================
# 共用小工具（與 main.py 邏輯相同，避免循環 import）
# ==========================

def get_current_user(request: Request):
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
    return user


def require_admin(request: Request):
    user = get_current_user(request)
    if not user:
        raise HTTPException(status_code=303, headers={"Location": "/"})
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="沒有管理員權限")
    return user


def get_csrf_token(request: Request) -> str:
    if "csrf_token" not in request.session:
        request.session["csrf_token"] = secrets.token_hex(32)
    return request.session["csrf_token"]


def check_csrf(request: Request, token: str):
    expected = request.session.get("csrf_token")
    if not expected or not secrets.compare_digest(expected, token):
        raise HTTPException(status_code=403, detail="無效的操作請求")


# ==========================
# 圖片處理
# ==========================

def looks_like_image(data: bytes, ext: str) -> bool:
    if ext in (".jpg", ".jpeg"):
        return data.startswith(b"\xff\xd8\xff")
    if ext == ".png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    return False


def save_image(upload: UploadFile, directory: Path, stem: str | None = None) -> str:
    ext = Path(upload.filename or "").suffix.lower()
    if ext not in IMAGE_EXTS:
        raise ValueError("只接受 JPG 或 PNG 圖片。")

    data = upload.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("圖片不可超過 20 MB。")
    if not looks_like_image(data, ext):
        raise ValueError("檔案內容不是有效的圖片。")

    filename = f"{stem or uuid.uuid4().hex}{ext}"
    (directory / filename).write_bytes(data)
    return filename


def delete_local_panorama(url: str | None):
    """只刪除我們自己上傳的全景圖；外部網址或其他路徑一律不動。"""
    if not url or not url.startswith(PANORAMA_URL_PREFIX):
        return
    filename = url[len(PANORAMA_URL_PREFIX):]
    # 必須是單純的檔名：不能有目錄分隔符號，也不能以 . 開頭（避免 ../ 之類）
    if not filename or "/" in filename or "\\" in filename or filename.startswith("."):
        return
    path = PANORAMA_DIR / filename
    if path.is_file():
        path.unlink()


def get_floorplans() -> dict:
    """回傳 {樓層: 圖片網址}"""
    plans = {}
    for p in FLOORPLAN_DIR.iterdir():
        if p.suffix.lower() in IMAGE_EXTS:
            plans[p.stem] = f"/static/floorplans/{p.name}?v={int(p.stat().st_mtime)}"
    return plans


# ==========================
# 資料查詢與驗證
# ==========================

def get_space(space_id: int):
    with get_db_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT * FROM spaces WHERE id = %s", (space_id,))
            return cur.fetchone()


def parse_space_form(
    code, name, floor, building, space_type, capacity, description,
    equipment, map_x, map_y, panorama_url, is_active,
):
    raw = {
        "code": code.strip(),
        "name": name.strip(),
        "floor": floor.strip(),
        "building": building.strip(),
        "space_type": space_type.strip(),
        "capacity": capacity.strip(),
        "description": description.strip(),
        "equipment": equipment.strip(),
        "map_x": map_x.strip(),
        "map_y": map_y.strip(),
        "panorama_url": panorama_url.strip(),
        "is_active": bool(is_active),
    }
    data = {**raw, "capacity": None, "map_x": None, "map_y": None,
            "panorama_url": raw["panorama_url"] or None}

    if not raw["code"] or len(raw["code"]) > 30:
        return raw, "教室編號必填，且不可超過 30 字。"
    if not raw["name"] or len(raw["name"]) > 100:
        return raw, "教室名稱必填，且不可超過 100 字。"
    if not FLOOR_PATTERN.match(raw["floor"]):
        return raw, "樓層請填英數字（例如 1F），最多 10 字。"
    if not raw["building"] or len(raw["building"]) > 50:
        return raw, "建築物必填，且不可超過 50 字。"
    if raw["space_type"] not in SPACE_TYPES:
        return raw, "空間類型不正確。"
    if len(raw["description"]) > 2000 or len(raw["equipment"]) > 2000:
        return raw, "說明與設備各不可超過 2000 字。"

    if raw["panorama_url"]:
        url = raw["panorama_url"]
        if len(url) > 500 or not (
            url.startswith("/static/") or url.startswith("https://")
        ):
            return raw, "全景圖路徑需以 /static/ 或 https:// 開頭（最多 500 字）。"

    if raw["capacity"]:
        if not raw["capacity"].isdigit() or int(raw["capacity"]) > 10000:
            return raw, "容納人數請填 0 到 10000 的整數。"
        data["capacity"] = int(raw["capacity"])

    if raw["map_x"] or raw["map_y"]:
        try:
            x, y = float(raw["map_x"]), float(raw["map_y"])
        except ValueError:
            return raw, "平面圖位置請在圖上點選，或填入 0 到 100 的數字。"
        if not (0 <= x <= 100 and 0 <= y <= 100):
            return raw, "平面圖位置必須介於 0 到 100。"
        data["map_x"], data["map_y"] = round(x, 2), round(y, 2)

    return data, ""


# ==========================
# 公開頁面（不需登入）
# ==========================

@router.get("/spaces", response_class=HTMLResponse)
def spaces_list(request: Request, floor: str = "", q: str = ""):
    user = get_current_user(request)
    floor = floor.strip()
    q = q.strip()[:50]

    sql = "SELECT * FROM spaces WHERE is_active = TRUE"
    params = []
    if floor:
        sql += " AND floor = %s"
        params.append(floor)
    if q:
        sql += " AND (name ILIKE %s OR code ILIKE %s)"
        params += [f"%{q}%", f"%{q}%"]
    sql += " ORDER BY floor, code"

    with get_db_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(sql, params)
            spaces = cur.fetchall()
            cur.execute(
                "SELECT DISTINCT floor FROM spaces WHERE is_active = TRUE ORDER BY floor"
            )
            floors = [r["floor"] for r in cur.fetchall()]

    plan_url = get_floorplans().get(floor) if floor else None

    return templates.TemplateResponse(
        request=request,
        name="spaces_list.html",
        context={
            "user": user,
            "spaces": spaces,
            "floors": floors,
            "floor": floor,
            "q": q,
            "plan_url": plan_url,
            "space_types": SPACE_TYPES,
        },
    )


@router.get("/spaces/{space_id}", response_class=HTMLResponse)
def space_detail(request: Request, space_id: int):
    user = get_current_user(request)
    space = get_space(space_id)

    # 停用的空間只有管理員看得到
    is_admin = bool(user and user["role"] == "admin")
    if not space or (not space["is_active"] and not is_admin):
        raise HTTPException(status_code=404, detail="找不到這個空間")

    return templates.TemplateResponse(
        request=request,
        name="space_detail.html",
        context={
            "user": user,
            "space": space,
            "space_types": SPACE_TYPES,
            "plan_url": get_floorplans().get(space["floor"]),
        },
    )


# ==========================
# 管理員：列表、平面圖上傳
# ==========================

def render_admin_list(request: Request, user, error: str = "", msg: str = ""):
    with get_db_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT * FROM spaces ORDER BY floor, code")
            spaces = cur.fetchall()

    return templates.TemplateResponse(
        request=request,
        name="admin_spaces.html",
        context={
            "user": user,
            "spaces": spaces,
            "space_types": SPACE_TYPES,
            "plans": get_floorplans(),
            "csrf_token": get_csrf_token(request),
            "error": error,
            "message": FLASH.get(msg, ""),
        },
    )


@router.get("/admin/spaces", response_class=HTMLResponse)
def admin_spaces(request: Request, msg: str = ""):
    user = require_admin(request)
    return render_admin_list(request, user, msg=msg)


@router.post("/admin/floorplans", response_class=HTMLResponse)
def upload_floorplan(
    request: Request,
    floor: str = Form(...),
    plan: UploadFile = File(...),
    csrf_token: str = Form(...),
):
    user = require_admin(request)
    check_csrf(request, csrf_token)

    floor = floor.strip()
    if not FLOOR_PATTERN.match(floor):
        return render_admin_list(request, user, error="樓層請填英數字（例如 1F）。")

    try:
        # 先驗證並存檔，成功後才刪舊檔
        new_name = save_image(plan, FLOORPLAN_DIR, stem=floor)
    except ValueError as e:
        return render_admin_list(request, user, error=str(e))

    for p in FLOORPLAN_DIR.iterdir():
        if p.stem == floor and p.name != new_name:
            p.unlink()

    return RedirectResponse("/admin/spaces?msg=plan_saved", status_code=303)


# ==========================
# 管理員：新增
# ==========================

def render_form(request, user, space, error="", is_new=True):
    action = "/admin/spaces/new" if is_new else f"/admin/spaces/{space['id']}/edit"
    return templates.TemplateResponse(
        request=request,
        name="admin_space_form.html",
        context={
            "user": user,
            "space": space,
            "error": error,
            "is_new": is_new,
            "action": action,
            "space_types": SPACE_TYPES,
            "plans": get_floorplans(),
            "csrf_token": get_csrf_token(request),
        },
    )


@router.get("/admin/spaces/new", response_class=HTMLResponse)
def admin_space_new_page(request: Request):
    user = require_admin(request)
    return render_form(request, user, {})


@router.post("/admin/spaces/new", response_class=HTMLResponse)
def admin_space_new(
    request: Request,
    code: str = Form(""),
    name: str = Form(""),
    floor: str = Form(""),
    building: str = Form("管院"),
    space_type: str = Form("classroom"),
    capacity: str = Form(""),
    description: str = Form(""),
    equipment: str = Form(""),
    map_x: str = Form(""),
    map_y: str = Form(""),
    panorama_url: str = Form(""),
    is_active: str = Form(""),
    panorama: UploadFile = File(None),
    csrf_token: str = Form(...),
):
    user = require_admin(request)
    check_csrf(request, csrf_token)

    data, error = parse_space_form(
        code, name, floor, building, space_type, capacity, description,
        equipment, map_x, map_y, panorama_url, is_active,
    )
    if error:
        return render_form(request, user, data, error)

    uploaded_url = None
    if panorama and panorama.filename:
        try:
            uploaded_url = PANORAMA_URL_PREFIX + save_image(panorama, PANORAMA_DIR)
        except ValueError as e:
            return render_form(request, user, data, str(e))
        data["panorama_url"] = uploaded_url  # 上傳的檔案優先於手填的路徑

    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO spaces
                        (code, name, floor, building, space_type, is_active,
                         capacity, description, equipment, panorama_url,
                         map_x, map_y)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        data["code"], data["name"], data["floor"], data["building"],
                        data["space_type"], data["is_active"], data["capacity"],
                        data["description"], data["equipment"], data["panorama_url"],
                        data["map_x"], data["map_y"],
                    ),
                )
    except UniqueViolation:
        delete_local_panorama(uploaded_url)
        return render_form(request, user, data, "此教室編號已存在。")

    return RedirectResponse("/admin/spaces?msg=saved", status_code=303)


# ==========================
# 管理員：修改、刪除
# ==========================

@router.get("/admin/spaces/{space_id}/edit", response_class=HTMLResponse)
def admin_space_edit_page(request: Request, space_id: int):
    user = require_admin(request)
    space = get_space(space_id)
    if not space:
        raise HTTPException(status_code=404, detail="找不到這個空間")
    return render_form(request, user, space, is_new=False)


@router.post("/admin/spaces/{space_id}/edit", response_class=HTMLResponse)
def admin_space_edit(
    request: Request,
    space_id: int,
    code: str = Form(""),
    name: str = Form(""),
    floor: str = Form(""),
    building: str = Form("管院"),
    space_type: str = Form("classroom"),
    capacity: str = Form(""),
    description: str = Form(""),
    equipment: str = Form(""),
    map_x: str = Form(""),
    map_y: str = Form(""),
    panorama_url: str = Form(""),
    is_active: str = Form(""),
    panorama: UploadFile = File(None),
    csrf_token: str = Form(...),
):
    user = require_admin(request)
    check_csrf(request, csrf_token)

    existing = get_space(space_id)
    if not existing:
        raise HTTPException(status_code=404, detail="找不到這個空間")

    data, error = parse_space_form(
        code, name, floor, building, space_type, capacity, description,
        equipment, map_x, map_y, panorama_url, is_active,
    )
    data["id"] = space_id
    if error:
        return render_form(request, user, data, error, is_new=False)

    uploaded_url = None
    if panorama and panorama.filename:
        try:
            uploaded_url = PANORAMA_URL_PREFIX + save_image(panorama, PANORAMA_DIR)
        except ValueError as e:
            return render_form(request, user, data, str(e), is_new=False)
        data["panorama_url"] = uploaded_url  # 上傳的檔案優先；路徑欄清空 = 移除全景圖

    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE spaces
                    SET code = %s, name = %s, floor = %s, building = %s,
                        space_type = %s, is_active = %s, capacity = %s,
                        description = %s, equipment = %s, panorama_url = %s,
                        map_x = %s, map_y = %s, updated_at = CURRENT_TIMESTAMP
                    WHERE id = %s
                    """,
                    (
                        data["code"], data["name"], data["floor"], data["building"],
                        data["space_type"], data["is_active"], data["capacity"],
                        data["description"], data["equipment"], data["panorama_url"],
                        data["map_x"], data["map_y"], space_id,
                    ),
                )
    except UniqueViolation:
        delete_local_panorama(uploaded_url)
        return render_form(request, user, data, "此教室編號已存在。", is_new=False)

    if existing["panorama_url"] != data["panorama_url"]:
        delete_local_panorama(existing["panorama_url"])

    return RedirectResponse("/admin/spaces?msg=saved", status_code=303)


@router.post("/admin/spaces/{space_id}/delete", response_class=HTMLResponse)
def admin_space_delete(
    request: Request,
    space_id: int,
    csrf_token: str = Form(...),
):
    user = require_admin(request)
    check_csrf(request, csrf_token)

    existing = get_space(space_id)
    if not existing:
        raise HTTPException(status_code=404, detail="找不到這個空間")

    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM spaces WHERE id = %s", (space_id,))
    except ForeignKeyViolation:
        return render_admin_list(
            request, user,
            error="此空間已有借用或排課紀錄，無法刪除。可以改成「停用」，一般使用者就看不到了。",
        )

    delete_local_panorama(existing["panorama_url"])
    return RedirectResponse("/admin/spaces?msg=deleted", status_code=303)
