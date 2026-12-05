import re
from datetime import date, timedelta

from fastapi.testclient import TestClient

from auth import hash_password
from database import get_db_connection
from main import app


def extract_csrf(html: str) -> str:
    m = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert m, "HTML 中找不到 csrf_token"
    return m.group(1)


def setup_test_users():
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            for uname, fname, role in [
                ("test_student_m2", "測試學生M2", "student"),
                ("test_teacher_m2", "測試老師M2", "teacher"),
                ("test_admin_m2", "測試管理員M2", "admin"),
            ]:
                cur.execute(
                    """
                    INSERT INTO users (username, password_hash, full_name, email, role, status)
                    VALUES (%s, %s, %s, %s, %s, 'approved')
                    ON CONFLICT (username) DO UPDATE
                    SET status = 'approved', role = EXCLUDED.role
                    """,
                    (uname, hash_password("TestPass123!"), fname, f"{uname}@ncnu.edu.tw", role),
                )
        conn.commit()


def cleanup_test_data():
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                DELETE FROM bookings
                WHERE user_id IN (
                    SELECT id FROM users WHERE username IN ('test_student_m2', 'test_teacher_m2', 'test_admin_m2')
                )
                """
            )
            cur.execute(
                "DELETE FROM users WHERE username IN ('test_student_m2', 'test_teacher_m2', 'test_admin_m2')"
            )
        conn.commit()


def login_as(client: TestClient, username: str):
    resp = client.post(
        "/login",
        data={"username": username, "password": "TestPass123!"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    assert resp.headers["location"] == "/dashboard"


def run_all_tests():
    setup_test_users()
    try:
        # 1. 未登入者無法使用預約功能與管理功能
        anon = TestClient(app)
        assert anon.get("/bookings", follow_redirects=False).status_code == 303
        assert anon.post("/bookings/create", follow_redirects=False).status_code == 401
        assert anon.get("/admin/bookings", follow_redirects=False).status_code == 303

        # 2. 學生登入後可進入 Dashboard 與 /bookings，但不可進入 /admin/bookings
        student = TestClient(app)
        login_as(student, "test_student_m2")
        dash = student.get("/dashboard")
        assert dash.status_code == 200
        assert "/bookings" in dash.text

        assert student.get("/admin/bookings").status_code == 403
        assert student.post(
            "/admin/bookings/1/review",
            data={"decision": "approved", "review_comment": "", "csrf_token": "x"},
        ).status_code == 403

        # 3. 老師登入後同樣不可進入 /admin/bookings
        teacher = TestClient(app)
        login_as(teacher, "test_teacher_m2")
        assert teacher.get("/admin/bookings").status_code == 403

        # 4. 取得 CSRF token 並測試時間驗證（開始時間 >= 結束時間）
        b_page = student.get("/bookings")
        assert b_page.status_code == 200
        s_csrf = extract_csrf(b_page.text)

        test_date = (date.today() + timedelta(days=14)).isoformat()
        bad_time = student.post(
            "/bookings/create",
            data={
                "csrf_token": s_csrf,
                "space_id": "1",
                "booking_date": test_date,
                "start_time": "14:00",
                "end_time": "12:00",
                "purpose": "錯誤時間測試",
            },
            follow_redirects=True,
        )
        assert "開始時間必須早於結束時間" in bad_time.text

        # 5. CSRF 驗證失敗應回傳 403
        bad_csrf = student.post(
            "/bookings/create",
            data={
                "csrf_token": "invalid_token",
                "space_id": "1",
                "booking_date": test_date,
                "start_time": "09:00",
                "end_time": "11:00",
                "purpose": "CSRF 測試",
            },
        )
        assert bad_csrf.status_code == 403

        # 6. 學生送出預約申請（含多項物品）
        ok_create = student.post(
            "/bookings/create",
            data={
                "csrf_token": s_csrf,
                "space_id": "1",
                "booking_date": test_date,
                "start_time": "09:00",
                "end_time": "11:00",
                "purpose": "學生專題討論",
                "item_ids": ["1", "2"],
                "qty_1": "1",
                "qty_2": "1",
            },
            follow_redirects=True,
        )
        assert ok_create.status_code == 200
        assert "已送出" in ok_create.text
        assert "學生專題討論" in ok_create.text

        # 7. 老師看不到學生的私人借用紀錄
        t_page = teacher.get("/bookings")
        assert "學生專題討論" not in t_page.text.split("我的借用紀錄")[1]

        # 8. 管理員審核通過 -> 領用 -> 歸還完整流程
        admin = TestClient(app)
        login_as(admin, "test_admin_m2")
        adm_page = admin.get("/admin/bookings")
        assert adm_page.status_code == 200
        a_csrf = extract_csrf(adm_page.text)

        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id FROM bookings WHERE purpose = '學生專題討論' ORDER BY id DESC LIMIT 1"
                )
                booking_id = cur.fetchone()[0]

        # 核准
        rev_resp = admin.post(
            f"/admin/bookings/{booking_id}/review",
            data={"decision": "approved", "review_comment": "准予借用", "csrf_token": a_csrf},
            follow_redirects=True,
        )
        assert "已核准" in rev_resp.text

        # 9. 同一教室衝突時段不可再預約
        conflict_resp = student.post(
            "/bookings/create",
            data={
                "csrf_token": s_csrf,
                "space_id": "1",
                "booking_date": test_date,
                "start_time": "10:00",
                "end_time": "12:00",
                "purpose": "衝突時段測試",
            },
            follow_redirects=True,
        )
        assert "已有核准或借出中的預約" in conflict_resp.text

        # 10. 領用與歸還
        borrow_resp = admin.post(
            f"/admin/bookings/{booking_id}/borrow",
            data={"csrf_token": a_csrf},
            follow_redirects=True,
        )
        assert "已註記領用借出" in borrow_resp.text

        return_resp = admin.post(
            f"/admin/bookings/{booking_id}/return",
            data={"csrf_token": a_csrf},
            follow_redirects=True,
        )
        assert "已確認歸還" in return_resp.text

        # 11. 退件後不可領用
        student.post(
            "/bookings/create",
            data={
                "csrf_token": s_csrf,
                "space_id": "2",
                "booking_date": test_date,
                "start_time": "13:00",
                "end_time": "15:00",
                "purpose": "退件測試",
            },
        )
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM bookings WHERE purpose = '退件測試' ORDER BY id DESC LIMIT 1")
                rej_id = cur.fetchone()[0]

        admin.post(
            f"/admin/bookings/{rej_id}/review",
            data={"decision": "rejected", "review_comment": "不符規定", "csrf_token": a_csrf},
        )
        bad_borrow = admin.post(
            f"/admin/bookings/{rej_id}/borrow",
            data={"csrf_token": a_csrf},
            follow_redirects=True,
        )
        assert "僅「審核通過」的預約可註記領用借出" in bad_borrow.text

        # 12. 登出功能正常
        logout_resp = student.post("/logout", follow_redirects=False)
        assert logout_resp.status_code == 303

        print("ALL 12 INTEGRATION & SECURITY TESTS PASSED!")
    finally:
        cleanup_test_data()


if __name__ == "__main__":
    run_all_tests()
