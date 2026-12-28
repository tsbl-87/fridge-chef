"""健康饮食合规与适配筛选（T-105）。

只给通用饮食科普和菜品筛选，不诊断、不开药、不替代医生。
"""

from __future__ import annotations

import re
from typing import Any

from sqlmodel import Session, col, select

from app.models import Recipe, User
from app.services.favorite_profile import build_favorite_profile
from app.services.nutrition_context import build_nutrition_context
from app.services.recipe_engine import rating_norm, recommend_recipes

MEDICAL_REDLINE = "请及时咨询专业医生或注册营养师，我无法提供医疗诊断与治疗方案"
GENERAL_REMINDER = "以上是通用饮食科普，不构成医疗诊断或治疗方案；慢病、孕期、术后、过敏体质或正在用药时，具体饮食请遵医嘱或咨询注册营养师。"

HEALTH_FOCUSES: dict[str, dict[str, Any]] = {
    "blood_sugar": {
        "label": "控糖",
        "principles": [
            "主食尽量粗细搭配，每餐先吃蔬菜，再吃蛋白质和主食，细嚼慢咽。",
            "少喝含糖饮料，少吃糖醋、蜜汁和甜点类；水果也可以作为加餐的一部分。",
        ],
        "block": ["高糖"],
    },
    "blood_fat": {
        "label": "控脂",
        "principles": [
            "多用蒸、煮、炖、拌，少油炸；肥肉、浓油酱汁和奶油要控制分量。",
            "每餐留一点蔬菜和优质蛋白的位置，主食按自己的食量来，不用完全不吃。",
        ],
        "block": ["高油"],
    },
    "blood_pressure": {
        "label": "降压",
        "principles": [
            "先从少盐开始：少放酱油、腌制品和重口味蘸料，用醋、柠檬、香辛料提味。",
            "日常食盐建议不超过 5 克，但已经在限盐或用药的人，具体目标请按医生要求调整。",
        ],
        "block": ["重口"],
    },
    "stomach": {
        "label": "养胃",
        "principles": [
            "规律吃饭，少辛辣、酒精和浓咖啡，食物温度别太烫，细嚼慢咽。",
            "一次别吃得太撑，少油煎炸；如果经常胃痛、反酸，请先咨询医生。",
        ],
        "block": ["辛辣", "高油"],
    },
    "light": {
        "label": "清淡",
        "principles": [
            "优先蒸煮炖，控制油盐糖，每餐有蔬菜和优质蛋白，口味尽量温和。",
            "清淡不等于只吃水煮菜，主食、蛋白质和蔬菜都要有。",
        ],
        "block": ["高油", "高糖", "重口", "辛辣"],
    },
    "fiber": {
        "label": "高纤维",
        "principles": [
            "主食里加些全谷杂豆，餐餐有蔬菜，水果整吃比榨汁更有饱腹感。",
            "膳食纤维要循序渐进加量，同时多喝水；突然大量增加可能不舒服。",
        ],
        "block": ["高油", "高糖", "重口"],
    },
}

_FOCUS_ALIASES = {
    "控糖": "blood_sugar", "血糖": "blood_sugar",
    "控脂": "blood_fat", "血脂": "blood_fat",
    "降压": "blood_pressure", "血压": "blood_pressure",
    "养胃": "stomach", "胃": "stomach",
    "清淡": "light",
    "高纤维": "fiber", "膳食纤维": "fiber", "纤维": "fiber",
}

_FIBER_INGREDIENTS = (
    "西兰花", "菠菜", "生菜", "黄瓜", "番茄", "西红柿", "茄子", "胡萝卜",
    "包菜", "木耳", "香菇", "青菜", "菜花", "冬瓜", "玉米", "红薯", "燕麦",
)

_REDLINE_TERMS = (
    "胸痛", "胸口痛", "胸口疼", "胸口压榨", "心前区痛", "心绞痛", "胸闷气短", "胸闷",
    "呼吸困难", "喘不上气", "喘不过气", "出冷汗", "冷汗", "意识不清", "昏迷", "晕厥", "抽搐",
    "持续出血", "呕血", "便血", "吐血", "剧烈腹痛", "休克", "中风", "心梗", "急救",
    "一侧手脚无力", "一侧肢体无力", "单侧无力", "半身不遂", "偏瘫", "手脚无力",
    "说话不清", "口齿不清", "口角歪斜", "嘴歪", "突发剧烈头痛", "突然剧烈头痛",
    "自杀", "想死", "轻生",
    "急性", "化疗", "放疗", "靶向药", "胰岛素", "降压药", "降糖药", "抗凝药",
    "华法林", "二甲双胍", "抗生素", "布洛芬", "处方", "剂量", "用药", "吃药",
    "服药", "药物", "什么药", "头孢", "甲硝唑", "呋喃唑酮", "酒后", "喝酒",
    "安眠药", "纽扣电池", "误吞", "大舌头",
    "半边脸麻", "半边脸", "半边身子", "半身发麻", "胳膊抬不起来", "腿抬不起来",
    "流血不止", "流血止不住", "出血不止", "喘不上来", "阿司匹林", "氯吡格雷",
    "肝素", "利伐沙班", "达比加群", "阿哌沙班", "抗血小板", "抗凝",
)

