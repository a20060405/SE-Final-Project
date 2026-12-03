
# SE-Final-Project

軟體工程期末專案－管院空間管理系統

## 小組分工

- 模組一：管院空間查詢
- 模組二：空間／物品預約借用
- 模組三：志願排課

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
