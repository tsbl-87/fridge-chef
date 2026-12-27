"""FridgeChef API 入口（T-06）。"""

import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager
from pathlib import Path

import anyio
from fastapi import FastAPI, Request
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.config import settings
from app.database import engine, init_db
from app.middleware import security_and_request_log_middleware
from app.routers.auth import router as auth_router
from app.routers.chat import router as chat_router
from app.routers.consent import router as consent_router
from app.routers.cook_history import router as cook_history_router
from app.routers.exercise import router as exercise_router
from app.routers.feedback import router as feedback_router
from app.routers.fitness import router as fitness_router
from app.routers.food_data import router as food_data_router
from app.routers.health_diet import router as health_diet_router
from app.routers.me import router as me_router
from app.routers.medical import router as medical_router
from app.routers.medical_reminder import router as medical_reminder_router
from app.routers.memory import router as memory_router
from app.routers.metrics import router as metrics_router
from app.routers.pantry import router as pantry_router
from app.routers.profile import router as profile_router
from app.routers.recipe_rag import router as recipe_rag_router
from app.routers.recipes import router as recipes_router
from app.routers.reminders import router as reminders_router
from app.routers.shopping import router as shopping_router
from app.routers.vision import router as vision_router
from app.routers.voice import router as voice_router
from app.routers.web import router as web_router
from app.routers.workout import router as workout_router
from app.routers.ws import router as ws_router
from app.services import tracing
from app.services.adaptive_tdee import calibrate_due_users
from app.services.connectivity import is_online
from app.services.food_nutrition import seed_food_nutrition
from app.services.llm import create_shared_http_client, set_shared_http_client
from app.services.logging_setup import configure_logging
from app.services.scheduler import mark_due_reminders
from app.services.tokens import cleanup_expired_tokens
from app.services.web import create_shared_web_client, set_shared_web_client

logger = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).resolve().parent / "static"


def _cleanup_tokens_once() -> dict[str, int]:
    with Session(engine) as session:
        return cleanup_expired_tokens(session)


def _calibrate_adaptive_tdee_once() -> dict[str, int]:
    with Session(engine) as session:
        return calibrate_due_users(session)


def _scan_reminders_once() -> dict[str, int]:
    with Session(engine) as session:
        return {"due_marked": len(mark_due_reminders(session))}


async def _reminder_loop(interval_seconds: float) -> None:
    """到期提醒扫描：把到点的 Reminder 标 sent；单次失败只记日志。"""
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            await anyio.to_thread.run_sync(_scan_reminders_once)
        except Exception:  # noqa: BLE001
            logger.exception("后台提醒扫描失败")


async def _token_cleanup_loop(interval_seconds: float) -> None:
    """后台清理过期令牌 + 每周自适应 TDEE 校准；单次失败只记日志，不退出循环。"""
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            await anyio.to_thread.run_sync(_cleanup_tokens_once)
        except Exception:  # noqa: BLE001
            logger.exception("后台清理过期令牌失败")
        try:
            await anyio.to_thread.run_sync(_calibrate_adaptive_tdee_once)
        except Exception:  # noqa: BLE001
            logger.exception("后台自适应 TDEE 校准失败")


@asynccontextmanager
async def lifespan(_: FastAPI):
    """应用启动时建表（首次运行直接可用），并清理过期令牌。"""
    configure_logging(settings.log_json)
    tracer_provider = tracing.setup_tracing()
    init_db()
    try:
        with Session(engine) as seed_session:
            seed_food_nutrition(seed_session)
    except Exception:  # noqa: BLE001
        logger.exception("食物营养库初始化失败")
    try:
        _cleanup_tokens_once()
    except Exception:  # noqa: BLE001
        logger.exception("启动时清理过期令牌失败")
    try:
        _calibrate_adaptive_tdee_once()
    except Exception:  # noqa: BLE001
        logger.exception("启动时自适应 TDEE 校准失败")
    try:
        _scan_reminders_once()
    except Exception:  # noqa: BLE001
        logger.exception("启动时提醒扫描失败")
    # 进程级共享 HTTP 连接池：LLM / 视觉调用复用 keep-alive，不再每次 new AsyncClient。
    shared_http = create_shared_http_client()
    set_shared_http_client(shared_http)
    shared_web = create_shared_web_client()
    set_shared_web_client(shared_web)
    interval = settings.token_cleanup_interval_seconds
    cleanup_task = (
        asyncio.create_task(_token_cleanup_loop(interval)) if interval > 0 else None
    )
    reminder_interval = settings.reminder_scan_interval_seconds
    reminder_task = (
        asyncio.create_task(_reminder_loop(reminder_interval))
        if reminder_interval > 0
        else None
    )
    try:
        yield
    finally:
        if reminder_task is not None:
            reminder_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await reminder_task
        if cleanup_task is not None:
            cleanup_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await cleanup_task
        set_shared_http_client(None)
        await shared_http.aclose()
        set_shared_web_client(None)
        shared_web.close()
        tracing.shutdown_tracing(tracer_provider)


app = FastAPI(
    title="FridgeChef API",
    description="FridgeChef 健康饮食管家 —— 根据身体档案、饮食目标、口味与忌口，帮助用户安排每天吃什么、怎么吃",
    version="0.1.0",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
)
app.middleware("http")(security_and_request_log_middleware)
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=[host.strip() for host in settings.trusted_hosts.split(",") if host.strip()],
)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.include_router(auth_router)
app.include_router(pantry_router)
app.include_router(recipes_router)
app.include_router(recipe_rag_router)
app.include_router(cook_history_router)
app.include_router(shopping_router)
app.include_router(chat_router)
app.include_router(consent_router)
app.include_router(web_router)
app.include_router(food_data_router)
app.include_router(exercise_router)
app.include_router(fitness_router)
app.include_router(feedback_router)
app.include_router(health_diet_router)
app.include_router(me_router)
app.include_router(metrics_router)
app.include_router(medical_router)
app.include_router(medical_reminder_router)
app.include_router(memory_router)
app.include_router(profile_router)
app.include_router(reminders_router)
app.include_router(voice_router)
app.include_router(vision_router)
app.include_router(ws_router)
app.include_router(workout_router)


