
import os
import secrets
from fastapi import HTTPException
from pathlib import Path

from fastapi import FastAPI, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from dotenv import load_dotenv
from markupsafe import escape

from database import get_db_connection
from fastapi.staticfiles import StaticFiles
from spaces import router as spaces_router
from auth import hash_password, verify_password
from booking import router as booking_router

load_dotenv()

app = FastAPI(title="管院空間管理系統")
from schedule import router as schedule_router
app.include_router(schedule_router)

app.add_middleware(
    SessionMiddleware,
    secret_key=os.environ["SESSION_SECRET"],
    same_site="lax",
    max_age=3600
)

BASE_DIR = Path(__file__).resolve().parent

app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

templates = Jinja2Templates(
    directory=str(BASE_DIR / "templates")
)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
app.include_router(spaces_router)


# ==========================
# 共用登入身分查詢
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
                (user_id,)
            )

            user = cur.fetchone()

    if not user:
        request.session.clear()

    return user


# ==========================
# 首頁
# ==========================

@app.get("/", response_class=HTMLResponse)
def home(request: Request):

    user = get_current_user(request)

    if user:
        return RedirectResponse(
            url="/dashboard",
            status_code=303
        )

    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={"message": ""}
    )


# ==========================
# 登入頁面
# ==========================

@app.get("/login")
def login_page():

    return RedirectResponse(
        url="/",
        status_code=303
    )


# ==========================
# 登入功能
# ==========================

@app.post("/login", response_class=HTMLResponse)
def login(
    request: Request,
    username: str = Form(...),
    password: str = Form(...)
):

    username = username.strip()

    with get_db_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT *
                FROM users
                WHERE username = %s
                """,
                (username,)
            )

            user = cur.fetchone()

    if not user or not verify_password(
        password, user["password_hash"]
    ):
        message = "帳號或密碼錯誤。"

    elif user["status"] == "pending":
        message = "您的帳號目前尚未啟用。"

    elif user["status"] == "rejected":
        message = "您的帳號未通過審核。"

    else:
        request.session.clear()
        request.session["user_id"] = user["id"]

        return RedirectResponse(
            url="/dashboard",
            status_code=303
        )

    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={"message": message}
    )


# ==========================
# 註冊頁面
# ==========================

@app.get("/register", response_class=HTMLResponse)
def register_page(request: Request):

    return templates.TemplateResponse(
        request=request,
        name="register.html",
        context={"message": ""}
    )


# ==========================
# 註冊功能
# ==========================

@app.post("/register", response_class=HTMLResponse)
def register(
    request: Request,
    full_name: str = Form(...),
    username: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    confirm_password: str = Form(...),
    role: str = Form(...)
):

    full_name = full_name.strip()
    username = username.strip()
    email = email.strip().lower()

    if (
        not full_name or not username or not email
        or len(full_name) > 100
        or len(username) > 50
        or len(email) > 255
    ):
        message = "請正確填寫所有欄位。"

    elif password != confirm_password:
        message = "兩次輸入的密碼不一致。"

    elif not 8 <= len(password) <= 128:
        message = "密碼長度須為 8 至 128 個字元。"

    elif role not in ["student", "teacher"]:
        message = "使用者身分不正確。"

    else:
        try:
            with get_db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO users (
                            username,
                            password_hash,
                            full_name,
                            email,
                            role,
                            status
                        )
                        VALUES (%s, %s, %s, %s, %s, %s)
                        """,
                        (
                            username,
                            hash_password(password),
                            full_name,
                            email,
                            role,
                            "pending"
                        )
                    )

            message = "註冊成功！"

        except UniqueViolation:
            message = "此帳號或電子信箱已被使用。"

    return templates.TemplateResponse(
        request=request,
        name="register.html",
        context={"message": message}
    )


# ==========================
# 登入後的系統首頁
# ==========================

