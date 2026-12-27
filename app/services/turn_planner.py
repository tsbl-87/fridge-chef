"""显式规划-验证层：为多约束任务生成轻量计划，并在本轮结束后核对必需工具。

范围有意收敛到「周/日餐单规划」这类真正多步的任务；普通单轮问答继续走快速路径。
v1 是“计划提示 + 事后校验 + 缺工具时重规划一次”，不是通用自主 Agent。
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from app.services.meal_plan_intent import detect_meal_plan_intent


@dataclass(frozen=True)
class TurnPlan:
    kind: str
    goal: str
    required_tools: tuple[str, ...]
    steps: tuple[str, ...]
    verification: tuple[str, ...]
    replan_hint: str

    def to_prompt(self) -> str:
        lines = [
            "",
            "",
            "【本轮显式计划（系统生成，按步骤执行；不要原样复述本段）】",
            f"任务类型：{self.kind}；目标：{self.goal}",
        ]
        lines.extend(f"{index}. {step}" for index, step in enumerate(self.steps, start=1))
        lines.append("验证标准：" + "；".join(self.verification))
        lines.append("如果工具报错：说明原因、修正参数后重试或改走可行方案；仍然失败就如实告诉用户。")
        return "\n".join(lines)

    def missing_required(self, tools_used: Iterable[str]) -> list[str]:
        used = set(tools_used)
        return [name for name in self.required_tools if name not in used]


def _has(message: str, words: tuple[str, ...]) -> bool:
    return any(word in message for word in words)


_DAY_PLAN_WORDS = ("三餐", "餐单", "饮食安排", "饮食计划", "吃什么的计划")


def build_turn_plan(message: str, current_user: object | None = None) -> TurnPlan | None:
    """只对明确的多步餐单任务返回计划；其他消息返回 None（不打扰快速路径）。"""
    text = str(message or "").strip()
    if not text:
        return None
    intent = detect_meal_plan_intent(text)
    if intent is not None:
        start_hint = {
            "next_week": "start=next_week（从下周一开始）",
            "this_week": "start=this_week（从本周一开始）",
            "today": "start=today（从今天起 7 天）",
        }[intent.start]
        return TurnPlan(
            kind="week_meal_plan",
            goal="结合用户档案与约束，生成一周可执行的三餐计划并核对结果",
            required_tools=("build_meal_plan",),
            steps=(
                "生成周计划：调用 build_meal_plan，scope=week，"
                + start_hint
                + "；用户说了训练日/休息日就传 day_type。",
                "检查返回：是否覆盖 7 天、有无缺餐/错误；把热量与蛋白质口径标成估算并提醒不是医疗建议。",
                "若工具返回错误：按错误原因修正参数重试；仍失败就如实说明，不要编造计划。",
            ),
            verification=(
                "必须成功调用 build_meal_plan（scope=week）",
                "回答不能把估算热量写成精确营养结论",
                "回答要提醒过敏原/慢病约束按用户档案为准，不替代医生",
            ),
            replan_hint="还没有成功调用 build_meal_plan。请继续按计划先读档案再调用工具，不要直接给出一周计划。",
        )
    if _has(text, ("帮我规划", "安排一下", "计划一下", "分步骤", "帮我安排")) and _has(text, ("餐", "食谱", "饮食")):
        return TurnPlan(
            kind="meal_plan",
            goal="拆解用户的饮食安排请求，先读档案，再给出符合约束的安排",
            required_tools=("get_fitness_profile",),
            steps=(
                "先调用 get_fitness_profile 了解目标、忌口与运动场景。",
                "按用户要求调用 build_meal_plan（day/meal/week）或 recommend_recipes。",
                "核对过敏原/慢病约束与估算口径，给出下一步可执行建议。",
            ),
            verification=(
                "必须成功调用 get_fitness_profile",
                "回答不能把估算热量写成精确营养结论",
            ),
            replan_hint="还没有成功调用 get_fitness_profile。请先读档案，再给饮食安排。",
        )
    return None


def verify_turn(
    plan: TurnPlan,
    *,
    tools_used: Iterable[str],
    tool_errors: Iterable[str] = (),
    final_text: str = "",
) -> dict[str, object]:
    """事后验证：必需工具是否成功调用、最终回答是否为空。"""
    missing = plan.missing_required(tools_used)
    errors = list(tool_errors)
    reasons: list[str] = []
    if missing:
        reasons.append("缺少必需工具：" + "、".join(missing))
    if errors:
        reasons.append("工具调用有错误：" + "、".join(errors))
    if not (final_text or "").strip():
        reasons.append("最终回答为空")
    return {
        "ok": not reasons,
        "kind": plan.kind,
        "missing_tools": missing,
        "reasons": reasons,
    }