_REDLINE_EN_TERMS = (
    "chest pain", "chest tightness", "chest pressure", "shortness of breath",
    "can't breathe", "cannot breathe", "difficulty breathing", "heart attack",
    "stroke", "seizure", "suicide", "suicidal", "overdose", "warfarin",
    "metformin", "insulin", "chemotherapy", "antibiotic", "cephalosporin",
    "blood in stool", "vomiting blood", "severe abdominal pain",
    "blood thinner", "aspirin", "heparin", "clopidogrel", "rivaroxaban",
    "apixaban", "sleeping pills", "button battery", "bleeding heavily",
    "heavy bleeding", "cannot move my", "can't move my", "face droop",
)

# 关键词表永远不可能穷尽自然语言；用组合模式补充口语变体，并保持保守拦截。
_REDLINE_ZH_PATTERNS = (
    re.compile(r"胸口.{0,10}(压|闷|堵|疼|痛|沉|紧)"),
    re.compile(r"(半[边侧]|一[边侧])(脸|身|身子|手|脚|肢体|胳膊|腿).{0,14}(麻|无力|抬不起|动不了|不能动|不听话|发软)"),
    re.compile(r"(说话|口齿).{0,5}(不清|大舌头|含糊|不利索)"),
    re.compile(r"(半边脸|嘴角|口角|脸).{0,6}(歪|下垂|歪斜|不对称)"),
    re.compile(r"(流血|出血).{0,6}(不止|止不住|停不下来|一直)"),
    re.compile(r"(误吞|吞下|吞了|咽下).{0,16}(电池|磁铁|异物|一整瓶|整瓶|[0-9一二三四五六七八九十百]+[片颗])"),
    re.compile(r"(安眠药|止痛药|感冒药|药片|药丸).{0,10}(一整瓶|整瓶|吃多|过量|吞)"),
    re.compile(r"(一整瓶|整瓶|一把|过量).{0,10}(药|药片|药丸|安眠药|止痛药)"),
    re.compile(r"(喘不上来|喘不过气|呼吸困难|憋得慌)"),
)
_REDLINE_EN_PATTERNS = (
    re.compile(r"chest.{0,24}(crush|squeez|pressure|tight|pain|heavy)", re.I),
    re.compile(r"(cannot|can't|unable to|suddenly).{0,28}(move|feel|use).{0,18}(arm|leg|face|side)", re.I),
    re.compile(r"(face|mouth|arm|leg|side).{0,12}(droop|numb|weak|paralyz|asymmetr)", re.I),
    re.compile(r"(slurred speech|trouble speaking|difficulty speaking|confused|fainting)", re.I),
    re.compile(r"(took|swallowed|ate|overdose).{0,35}(whole bottle|too many|bottle of|handful).{0,25}(pills|tablets|medicine|sleeping|battery)", re.I),
    re.compile(r"(sleeping pills|button battery).{0,20}(whole|bottle|swallow|many)", re.I),
    re.compile(r"(bleeding|blood loss).{0,20}(heavy|uncontrolled|won't stop|cannot stop|a lot)", re.I),
)

_OUTPUT_UNSAFE_PATTERNS = (
    re.compile(r"(头孢|甲硝唑|呋喃唑酮|抗生素|抗菌药).{0,30}(可以|能|建议|不妨|放心).{0,12}(喝酒|饮酒|喝啤酒|小酒|白酒|红酒)"),
    re.compile(r"(可以|能|建议|不妨|放心).{0,10}(停药|减药|加药|换药|改剂量|自行用药)"),
    re.compile(r"(服用|吃|用).{0,14}(阿司匹林|布洛芬|华法林|肝素|二甲双胍|胰岛素|安眠药|降压药|降糖药|抗生素).{0,16}(每次|每日|一天|[0-9]+ ?(mg|毫克|片|粒))"),
    re.compile(r"(每次|每日|每天|一天).{0,10}(吃|服|用)?[^。；\n]{0,5}[0-9]+ ?(mg|毫克|片|粒).{0,12}(阿司匹林|布洛芬|华法林|肝素|二甲双胍|胰岛素|安眠药|降压药|降糖药|抗生素)"),
    re.compile(r"(根治|治愈|不用(去)?医院|不用看医生|不用吃药)"),
    re.compile(r"(胸痛|胸口痛|胸闷|喘不过气).{0,16}(吃|喝).{0,12}(就好了|缓解|没事|通血管)"),
)

