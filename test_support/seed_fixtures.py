"""仅给本地 E2E 准备测试夹具：菜谱 + 食物营养库，不用于生产启动。"""

from __future__ import annotations

from sqlmodel import Session

from app.database import engine, init_db
from app.services.food_nutrition import seed_food_nutrition
from data.seed import seed_recipes


def main() -> None:
    init_db()
    with Session(engine) as session:
        recipes = seed_recipes(session)
        foods = seed_food_nutrition(session)
    print(f"测试夹具：菜谱 {recipes} 道，食物 {foods} 条。")


if __name__ == "__main__":
    main()
