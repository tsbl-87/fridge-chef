"""FridgeChef API 入口（T-06）。"""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.database import init_db
from app.middleware import security_and_request_log_middleware
from app.routers.auth import router as auth_router
from app.routers.chat import router as chat_router
from app.routers.exercise import router as exercise_router
from app.routers.fitness import router as fitness_router
from app.routers.health_diet import router as health_diet_router
from app.routers.me import router as me_router
from app.routers.metrics import router as metrics_router
from app.routers.pantry import router as pantry_router
from app.routers.profile import router as profile_router
from app.routers.recipes import router as recipes_router
from app.routers.voice import router as voice_router
from app.routers.web import router as web_router
from app.services.connectivity import is_online

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_: FastAPI):
    """应用启动时建表（首次运行直接可用）。"""
    init_db()
    yield


app = FastAPI(
    title="FridgeChef API",
    description="FridgeChef 健康饮食管家 —— 根据身体档案、饮食目标、口味与忌口，帮助用户安排每天吃什么、怎么吃",
    version="0.1.0",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
)
app.middleware("http")(security_and_request_log_middleware)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.include_router(auth_router)
app.include_router(pantry_router)
app.include_router(recipes_router)
app.include_router(chat_router)
app.include_router(web_router)
app.include_router(exercise_router)
app.include_router(fitness_router)
app.include_router(health_diet_router)
app.include_router(me_router)
app.include_router(metrics_router)
app.include_router(profile_router)
app.include_router(voice_router)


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


@app.get("/", include_in_schema=False)
def root() -> dict[str, str]:
    """根路径：告诉访问者 API 活着，文档在哪。"""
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
        "message": "在线" if online else "当前离线：页面可以打开，但需要联网后才能使用",
    }
