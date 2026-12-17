"""健身运动推荐（T-83）：按目标 / 水平 / 可用时间给动作和组数次数。"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Sequence

DATA_FILE = Path(__file__).resolve().parent.parent.parent / "data" / "exercises.json"

GOAL_LABELS = {
    "gain_weight": "增重",
    "gain_muscle": "增肌",
    "lose_weight": "减肥",
    "lose_fat": "减脂",
    "body_recomp": "塑形",
    "maintain": "保持",
}

GOAL_WEEKLY_TIPS = {
    "gain_muscle": "每周 3~5 次力量训练，同一肌群间隔至少 48 小时，逐步增加重量或次数。",
    "gain_weight": "每周 3~4 次力量训练；吃够蛋白质和总热量，保证睡眠。",
    "lose_fat": "每周 3~5 次有氧 + 2~3 次力量训练；强度循序渐进。",
    "lose_weight": "每周累计 150 分钟中等强度有氧，配合 2 次力量训练，不必一上来就猛练。",
    "body_recomp": "每周 2~3 次力量 + 2 次有氧，优先吃够蛋白质、保证睡眠。",
    "maintain": "每周累计 150 分钟中等强度活动，加 2 次力量训练，规律作息。",
}

DISCLAIMER = (
    "运动建议仅供参考，不构成医疗建议。有伤病、慢性病、孕期或身体不适时，"
    "请先咨询医生或专业教练；运动时量力而行，不舒服立即停止。"
)

_LEVEL_ALLOWED = {
    "beginner": {"入门"},
    "intermediate": {"入门", "进阶"},
}


@lru_cache(maxsize=1)
def load_exercises(path: str | Path = DATA_FILE) -> list[dict[str, Any]]:
    with Path(path).open(encoding="utf-8") as f:
        return json.load(f)


def _score(exercise: dict[str, Any], goal: str) -> float:
    tags = exercise.get("goal_tags") or []
    if goal not in tags:
        return -1.0
    # goal_tags 的前后顺序就是目标相关度（越靠前越推荐）。
    score = 1.0 - tags.index(goal) * 0.12
    category = exercise.get("category")
    if goal in {"gain_muscle", "gain_weight"} and category == "力量":
        score += 0.15
    if goal in {"lose_fat", "lose_weight"}:
        score += min(float(exercise.get("calories_per_minute") or 0) / 100.0, 0.1)
    if goal == "body_recomp" and category in {"力量", "核心"}:
        score += 0.08
    if goal == "maintain" and category == "拉伸":
        score += 0.08
    return min(score, 1.0)


def _reason(exercise: dict[str, Any], goal: str) -> str:
    label = GOAL_LABELS[goal]
    category = exercise.get("category")
    if goal in {"gain_muscle", "gain_weight"}:
        return f"适合{label}：{category}动作，按组数次数循序渐进，配合渐进超负荷。"
    if goal in {"lose_fat", "lose_weight"}:
        return f"适合{label}：动起来消耗热量，可和力量训练搭配，别只靠饿肚子。"
    if goal == "body_recomp":
        return "适合塑形：力量和活动量搭配，帮助改善体态和身体成分。"
    return "适合保持状态：让日常活动量达标，动作难度不高，容易坚持。"


def recommend_exercises(
    exercises: Sequence[dict[str, Any]],
    goal: str,
    *,
    level: str | None = None,
    max_time_minutes: int | None = None,
    limit: int = 6,
) -> dict[str, Any]:
    """返回 {goal, goal_label, goal_fit, exercises, total_minutes, tips, disclaimer}。"""
    if goal not in GOAL_LABELS:
        raise ValueError(f"未知目标：{goal}")
    if level is not None and level not in _LEVEL_ALLOWED:
        raise ValueError(f"未知水平：{level}")
    allowed = _LEVEL_ALLOWED.get(level) if level else None
    n = max(1, min(int(limit or 6), 20))

    pool: list[tuple[float, int, dict[str, Any]]] = []
    for idx, ex in enumerate(exercises):
        if goal not in (ex.get("goal_tags") or []):
            continue
        if allowed is not None and ex.get("difficulty") not in allowed:
            continue
        pool.append((_score(ex, goal), idx, ex))
    pool.sort(key=lambda item: (-item[0], item[1]))

    chosen: list[dict[str, Any]] = []
    total = 0
    for score, _idx, ex in pool:
        if len(chosen) >= n:
            break
        minutes = int(ex.get("minutes") or 0)
        if max_time_minutes is not None and minutes > max_time_minutes:
            continue
        if max_time_minutes is not None and chosen and total + minutes > max_time_minutes:
            continue
        chosen.append({
            **ex,
            "goal_fit": round(score, 2),
            "reason": _reason(ex, goal),
        })
        total += minutes
        if max_time_minutes is not None and total >= max_time_minutes:
            break

    return {
        "goal": goal,
        "goal_label": GOAL_LABELS[goal],
        "exercises": chosen,
        "count": len(chosen),
        "total_minutes": total,
        "weekly_tip": GOAL_WEEKLY_TIPS[goal],
        "tips": [
            GOAL_WEEKLY_TIPS[goal],
            "先热身 5 分钟；动作全程不要憋气；出现疼痛立即停止。",
        ],
        "disclaimer": DISCLAIMER,
    }
