# FridgeChef 固定评测

本目录回答三个问题：推荐是否按既定产品约束工作，优质蛋白优先是否按真实入口口径生效，
菜谱标注的热量与三大营养素是否自洽。
它是可重复的回归评测，不是用户满意度调查，也不等于营养学上的绝对准确。

## 怎么跑

```powershell
.\.venv\Scripts\python.exe evaluation\run_eval.py --write
```

结果写入 `evaluation/results/latest.json`，`tests/test_evaluation.py` 会校验提交结果和当前代码一致。

发布前/上线后可复用冒烟脚本 `scripts/protein_release_smoke.py`：隔离预发用
`--base-url http://127.0.0.1:<port> --register`；线上用
`--share-url-file <交接文件>`（或 `FRIDGECHEF_SHARE_URL`）加只读验收账号。脚本只打印检查项与推荐结果，
不把密码、token 或分享码写入结果文件。

真实模型行为评测用 `scripts/live_protein_eval.py`（需有真实 LLM 的本地预发或线上分享入口）；
它每次用全新临时账号、临时关闭长期记忆并在 finally 恢复，覆盖标签、鸡蛋过敏、明确指定食材、
慢性肾病+痛风、关闭偏好和份量估算六种场景。结果留档在
`evaluation/results/live-protein-priority.json`；最近一次线上（v6，2026-12-26）为 **6/6**，
临时账号评测后已删除。真实模型输出有随机性，单次 6/6 不能保证所有问法；失败不阻断旧金标但应在发布记录里说明。

蛋白质量表的证据审计：`scripts/audit_protein_quality.py --out evaluation/results/protein-quality-evidence.json`。
核对四类证据：`usda_fdc`（本地 `food_sources.json`/`food_nutrition.json` 或 `usda-protein-lookup.json`
的 FDC 编号与蛋白值）、`usda_fdc_proxy`（台账必须标 proxy 且说明写明代理）、`cn_cdc`
（中国疾控中心营养与健康所食物营养成分查询平台页面的 id/URL 与 `cncdc-protein-lookup.json` 一致）、
`local_estimate`。任何审计问题都会非零退出。

## 本地菜谱问答检索金标（T-191）

```powershell
.\.venv\Scripts\python.exe evaluation\retrieval_eval.py --write
```

`retrieval_cases.json` 用 52 道内置菜谱 × 4 种问法（「怎么做 / 的做法 / 要多久 / 用什么食材」）检查 `answer_recipe_question` 的 top1 是否返回该菜，另用 20 条明显无关的虚构/英文查询检查 `matched=false, sources=[]`。结果保存 `evaluation/results/retrieval.json`，测试与提交结果一致：**196/196 top1、20/20 拒答**。该金标是检索回归，不代表真实语音识别、LLM 生成或视觉识别质量。

## 评分与结果（2026-12-26 重跑）

- **推荐金标**：18 条固定用例全部通过，通过率 18/18；有明确 top1 预期的 16 条全部命中。
- **硬约束**：六种目标 `gain_muscle` / `gain_weight` / `lose_fat` / `lose_weight` / `body_recomp` / `maintain`
  都有覆盖，另含普通无目标场景；过敏、忌口、解馋预算、时限、口味、收藏优先、冰箱外食材均有用例。
  `safety_violations = 0`，所有过敏/忌口用例的前三条推荐均未命中禁用词。
- **营养标注内部一致性**：52 条全部满足“标注热量与 4×蛋白 + 4×碳水 + 9×脂肪 的折算值
  偏差不超过 ±15%”。最大偏差 10.0%，平均 2.53%。
- **优质蛋白专项**：`evaluation/protein_priority_cases.json` 6 条按线上接口真实入参口径
  （`extra_ingredients` 同时用于库存匹配和“想吃的食材”）验证：无食材时前三均含优质蛋白主料；
  接近条件下蛋白加分可把更优质的一道送进前三；同时固定三条边界——过敏/忌口、收藏、
  用户明确指定食材优先于优质蛋白加分；关闭用户偏好后不加分、不显示徽标、不写蛋白理由。
  通过 6/6，安全词命中 0。

金标用例写在 `evaluation/recommendation_cases.json`。每条包含测试输入、产品理由和可机检预期；
它们不是把当前页面输出抄一遍。改推荐逻辑或菜谱数据后需要重跑，失败即回归。
真实入口的优质蛋白专项写在 `evaluation/protein_priority_cases.json`；评分数据、份量换算与
注释在 `data/protein_quality.json`。它按每份估算优质蛋白克数归一化，不把普通蔬菜的
`protein_g` 当成优质蛋白来源，也只是课程演示用的估算口径。

## Prompt 版本（T-149）

- 当前系统提示词：`app/prompts/system.v6.md`，`prompt_registry.PROMPT_ID="system.v6"`。
- `evaluation/results/latest.json` 记录 `prompt`（id/version/file/sha256）；`tests/test_evaluation.py` 会比对当前 prompt 的 hash。
- 改 prompt 的流程：复制成 `system.vN+1.md` → 改 `app/services/prompt_registry.py` 的 `PROMPT_VERSION` → 跑 `.venv\Scripts\python.exe evaluation\run_eval.py --write` → 跑 pytest。**不重跑评测，hash 对不上会红。**

## 边界（不要把结论说大）

- 饥饿/偏好/健身目标、口味、过敏原、时间、收藏与冰箱外食材的固定场景能回归，但不能代替真实用户测试。
- 热量标注与整份菜总蛋白的内部一致性只是数据门禁，**没有**和权威库逐项比对全表；
  菜品配方、份量和烹饪吸油量都会影响真实摄入。`protein_quality.json` 的 **31 个来源**中：
  **20 个 `usda_fdc`**（15 个与本地 `food_nutrition.json` 的 USDA 值同名匹配，另 5 个见
  `usda-protein-lookup.json`）；**8 个 `usda_fdc_proxy`**（豆干/鸡肉/肥牛/鳕鱼/奶酪/蟹/贝类，
  以及 FNDDS 的 `Fish, raw` 代理通用鱼类；均已写明代理差异）；**3 个 `cn_cdc`**
  （千张/百页 24.5g、豆腐皮 44.6g、腐竹 44.6g，逐项来自中国疾控中心营养与健康所食物营养成分
  查询平台 `cncdc-protein-lookup.json`，其中旧“豆皮”按千张数据改为 24.5g，并新增独立“豆腐皮”
  条目避免把两者混为 20g 估算）；`local_estimate` 为 0 个。
  仍不能把来源可追溯外推成整份菜或个体化营养处方；千张、豆腐皮、腐竹的页面数值和别名口径
  仍建议注册营养师复核。
- 识图与自由生成还未纳入本离线金标：它们需要真实视觉/对话模型，属于需配置 `LLM_API_KEY` 和
  `VISION_API_KEY` 的实时验收范围。
- 真实用户是否愿意持续使用尚无证据；验证方案见 `docs/13-用户验证方案.md`，不能把本报告当作留存背书。