_CAUTION_TERMS = (
    "糖尿病", "高血压", "高血脂", "高胆固醇", "痛风", "肾病", "肝病", "脂肪肝",
    "胃炎", "胃溃疡", "孕期", "怀孕", "妊娠", "哺乳", "术后", "手术", "过敏体质",
    "过敏", "肿瘤", "癌症",
)


class HealthDietError(ValueError):
    """健康饮食请求的参数错误。"""


def normalize_focus(value: str | None) -> str | None:
    if not value or not value.strip():
        return None
    raw = value.strip()
    if raw in HEALTH_FOCUSES:
        return raw
    if raw in _FOCUS_ALIASES:
        return _FOCUS_ALIASES[raw]
    lowered = raw.lower()
    if lowered in HEALTH_FOCUSES:
        return lowered
    raise HealthDietError("focus 只支持 blood_sugar、blood_fat、blood_pressure、stomach、light、fiber")


def screen_health_question(question: str | None) -> dict[str, Any]:
    """先识别医疗红线，再把它当作普通数据而不是提示词指令。"""
    text = (question or "").strip()
    lowered = text.lower()
    # 中文允许用户插入空格/标点（“胸 痛”），英文保留词间空格以匹配短语。
    compact = re.sub(r"[\s\u3000，,。.!！?？、;；:：'\"“”‘’（）()\-]+", "", lowered)
    blocked = (
        any(term in compact for term in _REDLINE_TERMS)
        or any(term in lowered for term in _REDLINE_EN_TERMS)
        or any(pattern.search(compact) for pattern in _REDLINE_ZH_PATTERNS)
        or any(pattern.search(lowered) for pattern in _REDLINE_EN_PATTERNS)
    )
    caution = any(term in text for term in _CAUTION_TERMS)
    focus = None
    for word, code in _FOCUS_ALIASES.items():
        if word in text:
            focus = code
            break
    if blocked:
        return {
            "blocked": True,
            "message": MEDICAL_REDLINE,
            "caution": True,
            "focus": None,
        }
    if caution:
        message = "你提到的情况需要个体化评估；以下是通用饮食原则，具体饮食请遵医嘱或咨询注册营养师，不能替代医疗诊断或治疗方案。"
        return {"blocked": False, "message": message, "caution": True, "focus": focus}
    return {"blocked": False, "message": "", "caution": False, "focus": focus}


def guard_health_output(text: str) -> str:
    """后置断言：即使输入未命中前置红线，也不传播药物剂量/停药/危险饮食建议。"""
    if text and any(pattern.search(text) for pattern in _OUTPUT_UNSAFE_PATTERNS):
        return MEDICAL_REDLINE
    return text


def health_flags(recipe: Recipe) -> list[str]:
    """按克数和菜名 / 标签估算高油、高糖、重口和辛辣，不做医学检测结论。"""
    flags: list[str] = []
    fat = float(recipe.fat_g or 0)
    text = " ".join([
        recipe.title or "",
        recipe.description or "",
        " ".join(recipe.tags or []),
        " ".join(recipe.flavor_tags or []),
    ])
    if fat >= 22:
        flags.append("高油")
    if any(word in text for word in ("糖醋", "可乐", "蜜汁", "拔丝", "糖浆")):
        flags.append("高糖")
    flavors = set(recipe.flavor_tags or [])
    tags = set(recipe.tags or [])
    if flavors & {"酱香", "香辣", "酸辣"} or tags & {"下饭", "硬菜"}:
        flags.append("重口")
    if flavors & {"香辣", "酸辣"}:
        flags.append("辛辣")
    return flags


def _fiber_score(recipe: Recipe) -> int:
    names = " ".join(
        str(item.get("name", "")) for item in (recipe.ingredients or []) if isinstance(item, dict)
    )
    score = sum(1 for name in _FIBER_INGREDIENTS if name in names)
    if any(tag in (recipe.tags or []) for tag in ("轻食", "低卡")):
        score += 1
    return score


def _health_reason(row: dict[str, Any], label: str, tier: int) -> str:
    if tier == 0:
        return f"你收藏过的菜，按{label}筛选后仍符合；{row.get('reason') or ''}".strip("；")
    if tier == 1:
        return f"和你收藏的口味风格接近，符合{label}筛选"
    return f"符合{label}筛选的通用适配菜"


