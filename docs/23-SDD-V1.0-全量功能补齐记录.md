# SDD V1.0 全量功能补齐记录

> 2026-12-20 · 分支 `feat/sdd-full-coverage`（基线 `ff5cb6e`）
> 实现提交：`d1efafd`（全量功能）、`8062e35`（视觉超时与验收记录）；合并 main：`10a619d`。
> 需求来源：桌面《健康饮食管家智能体_软件设计说明书SDD.docx》V1.0。
> 口径：**原 SDD 是需求清单，系统必须包含其中所有功能**；不是把文档改成只描述现状。

## 1. 补齐范围总览

原稿 15 条功能需求 + 用户故事里的验收要求全部进入范围。本轮补齐的缺口：

| 原稿需求 | 补齐内容 | 主要入口 | 验证 |
|---|---|---|---|
| FR-03 菜品拍照识别并录入 | 餐盘照片识别菜名 + 估算营养后可入账、可 PATCH 手动修正（原有 `/api/fitness/meals/estimate` 草稿保留） | `POST /api/vision/meal-photo`、`POST/PATCH/GET/DELETE /api/fitness/meals`、`/ui/tools` | `tests/test_sdd_vision.py::test_sdd_photo_meal_records_macros_and_allows_manual_fix` |
| FR-04 预包装营养表 OCR | 多模态模型解析每 100g 能量 / 蛋白 / 碳水 / 脂肪 / 纤维 / 钠 / 添加糖；按食用克数折算；按慢病规则提示；可入 `meal_log`（source=ocr） | `POST /api/vision/ocr`、`parse_nutrition_label`、`/ui/tools` 营养标签卡 | `tests/test_sdd_vision.py::test_sdd_ocr_scales_by_serving_saves_and_checks_chronic_rules` |
| FR-05 食材新鲜度识别 | 新鲜度分级（fresh / slightly_stale / stale / spoiled / uncertain）、0–100 评分、食用 / 保存建议、剩余天数；可一键加入冰箱（过期日按剩余天数下限） | `POST /api/vision/freshness`、`inspect_freshness`、`/ui/tools` 新鲜度卡 | `tests/test_sdd_vision.py::test_sdd_freshness_level_advice_and_add_to_pantry` |
| FR-06 短视频整餐识别 | ffmpeg 抽取最多 5 个关键帧、8×8 均值哈希去重、逐帧估算、同名菜品平均 / 不同菜品求和，保存到对应餐次 | `POST /api/vision/video-meal`、`app/services/video_meal.py`、`/ui/tools` 视频卡 | `tests/test_sdd_vision.py`（含真实 ffmpeg 生成纯色视频去重测试） |
| FR-07 语音输入与播报 | 口述「晚上吃了一个苹果和 250 毫升纯牛奶」→ 本地食物库解析→记晚餐→TTS 确认；「我今天蛋白质吃够了吗」进度回答；「把今天的早餐读给我听」分条脚本 + 下一道 / 重复一遍；近音候选确认后执行 | `app/services/voice_commands.py`、`/ws/voice`、`chat.js` | `tests/test_sdd_recipes_voice.py::test_sdd_voice_text_parsing_tools_and_ws_commands` |
| FR-08 饮食记录增删改查 | `meal_log` 扩展 weight_g、carbs_g、fat_g、fiber_g、added_sugar_g、sodium_mg、gi_value、purine_level、image_url、food_groups、risk_flags；新增单条 GET、PATCH（按份数缩放 + 重算风险 + 手动修正）；来源支持 manual / recipe / photo / voice / ocr / video | `app/routers/fitness.py` `/api/fitness/meals` | `tests/test_sdd_core.py::test_sdd_meal_crud_macros_risk_flags_and_progress` |
| FR-09 日月周营养统计 | 今日进度扩展碳水 / 脂肪 / 纤维桶、均衡度评分、慢病 warnings、运动消耗调整；新增自然月月报 API；周报补三大营养素、均衡度平均、风险复盘 | `GET /api/fitness/progress`、`GET /api/fitness/report/monthly?month=YYYY-MM`、`GET /api/fitness/report/weekly`、`/ui/report` 月报区 | `tests/test_sdd_core.py::test_sdd_monthly_report_balance_and_extreme_deficit`、`tests/test_sdd_ui.py` |
| FR-10 定制食谱生成与替换 | 单日 / 单餐 / 周度 7 天食谱；同营养量级食材替换（热量波动 ≤5%）并可保存为新自定义菜谱；整道菜替换候选（每份热量差 ≤5%）；`build_meal_plan` / `replace_recipe_ingredient` 工具 | `GET /api/fitness/meal-plan?scope=day|meal|week&day_type=training|rest`、`POST /api/recipes/{id}/replace-ingredient`、`GET /api/recipes/{id}/alternatives`、菜谱页「不吃某样？换成别的」 | `tests/test_sdd_recipes_voice.py::test_sdd_ingredient_replace_preview_save_and_alternatives`、`tests/test_sdd_core.py` |
| FR-11 训练日与休息日差异方案 | 训练日：目标热量 +150 kcal、脂肪供能比 22%（碳水相应提高）、同蛋白质目标；餐单含练后加餐（post_workout）；休息日沿用基础目标；单日餐单自动将蛋白质收进目标 ±5%；可生成一周训练 / 休息混合食谱（按 training_days_per_week） | `app/services/fitness.py::targets_for_day_type`、`fitness_plan.py`、`GET /api/fitness/meal-plan?day_type=`、进度页餐单按钮 | `tests/test_sdd_recipes_voice.py::test_sdd_training_rest_and_weekly_meal_plan` |
| FR-12 运动消耗记录与摄入调整 | 新表 `exercise_log`：运动名、时长、强度、消耗 kcal；可手填或按时长/强度/体重估算；当日进度热量额度 +burned kcal，蛋白质按每 100 kcal +3 g 上调；可删除 | `GET/POST /api/fitness/workouts`、`DELETE /api/fitness/workouts/{id}`、`log_exercise` 工具、进度页表单 | `tests/test_sdd_core.py::test_sdd_exercise_burn_adjusts_targets_and_can_be_deleted` |
| FR-13 慢病禁忌规则校验 | `user.chronic_tags` 四标签（2型糖尿病 / 高血压 / 痛风 / 高血脂）；新表 `food_nutrition` 本地食物营养库（GI、嘌呤 mg、钠、添加糖等）；每日上限（添加糖 25g、钠 2000mg、嘌呤 400mg、高血脂脂肪按目标热量 30% 估算为上限）；记餐 / 生成 / 推荐风险校验（flags 写入记录）；红黑榜、进餐顺序建议、周度超限天数复盘；糖尿病餐单选菜只保留估算中低 GI 且无高糖风险者，并返回 estimated_gi / estimated_gl | `app/services/medical_rules.py`、`app/services/food_nutrition.py`、`/api/medical/*`、`/ui/health-rules`、`set_chronic_tags / get_health_rules / get_risk_review` 工具 | `tests/test_sdd_core.py::test_sdd_medical_validation_red_black_list_and_weekly_risk_review`、`test_sdd_profile_chronic_tags_and_day_type_targets` |
| FR-14 医疗咨询边界 | 在 `run_agent` 与 `fallback_chat` 入口先过 `screen_health_question`：命中红线原样回复固定话术，不把用药 / 诊断问题交给模型；保留原 `/api/health-diet/advice` 与免责声明 | `app/services/agent.py`、`app/services/health_diet.py` | 旧 `tests/test_health_diet.py` + 全套回归；`run_agent` 拦截为新增路径 |
| FR-15 食材库存与临期提醒 | 原实现保留；OCR 与新鲜度识别结果可进入库存 | 原 `/api/pantry/*`、`/api/reminders/*` | 旧测试 + `test_sdd_freshness_level_advice_and_add_to_pantry` |

