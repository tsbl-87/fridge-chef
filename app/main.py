"""FridgeChef API 入口（T-06）。"""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.database import init_db


@asynccontextmanager
async def lifespan(_: FastAPI):
    """应用启动时建表（首次运行直接可用）。"""
    init_db()
    yield


app = FastAPI(
    title="FridgeChef API",
    description="冰箱清道夫 FridgeChef —— 冰箱剩菜菜谱助手 API",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get("/", include_in_schema=False)
def root() -> dict[str, str]:
    """根路径：告诉访问者 API 活着，文档在哪。"""
    return {"message": "FridgeChef API", "docs": "/docs", "health": "/api/health"}


@app.get("/api/health", tags=["system"], summary="健康检查")
def health() -> dict[str, str]:
    return {"status": "ok"}
