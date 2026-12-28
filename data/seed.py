"""仅测试/开发使用的菜谱夹具导入器。

生产环境不再携带或自动导入内置菜谱；默认的 data/recipes.json 不存在。
测试进程通过 FRIDGECHEF_RECIPE_SEED_FILE 指向 test_support/fixtures/recipes.json。
"""

import json
import os
from pathlib import Path

from sqlmodel import Session, select

from app.database import engine, init_db
from app.models import Recipe

DATA_FILE = Path(__file__).with_name("recipes.json")


def _fixture_file() -> Path:
    override = os.environ.get("FRIDGECHEF_RECIPE_SEED_FILE", "").strip()
    return Path(override) if override else DATA_FILE


def load_recipes(path: Path | None = None) -> list[dict]:
    target = Path(path) if path is not None else _fixture_file()
    if not target.is_file():
        return []
    with target.open(encoding="utf-8") as f:
        return json.load(f)


def seed_recipes(session: Session, recipes: list[dict] | None = None) -> int:
    """导入内置菜谱；已存在（同标题的内置菜谱）就跳过。返回新增数量。"""
    rows = recipes if recipes is not None else load_recipes()
    existing = {
        r.title: r
        for r in session.exec(
            select(Recipe).where(Recipe.owner_id.is_(None), Recipe.source == "builtin")
        ).all()
    }
    created = 0
    for item in rows:
        current = existing.get(item["title"])
        if current is not None:
            # 给旧库补上新加的分类字段；不改用户自建菜谱，也不重复插入。
            if item.get("cuisine") and current.cuisine != item.get("cuisine"):
                current.cuisine = item["cuisine"]
            if item.get("meal_scenes") and current.meal_scenes != item.get("meal_scenes"):
                current.meal_scenes = item["meal_scenes"]
            session.add(current)
            continue
        recipe = Recipe(**item, source="builtin", is_custom=False, owner_id=None)
        session.add(recipe)
        existing[item["title"]] = recipe
        created += 1
    session.commit()
    return created


def main() -> None:
    init_db()
    with Session(engine) as session:
        created = seed_recipes(session)
        total = len(session.exec(select(Recipe)).all())
        print(f"种子完成：新增 {created} 道，共 {total} 道内置菜谱。")


if __name__ == "__main__":
    main()