其他原稿细则的落地：

- 2.2 通用：多模态录入统一进 `meal_log`（photo / voice / ocr / video）；TTS 播报（原已有 + 语音快捷指令新回答同走 speechSynthesis）；数据统计到月；单日 / 单餐 / 周度食谱。
- 2.3 普通版：每日均衡度评分（蔬菜 / 水果 / 奶类 / 全谷物薯类 / 优质蛋白五类，0–100 分 + 缺口）；库存匹配与菜谱推荐沿用原推荐引擎，均衡度在今日进度与月报每日行中返回。
- 2.4 健身版：UPRO-002 每周训练频次在档案页新增输入（`training_days_per_week`）；1.8 g/kg 目标沿用；每日健身建议与动作推荐沿用；训练日 / 休息日双标准与运动消耗联动已补齐。
- 2.5 医疗版：慢病标签多选、上限、GI / 嘌呤 / 钠校验、红黑榜、进餐顺序、周度风险复盘、极端节食预警（减脂 / 减肥连续 3 天低于 BMR）、红线话术。
- 自然语言统计：`get_monthly_report` / `get_weekly_report` / `get_daily_progress` 工具 + 无模型本地规则兜底（如「上个月平均每天吃多少蛋白质」）。
- 营养查询：`query_nutrition` 工具（本地食物营养库，每 100g 与按克数折算）；`search_food_data` 保留并在本地未命中时兜底。
- 模型不可用时的本地兜底：口述记餐、进度问答、月报 / 周报、营养查询、慢病标签与复盘、运动消耗、训练日 / 休息日目标均可在 `fallback_chat` 中处理。

