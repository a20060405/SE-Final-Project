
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
        <div class="card" style="border-left: 4px solid #2563eb;">
            <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px;">
                <div>
                    <span class="badge badge-borrowed" style="margin-bottom:6px;">管理員專區</span>
                    <h2 style="margin:4px 0;">系統管理與審核中心</h2>
                    <p style="margin:0; color:#64748b; font-size:14px;">快速前往帳號審核、教室空間維護與預約借用審核。</p>
                </div>
                <div style="display:flex; flex-wrap:wrap; gap:10px;">
                    <a href="/admin/users" class="btn">帳號審核管理</a>
                    <a href="/admin/spaces" class="btn btn-outline">空間資料管理</a>
                    <a href="/admin/bookings" class="btn btn-outline">預約借用管理</a>
                </div>
            </div>
        </div>
        """

    return f"""
    <!DOCTYPE html>
    <html lang="zh-TW">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>系統首頁｜管院空間管理系統</title>
        <link rel="stylesheet" href="/static/css/theme.css">
        <style>
            .hero {{
                background: linear-gradient(135deg, #0f172a 0%, #1e293b 100%);
                border: 1px solid rgba(201, 161, 82, 0.35);
                border-radius: 18px;
                padding: 28px 32px;
                margin-bottom: 24px;
                color: #ffffff;
                display: flex;
                justify-content: space-between;
                align-items: center;
                flex-wrap: wrap;
                gap: 16px;
                box-shadow: 0 12px 30px rgba(15, 23, 42, 0.12);
            }}
            .module-grid {{
                display: grid;
                grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
                gap: 20px;
            }}
            .module-card {{
                background: #ffffff;
                border: 1px solid #e2e8f0;
                border-radius: 14px;
                padding: 24px;
                box-shadow: 0 4px 14px rgba(15, 23, 42, 0.05);
                display: flex;
                flex-direction: column;
                justify-content: space-between;
                transition: transform 0.15s, box-shadow 0.15s;
            }}
            .module-card:hover {{
                transform: translateY(-2px);
                box-shadow: 0 8px 22px rgba(15, 23, 42, 0.08);
            }}
            .module-tag {{
                display: inline-block;
                background: #f6efe2;
                color: #8c6723;
                border: 1px solid #ead8b3;
                font-size: 12px;
                font-weight: 700;
                padding: 4px 10px;
                border-radius: 999px;
                margin-bottom: 10px;
            }}
            .module-desc {{
                color: #64748b;
                font-size: 14px;
                margin: 8px 0 20px;
                line-height: 1.6;
            }}
        </style>
    </head>
    <body>
        <header class="topbar">
            <div class="topbar-inner">
                <a href="/dashboard" class="brand">
                    <span class="brand-badge">NCNU 管院</span>
                    <span class="brand-title">空間與課程管理系統</span>
                </a>
                <nav class="nav-links">
                    <a href="/dashboard" class="nav-link active">首頁</a>
                    <a href="/spaces" class="nav-link">空間查詢</a>
                    <a href="/bookings" class="nav-link">預約借用</a>
                    <a href="/schedule" class="nav-link">志願排課</a>
                    <form method="post" action="/logout" style="margin:0;">
                        <button type="submit" class="btn btn-outline" style="padding:6px 12px; font-size:13px;">登出</button>
                    </form>
                </nav>
            </div>
        </header>

        <div class="page-container">
            <div class="hero">
                <div>
                    <div style="font-size:12px; color:#e5c888; font-weight:700; letter-spacing:0.8px; margin-bottom:6px;">NATIONAL CHI NAN UNIVERSITY｜MANAGEMENT COLLEGE</div>
                    <h1 style="margin:0; font-size:25px; color:#ffffff;">歡迎回來，{escape(user["full_name"])}</h1>
                    <div style="margin-top:8px; font-size:14px; color:#cbd5e1;">
                        目前登入身分：<span class="badge" style="background:rgba(201,161,82,0.22); color:#f3dfb3; border:1px solid rgba(201,161,82,0.45);">{role}</span>
                    </div>
                </div>
            </div>

            {admin_card}

            <div class="module-grid">
                <div class="module-card">
                    <div>
                        <span class="module-tag">模組一</span>
                        <h2 style="margin:0; font-size:19px;">管院空間查詢</h2>
                        <p class="module-desc">瀏覽各樓層教室資訊、容納人數、設備說明、平面圖位置標示與 360° 全景檢視。</p>
                    </div>
                    <div style="display:flex; gap:8px; flex-wrap:wrap;">
                        <a href="/spaces" class="btn">進入空間查詢</a>
                        {'''<a href="/admin/spaces" class="btn btn-outline">空間管理</a>''' if user["role"] == "admin" else ""}
                    </div>
                </div>

                <div class="module-card">
                    <div>
                        <span class="module-tag">模組二</span>
                        <h2 style="margin:0; font-size:19px;">空間／物品預約借用</h2>
                        <p class="module-desc">查看教室每週借用日曆、線上申請借用空間與多項器材設備，並追蹤審核與領用狀態。</p>
                    </div>
                    <div style="display:flex; gap:8px; flex-wrap:wrap;">
                        <a href="/bookings" class="btn">進入預約借用</a>
                        {'''<a href="/admin/bookings" class="btn btn-outline">預約管理</a>''' if user["role"] == "admin" else ""}
                    </div>
                </div>

                <div class="module-card">
                    <div>
                        <span class="module-tag">模組三</span>
                        <h2 style="margin:0; font-size:19px;">志願排課系統</h2>
                        <p class="module-desc">檢視全院週日曆課表、教師課程時段登記與調整，以及管理員排課衝突偵測與拖曳排課。</p>
                    </div>
                    <div>
                        <a href="/schedule" class="btn">進入志願排課</a>
                    </div>
                </div>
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
