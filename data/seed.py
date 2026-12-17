"""把 data/recipes.json 的内置菜谱导入 SQLite（T-15）。

用法：python -m data.seed
可重复执行：同名的内置菜谱不会重复插入。
"""

import json
from pathlib import Path

from sqlmodel import Session, select

from app.database import engine, init_db
from app.models import Recipe

DATA_FILE = Path(__file__).with_name("recipes.json")


def load_recipes(path: Path = DATA_FILE) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def seed_recipes(session: Session, recipes: list[dict] | None = None) -> int:
    """导入内置菜谱；已存在（同标题的内置菜谱）就跳过。返回新增数量。"""
    rows = recipes if recipes is not None else load_recipes()
    existing = {
        r.title
        for r in session.exec(
            select(Recipe).where(Recipe.owner_id.is_(None), Recipe.source == "builtin")
        ).all()
    }
    created = 0
    for item in rows:
        if item["title"] in existing:
            continue
        recipe = Recipe(**item, source="builtin", is_custom=False, owner_id=None)
        session.add(recipe)
        existing.add(item["title"])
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
