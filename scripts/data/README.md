# USDA FDC 数据溯源脚本

这三份脚本是 2026-12-21 导入 `data/food_nutrition.json` / 生成 `data/food_sources.json` 的实际代码（从工作区移入仓库并去掉硬编码路径；**不提交 4 MB 的 fdc_index.json 与 17 MB 官方 zip**）。

## 数据来源（需自行从 USDA 官网下载到 `.fdc_cache/`，该目录已 gitignore）

- 下载页：https://fdc.nal.usda.gov/download-datasets/
- `FoodData_Central_foundation_food_json_2026-10-29.zip`
- `FoodData_Central_sr_legacy_food_json_2018-04.zip`
- `FoodData_Central_survey_food_json_2024-10-31.zip`

## 重建顺序

```powershell
# 1) 下载上述三个 zip 到 .fdc_cache/（文件名必须一致）
python scripts/data/fdc_index.py --cache .fdc_cache --out .fdc_cache/fdc_index.json
# 2) 生成候选（人工审定 MAPPING 时参考）
python scripts/data/fdc_match.py --index .fdc_cache/fdc_index.json --out .fdc_cache/fdc_candidates.json
# 3) 将人工审定的 MAPPING 应用到 data/food_nutrition.json，并生成 data/food_sources.json
python scripts/data/apply_fdc_sources.py --index .fdc_cache/fdc_index.json --repo .
```

注意：

- `apply_fdc_sources.py` 现在是**幂等**的：它优先沿用已有 `food_sources.json` 中各食物的 `local_before`，所以重跑不会把 USDA 导入后的值误记为“导入前原值”。但若第一次在全新仓库运行，`local_before` 就是当时的 `data/food_nutrition.json` 值。
- FDC API（`api.nal.usda.gov/fdc/v1/foods/search`）在本机 HTTP 400，因此使用官网静态数据集；不依赖任何联网 API Key。
- 仅导入 FDC 的 `calories/protein/carbs/fat/fiber/sodium`；`gi_value`、`purine_mg/purine_level`、`added_sugar_g` 仍是本地估算（`gi_source` 已逐条声明），不能当 USDA 权威值。
- 回归测试：`python -m pytest -q tests/test_food_sources.py tests/test_data_scripts.py`。
