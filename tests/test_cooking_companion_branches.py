"""T-154 烹饪陪伴分支补充：计时格式、人工提示校验与各类答疑分支。"""

import json
from types import SimpleNamespace

from app.services import cooking_companion as cc


def _recipe(steps, *, title="自制测试菜", is_custom=True):
    return SimpleNamespace(id=7, title=title, time_minutes=10, steps=steps, is_custom=is_custom)


def test_number_unit_and_duration_formatting() -> None:
    assert cc._format_number(2.0) == "2"
    assert cc._format_number(2.5) == "2.5"
    assert cc._format_number(1.256) == "1.26"
    assert cc._unit_to_seconds(1.5, "小时") == 5400
    assert cc._unit_to_seconds(1.5, "分钟") == 90
    assert cc._unit_to_seconds(45, "秒") == 45
    assert cc._format_duration(45) == "45 秒"
    assert cc._format_duration(120) == "2 分钟"
    assert cc._format_duration(125) == "2 分钟 5 秒"


def test_extract_timers_parses_seconds_hours_and_equal_ranges() -> None:
    timers = cc.extract_timers("焯水 30 秒，炖 1-2 小时，最后煮 5 分钟。")
    assert [(t["seconds"], t["max_seconds"], t["label"]) for t in timers] == [
        (30, 30, "30 秒"),
        (3600, 7200, "1～2 小时"),
        (300, 300, "5 分钟"),
    ]
    assert "先按 60 分钟 计时" in timers[1]["note"]
    assert "延长到 120 分钟" in timers[1]["note"]
    assert timers[0]["note"] == "到点后先看颜色、质地和中心熟度，再决定要不要补时间。"

    # 区间上限不大于下限时仍用保守提示，不出现「先按 5 分钟再延长到 5 分钟」。
    equal_range = cc.extract_timers("再煮 5-5 分钟")
    assert equal_range[0]["label"] == "5～5 分钟"
    assert "到点后先看颜色" in equal_range[0]["note"]


def test_curated_guides_reject_wrong_shape_length_and_non_dict_entries() -> None:
    assert cc._curated_steps(_recipe(["a"]), 1) is None  # 自建菜谱不套用内置提示
    builtin = _recipe(["一步"], title="不存在的菜", is_custom=False)
    assert cc._curated_steps(builtin, 1) is None

    original = cc._load_curated_guides
    try:
        cc._load_curated_guides = lambda: {  # type: ignore[method-assign]
            "步数不符": [{"tips": ["x"]}],
            "不是列表": {"tips": []},
            "条目不是字典": ["bad"],
            "合法菜": [{"tips": ["认真切"], "pitfalls": ["别切手"]}],
        }
        assert cc._curated_steps(_recipe(["a", "b"], title="步数不符", is_custom=False), 2) is None
        assert cc._curated_steps(_recipe(["a"], title="不是列表", is_custom=False), 1) is None
        assert cc._curated_steps(_recipe(["a"], title="条目不是字典", is_custom=False), 1) is None
        guide = cc.build_cooking_guide(_recipe(["a"], title="合法菜", is_custom=False))
        assert guide["steps"][0]["tips"] == ["认真切"]
        assert guide["steps"][0]["pitfalls"] == ["别切手"]
    finally:
        cc._load_curated_guides = original  # type: ignore[method-assign]


def test_load_curated_guides_returns_empty_on_missing_broken_or_non_dict(tmp_path, monkeypatch) -> None:
    original = cc._CURATED_GUIDES_PATH
    try:
        missing = tmp_path / "missing.json"
        monkeypatch.setattr(cc, "_CURATED_GUIDES_PATH", missing)
        cc._load_curated_guides.cache_clear()
        assert cc._load_curated_guides() == {}

        broken = tmp_path / "broken.json"
        broken.write_text("{not json", encoding="utf-8")
        monkeypatch.setattr(cc, "_CURATED_GUIDES_PATH", broken)
        cc._load_curated_guides.cache_clear()
        assert cc._load_curated_guides() == {}

        not_object = tmp_path / "list.json"
        not_object.write_text(json.dumps(["x"]), encoding="utf-8")
        monkeypatch.setattr(cc, "_CURATED_GUIDES_PATH", not_object)
        cc._load_curated_guides.cache_clear()
        assert cc._load_curated_guides() == {}

        wrong_recipes = tmp_path / "wrong.json"
        wrong_recipes.write_text(json.dumps({"recipes": ["x"]}), encoding="utf-8")
        monkeypatch.setattr(cc, "_CURATED_GUIDES_PATH", wrong_recipes)
        cc._load_curated_guides.cache_clear()
        assert cc._load_curated_guides() == {}
    finally:
        monkeypatch.setattr(cc, "_CURATED_GUIDES_PATH", original)
        cc._load_curated_guides.cache_clear()


