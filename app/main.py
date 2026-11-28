"""実習システム「社内ヘルプデスク」の入口。v0.1 は、動くことの確認だけ（health）。"""
from fastapi import FastAPI

from app.config import settings

app = FastAPI(title="AI Dev Handson - Helpdesk", version=settings.app_version)


@app.get("/health", tags=["system"])
def health() -> dict[str, str]:
    """生きているかの確認。外形監視（第 9 巻）が、この URL を見る。"""
    return {"status": "ok", "version": settings.app_version}
