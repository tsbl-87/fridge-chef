# FridgeChef 固定评测

本目录回答两个问题：推荐是否按既定产品约束工作，菜谱标注的热量与三大营养素是否自洽。
它是可重复的回归评测，不是用户满意度调查，也不等于营养学上的绝对准确。

## 怎么跑

```powershell
.\.venv\Scripts\python.exe evaluation\run_eval.py --write
```

结果写入 `evaluation/results/latest.json`，`tests/test_evaluation.py` 会校验提交结果和当前代码一致。

## 本地菜谱问答检索金标（T-191）

```powershell
.\.venv\Scripts\python.exe evaluation\retrieval_eval.py --write
```

`retrieval_cases.json` 用 52 道内置菜谱 × 4 种问法（「怎么做 / 的做法 / 要多久 / 用什么食材」）检查 `answer_recipe_question` 的 top1 是否返回该菜，另用 20 条明显无关的虚构/英文查询检查 `matched=false, sources=[]`。结果保存 `evaluation/results/retrieval.json`，测试与提交结果一致：**196/196 top1、20/20 拒答**。该金标是检索回归，不代表真实语音识别、LLM 生成或视觉识别质量。

## 评分与结果（2026-12-21 重跑）

- **推荐金标**：18 条固定用例全部通过，通过率 18/18；有明确 top1 预期的 16 条全部命中。
- **硬约束**：六种目标 `gain_muscle` / `gain_weight` / `lose_fat` / `lose_weight` / `body_recomp` / `maintain`
  都有覆盖，另含普通无目标场景；过敏、忌口、解馋预算、时限、口味、收藏优先、冰箱外食材均有用例。
  `safety_violations = 0`，所有过敏/忌口用例的前三条推荐均未命中禁用词。
- **营养标注内部一致性**：52 条全部满足“标注热量与 4×蛋白 + 4×碳水 + 9×脂肪 的折算值
  偏差不超过 ±15%”。最大偏差 10.0%，平均 2.53%。

金标用例写在 `evaluation/recommendation_cases.json`。每条包含测试输入、产品理由和可机检预期；
它们不是把当前页面输出抄一遍。改推荐逻辑或菜谱数据后需要重跑，失败即回归。

## Prompt 版本（T-149）

- 当前系统提示词：`app/prompts/system.v3.md`，`prompt_registry.PROMPT_ID="system.v3"`。
- `evaluation/results/latest.json` 记录 `prompt`（id/version/file/sha256）；`tests/test_evaluation.py` 会比对当前 prompt 的 hash。
- 改 prompt 的流程：复制成 `system.vN+1.md` → 改 `app/services/prompt_registry.py` 的 `PROMPT_VERSION` → 跑 `.venv\Scripts\python.exe evaluation\run_eval.py --write` → 跑 pytest。**不重跑评测，hash 对不上会红。**

## 边界（不要把结论说大）

- 饥饿/偏好/健身目标、口味、过敏原、时间、收藏与冰箱外食材的固定场景能回归，但不能代替真实用户测试。
- 热量标注的内部一致性只是一种数据门禁，**没有**和《中国食物成分表》等权威食物成分数据逐项比对；
  菜品配方、份量和烹饪吸油量都会影响真实摄入。对外仍应写“估算，仅供参考”。
- 识图与自由生成还未纳入本离线金标：它们需要真实视觉/对话模型，属于需配置 `LLM_API_KEY` 和
  `VISION_API_KEY` 的实时验收范围。
- 真实用户是否愿意持续使用尚无证据；验证方案见 `docs/13-用户验证方案.md`，不能把本报告当作留存背书。