## 2. 数据结构与迁移

- Alembic 新 head：`0006_sdd_full_coverage`（Revises `0005_step_images`）。升级 / 降级闭环通过 `tests/test_alembic_migrations.py`。
- 新表：
  - `food_nutrition`：食物名、别名、类别；每 100g 热量 / 蛋白 / 碳水 / 脂肪 / 纤维 / 钠 / 添加糖 / GI / 嘌呤 mg / 嘌呤等级；种子 `data/food_nutrition.json`（69 条常见食物，值为课程演示用近似估计，不是权威成分表）。
  - `exercise_log`：user_id、运动名、时长、强度、消耗 kcal、备注、运动时间。
- 新列：
  - `user.chronic_tags` JSON；`user.training_days_per_week`。
  - `meal_log`：weight_g、carbs_g、fat_g、fiber_g、added_sugar_g、sodium_mg、gi_value、purine_level、image_url、food_groups、risk_flags。
- `init_db` 的 SQLite 轻量补列已覆盖新列；新库由 SQLModel metadata 建表，真实旧库由 Alembic 0006 升级。`app/database.py` 的 `ALEMBIC_HEAD_REVISION` 同步为 `0006_sdd_full_coverage`。

## 3. 新 / 变更的 HTTP 接口（摘要）

- 视觉：`POST /api/vision/ocr`、`POST /api/vision/freshness`、`POST /api/vision/video-meal`、`POST /api/vision/meal-photo`（multipart 上传；AI token 配额受 `ai_quota_guard` 保护；令牌计量入账）。
- 慢病：`GET /api/medical/rules`、`POST /api/medical/chronic-tags`、`GET /api/medical/red-black-list`、`GET /api/medical/risk-review`、`POST /api/medical/validate-meal`、`GET /api/medical/day-targets`。
- 饮食：`POST /api/fitness/meals`（扩展字段 / source）、`GET /api/fitness/meals/{id}`、`PATCH /api/fitness/meals/{id}`（新）、`DELETE /api/fitness/meals/{id}`。
- 统计：`GET /api/fitness/progress`（多 day_type 和扩展桶）、`GET /api/fitness/report/weekly`（扩展 macro + risk_review + health_warnings）、`GET /api/fitness/report/monthly`（新）。
- 餐单 / 替换：`GET /api/fitness/meal-plan?scope=day|meal|week&day_type=...`、`POST /api/fitness/meal-plan/shopping-list`（支持 day_type）、`POST /api/recipes/{id}/replace-ingredient`、`GET /api/recipes/{id}/replace-options`、`GET /api/recipes/{id}/alternatives`。
- 运动：`GET/POST /api/fitness/workouts`、`DELETE /api/fitness/workouts/{id}`。
- 页面：`GET /ui/tools`（拍照识别与录入）、`GET /ui/health-rules`（慢病规则）；`/ui/progress`、`/ui/report`、`/ui/recipe/{id}` 扩展；聊天与共享侧栏加入口。

## 4. 前端页面

- `/ui/tools`：四个卡片，分别对应营养表 OCR、新鲜度、短视频整餐、餐盘照片记一餐；展示结果、风险提醒与保存按钮。保存走统一 `/api/fitness/meals`，保留手动修正与删除能力。
- `/ui/health-rules`：慢病标签多选与保存、每日上限、进餐顺序、食材红榜 / 黑榜、最近 7 天超限天数与每日风险表。
- `/ui/progress`：今日碳水 / 脂肪 / 纤维进度、均衡度、慢病 warnings、运动消耗表单与当日额度调整、训练日 / 休息日 / 周度餐单按钮。
- `/ui/report`：原周报 + 月报（月份选择、日均三大营养素与纤维、建议）+ 慢病风险摘要。
- `/ui/recipe/{id}`：「不吃某样？换成别的」面板：食材下拉、自动 / 指定替代、每份营养变化展示、保存为新菜谱。
- `/ui/profile`：每周训练天数输入；`app-nav.js` 与聊天侧栏新增「识图与录入」「慢病规则」（为遵守旧被动识图门禁，聊天侧栏不出现“拍照”二字）。

