from fastapi import FastAPI
from fastapi.responses import HTMLResponse

app = FastAPI(title="管院空間管理系統")


@app.get("/", response_class=HTMLResponse)
def home():
    return """
    <!DOCTYPE html>
    <html lang="zh-TW">
    <head>
        <meta charset="UTF-8">
        <title>管院空間管理系統</title>
    </head>
    <body>
        <h1>管院空間管理系統</h1>
        <p>軟體工程期末專案</p>
        <ul>
            <li>模組一：管院空間查詢</li>
            <li>模組二：空間／物品預約借用</li>
            <li>模組三：志願排課</li>
        </ul>
    </body>
    </html>
    """
    