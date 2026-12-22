
# SE-Final-Project

軟體工程期末專案－管院空間管理系統

## 小組分工

| 組員姓名 | 學號 | GitHub Username | 負責工作 |
|---|---|---|---|
| 馮懷立 | 113213010 | willy0813 | 模組一：管院空間查詢、模組一與二影片剪輯、模組一操作錄影 |
| 陳宥蓉 | 113213083 | a20060405 | 模組二：預約借用、介面大廳設計與系統整合、模組二操作錄影 |
| 黃科竤 | 113213031 | kurt950204-blip | 模組三：志願排課系統 |


## 共用功能

- 帳號註冊
- 帳號審核
- 登入與登出
- 使用者身分及權限管理
- PostgreSQL 資料庫連線

## 安裝步驟

1. Clone GitHub 專案。
2. 建立 Python 虛擬環境。
3. 執行 pip install -r requirements.txt。
4. 在 PostgreSQL 建立 se_final_project 資料庫。
5. 選擇該資料庫並執行 sql/00_core.sql。
6. 複製 .env.example 為 .env。
7. 修改自己的資料庫連線設定。
8. 使用 python -c "import secrets; print(secrets.token_hex(32))" 產生金鑰，填入 SESSION_SECRET。
9. 執行 python -m fastapi dev main.py。

## 網站網址

http://127.0.0.1:8000

## 管理員設定

先註冊自己的管理員帳號，再透過 Adminer 執行 SQL，
將該帳號的 role 設為 admin，status 設為 approved。

## Git 分支

- main：共用及整合版本
- feature/common：共用功能
- feature/space：空間查詢
- feature/booking：預約借用
- feature/course：志願排課

請勿將 .env 或資料庫密碼上傳 GitHub。
## 模組一｜管院空間查詢模組

### 一、資料庫建置

請於 `se_final_project` 資料庫依序執行以下 SQL：

1. `sql/00_core.sql`
2. `sql/02_booking.sql`
3. `sql/10_space.sql`
4. `sql/02_ncnu_spaces.sql`

建立共用 `spaces` 資料表、擴充教室資訊欄位，並新增 44 筆管理學院教室資料及平面圖座標。

`sql/20_space_demo_data.sql` 為選用項目，用於新增 360° 全景圖示範資料。

### 二、模組功能與測試

- **一般使用者（免登入）**：由首頁進入「空間查詢」（`/spaces`），可依樓層與關鍵字搜尋教室，查看樓層平面圖、教室位置、詳細資訊及 360° 全景，並可直接連結至教室預約頁面（`/bookings?space_id={id}`）。
- **管理員**：由導覽列進入「空間管理」（`/admin/spaces`），可新增、修改、刪除教室，上傳樓層平面圖及 360° 全景圖、設定教室位置，並切換教室啟用／停用狀態。已被預約或排課引用的教室不可刪除，需改為停用。
- **安全性**：管理頁面需管理員登入，表單具備 CSRF 防護，圖片上傳會檢查副檔名、檔案大小及內容。
- **模組整合**：與其他模組共用 `spaces` 資料表，以 `spaces.id` 作為教室外鍵，並可從教室詳細頁直接進入預約借用功能。

### 三、手動測試

1. 登出狀態開啟 `/spaces`，確認可搜尋教室、查看平面圖及進入教室詳細頁。
2. 以管理員登入 `/admin/spaces`，測試新增教室及設定平面圖位置。
3. 編輯教室並上傳 360° 全景圖，確認詳細頁可正常瀏覽。
4. 將教室設為停用，確認一般使用者無法搜尋到該教室。
5. 登出後開啟 `/admin/spaces`，確認系統會導回登入頁。

## 模組二｜空間／物品預約借用模組

### 資料庫建置

請於 `se_final_project` 資料庫依序執行 `sql/00_core.sql` 與 `sql/02_booking.sql`（內含 `spaces`、`items`、`bookings`、`booking_items` 資料表與測試空間／物品資料）。

### 模組功能與測試

- 一般使用者：登入後由首頁點擊「進入預約借用」（`/bookings`），可切換教室與週次日曆、送出預約申請（支援複選物品與數量）及查詢個人借用紀錄與審核意見。
- 管理員：由首頁點擊「預約管理（管理員）」（`/admin/bookings`），可依狀態、教室、日期篩選申請，執行核准／退件（含審核意見）、註記領用借出及確認歸還。
- 自動化測試：執行 `PYTHONPATH=. .venv/bin/python tests/test_booking.py`。

### 與其他模組整合約定

- **與模組一（空間查詢）整合**：共用 `spaces` 資料表（`id`, `code`, `name`, `building`, `floor`, `capacity`, `space_type`, `is_active`）。模組一若擴充欄位（如 360 全景圖 URL 或平面圖座標），可直接 `ALTER TABLE spaces ADD COLUMN ...` 不影響模組二。
- **與模組三（志願排課）整合**：
  - 模組二於預約與核准時會檢查 `schedules` 資料表（`space_id`, `day_of_week`, `start_time`, `end_time`, `course_name`）是否存在排課衝突。
  - 模組二提供 `GET /api/bookings/approved-slots?space_id=...&start_date=...&end_date=...` 供模組三查詢已核准／已借出時段進行排課衝突檢查。

## 模組三｜志願排課模組

### 資料庫建置

請於 `se_final_project` 資料庫依序執行 `sql/00_core.sql`、`sql/10_space.sql`（或先建置 `spaces` 資料表）與 `sql/03_schedule.sql`（內含 `schedules` 課表資料表）。

### 模組功能與測試

- 排課管理與志願填報：登入後由首頁點擊進入排課系統，老師身分可依星期、節次與教室進行課程排程，並會自動檢查時段與教室是否衝突，學生身分僅可查看課表，管理員身分可以審核老師排課是否通過。
- 學生帳號:kurt9502041 學生密碼:kurt74259401
- 老師帳號:kurt9502042 老師密碼:kurt74259402
- 管理員帳號:kurt950204 管理員密碼:kurt7425940

