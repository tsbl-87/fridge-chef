"""T-47 验收：制定菜谱草稿生成、RecipeDraft 校验、重试一次。"""

import copy
import json

import anyio
import pytest
from pydantic import ValidationError

from app.services.llm import LLMError
from app.services.nutrition_context import NutritionContext
from app.services.recipe_gen import (
    GENERATION_ERROR,
    RecipeDraft,
    RecipeGenerationError,
    build_recipe_messages,
    generate_recipe,
    generate_recipe_draft,
)


def _valid() -> dict:
    return {
        "title": "番茄鸡蛋盖饭",
        "description": "用候选食材做的快手家常饭",
        "ingredients": [
            {"name": "番茄", "amount": "2", "unit": "个"},
            {"name": "鸡蛋", "amount": "3", "unit": "个"},
            {"name": "盐", "amount": "少许", "unit": ""},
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


class FakeLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[list[dict]] = []
        self.options: list[dict] = []

    async def complete(self, messages, **options):
        self.calls.append(copy.deepcopy(messages))
        self.options.append(options)
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def test_recipe_draft_validates_required_fields_and_bounds() -> None:
    valid = _valid()
    draft = RecipeDraft.model_validate(valid)
    assert draft.source == "ai"
    assert draft.ingredients[0].name == "番茄"

    bad_payloads = [
        {**valid, "title": ""},
        {**valid, "title": "菜" * 41},
        {**valid, "ingredients": [{"name": "鸡蛋"}]},
        {**valid, "steps": ["一步", "两步"]},
        {**valid, "steps": ["一", "二", "步" * 81]},
        {**valid, "time_minutes": 4},
        {**valid, "time_minutes": 181},
        {**valid, "servings": 0},
        {**valid, "servings": 11},
        {**valid, "difficulty": "hard"},
        {"title": "缺字段"},
        {**valid, "goal_tags": ["not-a-goal"]},
    ]
    for payload in bad_payloads:
        with pytest.raises(ValidationError):
            RecipeDraft.model_validate(payload)


def test_generate_recipe_prompt_and_json_fence() -> None:
    raw = "```json\n" + json.dumps(_valid(), ensure_ascii=False) + "\n```"
    llm = FakeLLM([raw])

    async def run():
        return await generate_recipe_draft(
            ingredients=["鸡蛋"],
            extra_ingredients=["番茄"],
            goal="gain_muscle",
            servings=2,
            client=llm,
        )

    draft = anyio.run(run)
    assert draft.title == "番茄鸡蛋盖饭"
    assert draft.source == "ai"
    assert draft.calories_kcal == 280
    assert len(llm.calls) == 1
    messages = llm.calls[0]
    assert messages[0]["role"] == "system"
    assert "只输出一个 JSON 对象" in messages[0]["content"]
    assert "鸡蛋" in messages[1]["content"] and "番茄" in messages[1]["content"]
    assert "gain_muscle" in messages[1]["content"]
    assert "份数：2" in messages[1]["content"]
    assert llm.options == [{"temperature": 0.4}]

    messages = build_recipe_messages(ingredients=["鸡蛋"], extra_ingredients=["土豆"])
    assert "鸡蛋" in messages[1]["content"] and "土豆" in messages[1]["content"]


def test_generate_recipe_retries_once_and_feeds_back_error() -> None:
    llm = FakeLLM(["这不是 JSON", json.dumps(_valid(), ensure_ascii=False)])
    draft = anyio.run(
        lambda: generate_recipe_draft(
            ingredients=["鸡蛋", "番茄"], client=llm, goal="gain_muscle"
        )
    )
    assert draft.title == "番茄鸡蛋盖饭"
    assert len(llm.calls) == 2
    assert len(llm.calls[1]) == 4
    assert "没有通过校验" in llm.calls[1][-1]["content"]


def test_generate_recipe_fails_after_two_invalid_outputs() -> None:
    llm = FakeLLM(["{}", "{}"])
    with pytest.raises(RecipeGenerationError) as caught:
        anyio.run(
            lambda: generate_recipe_draft(
                ingredients=["鸡蛋", "番茄"], client=llm
            )
        )
    assert str(caught.value) == GENERATION_ERROR
    assert len(llm.calls) == 2


def test_generate_recipe_rejects_dish_that_uses_no_candidate_ingredient() -> None:
    absent = _valid()
    absent["ingredients"] = [
        {"name": "土豆", "amount": "1", "unit": "个"},
        {"name": "盐", "amount": "少许", "unit": ""},
    ]
    llm = FakeLLM([json.dumps(absent, ensure_ascii=False), json.dumps(_valid(), ensure_ascii=False)])
    draft = anyio.run(
        lambda: generate_recipe_draft(ingredients=["鸡蛋"], client=llm)
    )
    assert any(ingredient.name == "鸡蛋" for ingredient in draft.ingredients)
    assert len(llm.calls) == 2


def test_generate_recipe_empty_ingredients_and_llm_errors() -> None:
    with pytest.raises(RecipeGenerationError) as caught:
        anyio.run(lambda: generate_recipe_draft(ingredients=[]))
    assert "先选或说一个食材" in str(caught.value)

    llm = FakeLLM([LLMError("网络错误"), LLMError("还是网络错误")])
    with pytest.raises(RecipeGenerationError) as caught2:
        anyio.run(lambda: generate_recipe_draft(ingredients=["鸡蛋"], client=llm))
    assert str(caught2.value) == GENERATION_ERROR
    assert len(llm.calls) == 2


def test_generate_recipe_alias() -> None:
    llm = FakeLLM([json.dumps(_valid(), ensure_ascii=False)])
    draft = anyio.run(lambda: generate_recipe(ingredients=["番茄"], client=llm))
    assert isinstance(draft, RecipeDraft)


def test_generate_recipe_attaches_personal_context_and_web_references() -> None:
    context = NutritionContext(
        direction="medical",
        summary="医疗健康模式：优先遵循饮食限制。",
        prompt="医疗健康用户：必须避开花生。",
        avoid_terms=["花生"],
    )
    references = [{
        "title": "公开菜谱参考",
        "url": "https://example.test/recipe",
        "snippet": "先焯水，再炖煮。",
    }]
    llm = FakeLLM([json.dumps(_valid(), ensure_ascii=False)])
    draft = anyio.run(
        lambda: generate_recipe_draft(
            ingredients=["鸡蛋", "番茄"],
            context=context,
            research_references=references,
            client=llm,
        )
    )
    assert draft.personalization_note == context.summary
    assert draft.references[0].url == "https://example.test/recipe"
    assert draft.nutrition_notes
    prompt = llm.calls[0][1]["content"]
    assert "个人化营养要求" in prompt
    assert "必须避开花生" in prompt
    assert "公开菜谱参考" in prompt and "先焯水" in prompt
    assert "只作信息" in prompt


def test_generate_recipe_retries_when_output_contains_forbidden_ingredient() -> None:
    forbidden = _valid()
    forbidden["ingredients"][0] = {"name": "花生", "amount": "1", "unit": "份"}
    context = NutritionContext(
        direction="medical", summary="医疗", prompt="避免花生。", avoid_terms=["花生"]
    )
    llm = FakeLLM([json.dumps(forbidden), json.dumps(_valid(), ensure_ascii=False)])
    draft = anyio.run(
        lambda: generate_recipe_draft(
            ingredients=["花生", "鸡蛋"], context=context, client=llm
        )
    )
    assert len(llm.calls) == 2
    assert "过敏原或忌口" in llm.calls[1][-1]["content"]
    assert all(item.name != "花生" for item in draft.ingredients)

    llm2 = FakeLLM([json.dumps(forbidden), json.dumps(forbidden)])
    with pytest.raises(RecipeGenerationError):
        anyio.run(
            lambda: generate_recipe_draft(
                ingredients=["花生", "鸡蛋"], context=context, client=llm2
            )
        )
    assert len(llm2.calls) == 2