def test_step_cue_covers_every_cooking_method_and_generic_fallback() -> None:
    assert cc._step_cue("上锅蒸") == "看上汽后的时间与筷子能否轻松扎透"
    assert "微沸" in cc._step_cue("小火炖")
    assert "金黄" in cc._step_cue("两面煎")
    assert "断生" in cc._step_cue("大火炒")
    assert "中心熟透" in cc._step_cue("空气炸锅")
    assert "腌料" in cc._step_cue("提前腌")
    assert cc._step_cue("装盘") == "看颜色、质地和中心状态"


def test_find_step_prefers_explicit_question_and_falls_back_to_given_index() -> None:
    assert cc._find_step("第2步要多久", None, 3) == 2
    assert cc._find_step("第9步要多久", 1, 3) == 1
    assert cc._find_step("第0步要多久", None, 3) is None
    assert cc._find_step("要多久", 2, 3) == 2
    assert cc._find_step("要多久", 9, 3) is None


def test_answer_without_steps_returns_general_guidance() -> None:
    result = cc.answer_cooking_question(_recipe([]), "第1步要多久？", 1)
    assert result["kind"] == "general"
    assert result["step_index"] is None
    assert "没有步骤文字" in result["answer"]


def test_timer_questions_for_step_with_and_without_written_time() -> None:
    recipe = _recipe(
        [
            "鸡胸肉切块，用盐腌制 10 分钟。",
            "热锅下油，放入鸡胸肉煎至两面金黄。",
        ]
    )
    with_timer = cc.answer_cooking_question(recipe, "第1步要多久？")
    assert with_timer["kind"] == "timer"
    assert with_timer["step_index"] == 1
    assert with_timer["timer"]["seconds"] == 600
    assert "10 分钟" in with_timer["answer"]

    without_timer = cc.answer_cooking_question(recipe, "第2步要几分钟？", 2)
    assert without_timer["kind"] == "timer"
    assert without_timer["timer"] is None
    assert "没有写固定时间" in without_timer["answer"]
    assert cc._step_cue(recipe.steps[1]) in without_timer["answer"]

    # 没有定位到步骤的计时问题不硬编时间，转入通用引导。
    no_step = cc.answer_cooking_question(recipe, "要多久？")
    assert no_step["kind"] == "guide"
    assert no_step["step_index"] is None


def test_heat_questions_cover_pot_frying_steaming_and_stir_fry_steps() -> None:
    cases = {
        "小火炖 10 分钟": "中火煮开",
        "平底锅煎": "中小火",
        "上锅蒸": "上汽后再计时",
        "大火快炒": "中火快炒",
    }
    for step, expected in cases.items():
        result = cc.answer_cooking_question(_recipe([step]), "火候怎么控制？", 1)
        assert result["kind"] == "heat"
        assert result["step_index"] == 1
        assert expected in result["answer"], (step, result)

    no_step = cc.answer_cooking_question(_recipe(["装盘"]), "火候怎么控制？", 9)
    assert no_step["kind"] == "heat"
    assert no_step["step_index"] is None
    assert "多数炒菜是中火快炒" in no_step["answer"]


def test_fix_questions_for_each_common_problem() -> None:
    recipe = _recipe(["番茄炒蛋，少放盐。"])
    cases = {
        "太淡了怎么办？": "少量补盐",
        "糊锅了怎么救？": "先关火",
        "油放多了怎么办？": "把多余的油倒出",
        "盐放多了怎么办？": "先不要再加盐",
    }
    for question, expected in cases.items():
        result = cc.answer_cooking_question(recipe, question, 1)
        assert result["kind"] == "fix"
        assert expected in result["answer"], (question, result)
        assert result["step_index"] == 1
    # 没有问题关键词且没有定位到步骤时，给出引导而不是编答案。
    assert cc.answer_cooking_question(recipe, "随便聊聊", 9)["kind"] == "guide"


def test_doneness_questions_with_and_without_a_current_step() -> None:
    recipe = _recipe(["上锅蒸 8 分钟。"])
    with_step = cc.answer_cooking_question(recipe, "怎么判断熟没熟？", 1)
    assert with_step["kind"] == "doneness"
    assert "上汽" in with_step["answer"]
    without_step = cc.answer_cooking_question(recipe, "怎么判断熟了吗？", 9)
    assert without_step["kind"] == "doneness"
    assert without_step["step_index"] is None
    assert "继续加热" in without_step["answer"]


def test_open_step_question_appends_timer_tip_and_pitfall_only_when_present() -> None:
    rich = _recipe(["鸡胸肉切块，用盐腌制 10 分钟。"])
    result = cc.answer_cooking_question(rich, "第1步具体怎么做？")
    assert result["kind"] == "step"
    assert result["timer"]["label"] == "10 分钟"
    assert "这步写的是 10 分钟" in result["answer"]
    assert "腌料抓匀" in result["answer"]
    assert "腌料偏咸" in result["answer"]

    plain = _recipe(["装盘。"])
    plain_result = cc.answer_cooking_question(plain, "第1步具体怎么做？")
    assert plain_result["kind"] == "step"
    assert plain_result["timer"] is None
    assert plain_result["answer"].endswith("第1步是：装盘。")
