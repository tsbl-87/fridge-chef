"""真实模型端到端验收：用你的真实 Key 跑聊天 Function Calling、菜谱生成、识图推荐。

这不是 pytest 里的 mock。脚本会真实请求 `.env` 中配置的模型服务并产生用量费用。
用法：
    .venv\\Scripts\\python.exe scripts\\live_ai_acceptance.py --out evaluation/results/live-ai.json

只有同时配置 LLM_API_KEY / VISION_API_KEY 才会全量通过；缺 Key 时退出码为 2。
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
from collections.abc import Generator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine  # noqa: E402

from app.config import settings  # noqa: E402
from app.database import get_session  # noqa: E402
from app.main import app  # noqa: E402
from data.seed import seed_recipes  # noqa: E402

IMAGE = ROOT / "evaluation" / "fixtures" / "tomato-scrambled-eggs.jpg"
PLACEHOLDER_KEYS = {"sk-xxxx", "change-me", "anonymous-public"}


def _configured(value: str) -> bool:
    return bool(value and value.strip() and value.strip() not in PLACEHOLDER_KEYS)


def _parse_sse(text: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for line in text.splitlines():
        if not line.startswith("data:"):
            continue
        raw = line[5:].strip()
        if not raw or raw == "[DONE]":
            continue
        try:
            events.append(json.loads(raw))
        except json.JSONDecodeError:
            continue
    return events


class Ctx:
    def __init__(self) -> None:
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        SQLModel.metadata.create_all(engine)
        with Session(engine) as session:
            seed_recipes(session)

        def override() -> Generator[Session, None, None]:
            with Session(engine) as session:
                yield session

        app.dependency_overrides[get_session] = override
        self.client = TestClient(app)
        self.engine = engine

    def close(self) -> None:
        self.client.close()
        app.dependency_overrides.clear()


def _register(ctx: Ctx) -> dict[str, str]:
    username = "livecheck" + datetime.now(timezone.utc).strftime("%m%d%H%M%S")
    response = ctx.client.post(
        "/api/auth/register",
        json={"username": username, "password": "secret123"},
    )
    if response.status_code not in (200, 201):
        raise RuntimeError(f"注册测试用户失败：{response.status_code} {response.text[:300]}")
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def check_chat(ctx: Ctx, headers: dict[str, str]) -> dict[str, Any]:
    for name in ("鸡蛋", "番茄", "葱"):
        response = ctx.client.post(
            "/api/pantry/items", headers=headers, json={"name": name, "quantity": 1, "unit": "份"}
        )
        assert response.status_code == 201, response.text
    response = ctx.client.post(
        "/api/chat",
        headers=headers,
        json={"message": "先看看我的冰箱里有什么，再用现有食材推荐一道菜，说明为什么。"},
        timeout=240,
    )
    events = _parse_sse(response.text)
    finals = [event for event in events if event.get("type") == "final"]
    tool_events = [event for event in events if event.get("type") == "tool_call"]
    final = finals[-1] if finals else {}
    reasons: list[str] = []
    if response.status_code != 200:
        reasons.append(f"HTTP {response.status_code}")
    if not finals:
        reasons.append("SSE 没有 final 事件")
    if final.get("engine") != "llm":
        reasons.append(f"engine={final.get('engine')!r}，不是 llm（可能走了本地兜底）")
    if len(str(final.get("content") or "").strip()) < 20:
        reasons.append("LLM 回复为空或过短")
    if not tool_events:
        reasons.append("没有看到 Function Calling 的 tool_call 事件")
    return {
        "passed": not reasons,
        "http_status": response.status_code,
        "engine": final.get("engine"),
        "tools_used": final.get("tools_used") or [],
        "tool_call_events": len(tool_events),
        "content_preview": str(final.get("content") or "")[:200],
        "reasons": reasons,
    }


def check_recipe_generation(ctx: Ctx, headers: dict[str, str]) -> dict[str, Any]:
    response = ctx.client.post(
        "/api/recipes/generate",
        headers=headers,
        json={
            "ingredients": ["鸡蛋", "番茄"],
            "extra_ingredients": ["葱"],
            "goal": "maintain",
            "cuisine": "家常",
            "servings": 2,
        },
        timeout=240,
    )
    reasons: list[str] = []
    body: dict[str, Any] = {}
    try:
        body = response.json()
    except ValueError:
        reasons.append("响应不是 JSON")
    if response.status_code != 200:
        reasons.append(f"HTTP {response.status_code}: {response.text[:200]}")
    if not str(body.get("title") or "").strip():
        reasons.append("草稿没有标题")
    if len(body.get("ingredients") or []) < 2 or len(body.get("steps") or []) < 3:
        reasons.append("草稿用料/步骤数量不足")
    if not body.get("calories_kcal") or not body.get("protein_g"):
        reasons.append("草稿缺少热量/蛋白质")
    return {
        "passed": not reasons,
        "http_status": response.status_code,
        "title": body.get("title"),
        "ingredient_count": len(body.get("ingredients") or []),
        "step_count": len(body.get("steps") or []),
        "calories_kcal": body.get("calories_kcal"),
        "protein_g": body.get("protein_g"),
        "research_note": body.get("research_note"),
        "reasons": reasons,
    }


def check_vision(ctx: Ctx, headers: dict[str, str]) -> dict[str, Any]:
    if not IMAGE.is_file():
        raise RuntimeError(f"缺少验收图片：{IMAGE}")
    encoded = base64.b64encode(IMAGE.read_bytes()).decode("ascii")
    response = ctx.client.post(
        "/api/recipes/recognize",
        headers=headers,
        json={"image_base64": encoded, "mime_type": "image/jpeg", "limit": 3},
        timeout=240,
    )
    reasons: list[str] = []
    body: dict[str, Any] = {}
    try:
        body = response.json()
    except ValueError:
        reasons.append("响应不是 JSON")
    if response.status_code != 200:
        reasons.append(f"HTTP {response.status_code}: {response.text[:200]}")
    if body.get("recognized") is not True:
        reasons.append(f"未识别成功：{body.get('message') or 'recognized != true'}")
    if not body.get("recommendations"):
        reasons.append("识别后没有推荐结果")
    return {
        "passed": not reasons,
        "http_status": response.status_code,
        "recognized": body.get("recognized"),
        "dish_name": body.get("dish_name"),
        "main_ingredients": body.get("main_ingredients") or [],
        "recommendation_count": len(body.get("recommendations") or []),
        "reasons": reasons,
    }


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="FridgeChef 真实模型端到端验收")
    parser.add_argument("--out", help="把结果写到 JSON（不要放进公开仓库）")
    parser.add_argument("--skip-generation", action="store_true", help="暂不验收菜谱生成")
    parser.add_argument("--skip-vision", action="store_true", help="没有视觉 Key 时跳过识图")
    parser.add_argument("--skip-chat", action="store_true", help="暂不验收聊天 Function Calling")
    args = parser.parse_args()

    missing = []
    if not args.skip_chat or not args.skip_generation:
        if not _configured(settings.llm_api_key):
            missing.append("LLM_API_KEY")
    if not args.skip_vision and not _configured(settings.vision_api_key):
        missing.append("VISION_API_KEY")
    if missing:
        print("未配置真实模型 Key：" + "、".join(missing), file=sys.stderr)
        print("请按 .env.example 配置后重跑；没有真实 Key 时不能把 mock 说成实测。", file=sys.stderr)
        return 2

    ctx = Ctx()
    try:
        headers = _register(ctx)
        report: dict[str, Any] = {
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "llm_model": None if args.skip_chat and args.skip_generation else settings.llm_model,
            "llm_base_url": None
            if args.skip_chat and args.skip_generation
            else settings.llm_base_url,
            "vision_model": None if args.skip_vision else settings.vision_model,
            "checks": {},
        }
        if not args.skip_chat:
            report["checks"]["chat"] = check_chat(ctx, headers)
        if not args.skip_generation:
            report["checks"]["recipe_generation"] = check_recipe_generation(ctx, headers)
        if not args.skip_vision:
            report["checks"]["vision"] = check_vision(ctx, headers)
        report["passed"] = all(item["passed"] for item in report["checks"].values())
        for name, item in report["checks"].items():
            print(f"[{'PASS' if item['passed'] else 'FAIL'}] {name}")
            if not item["passed"]:
                for reason in item["reasons"]:
                    print("  - " + reason)
            elif name == "chat":
                print(
                    f"  tools={item['tools_used']} tool_call_events={item['tool_call_events']} "
                    f"preview={item['content_preview']!r}"
                )
            elif name == "recipe_generation":
                print(f"  title={item['title']!r} steps={item['step_count']}")
            elif name == "vision":
                print(f"  dish={item['dish_name']!r} ingredients={item['main_ingredients']}")
        if args.out:
            output = Path(args.out)
            if not output.is_absolute():
                output = ROOT / output
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"结果已写入 {output}")
        return 0 if report["passed"] else 1
    finally:
        ctx.close()


if __name__ == "__main__":
    raise SystemExit(main())