## 5. 测试与验证

- 新增测试：`tests/test_sdd_core.py`（6）、`tests/test_sdd_vision.py`（5）、`tests/test_sdd_recipes_voice.py`（5）、`tests/test_sdd_ui.py`（4）。
- 2026-12-20 全量 `.venv` pytest（`--ignore=tests/test_local_speech.py`）：**483 passed, 8 skipped**（本机未设置可选 Postgres / Redis 测试环境，相关 skip；所有用例 0 fail；日志在工作区 `fc-pytest-sdd-final.log`）。**该数字后续被推翻（超时改动后只重跑了子集）；当前真实结果与整改见 `docs/24-行业顶尖复评整改记录-2026-12-20.md`：502 passed / 8 skipped、覆盖率 90.63/80.10/87.95。**
- `ruff check app tests evaluation scripts`：通过；`mypy`：通过（73 source files）。
- `node --check` 所有改动 JS：通过。
-  Alembic 往返、init_db 对等：`tests/test_alembic_migrations.py` 10 passed。
- 全量隔离 E2E：**31/31 通过**（最终全量重跑；日志在工作区 `fc-e2e-sdd-final.log`）。无障碍审计 `evaluation/results/accessibility-audit.json`：11 路由、0 issues、0 page errors、Tab 287/287 可达且可见描边；新增页面与扩展 UI 的契约测试见 `tests/test_sdd_ui.py`。
- 真实豆包视觉补充验收（2026-12-20，本机 `.env` 的 `doubao-seed-2-1-pro-260915`，模型输出只是抽样）：
  - OCR：合成「原味燕麦片」营养标签图 → 识别 `原味燕麦片`，每 100g：377 kcal / 13.2g 蛋白 / 67.7g 碳水 / 6.5g 脂肪 / 10.1g 纤维 / 3mg 钠 / 0.8g 糖；50g 折算 188.5 kcal；HTTP 200。
  - 餐盘照片：既有 `evaluation/fixtures/tomato-scrambled-eggs.jpg` → `番茄炒鸡蛋（西红柿炒鸡蛋）`，约 330 kcal / 蛋白 16g / 碳水 13g / 脂肪 24g，confidence=high；HTTP 200。
  - 新鲜度：同一张番茄炒蛋图 → `番茄炒蛋`、`fresh`、「新鲜」、safe_to_eat=true；HTTP 200（只是链路 / 格式验证，图片不是生鲜食材）。
  - 短视频：把同一张图循环成 2 秒 MP4，抽 5 帧、去重剩 1 帧 → `视频整餐：番茄炒蛋`，320 kcal / 蛋白 15g / 碳水 11g / 脂肪 24g，20.7s；HTTP 200。首次实测因视觉调用 30s 超时返回未识别，已把 `VISION_TIMEOUT_SECONDS` 默认改成 90s（`.env.example` 同步）。
- 边界：视觉新能力（OCR、新鲜度、视频、餐盘估算）走 `VISION_BASE_URL/MODEL/API_KEY` 的 OpenAI 兼容多模态模型；以上真实调用只验证了链路与格式，**不是识别准确率或营养准确率的固定评测**。真实摄像头、复杂背景餐盘、多种食材新鲜度、多人多菜视频仍需现场演示确认；营养库数值为近似估计，不构成医疗建议。离线时新页面同样被现有 `online-gate.js` 门禁锁定。

## 6. 常用入口

- 服务：`http://127.0.0.1:8000/ui`（重启后生效新代码）。
- 拍照识别与录入：`http://127.0.0.1:8000/ui/tools`
- 慢病规则：`http://127.0.0.1:8000/ui/health-rules`
- 健康总览：`http://127.0.0.1:8000/ui/progress`
- 周报 / 月报：`http://127.0.0.1:8000/ui/report`
- API 文档：`http://127.0.0.1:8000/docs`
