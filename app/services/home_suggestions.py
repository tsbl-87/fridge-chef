"""首页动态建议与轮播文案（2026-12-18）。

只根据用户真实状态生成；没有状态时回落到通用问法。
页面不写死这三枚按钮，由 GET /api/chat/suggestions 提供。
"""

from __future__ import annotations

from typing import Any

from sqlmodel import Session, select

from app.models import Favorite, PantryItem, User
from app.services.fitness import GOAL_LABELS


def _item(item_id: str, label: str, prompt: str, icon: str) -> dict[str, str]:
    return {"id": item_id, "label": label, "prompt": prompt, "icon": icon}


def build_home_suggestions(session: Session, user: User) -> dict[str, Any]:
    user_id = user.id or 0
    pantry_count = len(
        session.exec(select(PantryItem).where(PantryItem.user_id == user_id)).all()
    )
    favorite_count = len(
        session.exec(select(Favorite).where(Favorite.user_id == user_id)).all()
    )
    direction = getattr(user, "profile_direction", "healthy") or "healthy"
    goal = getattr(user, "goal", None) or ""
    goal_label = GOAL_LABELS.get(goal, "") if direction == "fitness" else ""
    protein_target = getattr(user, "protein_target_g", None) or 0

    if pantry_count:
        pantry = _item(
            "pantry",
            "清冰箱做一道",
            "用我冰箱里的食材，推荐 3 道今天能做的菜",
            "fridge",
        )
    else:
        pantry = _item("pantry", "看看冰箱", "我的冰箱里现在有什么？", "fridge")

    if favorite_count:
        today = _item(
            "today",
            "按收藏来一道",
            "按我的收藏口味推荐一道菜",
            "bowl",
        )
    else:
        today = _item("today", "今天吃什么", "今天吃什么？推荐 3 道菜", "bowl")

    if goal_label:
        nutrition = _item(
            "nutrition",
            f"{goal_label}怎么吃",
            f"我在{goal_label}，帮我看看今天怎么吃",
            "leaf",
        )
    elif direction == "medical":
        nutrition = _item(
            "nutrition",
            "清淡怎么吃",
            "我想吃得清淡一点，有什么推荐？",
            "leaf",
        )
    else:
        nutrition = _item("nutrition", "营养建议", "帮我看看今天的营养情况", "leaf")

    plan_one = _item("plan-main", "安排今天的三餐", "帮我安排今天的健康饮食计划", "bowl")
    if goal_label:
        plan_one = _item(
            "plan-main",
            f"按{goal_label}排三餐",
            f"帮我按{goal_label}目标安排今天的健康饮食计划",
            "bowl",
        )
    plan_two = _item("plan-light", "减脂怎么吃", "我在减脂，帮我配今天的餐", "leaf")
    plan_three = _item("plan-shopping", "列采购清单", "帮我列出采购清单和搭配建议", "bookmark")

    copy: list[str] = []
    if favorite_count:
        copy.append(f"你收藏了 {favorite_count} 道菜，今天要不要从收藏里挑一道？")
    if pantry_count:
        copy.append(f"冰箱里记着 {pantry_count} 种食材，先看看这些能搭配出什么。")
    if goal_label:
        copy.append(f"{goal_label}阶段，三餐别忘了蛋白质和蔬菜。")
    if protein_target:
        copy.append(f"今天的蛋白质参考是 {protein_target} g，分到三餐里会更轻松。")
    if direction == "medical":
        copy.append("医疗健康模式下只给通用饮食参考，具体请遵医嘱。")
    copy.append("告诉我想吃什么、手边有什么，或者今天的目标，我来帮你收窄选择。")
    copy.append("每一餐都算数，不用一次就想得很完美。")

    return {
        "suggestions": [pantry, today, nutrition],
        "plan_suggestions": [plan_one, plan_two, plan_three],
        "rotating_copy": copy[:4],
        "context": {
            "pantry_count": pantry_count,
            "favorite_count": favorite_count,
            "goal_label": goal_label,
            "profile_direction": direction,
        },
    }
