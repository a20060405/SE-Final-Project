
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

    space_count = 0
    my_booking_count = 0
    pending_count = 0
    course_count = 0
    pending_users_count = 0

    with get_db_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT COUNT(*) AS cnt FROM spaces WHERE is_active = TRUE")
            space_count = cur.fetchone()["cnt"]

            cur.execute("SELECT COUNT(*) AS cnt FROM bookings WHERE user_id = %s", (user["id"],))
            my_booking_count = cur.fetchone()["cnt"]

            if user["role"] == "admin":
                cur.execute("SELECT COUNT(*) AS cnt FROM bookings WHERE status = 'pending'")
                pending_count = cur.fetchone()["cnt"]
                cur.execute("SELECT COUNT(*) AS cnt FROM users WHERE status = 'pending'")
                pending_users_count = cur.fetchone()["cnt"]
            else:
                cur.execute("SELECT COUNT(*) AS cnt FROM bookings WHERE user_id = %s AND status = 'pending'", (user["id"],))
                pending_count = cur.fetchone()["cnt"]

            cur.execute("SELECT EXISTS (SELECT 1 FROM information_schema.tables WHERE table_schema = 'public' AND table_name = 'courses') AS ok")
            if cur.fetchone()["ok"]:
                cur.execute("SELECT COUNT(*) AS cnt FROM courses WHERE status != 'rejected'")
                course_count = cur.fetchone()["cnt"]

    admin_card = ""

    if user["role"] == "admin":
        admin_card = f"""
        <div class="card admin-banner" style="border-left: 4px solid #2f6f62; animation: fadeUp 0.45s ease-out;">
            <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:14px;">
                <div>
                    <span class="badge" style="background:#edf6f4; color:#2f6f62; border:1px solid #cce3dd; margin-bottom:6px;">管理員專區</span>
                    <h2 style="margin:4px 0;">系統管理與審核中心</h2>
                    <p style="margin:0; color:#64748b; font-size:14px;">
                        目前待審核帳號 <strong>{pending_users_count}</strong> 筆 ｜ 待審核預約申請 <strong>{pending_count}</strong> 筆
                    </p>
                </div>
                <div style="display:flex; flex-wrap:wrap; gap:10px;">
                    <a href="/admin/users" class="btn">帳號審核管理</a>
                    <a href="/admin/spaces" class="btn btn-outline">空間資料管理</a>
                    <a href="/admin/bookings" class="btn btn-outline">預約借用管理</a>
                </div>
            </div>
        </div>
        """

    pending_label = "全院待審核預約" if user["role"] == "admin" else "我的待審核預約"

    return f"""
    <!DOCTYPE html>
    <html lang="zh-TW">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>系統首頁｜管院空間管理系統</title>
        <link rel="stylesheet" href="/static/css/theme.css">
        <style>
            @keyframes fadeUp {{
                from {{ opacity: 0; transform: translateY(16px); }}
                to {{ opacity: 1; transform: translateY(0); }}
            }}
            @keyframes floatSlow {{
                0%, 100% {{ transform: translateY(0px); }}
                50% {{ transform: translateY(-7px); }}
            }}
            .hero {{
                background: linear-gradient(135deg, #ffffff 0%, #edf6f4 60%, #e5f0f3 100%);
                border: 1px solid #d5e3df;
                border-radius: 20px;
                padding: 30px 34px;
                margin-bottom: 24px;
                color: #0f172a;
                display: grid;
                grid-template-columns: 1.35fr 1fr;
                align-items: center;
                gap: 24px;
                box-shadow: 0 10px 30px rgba(15, 23, 42, 0.045);
                animation: fadeUp 0.4s ease-out;
            }}
            .hero-stats {{
                display: grid;
                grid-template-columns: repeat(4, 1fr);
                gap: 10px;
                margin-top: 20px;
            }}
            .hero-stat {{
                background: rgba(255, 255, 255, 0.86);
                border: 1px solid #d9e6e2;
                border-radius: 12px;
                padding: 11px 12px;
                transition: transform 0.2s, box-shadow 0.2s;
            }}
            .hero-stat:hover {{
                transform: translateY(-2px);
                box-shadow: 0 6px 14px rgba(47, 111, 98, 0.08);
            }}
            .hero-stat-num {{
                font-size: 21px;
                font-weight: 800;
                color: #2f6f62;
                line-height: 1.2;
            }}
            .hero-stat-label {{
                font-size: 11px;
                color: #64748b;
                margin-top: 3px;
            }}
            .hero-art {{
                display: flex;
                justify-content: center;
                align-items: center;
            }}
            .hero-svg {{
                width: 100%;
                max-width: 310px;
                animation: floatSlow 4.5s ease-in-out infinite;
                filter: drop-shadow(0 12px 24px rgba(47, 111, 98, 0.12));
            }}
            .module-grid {{
                display: grid;
                grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
                gap: 22px;
            }}
            .module-card {{
                background: #ffffff;
                border: 1px solid #e2e8e5;
                border-radius: 18px;
                overflow: hidden;
                box-shadow: 0 8px 24px rgba(15, 23, 42, 0.045);
                display: flex;
                flex-direction: column;
                justify-content: space-between;
                transition: transform 0.25s ease, box-shadow 0.25s ease, border-color 0.25s ease;
                animation: fadeUp 0.5s ease-out both;
            }}
            .module-card:nth-child(1) {{ animation-delay: 0.06s; }}
            .module-card:nth-child(2) {{ animation-delay: 0.15s; }}
            .module-card:nth-child(3) {{ animation-delay: 0.24s; }}
            .module-card:hover {{
                transform: translateY(-6px);
                border-color: #9ec9bf;
                box-shadow: 0 16px 34px rgba(47, 111, 98, 0.12);
            }}
            .module-banner {{
                height: 126px;
                display: flex;
                align-items: center;
                justify-content: center;
                overflow: hidden;
                border-bottom: 1px solid #eef2f1;
            }}
            .module-banner svg {{
                width: 100%;
                height: 100%;
                transition: transform 0.35s ease;
            }}
            .module-card:hover .module-banner svg {{
                transform: scale(1.05);
            }}
            .module-body {{
                padding: 22px 24px 24px;
                display: flex;
                flex-direction: column;
                justify-content: space-between;
                flex: 1;
            }}
            .module-tag {{
                display: inline-block;
                background: #edf6f4;
                color: #2f6f62;
                border: 1px solid #cce3dd;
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
            .btn-arrow::after {{
                content: " →";
                display: inline-block;
                transition: transform 0.2s ease;
            }}
            .module-card:hover .btn-arrow::after {{
                transform: translateX(4px);
            }}
            @media (max-width: 860px) {{
                .hero {{ grid-template-columns: 1fr; padding: 24px; }}
                .hero-stats {{ grid-template-columns: repeat(2, 1fr); }}
                .hero-art {{ display: none; }}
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
                    <div style="font-size:12px; color:#2f6f62; font-weight:700; letter-spacing:0.8px; margin-bottom:6px;">NATIONAL CHI NAN UNIVERSITY｜MANAGEMENT COLLEGE</div>
                    <h1 style="margin:0; font-size:26px; color:#0f172a;">歡迎回來，{escape(user["full_name"])}</h1>
                    <div style="margin-top:8px; font-size:14px; color:#475569;">
                        目前登入身分：<span class="badge" style="background:#edf6f4; color:#2f6f62; border:1px solid #cce3dd;">{role}</span>
                    </div>

                    <div class="hero-stats">
                        <div class="hero-stat">
                            <div class="hero-stat-num">{space_count}</div>
                            <div class="hero-stat-label">開放教室空間</div>
                        </div>
                        <div class="hero-stat">
                            <div class="hero-stat-num">{my_booking_count}</div>
                            <div class="hero-stat-label">我的預約紀錄</div>
                        </div>
                        <div class="hero-stat">
                            <div class="hero-stat-num">{pending_count}</div>
                            <div class="hero-stat-label">{pending_label}</div>
                        </div>
                        <div class="hero-stat">
                            <div class="hero-stat-num">{course_count}</div>
                            <div class="hero-stat-label">已登記排課數</div>
                        </div>
                    </div>
                </div>

                <div class="hero-art">
                    <svg class="hero-svg" viewBox="0 0 320 220" xmlns="http://www.w3.org/2000/svg">
                        <rect x="20" y="24" width="280" height="172" rx="18" fill="#ffffff" stroke="#d5e3df" stroke-width="2"/>
                        <rect x="38" y="44" width="110" height="62" rx="10" fill="#edf6f4" stroke="#b6dfd5"/>
                        <rect x="50" y="58" width="54" height="10" rx="5" fill="#2f6f62"/>
                        <rect x="50" y="76" width="84" height="8" rx="4" fill="#9ec9bf"/>
                        <rect x="162" y="44" width="120" height="62" rx="10" fill="#e8f1fb" stroke="#bfdbfe"/>
                        <circle cx="192" cy="75" r="16" fill="#3b82f6" opacity="0.2"/>
                        <circle cx="192" cy="75" r="8" fill="#2563eb"/>
                        <rect x="218" y="65" width="48" height="8" rx="4" fill="#1e3a8a" opacity="0.7"/>
                        <rect x="218" y="79" width="36" height="7" rx="3.5" fill="#64748b" opacity="0.5"/>
                        <rect x="38" y="120" width="244" height="54" rx="10" fill="#f8faf9" stroke="#e2e8e5"/>
                        <rect x="52" y="135" width="60" height="24" rx="6" fill="#2f6f62"/>
                        <rect x="122" y="135" width="68" height="24" rx="6" fill="#f8f1e5" stroke="#ead8b8"/>
                        <rect x="200" y="135" width="68" height="24" rx="6" fill="#e0e7ff"/>
                    </svg>
                </div>
            </div>

            {admin_card}

            <div class="module-grid">
                <div class="module-card">
                    <div class="module-banner" style="background: linear-gradient(135deg, #eef6ff 0%, #e0edff 100%);">
                        <svg viewBox="0 0 360 130" xmlns="http://www.w3.org/2000/svg">
                            <rect x="36" y="20" width="288" height="90" rx="12" fill="#ffffff" stroke="#bfdbfe" stroke-width="1.5"/>
                            <rect x="54" y="34" width="86" height="62" rx="8" fill="#eff6ff" stroke="#93c5fd"/>
                            <circle cx="97" cy="60" r="12" fill="#2563eb"/>
                            <circle cx="97" cy="60" r="5" fill="#ffffff"/>
                            <rect x="158" y="38" width="140" height="12" rx="6" fill="#1e3a8a" opacity="0.8"/>
                            <rect x="158" y="60" width="110" height="9" rx="4.5" fill="#64748b" opacity="0.45"/>
                            <rect x="158" y="78" width="76" height="14" rx="7" fill="#dbeafe"/>
                        </svg>
                    </div>
                    <div class="module-body">
                        <div>
                            <span class="module-tag">模組一</span>
                            <h2 style="margin:0; font-size:19px;">管院空間查詢</h2>
                            <p class="module-desc">瀏覽各樓層教室資訊、容納人數、設備說明、平面圖位置標示與 360° 全景檢視。</p>
                        </div>
                        <div style="display:flex; gap:8px; flex-wrap:wrap;">
                            <a href="/spaces" class="btn btn-arrow">進入空間查詢</a>
                            {'''<a href="/admin/spaces" class="btn btn-outline">空間管理</a>''' if user["role"] == "admin" else ""}
                        </div>
                    </div>
                </div>

                <div class="module-card">
                    <div class="module-banner" style="background: linear-gradient(135deg, #edf6f4 0%, #dcf0eb 100%);">
                        <svg viewBox="0 0 360 130" xmlns="http://www.w3.org/2000/svg">
                            <rect x="36" y="20" width="288" height="90" rx="12" fill="#ffffff" stroke="#b6dfd5" stroke-width="1.5"/>
                            <rect x="54" y="34" width="44" height="62" rx="6" fill="#edf6f4" stroke="#9ec9bf"/>
                            <rect x="106" y="34" width="44" height="62" rx="6" fill="#2f6f62"/>
                            <rect x="158" y="34" width="44" height="62" rx="6" fill="#edf6f4" stroke="#9ec9bf"/>
                            <rect x="214" y="38" width="90" height="12" rx="6" fill="#2f6f62"/>
                            <rect x="214" y="60" width="72" height="9" rx="4.5" fill="#64748b" opacity="0.45"/>
                            <rect x="214" y="78" width="58" height="14" rx="7" fill="#dcfce7"/>
                        </svg>
                    </div>
                    <div class="module-body">
                        <div>
                            <span class="module-tag">模組二</span>
                            <h2 style="margin:0; font-size:19px;">空間／物品預約借用</h2>
                            <p class="module-desc">向量平面圖直覺選教室、每週日曆檢視空檔、多項器材同時借用與即時衝突檢查。</p>
                        </div>
                        <div style="display:flex; gap:8px; flex-wrap:wrap;">
                            <a href="/bookings" class="btn btn-arrow">進入預約借用</a>
                            {'''<a href="/admin/bookings" class="btn btn-outline">預約管理</a>''' if user["role"] == "admin" else ""}
                        </div>
                    </div>
                </div>

                <div class="module-card">
                    <div class="module-banner" style="background: linear-gradient(135deg, #f5f3ff 0%, #ede9fe 100%);">
                        <svg viewBox="0 0 360 130" xmlns="http://www.w3.org/2000/svg">
                            <rect x="36" y="20" width="288" height="90" rx="12" fill="#ffffff" stroke="#ddd6fe" stroke-width="1.5"/>
                            <rect x="54" y="34" width="74" height="26" rx="6" fill="#e0e7ff"/>
                            <rect x="138" y="34" width="74" height="26" rx="6" fill="#fef3c7"/>
                            <rect x="222" y="34" width="84" height="26" rx="6" fill="#e0e7ff"/>
                            <rect x="54" y="68" width="110" height="26" rx="6" fill="#6366f1"/>
                            <rect x="174" y="68" width="132" height="26" rx="6" fill="#f3f4f6" stroke="#cbd5e1" stroke-dasharray="4 3"/>
                        </svg>
                    </div>
                    <div class="module-body">
                        <div>
                            <span class="module-tag">模組三</span>
                            <h2 style="margin:0; font-size:19px;">志願排課系統</h2>
                            <p class="module-desc">檢視全院週日曆課表、教師課程時段登記與調整，以及管理員排課衝突偵測與拖曳排課。</p>
                        </div>
                        <div>
                            <a href="/schedule" class="btn btn-arrow">進入志願排課</a>
                        </div>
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
