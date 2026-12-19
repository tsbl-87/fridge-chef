"""烹饪陪伴（T-103）：按步骤提取计时点、踩坑提示，并给出简短文字答疑。"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.models import Recipe

_CURATED_GUIDES_PATH = Path(__file__).resolve().parents[2] / "data" / "cooking_guides.json"

_TIME_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:[~～〜至到\-–]\s*(\d+(?:\.\d+)?))?\s*(分钟|小时|秒)"
)

_TIP_RULES: list[tuple[tuple[str, ...], str]] = [
    (("腌", "浸泡"), "腌料抓匀，按步骤里的时间计时；中途翻拌一次更均匀。"),
    (("焯", "沸水"), "水大开后再下锅，计时从再次沸腾开始，捞出后沥干。"),
    (("蒸",), "上汽后再开始计时，中途尽量少开盖，避免蒸汽流失。"),
    (("炖", "焖", "煮"), "先煮开后转小火保持微沸；水一次加够，中途补水用热水。"),
    (("煎",), "锅先烧热再下油和食材，先等一面定型再翻，中心要熟透。"),
    (("炒",), "锅先烧热再下油和食材，一次别堆太满，保持翻炒让受热均匀。"),
    (("凉拌", "拌"), "凉拌前确认食材已经洗净并处理到可食状态，木耳、豆腐要先焯熟。"),
    (("烤", "空气炸锅"), "到时间先检查中心是否熟透，再决定要不要补几分钟。"),
    (("打散", "蛋液"), "蛋液充分打匀，刚凝固就先盛出，后面回锅还在加热。"),
    (("切",), "尽量切成大小均匀的块或片，受热和熟的速度才会一致。"),
    (("勾芡",), "淀粉先用冷水调匀，分次淋入并搅动，变稠就停。"),
]

_PITFALL_RULES: list[tuple[tuple[str, ...], str]] = [
    (("煎",), "还没定型就翻面容易粘锅破皮；先等一面金黄再动它。"),
    (("焯",), "不要久焯，捞出后也不要一直泡在水里，口感会软。"),
    (("炖",), "中途加冷水容易让肉紧；要补就补热水。"),
    (("炒蛋", "蛋液"), "炒到完全干硬才盛出会变老，半凝固时就该离锅。"),
    (("蒸",), "蒸太久会老或出水，到时间先检查熟度。"),
    (("腌",), "腌料偏咸时要减少后面加的盐，先尝味再决定。"),
    (("炒",), "锅不够热或菜放太多容易出水、粘锅，分批炒更稳。"),
    (("凉拌", "木耳"), "木耳不要长时间在室温水里泡发，也不要生吃；泡发后先焯熟。"),
    (("烤", "空气炸锅"), "表面焦黄不等于中心熟透，厚的地方要先确认熟度。"),
]


def _format_number(value: float) -> str:
    rounded = round(value, 2)
    if abs(rounded - round(rounded)) < 1e-9:
        return str(int(round(rounded)))
    return f"{rounded:.2f}".rstrip("0").rstrip(".")


def _unit_to_seconds(amount: float, unit: str) -> int:
    if unit == "小时":
        return int(round(amount * 3600))
    if unit == "分钟":
        return int(round(amount * 60))
    return int(round(amount))


def _format_duration(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds} 秒"
    minutes, rest = divmod(seconds, 60)
    if rest == 0:
        return f"{minutes} 分钟"
    return f"{minutes} 分钟 {rest} 秒"


def extract_timers(text: str) -> list[dict[str, Any]]:
    """读取步骤里明确写出的时间，不替菜谱编一个时间。"""
    timers: list[dict[str, Any]] = []
    for match in _TIME_RE.finditer(text or ""):
        low = float(match.group(1))
        high = float(match.group(2)) if match.group(2) else None
        unit = match.group(3)
        low_seconds = _unit_to_seconds(low, unit)
        high_seconds = _unit_to_seconds(high, unit) if high is not None else low_seconds
        label = _format_number(low) + " " + unit
        if high is not None:
            label = _format_number(low) + "～" + _format_number(high) + " " + unit
        note = "到点后先看颜色、质地和中心熟度，再决定要不要补时间。"
        if high is not None and high_seconds > low_seconds:
            note = f"先按 {_format_duration(low_seconds)} 计时，到点后再视情况延长到 {_format_duration(high_seconds)}。"
        timers.append({
            "seconds": low_seconds,
            "max_seconds": high_seconds,
            "label": label,
            "note": note,
        })
    return timers


def _matching_rules(text: str, rules: list[tuple[tuple[str, ...], str]]) -> list[str]:
    hits: list[str] = []
    for keywords, advice in rules:
        if any(keyword in text for keyword in keywords) and advice not in hits:
            hits.append(advice)
    return hits


@lru_cache(maxsize=1)
def _load_curated_guides() -> dict[str, list[dict[str, list[str]]]]:
    """读取内置菜谱的逐步提示。文件缺失或损坏时退回保守规则，不让页面报错。"""
    try:
        raw = json.loads(_CURATED_GUIDES_PATH.read_text(encoding="utf-8"))
        recipes = raw.get("recipes", {}) if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}
    return recipes if isinstance(recipes, dict) else {}


def _curated_steps(recipe: Recipe, step_count: int) -> list[dict[str, list[str]]] | None:
    """只对内置菜谱使用专属提示；自建或 AI 菜谱同名的也不能套用。"""
    if getattr(recipe, "is_custom", False):
        return None
    entries = _load_curated_guides().get(recipe.title)
    if not isinstance(entries, list) or len(entries) != step_count:
        return None
    if not all(isinstance(entry, dict) for entry in entries):
        return None
    return entries


def _fallback_rules(
    text: str,
    rules: list[tuple[tuple[str, ...], str]],
    used: set[str],
) -> list[str]:
    """自建菜谱没有人工校验的提示时，只保留一条最优先且不重复的规则建议。"""
    for tip in _matching_rules(text, rules):
        if tip not in used:
            return [tip]
    return []


def build_cooking_guide(recipe: Recipe) -> dict[str, Any]:
    guide_steps: list[dict[str, Any]] = []
    steps = list(recipe.steps or [])
    curated = _curated_steps(recipe, len(steps))
    used_tips: set[str] = set()
    used_pitfalls: set[str] = set()
    for index, step in enumerate(steps, start=1):
        text = str(step)
        timers = extract_timers(text)
        if curated is not None:
            entry = curated[index - 1]
            tips = [str(item) for item in entry.get("tips", []) if str(item).strip()]
            pitfalls = [str(item) for item in entry.get("pitfalls", []) if str(item).strip()]
        else:
            tips = _fallback_rules(text, _TIP_RULES, used_tips)
            pitfalls = _fallback_rules(text, _PITFALL_RULES, used_pitfalls)
        used_tips.update(tips)
        used_pitfalls.update(pitfalls)
        guide_steps.append({
            "index": index,
            "text": text,
            "timers": timers,
            "tips": tips,
            "pitfalls": pitfalls,
        })

    timed_step = next((step for step in guide_steps if step["timers"]), None)
    quick_questions = ["火候怎么控制？", "盐放多了怎么办？", "怎么判断熟没熟？"]
    if timed_step:
        quick_questions.insert(0, f"第{timed_step['index']}步要多久？")
    return {
        "recipe_id": recipe.id,
        "title": recipe.title,
        "total_time_minutes": recipe.time_minutes,
        "steps": guide_steps,
        "quick_questions": quick_questions,
        "safety_note": "烹饪时间和熟度只是参考，请按锅具、火力与食材大小调整。禽肉、肉馅和海鲜要彻底熟透；不确定时多加热一会。",
    }


def _find_step(question: str, step_index: int | None, step_count: int) -> int | None:
    match = re.search(r"第\s*(\d+)\s*步", question)
    if match:
        parsed = int(match.group(1))
        if 1 <= parsed <= step_count:
            return parsed
    if step_index is not None and 1 <= step_index <= step_count:
        return step_index
    return None


def _step_cue(text: str) -> str:
    if any(word in text for word in ("蒸",)):
        return "看上汽后的时间与筷子能否轻松扎透"
    if any(word in text for word in ("炖", "焖", "煮", "汤")):
        return "看是否保持微沸、食材是否达到你想要的软烂度"
    if "煎" in text:
        return "看表面是否金黄、中心是否熟透"
    if "炒" in text:
        return "看食材是否断生、锅里是否多余水分收干"
    if any(word in text for word in ("烤", "空气炸锅")):
        return "看表面颜色并确认中心熟透"
    if "腌" in text:
        return "看食材表面是否均匀裹上腌料"
    return "看颜色、质地和中心状态"


def answer_cooking_question(
    recipe: Recipe,
    question: str,
    step_index: int | None = None,
) -> dict[str, Any]:
    """针对正在做的菜给短答案；无法确定时明确说不知道，不编时间或火候。"""
    text = question.strip()
    steps = [str(step) for step in (recipe.steps or [])]
    if not steps:
        return {"answer": "这道菜暂时没有步骤文字，先说下你卡在哪一步，我再帮你判断。", "step_index": None, "kind": "general"}
    index = _find_step(text, step_index, len(steps))
    current = steps[index - 1] if index else None
    timer = None
    if current:
        timers = extract_timers(current)
        if timers:
            timer = timers[0]

    if any(word in text for word in ("多久", "几分钟", "多长时间", "计时", "要煮", "要蒸", "要烤", "要煎")) and current:
        if timer:
            answer = f"第{index}步写的是 {timer['label']}。{timer['note']}"
        else:
            answer = f"第{index}步没有写固定时间，按状态判断：{_step_cue(current)}。不确定就先用小火，宁可少量补时间。"
        return {"answer": answer, "step_index": index, "kind": "timer", "timer": timer}

    if any(word in text for word in ("火候", "火力", "大火", "小火", "中火")):
        if current:
            if any(word in current for word in ("炖", "焖", "煮", "汤")):
                answer = f"第{index}步先用中火煮开，再转小火保持微沸；别一直大火滚，容易把水烧干。"
            elif "煎" in current:
                answer = f"第{index}步用中小火，锅先烧热再下食材；一面定型再翻，避免外焦里生。"
            elif "蒸" in current:
                answer = f"第{index}步等水开上汽后再计时，保持稳定蒸汽；不要用太猛的火把水烧干。"
            else:
                answer = f"第{index}步用中火快炒，锅热再下菜；出水多时先用大火收一收，再转中小火。"
        else:
            answer = "多数炒菜是中火快炒，汤和炖菜煮开后转小火微沸，煎制用中小火。先看看下一步的文字，那里有更好的参考。"
        return {"answer": answer, "step_index": index, "kind": "heat", "timer": timer}

    if any(word in text for word in ("盐放多", "太咸", "咸了", "加多盐")):
        return {"answer": "先不要再加盐。汤或炖菜可以补一点热水，再放些无盐蔬菜；炒菜可以加一点不加盐的配菜或主食分摊咸味。下餐记得少放一点盐，少量多次调味更稳。", "step_index": index, "kind": "fix", "timer": timer}
    if any(word in text for word in ("太淡", "不够咸", "盐不够")):
        return {"answer": "先尝一口，再少量补盐或酱油，搅匀后再尝。汤汁收浓也会让咸味变明显，别一次加太多。", "step_index": index, "kind": "fix", "timer": timer}
    if any(word in text for word in ("糊了", "焦了", "糊锅")):
        return {"answer": "先关火或离热源，把没糊的部分盛出来，不要刮吃发黑的锅底。下次把火调小一档、油和汤汁别烧干，到时间先检查再继续。", "step_index": index, "kind": "fix", "timer": timer}
    if any(word in text for word in ("太油", "油放多")):
        return {"answer": "先把多余的油倒出或撇掉，菜本身别再加油。下次油量按菜谱来，煎炒时用中小火也会更少吃油。", "step_index": index, "kind": "fix", "timer": timer}
    if any(word in text for word in ("不熟", "没熟", "熟没熟", "熟了吗", "怎么判断熟")):
        if current:
            answer = f"第{index}步的判断标准：{_step_cue(current)}。肉类、禽肉和海鲜要中心熟透，生熟别用同一双筷子直接夹熟食。"
        else:
            answer = "肉类、禽肉和海鲜要中心熟透，生熟分开处理；不确定就继续加热几分钟再检查。"
        return {"answer": answer, "step_index": index, "kind": "doneness", "timer": timer}

    if current:
        tips = _matching_rules(current, _TIP_RULES)
        pitfalls = _matching_rules(current, _PITFALL_RULES)
        answer = f"第{index}步是：{current}"
        if timer:
            answer += f" 这步写的是 {timer['label']}，可以用计时提醒。"
        if tips:
            answer += " " + tips[0]
        if pitfalls:
            answer += " " + pitfalls[0]
        return {"answer": answer, "step_index": index, "kind": "step", "timer": timer}

    return {
        "answer": "你可以把卡住的那一步发我，比如「第2步要煮多久？」或「火候怎么控制？」。我先按这道菜的步骤帮你判断。",
        "step_index": None,
        "kind": "guide",
        "timer": None,
    }