@app.get("/docs", include_in_schema=False)
async def custom_swagger_ui() -> HTMLResponse:
    """Swagger UI 用本地静态资源（jsdelivr 在国内可能打不开 → 白屏）。"""
    return get_swagger_ui_html(
        openapi_url=app.openapi_url or "/openapi.json",
        title=app.title + " · Swagger UI",
        oauth2_redirect_url=None,
        swagger_js_url="/static/swagger-ui/swagger-ui-bundle.js",
        swagger_css_url="/static/swagger-ui/swagger-ui.css",
        swagger_favicon_url="/static/swagger-ui/favicon-32x32.png",
    )


@app.get("/redoc", include_in_schema=False)
def redoc_redirect() -> RedirectResponse:
    return RedirectResponse(url="/docs")


@app.get("/ui", include_in_schema=False)
def chat_ui() -> FileResponse:
    """一个能直接聊天的网页（T-20，不依赖外网 CDN）。"""
    return FileResponse(STATIC_DIR / "chat.html")


@app.get("/ui/recipe/{recipe_id}", include_in_schema=False)
def recipe_ui(recipe_id: int) -> FileResponse:
    """菜谱详情页（T-22）：逐条朗读步骤。"""
    return FileResponse(STATIC_DIR / "recipe.html")


@app.get("/ui/profile", include_in_schema=False)
def profile_ui() -> FileResponse:
    """健身档案页（T-38）：身体数据 + 目标选择 + 营养目标。"""
    return FileResponse(STATIC_DIR / "profile.html")


@app.get("/ui/progress", include_in_schema=False)
def progress_ui() -> FileResponse:
    """今日进度页（T-44）：热量 / 蛋白质进度条、记一餐表单、体重趋势。"""
    return FileResponse(STATIC_DIR / "progress.html")


@app.get("/ui/fitness", include_in_schema=False)
def fitness_coach_ui() -> FileResponse:
    """今天练什么：动作库、状态降阶、跟练计时、轻打卡与训练提醒。"""
    return FileResponse(STATIC_DIR / "fitness.html")


@app.get("/ui/report", include_in_schema=False)
def report_ui() -> FileResponse:
    """周报页（T-156）：最近 7 天热量/蛋白/体重/记录天数/建议。"""
    return FileResponse(STATIC_DIR / "report.html")


@app.get("/ui/shopping", include_in_schema=False)
def shopping_ui() -> FileResponse:
    """购物清单页（T-162）：添加、勾选完成、删除、缺料一键加入。"""
    return FileResponse(STATIC_DIR / "shopping.html")


@app.get("/ui/recipes/new", include_in_schema=False)
def create_recipe_ui() -> FileResponse:
    """制定菜谱页（T-49）：选食材、生成草稿、编辑并保存。"""
    return FileResponse(STATIC_DIR / "create-recipe.html")


@app.get("/ui/my-recipes", include_in_schema=False)
def my_recipes_ui() -> FileResponse:
    """我的菜谱页（T-49）：自建菜谱列表、详情入口与删除。"""
    return FileResponse(STATIC_DIR / "my-recipes.html")


@app.get("/ui/favorites", include_in_schema=False)
def favorites_ui() -> FileResponse:
    """我的收藏页（T-98）：收藏列表、分组、备注、取消与删除。"""
    return FileResponse(STATIC_DIR / "favorites.html")


@app.get("/ui/settings", include_in_schema=False)
def settings_ui() -> FileResponse:
    """设置页：语言 / 语言播报 / 当前模式。"""
    return FileResponse(STATIC_DIR / "settings.html")


@app.get("/ui/tools", include_in_schema=False)
def recognition_tools_ui() -> FileResponse:
    """SDD V1.0：营养标签 OCR、食材新鲜度、短视频整餐与餐盘照片记一餐。"""
    return FileResponse(STATIC_DIR / "tools.html")


@app.get("/ui/health-rules", include_in_schema=False)
def health_rules_ui() -> FileResponse:
    """SDD V1.0：慢病标签、每日上限、红黑榜与周度风险复盘。"""
    return FileResponse(STATIC_DIR / "health-rules.html")


@app.get("/", include_in_schema=False, response_model=None)
def root(request: Request) -> dict[str, str] | RedirectResponse:
    """根路径：浏览器跳网站页面（保留分享参数）；API 客户端仍拿到说明 JSON。"""
    accept = (request.headers.get("accept") or "").lower()
    if "text/html" in accept:
        target = "/ui"
        if request.url.query:
            target += "?" + request.url.query
        return RedirectResponse(url=target, status_code=307)
    return {
        "message": "FridgeChef API",
        "docs": "/docs",
        "health": "/api/health",
        "ui": "/ui",
    }


@app.get("/api/health", tags=["system"], summary="健康检查")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/connectivity", tags=["system"], summary="当前是否可以联网使用")
def connectivity() -> dict[str, object]:
    online = is_online()
    return {
        "online": online,
        "message": "在线" if online else "当前离线：页面照常可用，仅大模型与联网搜索不可用",
    }
