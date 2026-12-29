"""测试进程的环境隔离：任何测试导入应用前都必须有测试专用安全配置。"""

import os
from pathlib import Path

import pytest

# 测试专用 JWT 秘钥，只在当前测试进程内使用；不进入生产配置。
os.environ.setdefault(
    "JWT_SECRET",
    "test-only-jwt-secret-not-for-production-0123456789abcdef",
)
# 默认关闭限流，避免大量注册/登录用例互相污染；限流单测会自行打开。
os.environ.setdefault("RATE_LIMIT_ENABLED", "0")
# 默认关闭 Cookie 会话，避免 TestClient 把注册/登录响应的 Cookie 带进后续"未登录"断言；
# Cookie 专项测试自行打开 settings.auth_cookie_enabled。
os.environ.setdefault("AUTH_COOKIE_ENABLED", "0")
# 首页建议的规则版断言需要确定性；LLM 个性化单独用假客户端测试。
os.environ.setdefault("HOME_SUGGESTIONS_AI_ENABLED", "0")
# 既有对话用例覆盖云端模型路径；本地快答与纯本地模式用独立用例显式打开。
os.environ.setdefault("CHAT_FAST_PATH", "0")
os.environ.setdefault("CHAT_LOCAL_ONLY", "0")
# 既有模型生成/首页建议用例保持同步模型路径；1 秒快路径由独立用例覆盖。
os.environ.setdefault("HOME_SUGGESTIONS_FAST_PATH", "0")
os.environ.setdefault("RECIPE_GENERATE_FAST_PATH", "0")

# 生产默认数据已移除；测试通过显式夹具路径保留历史覆盖样本。
_FIXTURE_DIR = Path(__file__).resolve().parents[1] / "test_support" / "fixtures"
os.environ.setdefault(
    "FRIDGECHEF_RECIPE_SEED_FILE", str(_FIXTURE_DIR / "recipes.json")
)
os.environ.setdefault(
    "FRIDGECHEF_FOOD_CATALOG_FILE", str(_FIXTURE_DIR / "food_nutrition.json")
)
os.environ.setdefault(
    "FRIDGECHEF_FOOD_SOURCES_FILE", str(_FIXTURE_DIR / "food_sources.json")
)


@pytest.fixture(autouse=True, scope="session")
def _freeze_shared_rate_limit_clock():
    """共享固定窗口限流按秒对齐；测试固定时钟，避免恰好在窗口边界上抖动。"""
    from app.services.rate_limit import set_rate_limit_clock

    set_rate_limit_clock(lambda: 1_700_000_000.0)
    yield
    set_rate_limit_clock(None)


@pytest.fixture(autouse=True)
def _reset_meal_plan_cache_between_tests():
    """不同测试各自建内存库；周餐单的进程级快速缓存不能把上一个库的结果带过来。"""
    from app.services.fitness_plan import clear_meal_plan_cache

    clear_meal_plan_cache()
    yield
    clear_meal_plan_cache()


@pytest.fixture()
def generous_week_scan_budget(monkeypatch):
    """周餐单多样性用例只验正确性；放宽 0.95 秒扫描预算，避免机器繁忙时误判。"""
    from app.services import fitness_plan

    monkeypatch.setattr(fitness_plan, "_WEEKLY_SCAN_BUDGET_SECONDS", 10.0)
