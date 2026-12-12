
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
            @keyframes bounceDown {{
                0%, 100% {{ transform: translateY(0); }}
                50% {{ transform: translateY(6px); }}
            }}
            .hero-stage {{
                position: relative;
                min-height: 72vh;
                background: linear-gradient(125deg, #dce1e6 0%, #eef1f4 48%, #ffffff 100%);
                border: 1px solid #d5dbe1;
                border-radius: 26px;
                padding: 48px 36px;
                margin-bottom: 36px;
                display: flex;
                flex-direction: column;
                align-items: center;
                justify-content: center;
                text-align: center;
                overflow: hidden;
                box-shadow: 0 14px 40px rgba(15, 23, 42, 0.06);
                will-change: transform, opacity;
                transform-origin: top center;
                transition: transform 0.08s linear, opacity 0.08s linear;
            }}
            .dual-logo-row {{
                display: inline-flex;
                align-items: center;
                justify-content: center;
                gap: 22px;
                margin-bottom: 22px;
            }}
            .dual-logo-row img {{
                height: 68px;
                width: auto;
                object-fit: contain;
                transition: transform 0.25s ease;
            }}
            .dual-logo-row img:hover {{
                transform: scale(1.06);
            }}
            .im-logo-tint {{
                filter: brightness(0) saturate(100%) invert(42%) sepia(38%) saturate(850%) hue-rotate(155deg) brightness(92%) contrast(92%);
            }}
            .logo-divider {{
                width: 2px;
                height: 54px;
                background: #1e293b;
                border-radius: 2px;
                opacity: 0.75;
            }}
            .topbar-morph-brand {{
                opacity: 0;
                transform: translateY(-6px);
                transition: opacity 0.28s ease, transform 0.28s ease;
            }}
            .topbar.is-merged .topbar-morph-brand {{
                opacity: 1;
                transform: translateY(0);
            }}
            .topbar-mini-logos {{
                display: inline-flex;
                align-items: center;
                gap: 8px;
            }}
            .topbar-mini-logos img {{
                height: 26px;
                width: auto;
            }}
            .topbar-mini-divider {{
                width: 1.5px;
                height: 20px;
                background: #64748b;
            }}
            .hero-bg-art {{
                position: absolute;
                inset: 0;
                pointer-events: none;
                opacity: 0.45;
            }}
            .hero-content {{
                position: relative;
                z-index: 2;
                max-width: 820px;
                animation: fadeUp 0.55s ease-out;
            }}
            .ncnu-logo-box {{
                display: inline-flex;
                align-items: center;
                gap: 12px;
                background: rgba(255, 255, 255, 0.92);
                border: 1px solid #cce3dd;
                padding: 8px 18px;
                border-radius: 999px;
                margin-bottom: 22px;
                box-shadow: 0 4px 14px rgba(47, 111, 98, 0.08);
            }}
            .hero-big-title {{
                font-size: clamp(30px, 4.4vw, 48px);
                font-weight: 800;
                color: #0f172a;
                line-height: 1.2;
                margin: 0 0 14px;
                letter-spacing: -0.5px;
            }}
            .hero-big-title span {{
                color: #2f6f62;
            }}
            .hero-sub {{
                font-size: 16px;
                color: #475569;
                margin: 0 auto 24px;
                max-width: 600px;
            }}
            .hero-stats {{
                display: grid;
                grid-template-columns: repeat(4, 1fr);
                gap: 12px;
                margin: 24px auto 28px;
                max-width: 720px;
            }}
            .hero-stat {{
                background: rgba(255, 255, 255, 0.88);
                backdrop-filter: blur(8px);
                border: 1px solid #d9e6e2;
                border-radius: 14px;
                padding: 13px 14px;
                transition: transform 0.2s, box-shadow 0.2s;
            }}
            .hero-stat:hover {{
                transform: translateY(-3px);
                box-shadow: 0 8px 18px rgba(47, 111, 98, 0.1);
            }}
            .hero-stat-num {{
                font-size: 24px;
                font-weight: 800;
                color: #2f6f62;
                line-height: 1.2;
            }}
            .hero-stat-label {{
                font-size: 12px;
                color: #64748b;
                margin-top: 4px;
            }}
            .scroll-cue {{
                display: inline-flex;
                align-items: center;
                gap: 8px;
                background: #2f6f62;
                color: #ffffff;
                padding: 11px 22px;
                border-radius: 999px;
                font-size: 14px;
                font-weight: 600;
                text-decoration: none;
                box-shadow: 0 6px 18px rgba(47, 111, 98, 0.25);
                transition: background 0.2s, transform 0.2s;
            }}
            .scroll-cue:hover {{
                background: #23554b;
                transform: translateY(-2px);
            }}
            .scroll-cue-arrow {{
                display: inline-block;
                animation: bounceDown 1.6s ease-in-out infinite;
            }}
            .modules-section {{
                scroll-margin-top: 84px;
                padding-top: 8px;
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
                opacity: 0;
                transform: translateY(28px);
                transition: opacity 0.6s ease, transform 0.6s ease, box-shadow 0.25s ease, border-color 0.25s ease;
            }}
            .module-card.is-visible {{
                opacity: 1;
                transform: translateY(0);
            }}
            .module-card:nth-child(2) {{ transition-delay: 0.08s; }}
            .module-card:nth-child(3) {{ transition-delay: 0.16s; }}
            .module-card.is-visible:hover {{
                transform: translateY(-6px);
                border-color: #9ec9bf;
                box-shadow: 0 16px 34px rgba(47, 111, 98, 0.12);
            }}
            .module-card-top {{
                height: 4px;
                width: 100%;
            }}
            .module-body {{
                padding: 26px 26px 26px;
                display: flex;
                flex-direction: column;
                justify-content: space-between;
                flex: 1;
            }}
            .module-head {{
                display: flex;
                align-items: center;
                justify-content: space-between;
                margin-bottom: 14px;
            }}
            .module-icon {{
                width: 44px;
                height: 44px;
                border-radius: 12px;
                display: flex;
                align-items: center;
                justify-content: center;
                font-size: 20px;
                transition: transform 0.25s ease;
            }}
            .module-card:hover .module-icon {{
                transform: scale(1.1) rotate(-3deg);
            }}
            .feature-pills {{
                display: flex;
                flex-wrap: wrap;
                gap: 6px;
                margin: 0 0 22px;
            }}
            .feature-pill {{
                background: #f4f6f5;
                color: #475569;
                border: 1px solid #e2e8e5;
                font-size: 12px;
                padding: 3px 10px;
                border-radius: 999px;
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
                .hero-stage {{ min-height: auto; padding: 36px 20px; }}
                .hero-stats {{ grid-template-columns: repeat(2, 1fr); }}
            }}
        </style>
    </head>
    <body>
        <header class="topbar" id="mainTopbar">
            <div class="topbar-inner">
                <a href="/dashboard" class="brand topbar-morph-brand">
                    <span class="topbar-mini-logos">
                        <img src="/static/images/logos/ncnu_logo.png" alt="暨大校徽">
                        <span class="topbar-mini-divider"></span>
                        <img src="/static/images/logos/im_logo.png" alt="資管系徽" class="im-logo-tint">
                    </span>
                    <span class="brand-title" style="font-size:15px;">國立暨南國際大學 管院空間與排課系統</span>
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
            <section class="hero-stage" id="heroStage">
                <svg class="hero-bg-art" viewBox="0 0 1200 600" preserveAspectRatio="xMidYMid slice" xmlns="http://www.w3.org/2000/svg">
                    <path d="M0 470 Q 260 360 540 450 T 1200 410 L 1200 600 L 0 600 Z" fill="#cfd6dd" opacity="0.5"/>
                    <path d="M0 520 Q 340 430 680 500 T 1200 480 L 1200 600 L 0 600 Z" fill="#ffffff" opacity="0.65"/>
                </svg>

                <div class="hero-content">
                    <div class="dual-logo-row">
                        <img src="/static/images/logos/ncnu_logo.png" alt="國立暨南國際大學校徽">
                        <span class="logo-divider"></span>
                        <img src="/static/images/logos/im_logo.png" alt="暨大資管系徽" class="im-logo-tint">
                    </div>

                    <h1 class="hero-big-title" style="font-size: clamp(26px, 3.8vw, 42px);">
                        國立暨南國際大學 <span>管院空間與排課系統</span>
                    </h1>
                    <p class="hero-sub">
                        歡迎回來，<strong>{escape(user["full_name"])}</strong>（身分：{role}）<br>
                        一站式整合管院教室查詢、向量平面圖預約借用與學期志願排課。
                    </p>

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

                    <a href="#modulesSection" class="scroll-cue" onclick="scrollToModules(event)">
                        向下探索系統模組 <span class="scroll-cue-arrow">↓</span>
                    </a>
                </div>
            </section>

            <div class="modules-section" id="modulesSection">
            {admin_card}

            <div class="module-grid">
                <div class="module-card">
                    <div class="module-card-top" style="background: linear-gradient(90deg, #3b82f6, #60a5fa);"></div>
                    <div class="module-body">
                        <div>
                            <div class="module-head">
                                <span class="module-tag" style="margin:0; background:#eff6ff; color:#1d4ed8; border-color:#bfdbfe;">模組一</span>
                                <div class="module-icon" style="background:#eff6ff; color:#2563eb;">
                                    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"/><circle cx="12" cy="10" r="3"/></svg>
                                </div>
                            </div>
                            <h2 style="margin:0; font-size:20px;">管院空間查詢</h2>
                            <p class="module-desc">瀏覽各樓層教室資訊、容納人數、設備說明、平面圖位置標示與 360° 全景檢視。</p>
                            <div class="feature-pills">
                                <span class="feature-pill">樓層平面圖</span>
                                <span class="feature-pill">360° 全景</span>
                                <span class="feature-pill">免登入查詢</span>
                            </div>
                        </div>
                        <div style="display:flex; gap:8px; flex-wrap:wrap;">
                            <a href="/spaces" class="btn btn-arrow">進入空間查詢</a>
                            {'''<a href="/admin/spaces" class="btn btn-outline">空間管理</a>''' if user["role"] == "admin" else ""}
                        </div>
                    </div>
                </div>

                <div class="module-card">
                    <div class="module-card-top" style="background: linear-gradient(90deg, #2f6f62, #4fa08f);"></div>
                    <div class="module-body">
                        <div>
                            <div class="module-head">
                                <span class="module-tag" style="margin:0;">模組二</span>
                                <div class="module-icon" style="background:#edf6f4; color:#2f6f62;">
                                    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="18" rx="2" ry="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>
                                </div>
                            </div>
                            <h2 style="margin:0; font-size:20px;">空間／物品預約借用</h2>
                            <p class="module-desc">向量平面圖直覺選教室、每週日曆檢視空檔、多項器材同時借用與即時衝突檢查。</p>
                            <div class="feature-pills">
                                <span class="feature-pill">向量選教室</span>
                                <span class="feature-pill">多項器材借用</span>
                                <span class="feature-pill">排課衝突檢查</span>
                            </div>
                        </div>
                        <div style="display:flex; gap:8px; flex-wrap:wrap;">
                            <a href="/bookings" class="btn btn-arrow">進入預約借用</a>
                            {'''<a href="/admin/bookings" class="btn btn-outline">預約管理</a>''' if user["role"] == "admin" else ""}
                        </div>
                    </div>
                </div>

                <div class="module-card">
                    <div class="module-card-top" style="background: linear-gradient(90deg, #6366f1, #818cf8);"></div>
                    <div class="module-body">
                        <div>
                            <div class="module-head">
                                <span class="module-tag" style="margin:0; background:#f5f3ff; color:#4f46e5; border-color:#ddd6fe;">模組三</span>
                                <div class="module-icon" style="background:#f5f3ff; color:#6366f1;">
                                    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/></svg>
                                </div>
                            </div>
                            <h2 style="margin:0; font-size:20px;">志願排課系統</h2>
                            <p class="module-desc">檢視全院週日曆課表、教師課程時段登記與調整，以及管理員排課衝突偵測與拖曳排課。</p>
                            <div class="feature-pills">
                                <span class="feature-pill">週日曆課表</span>
                                <span class="feature-pill">拖曳調整</span>
                                <span class="feature-pill">自動衝突警示</span>
                            </div>
                        </div>
                        <div>
                            <a href="/schedule" class="btn btn-arrow">進入志願排課</a>
                        </div>
                    </div>
                </div>
            </div>
            </div>
        </div>
        <script>
            function scrollToModules(e) {{
                e.preventDefault();
                const el = document.getElementById('modulesSection');
                if (el) el.scrollIntoView({{ behavior: 'smooth', block: 'start' }});
            }}
            const heroStage = document.getElementById('heroStage');
            const mainTopbar = document.getElementById('mainTopbar');
            window.addEventListener('scroll', () => {{
                if (!heroStage) return;
                const y = window.scrollY;
                const progress = Math.min(y / 320, 1);
                heroStage.style.transform = `translateY(${{-progress * 44}}px) scale(${{1 - progress * 0.14}})`;
                heroStage.style.opacity = String(Math.max(1 - progress * 0.95, 0.05));
                if (mainTopbar) {{
                    if (y > 140) mainTopbar.classList.add('is-merged');
                    else mainTopbar.classList.remove('is-merged');
                }}
            }}, {{ passive: true }});

            const observer = new IntersectionObserver((entries) => {{
                entries.forEach(entry => {{
                    if (entry.isIntersecting) {{
                        entry.target.classList.add('is-visible');
                    }}
                }});
            }}, {{ threshold: 0.12 }});
            document.querySelectorAll('.module-card').forEach(card => observer.observe(card));
        </script>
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
