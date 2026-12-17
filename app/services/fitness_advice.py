"""每日健身建议（T-84）：按日期给训练日 / 恢复日 + 当天训练 + 营养 / 恢复提示。"""

from __future__ import annotations

import json
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.services.exercise_engine import (
    DISCLAIMER,
    GOAL_LABELS,
    SCENE_LABELS,
    SCENE_PROMPT,
    load_exercises,
    normalize_scene,
    recommend_exercises,
)

TIPS_FILE = Path(__file__).resolve().parent.parent.parent / "data" / "fitness_tips.json"
_WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

# 每个目标的训练日（0=周一）。其他日子是恢复日，不硬练。
TRAINING_WEEKDAYS = {
    "gain_muscle": {0, 1, 3, 4},
    "gain_weight": {0, 2, 4, 5},
    "lose_fat": {0, 1, 2, 4, 5},
    "lose_weight": {0, 1, 2, 4, 5},
    "body_recomp": {0, 2, 4, 5},
    "maintain": {1, 3, 5},
}

_REST_TRAINING_TIP = "今天休息 / 恢复：散步 10~20 分钟或做下面的拉伸，别练到力竭。"


@lru_cache(maxsize=1)
def load_tips(path: str | Path = TIPS_FILE) -> dict[str, Any]:
    with Path(path).open(encoding="utf-8") as f:
        return json.load(f)


def _allowed_level(level: str | None) -> set[str] | None:
    if level is None:
        return None
    if level == "beginner":
        return {"入门"}
    if level == "intermediate":
        return {"入门", "进阶"}
    raise ValueError(f"未知水平：{level}")


def _stretch_for_rest_day(level: str | None) -> list[dict[str, Any]]:
    allowed = _allowed_level(level)
    stretches = [
        ex for ex in load_exercises()
        if ex.get("category") == "拉伸"
        and (allowed is None or ex.get("difficulty") in allowed)
    ]
    return stretches


def _workout_for_scene(
    goal: str,
    day: date,
    *,
    training_day: bool,
    level: str | None,
    max_time_minutes: int | None,
    scene: str,
) -> tuple[list[dict[str, Any]], int, str]:
    if training_day:
        pool = recommend_exercises(
            load_exercises(),
            goal,
            level=level,
            max_time_minutes=max_time_minutes,
            limit=8,
            scene=scene,
        )["exercises"]
        if pool:
            start = day.toordinal() % len(pool)
            pool = pool[start:] + pool[:start]
        chosen = pool[:3]
        total = sum(int(e.get("minutes") or 0) for e in chosen)
        return chosen, total, "训练日"

    stretches = _stretch_for_rest_day(level)
    if stretches:
        start = day.toordinal() % len(stretches)
        stretches = stretches[start:] + stretches[:start]
    chosen = [
        {**ex, "goal_fit": 0.5, "reason": "恢复日：舒展一下，动作慢一点，不用上强度。"}
        for ex in stretches[:2]
    ]
    total = sum(int(e.get("minutes") or 0) for e in chosen)
    return chosen, total, "恢复日"


def build_daily_advice(
    goal: str,
    *,
    on: date | None = None,
    level: str | None = None,
    max_time_minutes: int | None = None,
    scene: str | None = None,
) -> dict[str, Any]:
    """返回某一天的健身建议（同一天结果固定，方便重试 / 缓存）。"""
    if goal not in GOAL_LABELS:
        raise ValueError(f"未知目标：{goal}")
    day = on or date.today()
    tips = load_tips()
    training_day = day.weekday() in TRAINING_WEEKDAYS[goal]
    chosen_scene = normalize_scene(scene)
    scenes = [chosen_scene] if chosen_scene is not None else ["home", "gym"]
    plans: list[dict[str, Any]] = []
    for item in scenes:
        workout, total_minutes, focus = _workout_for_scene(
            goal,
            day,
            training_day=training_day,
            level=level,
            max_time_minutes=max_time_minutes,
            scene=item,
        )
        plans.append({
            "scene": item,
            "scene_label": SCENE_LABELS[item],
            "headline": f"{GOAL_LABELS[goal]} · {SCENE_LABELS[item]} · {focus}",
            "focus": focus,
            "workout": workout,
            "total_minutes": total_minutes,
        })
    primary = plans[0]
    focus = primary["focus"]

    training_list = tips["training"][goal]
    nutrition_list = tips["nutrition"][goal]
    recovery_list = tips["recovery"]
    index = day.toordinal()
    training_tip = (
        training_list[index % len(training_list)] if training_day else _REST_TRAINING_TIP
    )
    nutrition_tip = nutrition_list[index % len(nutrition_list)]
    recovery_tip = recovery_list[index % len(recovery_list)]

    return {
        "date": day.isoformat(),
        "weekday": _WEEKDAYS[day.weekday()],
        "goal": goal,
        "goal_label": GOAL_LABELS[goal],
        "is_rest_day": not training_day,
        "focus": focus,
        "headline": f"{GOAL_LABELS[goal]} · {focus}",
        "workout": primary["workout"],
        "total_minutes": primary["total_minutes"],
        "scene": chosen_scene,
        "scene_label": SCENE_LABELS.get(chosen_scene) if chosen_scene else None,
        "scene_choice_required": chosen_scene is None,
        "scene_prompt": SCENE_PROMPT,
        "plans": plans,
        "advice": {
            "training": training_tip,
            "nutrition": nutrition_tip,
            "recovery": recovery_tip,
        },
        "training_weekdays": [_WEEKDAYS[i] for i in sorted(TRAINING_WEEKDAYS[goal])],
        "disclaimer": DISCLAIMER,
    }
