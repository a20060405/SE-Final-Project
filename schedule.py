from pathlib import Path
from fastapi import APIRouter, Request, Form, Body
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from psycopg.rows import dict_row
from database import get_db_connection

router = APIRouter(prefix="/schedule", tags=["schedule"])

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

def get_current_user(request: Request):
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    with get_db_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "SELECT id, username, full_name, role, status FROM users WHERE id = %s AND status = 'approved'",
                (user_id,)
            )
            user = cur.fetchone()
    if not user:
        request.session.clear()
    return user

def detect_conflicts(courses):
    conflicts = []
    n = len(courses)
    for i in range(n):
        for j in range(i + 1, n):
            c1 = courses[i]
            c2 = courses[j]
            if c1["day_of_week"] == c2["day_of_week"]:
                if not (c1["end_period"] < c2["start_period"] or c1["start_period"] > c2["end_period"]):
                    reasons = []
                    if c1["teacher_id"] == c2["teacher_id"]:
                        reasons.append("同一位教師時段重疊")
                    r1 = c1["assigned_room"] or c1["preferred_room"]
                    r2 = c2["assigned_room"] or c2["preferred_room"]
                    if r1 and r2 and r1 == r2:
                        reasons.append(f"教室 ({r1}) 時段重疊")
                    if reasons:
                        conflicts.append({
                            "course1": c1,
                            "course2": c2,
                            "reason": "、".join(reasons)
                        })
    return conflicts

@router.get("/", response_class=HTMLResponse)
def schedule_home(request: Request, msg: str = ""):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/", status_code=303)

    with get_db_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "SELECT c.*, u.full_name AS teacher_name FROM courses c JOIN users u ON c.teacher_id = u.id ORDER BY c.day_of_week ASC, c.start_period ASC, c.id ASC"
            )
            all_courses = cur.fetchall()

            cur.execute("SELECT id, full_name FROM users WHERE role = 'teacher' AND status = 'approved' ORDER BY id ASC")
            teachers = cur.fetchall()

    my_courses = [c for c in all_courses if c["teacher_id"] == user["id"]]
    conflicts = detect_conflicts(all_courses)

    return templates.TemplateResponse(
        request=request,
        name="schedule.html",
        context={
            "user": user,
            "msg": msg,
            "all_courses": all_courses,
            "my_courses": my_courses,
            "teachers": teachers,
            "conflicts": conflicts
        }
    )

@router.post("/courses/add")
def add_course(
    request: Request,
    course_code: str = Form(...),
    course_name: str = Form(...),
    credits: int = Form(...),
    required_type: str = Form(...),
    preferred_room: str = Form(""),
    assigned_room: str = Form(""),
    day_of_week: int = Form(...),
    start_period: int = Form(...),
    end_period: int = Form(...),
    teacher_id: int = Form(None)
):
    user = get_current_user(request)
    if not user or user["role"] not in ["teacher", "admin"]:
        return RedirectResponse(url="/", status_code=303)

    if end_period < start_period:
        return RedirectResponse(url="/schedule?msg=結束節次不能小於開始節次", status_code=303)

    target_teacher_id = user["id"] if user["role"] == "teacher" else teacher_id
    if not target_teacher_id:
        return RedirectResponse(url="/schedule?msg=請選擇授課教師", status_code=303)

    status = "approved" if user["role"] == "admin" else "pending"
    final_assigned_room = assigned_room.strip() if user["role"] == "admin" else ""

    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO courses (course_code, course_name, teacher_id, credits, required_type, preferred_room, assigned_room, day_of_week, start_period, end_period, status) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        course_code.strip(), course_name.strip(), target_teacher_id, credits, required_type,
                        preferred_room.strip(), final_assigned_room, day_of_week, start_period, end_period, status
                    )
                )
        return RedirectResponse(url="/schedule?msg=課程新增成功", status_code=303)
    except Exception:
        return RedirectResponse(url="/schedule?msg=課程代碼重複或資料格式錯誤", status_code=303)