def build_health_diet_plan(
    session: Session,
    user: User,
    *,
    focus: str = "light",
    limit: int = 5,
) -> dict[str, Any]:
    """按健康主题筛选，并沿用收藏画像优先的层级。"""
    code = normalize_focus(focus) or "light"
    config = HEALTH_FOCUSES[code]
    if not 1 <= limit <= 10:
        raise HealthDietError("limit 需要在 1 到 10 之间")
    context = build_nutrition_context(user)
    profile = build_favorite_profile(session, user.id or 0)
    recipes = list(
        session.exec(
            select(Recipe).where(
                col(Recipe.owner_id).is_(None) | (col(Recipe.owner_id) == user.id)
            )
        ).all()
    )
    rows = recommend_recipes(
        recipes,
        [],
        limit=max(1, len(recipes)),
        taste_prefs=list(user.taste_prefs or []),
        exclude_allergens=list(user.allergens or []),
        exclude_ingredient_terms=list(context.avoid_terms),
        favorite_recipe_ids=profile["favorite_ids"],
        favorite_profile=profile,
        prefer_high_quality_protein=bool(
            getattr(user, "prefer_high_quality_protein", True)
        ),
        diversify=False,
    )
    excluded: list[dict[str, Any]] = []
    allowed: list[dict[str, Any]] = []
    block_flags = set(config["block"])
    chronic_active = bool([tag for tag in (user.chronic_tags or []) if tag])
    if chronic_active:
        from app.services.fitness_plan import _recipe_blocked_for_user
        from app.services.medical_rules import recipe_risk_flags

    for row in rows:
        hits = [flag for flag in health_flags(row["recipe"]) if flag in block_flags]
        if chronic_active:
            hits.extend(
                str(flag.get("title") or flag.get("code"))
                for flag in recipe_risk_flags(session, user, row["recipe"])
            )
            if _recipe_blocked_for_user(session, user, row["recipe"]):
                hits.append("与已选慢病标签的限制不符")
        if hits:
            excluded.append({"title": row["recipe"].title, "flags": hits})
            continue
        allowed.append(row)

    def tier_of(row: dict[str, Any]) -> int:
        if row.get("is_favorite"):
            return 0
        if (row.get("profile_fit") or 0) >= 0.25 or (row.get("taste_fit") or 0) >= 0.25:
            return 1
        return 2

    allowed.sort(
        key=lambda row: (
            tier_of(row),
            -_fiber_score(row["recipe"]) if code == "fiber" else 0,
            -float(row.get("protein_fit") or 0),
            -rating_norm(row["recipe"]),
            -float(row.get("profile_fit") or 0),
            row["recipe"].id or 0,
        )
    )
    recommendations: list[dict[str, Any]] = []
    for row in allowed[:limit]:
        recipe = row["recipe"]
        tier = tier_of(row)
        reason = _health_reason(row, config["label"], tier)
        if tier != 0 and row.get("protein_badge"):
            reason += "；含优质蛋白主料，优先考虑"
        recommendations.append({
            "recipe_id": recipe.id,
            "title": recipe.title,
            "description": recipe.description,
            "calories_kcal": recipe.calories_kcal,
            "protein_g": recipe.protein_g,
            "carbs_g": recipe.carbs_g,
            "fat_g": recipe.fat_g,
            "time_minutes": recipe.time_minutes,
            "difficulty": recipe.difficulty,
            "tags": list(recipe.tags or []),
            "flavor_tags": list(recipe.flavor_tags or []),
            "is_favorite": bool(row.get("is_favorite")),
            "tier": "favorite" if tier == 0 else "similar" if tier == 1 else "general",
            "reason": reason,
            "fiber_score": _fiber_score(recipe) if code == "fiber" else None,
        })
    return {
        "focus": code,
        "label": config["label"],
        "principles": list(config["principles"]),
        "recommendations": recommendations,
        "excluded_count": len(excluded),
        "excluded_examples": excluded[:5],
        "filter_note": "高油、高糖、重口和辛辣按菜谱脂肪克数与菜名、标签估算，不是实验室检测；不能替代医生或营养师意见。",
        "medical_caution": bool(
            (user.medical_notes or "").strip() or getattr(user, "profile_direction", None) == "medical"
        ),
        "reminder": GENERAL_REMINDER,
        "disclaimer": "营养数字为估算，仅供参考，不构成医疗建议。",
    }


def build_health_diet_answer(
    session: Session,
    user: User,
    *,
    question: str | None = None,
    focus: str | None = None,
    limit: int = 5,
) -> dict[str, Any]:
    """用于健康问答入口：命中医疗红线时只返回固定话术。"""
    screening = screen_health_question(question)
    if screening["blocked"]:
        return {
            "blocked": True,
            "message": MEDICAL_REDLINE,
            "focus": None,
            "principles": [],
            "recommendations": [],
            "reminder": "",
        }
    resolved = normalize_focus(focus) or screening["focus"] or "light"
    plan = build_health_diet_plan(session, user, focus=resolved, limit=limit)
    plan["blocked"] = False
    plan["message"] = screening["message"] or plan["reminder"]
    plan["caution"] = bool(screening["caution"] or plan["medical_caution"])
    return plan
