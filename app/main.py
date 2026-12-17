"""FridgeChef API 入口（T-06）。"""

from fastapi import FastAPI

app = FastAPI(
    title="FridgeChef API",
    description="冰箱清道夫 FridgeChef —— 冰箱剩菜菜谱助手 API",
    version="0.1.0",
)


@app.get("/", include_in_schema=False)
def root() -> dict[str, str]:
    """根路径：告诉访问者 API 活着，文档在哪。"""
    return {"message": "FridgeChef API", "docs": "/docs", "health": "/api/health"}


@app.get("/api/health", tags=["system"], summary="健康检查")
def health() -> dict[str, str]:
    return {"status": "ok"}