@router.post("/courses/update/{course_id}")
def update_course(
    request: Request,
    course_id: int,
    course_name: str = Form(...),
    credits: int = Form(...),
    required_type: str = Form(...),
    preferred_room: str = Form(""),
    assigned_room: str = Form(""),
    day_of_week: int = Form(...),
    start_period: int = Form(...),
    end_period: int = Form(...),
    teacher_id: int = Form(None),
    status: str = Form(None)
):
    user = get_current_user(request)
    if not user or user["role"] not in ["teacher", "admin"]:
        return RedirectResponse(url="/", status_code=303)

    if end_period < start_period:
        return RedirectResponse(url="/schedule?msg=結束節次不能小於開始節次", status_code=303)

    with get_db_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT * FROM courses WHERE id = %s", (course_id,))
            course = cur.fetchone()
            if not course:
                return RedirectResponse(url="/schedule?msg=找不到該課程", status_code=303)

            if user["role"] == "teacher" and course["teacher_id"] != user["id"]:
                return RedirectResponse(url="/schedule?msg=權限不足：只能修改自己的課程", status_code=303)

            if user["role"] == "teacher":
                cur.execute(
                    "UPDATE courses SET course_name = %s, credits = %s, required_type = %s, preferred_room = %s, day_of_week = %s, start_period = %s, end_period = %s, status = 'pending' WHERE id = %s AND teacher_id = %s",
                    (
                        course_name.strip(), credits, required_type,
                        preferred_room.strip(), day_of_week, start_period, end_period,
                        course_id, user["id"]
                    )
                )
            else:
                new_teacher = teacher_id if teacher_id else course["teacher_id"]
                new_status = status if status in ["pending", "approved", "rejected"] else course["status"]
                cur.execute(
                    "UPDATE courses SET course_name = %s, teacher_id = %s, credits = %s, required_type = %s, preferred_room = %s, assigned_room = %s, day_of_week = %s, start_period = %s, end_period = %s, status = %s WHERE id = %s",
                    (
                        course_name.strip(), new_teacher, credits, required_type,
                        preferred_room.strip(), assigned_room.strip(), day_of_week,
                        start_period, end_period, new_status, course_id
                    )
                )

    return RedirectResponse(url="/schedule?msg=課程資料已更新", status_code=303)

@router.post("/courses/delete/{course_id}")
def delete_course(request: Request, course_id: int):
    user = get_current_user(request)
    if not user or user["role"] not in ["teacher", "admin"]:
        return RedirectResponse(url="/", status_code=303)

    with get_db_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT * FROM courses WHERE id = %s", (course_id,))
            course = cur.fetchone()
            if not course:
                return RedirectResponse(url="/schedule?msg=找不到該課程", status_code=303)

            if user["role"] == "teacher" and course["teacher_id"] != user["id"]:
                return RedirectResponse(url="/schedule?msg=權限不足：只能刪除自己的課程", status_code=303)

            cur.execute("DELETE FROM courses WHERE id = %s", (course_id,))

    return RedirectResponse(url="/schedule?msg=課程已刪除", status_code=303)

@router.post("/api/drag_move")
def drag_move_course(request: Request, payload: dict = Body(...)):
    user = get_current_user(request)
    if not user or user["role"] != "admin":
        return JSONResponse(status_code=403, content={"ok": False, "error": "僅管理員可拖曳調整排課"})

    course_id = payload.get("course_id")
    new_day = int(payload.get("day_of_week"))
    new_start = int(payload.get("start_period"))

    with get_db_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT * FROM courses WHERE id = %s", (course_id,))
            course = cur.fetchone()
            if not course:
                return JSONResponse(status_code=404, content={"ok": False, "error": "找不到課程"})

            duration = course["end_period"] - course["start_period"]
            new_end = new_start + duration
            if new_end > 14:
                new_end = 14
                new_start = max(1, 14 - duration)

            cur.execute(
                "UPDATE courses SET day_of_week = %s, start_period = %s, end_period = %s WHERE id = %s",
                (new_day, new_start, new_end, course_id)
            )

    return JSONResponse(content={"ok": True})
