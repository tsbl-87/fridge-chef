r"""T-166 一键演示脚本：注册→我的冰箱→推荐→菜谱详情→记一餐→周报。

用法：.\.venv\Scripts\python.exe scripts\demo.py [--keep-db]
默认临时 SQLite（运行完删除）；不调用真实 LLM/视觉 Key，也不需要先打开网页。
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="FridgeChef 一键演示")
    parser.add_argument("--keep-db", action="store_true", help="保留演示用 SQLite 文件并打印路径")
    args = parser.parse_args(argv)

    temp_dir = Path(tempfile.mkdtemp(prefix="fridgechef-demo-"))
    database = temp_dir / "demo.db"
    os.environ["DATABASE_URL"] = "sqlite:///" + database.as_posix()
    os.environ["RATE_LIMIT_BACKEND"] = "memory"
    os.environ["REMINDER_SCAN_INTERVAL_SECONDS"] = "0"
    os.environ["TOKEN_CLEANUP_INTERVAL_SECONDS"] = "0"
    os.environ.setdefault("JWT_SECRET", "demo-only-secret-for-local-script-0123456789abcdef")

    from fastapi.testclient import TestClient
    from sqlmodel import Session

    from app.database import engine
    from app.main import app
    from data.seed import seed_recipes

    def call(client, method: str, path: str, token: str | None = None, **kwargs):
        headers = kwargs.pop("headers", {})
        if token:
            headers["Authorization"] = "Bearer " + token
        response = client.request(method, path, headers=headers, **kwargs)
        if response.status_code >= 400:
            raise AssertionError(f"{method} {path} → {response.status_code}: {response.text[:300]}")
        return response

    def step(index: int, text: str) -> None:
        print(f"[{index}/7] {text}")

    try:
        with TestClient(app) as client:
            with Session(engine) as seed_session:
                seed_recipes(seed_session)
            step(1, "健康检查 GET /api/health …")
            health = call(client, "GET", "/api/health")
            print("     ", health.json())

            step(2, "注册演示账号 …")
            username = "demo_" + str(int(time.time() * 1000))[-8:]
            registered = call(
                client,
                "POST",
                "/api/auth/register",
                json={"username": username, "password": "demo-pass-123"},
            ).json()
            token = registered["access_token"]
            print("      用户：", username)

            step(3, "往我的冰箱加入 番茄 / 鸡蛋 / 葱 …")
            for name in ("番茄", "鸡蛋", "葱"):
                call(
                    client,
                    "POST",
                    "/api/pantry/items",
                    token=token,
                    json={"name": name, "quantity": 1, "unit": "份"},
                )
            pantry = call(client, "GET", "/api/pantry/items", token=token).json()
            print("      冰箱食材：", "、".join(item["name"] for item in pantry))

            step(4, "按目标推荐下一餐 …")
            recommendations = call(
                client, "POST", "/api/recipes/recommend", token=token, json={"limit": 3}
            ).json()["recommendations"]
            if not recommendations:
                raise AssertionError("推荐为空")
            for row in recommendations:
                recipe = row["recipe"]
                print(f"      {recipe['title']}（{recipe['calories_kcal']} kcal）")
            top = recommendations[0]["recipe"]

            step(5, "打开推荐菜谱详情 …")
            detail = call(client, "GET", f"/api/recipes/{top['id']}", token=token).json()
            print("      菜谱：", detail["title"])

            step(6, "记下这一餐（午餐 1 份） …")
            meal = call(
                client,
                "POST",
                "/api/fitness/meals",
                token=token,
                json={"recipe_id": top["id"], "meal_type": "lunch", "servings": 1},
            ).json()
            print(f"      已记：{meal['dish_name']} · {meal['calories_kcal']} kcal")

            step(7, "看今天的进度与本周周报 …")
            progress = call(client, "GET", "/api/fitness/progress", token=token).json()
            report = call(client, "GET", "/api/fitness/report/weekly", token=token).json()
            print("      今日已摄入：", progress.get("calories", {}).get("consumed"))
            print("      周报记录天数：", report.get("recorded_days"), "/", report.get("days"))

            history = call(client, "POST", "/api/cook-history", token=token, json={"recipe_id": top["id"]})
            assert history.status_code == 201
            print("      做菜历史已记一笔。")
        print("\n演示完成：注册→冰箱→推荐→菜谱→记餐→进度/周报 全部通过。")
        if args.keep_db:
            print("演示数据库保留在：", database)
        return 0
    finally:
        if not args.keep_db:
            shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