@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request):

    user = get_current_user(request)

    if not user:
        return RedirectResponse(
            url="/",
            status_code=303
        )

    role_names = {
        "student": "學生",
        "teacher": "老師",
        "admin": "管理員"
    }

    role = role_names.get(user["role"], "未知")

    admin_card = ""

    if user["role"] == "admin":
        admin_card = """
        <div class="card">
            <h2>帳號審核管理</h2>
            <p>審核新註冊的使用者帳號。</p>
            <a href="/admin/users">
                <button>進入帳號審核</button>
            </a>
        </div>
        """

    return f"""
    <!DOCTYPE html>
    <html lang="zh-TW">
    <head>
        <meta charset="UTF-8">
        <title>管院空間管理系統</title>
        <style>
            body {{
                font-family: Arial, sans-serif;
                background: #f1f5f9;
                padding: 40px;
                color: #334155;
            }}

            .container {{
                max-width: 1000px;
                margin: auto;
            }}

            .header {{
                display: flex;
                justify-content: space-between;
                align-items: center;
            }}

            .card {{
                background: white;
                padding: 24px;
                margin-top: 20px;
                border-radius: 12px;
            }}

            button {{
                background: #527da7;
                color: white;
                border: none;
                padding: 10px 20px;
                border-radius: 8px;
                cursor: pointer;
            }}
        </style>
    </head>

    <body>
        <div class="container">

            <div class="header">
                <h1>管院空間管理系統</h1>

                <form method="post" action="/logout">
                    <button type="submit">登出</button>
                </form>
            </div>

            <p>
                歡迎，{escape(user["full_name"])}
                ｜身分：{role}
            </p>

        {admin_card}

            <div class="card">
                <h2>模組一｜管院空間查詢</h2>
                <p>查詢教室及空間資訊。</p>
		<a href="/spaces"><button>進入空間查詢</button></a>
            </div>

            <div class="card">
                <h2>模組二｜空間／物品預約借用</h2>
                <p>預約教室、借用物品及查詢紀錄。</p>
                <a href="/bookings">
                    <button>進入預約借用</button>
                </a>
                {'''<a href="/admin/bookings" style="margin-left: 8px;"><button>預約管理（管理員）</button></a>''' if user["role"] == "admin" else ""}
            </div>

            <div class="card">
                <h2>模組三｜志願排課</h2>
                <p>課程登記及排課管理。</p>
                                <a href="/schedule"><button>進入志願排課</button></a>
            </div>

        </div>
    </body>
    </html>
    """


# ==========================
# 登出功能
# ==========================

@app.post("/logout")
def logout(request: Request):

    request.session.clear()

    return RedirectResponse(
        url="/",
        status_code=303
    )

# ==========================
# 管理員帳號審核頁面
# ==========================

@app.get("/admin/users", response_class=HTMLResponse)
def admin_users(request: Request):

    current_user = get_current_user(request)

    if not current_user:
        return RedirectResponse("/", status_code=303)

    if current_user["role"] != "admin":
        raise HTTPException(
            status_code=403,
            detail="沒有管理員權限"
        )

    if "csrf_token" not in request.session:
        request.session["csrf_token"] = secrets.token_hex(32)

    with get_db_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT id, username, full_name,
                       email, role, status, review_comment
                FROM users
                ORDER BY
                    CASE
                        WHEN status = 'pending' THEN 0
                        ELSE 1
                    END,
                    created_at DESC
                """
            )

            users = cur.fetchall()

    return templates.TemplateResponse(
        request=request,
        name="admin_users.html",
        context={
            "users": users,
            "csrf_token": request.session["csrf_token"]
        }
    )


# ==========================
# 處理管理員審核
# ==========================

@app.post("/admin/users/{user_id}/review")
def review_user(
    request: Request,
    user_id: int,
    decision: str = Form(...),
    comment: str = Form(""),
    csrf_token: str = Form(...)
):

    current_user = get_current_user(request)

    if not current_user:
        return RedirectResponse("/", status_code=303)

    if current_user["role"] != "admin":
        raise HTTPException(
            status_code=403,
            detail="沒有管理員權限"
        )

    expected_token = request.session.get("csrf_token")

    if not expected_token or not secrets.compare_digest(
        expected_token, csrf_token
    ):
        raise HTTPException(
            status_code=403,
            detail="無效的操作請求"
        )

    if decision not in ["approved", "rejected"]:
        raise HTTPException(
            status_code=400,
            detail="審核狀態錯誤"
        )

    if len(comment) > 500:
        raise HTTPException(
            status_code=400,
            detail="審核意見過長"
        )

    with get_db_connection() as conn:
        with conn.cursor() as cur:

            cur.execute(
                """
                UPDATE users
                SET status = %s,
                    review_comment = %s,
                    reviewed_at = CURRENT_TIMESTAMP,
                    reviewed_by = %s
                WHERE id = %s
                  AND role != 'admin'
                  AND status = 'pending'
                """,
                (
                    decision,
                    comment.strip(),
                    current_user["id"],
                    user_id
                )
            )

    return RedirectResponse(
        url="/admin/users",
        status_code=303
    )


app.include_router(booking_router)
