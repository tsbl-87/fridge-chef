"""T-154 菜谱生成分支补充：校验器边界、参考链接过滤、默认营养说明和用量回调。"""

import copy
import json

import anyio
import pytest
from pydantic import ValidationError

from app.services.recipe_gen import (
    UNREASONABLE_INGREDIENTS_ERROR,
    RecipeDraft,
    RecipeGenerationError,
    RecipeIngredientDraft,
    RecipeReference,
    _default_nutrition_notes,
    _extract_json,
    _uses_candidate,
    _valid_references,
    build_recipe_messages,
    generate_recipe_draft,
)


def _valid() -> dict:
    return {
        "title": "番茄鸡蛋盖饭",
        "description": "用候选食材做的快手家常饭",
        "ingredients": [
            {"name": "番茄", "amount": "2", "unit": "个"},
            {"name": "鸡蛋", "amount": "3", "unit": "个"},
        ],
        "steps": ["番茄切块，鸡蛋打散。", "先炒熟鸡蛋盛出。", "番茄炒出汁后倒回鸡蛋翻匀。"],
        "time_minutes": 15,
        "difficulty": "easy",
        "servings": 2,
        "calories_kcal": 280,
        "protein_g": 18.5,
        "carbs_g": 25,
        "fat_g": 12,
        "goal_tags": ["gain_muscle"],
    }


def test_ingredient_validator_turns_none_into_blank_text() -> None:
    parsed = RecipeIngredientDraft.model_validate({"name": "盐", "amount": None, "unit": None})
    assert parsed.name == "盐"
    assert parsed.amount == "" and parsed.unit == ""


def test_reference_validator_requires_http_url() -> None:
    assert RecipeReference.model_validate({"url": "https://example.test/a"}).url.startswith("https://")
    with pytest.raises(ValidationError, match="http"):
        RecipeReference.model_validate({"url": "ftp://example.test/a"})


def test_draft_clean_steps_rejects_blank_step() -> None:
    with pytest.raises(ValidationError, match="步骤不能为空"):
        RecipeDraft.model_validate({**_valid(), "steps": ["第一步", "   ", "第三步"]})


def test_build_messages_includes_cuisine_direction() -> None:
    messages = build_recipe_messages(ingredients=["番茄"], cuisine="川菜")
    assert "菜系/口味方向：川菜" in messages[1]["content"]


def test_extract_json_rejects_blank_text() -> None:
    with pytest.raises(ValueError, match="没有返回 JSON"):
        _extract_json("")
    with pytest.raises(ValueError, match="没有返回 JSON"):
        _extract_json("   ")


def test_uses_candidate_skips_blank_candidates() -> None:
    draft = RecipeDraft.model_validate(_valid())
    assert _uses_candidate(draft, ["", "   ", "鸡蛋"]) is True
    assert _uses_candidate(draft, ["", "土豆"]) is False


def test_default_nutrition_notes_handles_missing_carbs_fat_and_zero_calories() -> None:
    draft = RecipeDraft.model_validate(_valid())
    both = _default_nutrition_notes(draft)
    assert "蛋白质供能约 26%" in both and "碳水约 36%" in both and "脂肪约 39%" in both

    no_fat = draft.model_copy(update={"fat_g": None})
    text = _default_nutrition_notes(no_fat)
    assert "碳水约" in text and "脂肪约" not in text

    no_carbs = draft.model_copy(update={"carbs_g": None})
    text = _default_nutrition_notes(no_carbs)
    assert "脂肪约" in text and "碳水约" not in text

    no_macros = draft.model_copy(update={"carbs_g": None, "fat_g": None})
    assert _default_nutrition_notes(no_macros) == "蛋白质供能约 26%；数字为估算。"

    zero = draft.model_copy(update={"calories_kcal": 0})
    assert _default_nutrition_notes(zero) == "营养数据为估算，请按个人情况适量食用。"


def test_valid_references_skips_invalid_and_keeps_only_four() -> None:
    valid = [{"url": f"https://example.test/{i}", "title": f"参考{i}"} for i in range(6)]
    cleaned = _valid_references([{"url": "ftp://bad"}, {"url": ""}, *valid])
    assert len(cleaned) == 4
    assert [item.url for item in cleaned] == [f"https://example.test/{i}" for i in range(4)]
    assert _valid_references(None) == []


def test_generate_recipe_rejects_seasoning_only_ingredients_before_calling_llm() -> None:
    with pytest.raises(RecipeGenerationError) as caught:
        anyio.run(lambda: generate_recipe_draft(ingredients=["盐", "水", "葱"]))
    assert str(caught.value) == UNREASONABLE_INGREDIENTS_ERROR


class UsageLLM:
    model = "usage-test-model"
    last_usage = {"prompt_tokens": 11, "completion_tokens": 7}

    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.calls = 0

    async def complete(self, messages, **options):
        self.calls += 1
        return json.dumps(self.payload, ensure_ascii=False)


def test_generate_recipe_reports_usage_and_keeps_provided_nutrition_notes() -> None:
    payload = {**_valid(), "nutrition_notes": "高蛋白，配主食和蔬菜"}
    llm = UsageLLM(payload.copy())
    recorded: list[tuple[str, dict | None]] = []
    draft = anyio.run(
        lambda: generate_recipe_draft(
            ingredients=["番茄"],
            client=llm,
            on_usage=lambda model, usage: recorded.append((model, usage)),
        )
    )
    assert draft.nutrition_notes == "高蛋白，配主食和蔬菜"
    assert recorded == [("usage-test-model", {"prompt_tokens": 11, "completion_tokens": 7})]
    assert llm.calls == 1


def test_generate_recipe_defaults_notes_when_model_omits_them() -> None:
    payload = copy.deepcopy(_valid())
    payload.pop("nutrition_notes", None)
    payload.pop("carbs_g")
    payload.pop("fat_g")
    llm = UsageLLM(payload)
    draft = anyio.run(lambda: generate_recipe_draft(ingredients=["番茄"], client=llm))
    assert draft.nutrition_notes == "蛋白质供能约 26%；数字为估算。"
    assert draft.carbs_g is None and draft.fat_g is None
