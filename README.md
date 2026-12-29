# 好好吃饭

> 远程仓库：Gitee <https://gitee.com/tsbl-87/fridge-chef> · GitHub <https://github.com/tsbl-87/fridge-chef>

> **好好吃饭** —— 不只是告诉你今晚吃什么，而是围绕你的身体档案、饮食目标、口味和忌口，把每天的饮食安排明白；菜谱只是执行的一环。

> **v3.0 打开即用**：网页打开即可使用，联网状态不再锁定任何操作。断网时本地功能照常可用，只有需要外网的大模型对话 / 联网搜索会自行失败并提示。

《智能体开发技术（Python+FastAPI版）》期末项目 · 最终 SDD v7.4 单一文档 · 2026-12-29

## 提交物

| 评审清单 | 位置 |
|---|---|
| 1. Git 远程仓库（含完整提交历史） | Gitee <https://gitee.com/tsbl-87/fridge-chef> · GitHub <https://github.com/tsbl-87/fridge-chef> |
| 2. SDD（规格 + 技术设计 + 任务清单） | [好好吃饭 期末 SDD](submission/SDD/好好吃饭-期末SDD-2026-12-29.md)（一份文档三部分） |
| 3. 源码 + README + 部署运行说明 | 本仓库；三步启动见本节「快速开始」，完整提交说明见 [submission/README.md](submission/README.md) |
| 4. 汇报 PPT | [PPT v6](submission/PPT/好好吃饭-5min-v6-2026-12-29.pptx) · [PDF](submission/PPT/好好吃饭-5min-v6-2026-12-29.pdf) · [有声讲解](submission/PPT/好好吃饭-5min-v6-2026-12-29.mp4) · [产品演示（真实界面）](submission/PPT/好好吃饭-产品演示-3min-2026-12-29.mp4) · [提词卡](submission/PPT/5分钟答辩提词卡.md) |

## 三分钟看懂

**难的不是「知道该吃什么」，是每天都要重算一遍**：今天想吃什么、目标允不允许、哪些不能碰、已经吃了多少、这周怎么样。菜谱 App 只解决其中一段，热量 App 要你手动搜半天，健身和吃饭分成两个 App。「好好吃饭」把这一串问题压成一次对话，并在后台用工具把答案落到记录上。

| 方向 | 用户说的话 | 智能体要做的事 |
|---|---|---|
| 爱吃 | 「今晚吃点什么」 | 按口味、忌口、手边食材给推荐并标热量蛋白；菜谱库空时直接给常见家常菜 |
| 健身 | 「增肌，今天吃什么、练什么」 | 每日热量与蛋白目标 → 按目标（增重/增肌/减肥/减脂/塑形/保持）排队菜与餐单 → 今天练什么、计时跟练、打卡 |
| 医疗健康 | 「血压高，今天注意什么」 | 按已确认的慢病标签给上限提示与每日小行动；不诊断、不开药 |

**为什么不是又一个菜谱 App**：决策（档案 → 目标 → 约束）、执行（推荐 → 做法 → 跟做）、记录（记餐 → 体重 → 周月报）在同一条链路里；过敏原、慢病上限、医疗红线由确定性代码兜底，不交给模型自由发挥。工具执行以当前登录用户身份进行，写入前先校验。

**技术骨架**：FastAPI + SQLModel + Alembic，原生 HTML/CSS/JS 无构建；云端模型走 OpenAI 兼容流式接口 + Function Calling（24 个白名单工具），常见问题走本地确定性快答，模型挂了仍能回答可确定的部分。

## 已验证

| 项 | 结果 |
|---|---|
| 全量回归 | pytest **893 passed / 12 skipped / 0 failed**；Node 前端测试 39 passed；ruff 通过 |
| 固定评测 | 推荐金标 18/18（top1 16/16）、蛋白优先级 6/6、营养内部一致性 52/52、蛋白来源 31/31 |
| 数据与规模 | SQLModel 26 张表，Alembic head `0018_chat_recommendations`，Function Calling 24 个工具 |
| 常用入口 | 高频非图片入口本地快答或本地先返回，上一轮线上实测 240–593 ms |

## 快速开始

```bash
python -m venv .venv                     # Windows: .venv\Scripts\python.exe
.venv/bin/pip install -r requirements.txt
cp .env.example .env                     # 必填 JWT_SECRET（≥32 字节）；接云端模型再填 LLM_API_KEY
.venv/bin/python run_local.py            # Windows: run_local.py 或双击 start_local.bat
```

打开 <http://127.0.0.1:8000/ui> 注册即可用；`/docs` 是接口文档，`/api/health` 是健康检查。没有模型 Key 时本地快答、记录、进度与已有菜谱的推荐仍可用。端口、迁移、PostgreSQL、Docker 与线上语音模型下载等细节见下文「本地运行」与 [submission/README.md](submission/README.md)。

## 边界（不做什么）

- 医疗只给通用饮食参考：不诊断、不处方、不调药、不解读检查指标；急症先就医。
- 不预置演示数据：新用户从空档案、空菜谱、空营养库开始，没有数据就如实说没有。
- 视觉模型推理与开放问题不承诺 1 秒；本地答不了的才交给云端模型。
- 未做真人用户研究、营养师/临床逐条审校与第三方合规审计，文档里不冒充「已通过」。

> 以下为按时间倒序的开发记录，包含每次改动的测试数字与踩坑，用于过程追溯。首次阅读或评阅可以跳过，直接看上面的提交物入口。

> **2026-12-24 更新**：已下架「我的冰箱」用户功能（左侧入口、`/ui/pantry` 页面、制定菜谱冰箱勾选、首页冰箱问法、临期食材卡片、识图加入冰箱、购物页冰箱链接及 Agent 三个冰箱工具）。菜谱生成/推荐改为直接写想吃的或手边的食材；旧 `/api/pantry` 与 `pantry_item` 表仅保留历史数据兼容，不再有界面入口。SDD 修订见 [docs/45](docs/45-健康饮食管家-SDD-v5.0-2026-12-23.md) 文首说明。

> **2026-12-27 功能融合**：页面从「入口列表」改成真正合并的工作区——`/ui/health`（今日总览 / 周报 / 购物清单）、`/ui/fitness`（今天练什么 / 健身档案）、`/ui/recipes`（制定菜谱 / 我的菜谱 / 我的收藏），旧地址带 `tab` 跳转；底层聊天工具从 37 个收敛到 23 个，删除 14 个旧工具名和兼容包装。详见 [docs/58](docs/58-功能融合-2026-12-27.md)。

> **2026-12-28 收尾加固**：部署副本热修已回灌仓库；三组工作区改为选中标签才加载对应脚本；已登录导航预取其他工作区，移动端共享导航补齐对话记录；补全回归与 13 路由无障碍审计；工作区配置集中登记并加契约测试。最终云端发布 `deploy=3a12b02b`，分享链接保持不变。详见 [docs/58](docs/58-功能融合-2026-12-27.md) 的「2026-12-28 收尾加固」。

> **2026-12-28 移除默认数据**：按用户确认，删除新用户默认参考画像、52 道内置菜谱与食物营养库种子；生产不再自动导入，原始样本移到测试夹具。线上数据库一次性清空全部用户、记录与默认数据（清理后首次注册 id=1），随后浏览器复验通过并删除验证账号。新用户现在从空档案、空菜谱、空营养库开始。详细记录见 [docs/59](docs/59-移除默认数据-2026-12-28.md)。最终发布 `deploy=1c5269e1`，分享链接不变。

> **2026-12-28 模式访问规则**：普通对话中不显示也不能查看健身档案与医疗病例；健身对话只开放健身档案，医疗健康对话只开放病例录入与医疗接口，「今天练什么」仍作为一般健康功能保留。前端入口、页面路由、API 与聊天工具都按当前方向校验，非健身/非医疗分别返回 403 或回到今天练什么。验证：全量 pytest **846 passed / 11 skipped**、本地空库浏览器 **47/47**、6 项 E2E 通过；线上发布 `deploy=0ccf685c`，分享链接不变。详见 [docs/60](docs/60-模式访问规则-2026-12-28.md)。

> **2026-12-28 本地快答与 1 秒响应**：对话改为“本地确定性快答优先 + 云端模型兜底”。常见饮食问答（问候、模式切换、档案/病例摘要、餐单、进度、营养、记餐、推荐等）走本地完整推理，不联网、不调用模型；本地答不了的开放问题继续交给云端，云端链路和兜底保留。全量 pytest **851 passed / 11 skipped**，浏览器真实发送 25–725ms 显示完整回答；线上 12 条常见消息 275–638ms，发布 `deploy=3b38cfc5`，分享链接不变。详见 [docs/61](docs/61-本地快答与一秒响应-2026-12-28.md)。

> **2026-12-28 其他非图片入口一秒响应**：首页建议先返回本地规则版、模型版后台刷新并写入缓存；制定菜谱默认本地生成完整可编辑草稿（不联网检索、不调用模型，冲突返回 400，营养估不出就写明未估算）；周餐单/日餐单的份量优化改为凸目标黄金分割，缓存推荐与候选排序，预算内搜索。实测本地 5 道不可达菜谱的周计划 0.485 秒并如实标 partial；线上首页建议 218ms、制定菜谱 245ms、聊天 305–764ms。保留边界：生图和识图仍走视觉模型，本地答不了的开放问题仍保留云端兜底。全量 pytest **860 passed / 11 skipped**；发布 `deploy=f5334a94`，分享链接不变。详见 [docs/62](docs/62-其他非图片入口一秒响应-2026-12-28.md)。

> **2026-12-28 推荐菜看做法按钮**：聊天推荐结果在回答文字后显示 `看做法 · 菜名` 按钮，点击进入对应菜谱做法页；按钮随 SSE final 下发并存入聊天历史，刷新、重进对话仍可用；兼容本地快答、云端工具推荐与图片推荐。`ChatMessage` 新增 `recommendations` 列，Alembic 迁移到 `0018_chat_recommendations`，旧 SQLite 库启动自动补列。全量 pytest **860 passed / 11 skipped**，线上推荐返回 3 个做法入口、历史原样返回、菜谱详情 200；发布 `deploy=f5334a94`，分享链接不变。详见 [docs/63](docs/63-推荐菜看做法按钮-2026-12-28.md)。

> **2026-12-28 期末提交物已定稿**：按课程评审细则整理四类提交物——Git 双远程与完整历史、一份最终 SDD（内含规格说明书、技术设计文档、任务清单）、源码/README/部署说明、汇报 PPT。统一入口见 [submission/README.md](submission/README.md)：[好好吃饭 期末 SDD](submission/SDD/好好吃饭-期末SDD-2026-12-29.md)、[5 分钟汇报 PPT v6（含 SDD/Git 实拍与有声视频）](submission/PPT/好好吃饭-5min-v6-2026-12-29.pptx)。

> **2026-12-29 HTTP 跨站 Origin 防护**：复测确认 WorkBuddy 分享网关会对任意 Origin 回显 `Access-Control-Allow-Origin` 与 `Allow-Credentials`。应用层新增统一同源校验：HTTP 请求的 Origin 必须匹配 Host，或由浏览器不可伪造的 `Sec-Fetch-Site: same-origin` 证明同源（兼容反代改写 Host）；跨站和同站子域在路由前返回 403，WebSocket 复用同一逻辑。线上用有效登录 Cookie 验证：跨站/同站子域 403、同源 200；真实 Chromium 同源请求正常。全量 pytest **864 passed / 11 skipped**，最终发布 `deploy=c607dc9f`。网关仍会回显 CORS 头并直接应答 OPTIONS，这是平台层残余；详见 [docs/64](docs/64-HTTP跨站Origin防护-2026-12-29.md)。

> **2026-12-29 在线语音识别兜底（已被服务器离线识别取代）**：线上 Linux 没有 Windows `System.Speech`，且 WorkBuddy 网关转发后的 WebSocket 握手 Cookie 鉴权不可用。该轮新增 `GET /api/voice/status` 并暂用浏览器 `SpeechRecognition`；后续实测浏览器厂商在线识别在当前网络返回 `network`，不能作为线上方案。最终改为服务器侧 sherpa-onnx 离线模型，见 [docs/66](docs/66-服务器离线语音识别-2026-12-29.md) 与下方 2026-12-29 服务器离线语音更新块。

> **2026-12-29 服务器离线语音识别（已上线 `deploy=71b70886`）**：Linux 线上新增 `sherpa-onnx` Paraformer 中文小模型（`model.int8.onnx` 约 82MB，纯离线；不入 Git，用 `scripts/download_asr_model.py` 获取）；Windows 仍优先 `System.Speech`。新增 `POST /api/voice/ask-audio`（WAV → 离线转写 → 同一语音问答，不写入聊天记录），sherpa 模式下聊天语音快问直接走 HTTP、不依赖 WebSocket Cookie；`GET /api/voice/status` 返回实际引擎。模型在启动时后台预热。真实 Chromium `MediaRecorder` + 假麦克风 WAV + 真实后端的本地与线上 E2E 均已验证聊天按住说话、语音快问、菜谱语音问答；线上临时账号删除 204。Windows System.Speech 旧链路 E2E 通过。详见 [docs/66](docs/66-服务器离线语音识别-2026-12-29.md)。

> **2026-12-29 图片与麦克风优化（已上线 `deploy=1e0b35c7`）**：参考 `D:\xuexi\ai` 下的非压缩课程示例后，新增服务器麦克风选择（优先真实输入、过滤虚拟/远程设备；见 `app/static/audio-input.js`）和 sherpa 识别前静音裁剪/响度归一化。图片方面：聊天、制定菜谱、拍照记餐、识图与录入页所有图片上传入口都显示选中预览；聊天中的图片回答改为 SSE 流式展示完整家常菜谱。线上真实 Chromium 上传菜图实测：用户消息显示 720px 缩略图，首段文字约 **2.06 秒**开始出现、完整回答约 **7.13 秒**（旧线上约 9.4 秒且只有识别结果），返回食材、特点、3 步做法、小技巧和追问；临时账号删除 204。当前全量 pytest **879 passed / 12 skipped**，Node 测试 42 passed；详见 [docs/67](docs/67-参考课程示例优化-2026-12-29.md)。

> **2026-12-29 合并识图模块（本地完成，待上传）**：识图与录入不再作为独立导航模块，并入「健康」工作区的「识图与录入」标签；旧地址 `/ui/tools` 保留 307 跳转到 `/ui/health?tab=tools`。左侧/顶部导航移除独立入口，功能、图片预览与接口不变。当前全量 pytest **880 passed / 12 skipped**，Node 42 passed；当前线上仍是 `1e0b35c7`，这次导航合并待上传。

> **2026-12-29 聊天图片多选（本地完成，待上传）**：聊天输入区的「发送图片」改为「图片选择（可多选）」，文件选择框加 `multiple`；多选后按顺序逐张识别并分别显示缩略图和菜谱回答，单张失败不阻断后续图片。本地浏览器实测两张图片分别显示并识别；全量 pytest **881 passed / 12 skipped**，Node 42 passed。线上仍是 `1e0b35c7`，与识图模块合并一起待上传。

> **2026-12-29 新对话输入区居中（本地完成，待上传）**：新对话空态且视口足够高时，输入区停在页面中部；用户发出第一条消息（输入或点击推荐问法）后，立刻回到底部。空间不足的矮屏/手机仍自动回退贴底，不遮挡推荐内容；新对话与初始首页统一空态，不再显示额外的「新的一页」空提示。本地 921×1471 浏览器实测输入区中心为 735px（视口中线），提问后 31ms 内贴底；原有 `chat_layout_smoke.py` 7 项通过。全量 pytest **882 passed / 12 skipped**，Node 42 passed；线上仍是 `1e0b35c7`，这项改动待上传。详见 [docs/68](docs/68-聊天空态输入区居中-2026-12-29.md)。

> **2026-12-29 导航文案与图标（本地完成，待上传）**：左侧导航和登录后共享导航中，「健康」改为「医疗健康」并换成医生图标；「健身」仍保留文字，图标换成肌肉手臂。聊天首页侧栏、各工作区共享导航与移动端导航同步更新，链接和访问规则不变。浏览器已验证桌面共享导航、聊天侧栏和 390px 移动端导航；全量 pytest **893 passed / 12 skipped**，Node 42 passed。线上仍是 `1e0b35c7`，本次改动待上传。详见 [docs/69](docs/69-导航文案与图标-2026-12-29.md)。

> **2026-12-29 期末提交版定稿（本地完成，待上传）**：按评审细则「四、提交物清单」收口。品牌统一为「好好吃饭」（界面、提示词、接口文档、交付说明不再出现旧英文名）；三个方向改名「爱吃 / 健身 / 医疗健康」；界面语言只保留简体中文（其余语言包文件保留但不加载）；新增第 24 个工具 `update_diet_profile`，推荐时主动问忌口并写回档案；首页推荐问法按三个方向各自一套并按日期轮换；菜谱库为空时直接给常见家常菜并过滤过敏原/忌口；未填完整档案时按普通成年人给建议，不再拦着先建档。全量 pytest **893 passed / 12 skipped / 0 failed**，Node 前端测试 **39 passed**，ruff 通过。最终 SDD v7.4：[好好吃饭 期末 SDD](submission/SDD/好好吃饭-期末SDD-2026-12-29.md)；汇报 PPT v6 含 [PPTX](submission/PPT/好好吃饭-5min-v6-2026-12-29.pptx)、[PDF](submission/PPT/好好吃饭-5min-v6-2026-12-29.pdf)、[有声视频](submission/PPT/好好吃饭-5min-v6-2026-12-29.mp4)；提交说明见 [submission/README.md](submission/README.md)。线上仍是 `deploy=1e0b35c7`，本轮改动待上传。

## 历史：SDD V1.0 全量功能补齐（已合入，数字为当时口径）

> 依据桌面《健康饮食管家智能体_软件设计说明书SDD.docx》V1.0 的需求清单逐项补齐；详细对照见 [docs/23-SDD-V1.0-全量功能补齐记录](docs/23-SDD-V1.0-全量功能补齐记录.md)。本节保留当时的工具数、迁移号与测试数，**不代表当前状态**（以文首「已验证」为准）。

- 新页面：`/ui/tools`（营养标签 OCR、食材新鲜度、短视频整餐识别、餐盘照片记一餐，均可保存 / 加入冰箱 / 修正）、`/ui/health-rules`（慢病标签、每日上限、红黑榜、进餐顺序、周度风险复盘）；聊天与共享侧栏已加入口。
- 新能力：慢病标签（2型糖尿病 / 高血压 / 痛风 / 高血脂）与上限校验、餐食风险提示与食材红黑榜；饮食记录字段扩展为三大营养素 + 纤维 / 钠 / GI / 嘌呤 / 添加糖等并支持 GET / PATCH 手动修正；月报与均衡度；训练日 / 休息日两套摄入标准、练后加餐与周度食谱；运动消耗记录与额度上调；同营养量级食材替换 / 整道菜替换；语音口述记餐、读早餐 / 下一道 / 重复一遍与近音确认。
- 数据：Alembic 新 head `0007_hardening`（`0006_sdd_full_coverage` + 加固迁移 0007 的嘌呤 mg、来源与组合索引）（`food_nutrition`、`exercise_log`、`user.chronic_tags / training_days_per_week`、`meal_log` 扩展列）。历史默认食物营养库 71 条（62 条匹配 USDA FDC，逐条来源清单；GI/嘌呤/添加糖仍为本地估算，见 docs/28）已于 2026-12-28 迁到 `test_support/fixtures/`，生产不再默认导入。
- 工具：23 个 Function Calling 工具（`TOOLS` 单一来源）；健康记录、营养、联网、健身建议、慢病规则、长期记忆各用合并入口 `get_health_report`、`lookup_nutrition`、`web_lookup`、`get_fitness_advice`、`health_rules`、`manage_memory`；旧工具名已从注册表删除。
- 测试：核心与新增用例见 `tests/test_sdd_core.py`、`test_sdd_vision.py`、`test_sdd_recipes_voice.py`、`test_sdd_ui.py`、`test_top_standard_fixes.py`、`test_remediation_coverage.py`、`test_redis_ws_state.py`、`test_sqlite_user_rebuild.py`、`test_diabetes_gl_policy.py`；2026-12-22 覆盖余量补测后全量 pytest（系统 Python 3.14 + coverage，启用本机真实 PostgreSQL 16 / Redis）为 **720 passed / 2 skipped**；覆盖率 **语句 93.79% / 分支 88.38% / 92.41%**；ruff / mypy（73 files）/ node --check / ESLint 9（`npm run lint:js`）通过；20 个 locale JSON 与 EN/ES 均为 506 键（23 语种完整文案，机器翻译待人工审校，见 docs/29）；P1 本机整改：餐单最慢单日 49s→1.3s、周计划 48.7s→9.6s（A/B）；语义新字段、i18n 按语言懒加载（引导器 876 B）、food evidence_level、FDC 脚本入库见 docs/30；第三轮六维本机提升（周计划缓存 cold 1.95s/warm 0.002s、JS locales 单测、helper 分支测试、RTL 冒烟、pip-audit Pillow CVE 记录）见 docs/31；覆盖余量补测（新增 tests/test_branch_buffer.py 63 条、tests/js/i18n-dom.test.mjs 11 条；JS 覆盖率 line 100.00% / branch 91.85% / functions 100.00%，CI 门槛升为语句 93 / 分支 87）见 docs/31 §9；四项残余专项（有界 mutation 完整基线 49.53%、Redis 跨进程周计划缓存、SLO 受控基线、AI 定价生产护栏、Pillow CVE 可达性缓解、Trivy OS 扫描先发现 43 CVE，后改用 digest 固定的 Alpine 基础镜像重建，同口径复扫 0 HIGH/CRITICAL 且容器内全量 pytest 711 passed/13 skipped；用户同意公开 GitHub 仓后，GHCR + GitHub OIDC keyless 发布 workflow 实跑成功（run 51030664237），为 ghcr.io/tsbl-87/fridge-chef@sha256:6903f586… 签名并经本地 cosign 独立验签通过，详见 docs/34）见 docs/32；无障碍审计 13 路由 340/340 Tab、0 issue；Docker 镜像 `fridgechef:local` 本地构建并容器自检通过（docs/29）；全量隔离 E2E 见 docs/27。
- 供应链：`pip-audit -r requirements.lock --strict --ignore-vuln CVE-2026-137940` 仅余 1 条已记录豁免（Pillow 13.0.0 的 CVE-2026-137940，上游暂无修复版；可达性缓解与退出条件见 `docs/35-CI两处红修复与Pillow审计豁免-2026-12-22.md`）；CycloneDX SBOM 在 `docs/sbom/requirements.cdx.json`；CI 的 supply-chain 阻断审计（除该豁免）与秘密扫描；提供 `Dockerfile`、`.dockerignore`、`docker-compose.yml`（非 root，数据卷，关闭 uvicorn access log）。

> 2026-12-20 行业顶尖复评（5.2/10）后的 P0/P1 整改与真实测试数字见 [docs/24-行业顶尖复评整改记录](docs/24-行业顶尖复评整改记录-2026-12-20.md)。该轮修复了过敏原/医疗红线、糖尿病/高血压/健身餐单约束、PostgreSQL stamp、删号令牌复用、上传边界、EXIF/同意、查询放大、语音单位、工具校验与前端 UX/a11y；外部用户/临床/第三方审计仍明确列为未完成。

> 独立复评 7.0/10 后的第三轮工程冲刺见 [docs/25-9.5分冲刺整改记录](docs/25-9.5分冲刺整改记录-2026-12-20.md)：红线组合模式与后置输出守卫、过敏原同义词本体（拦截隐藏配料保存）、一般膳食参考告警、撤下未校准 ±20%、食物来源版本与 WS query-token 同源校验。**“九维≥9.5”仍未达成，外部真实用户/营养师/临床/第三方审计与部分餐单策略缺口如实保留。**

## SDD（期末提交版 2026-12-29）

| 文档 | 内容 |
|---|---|
| [好好吃饭 期末 SDD（单一文档）](submission/SDD/好好吃饭-期末SDD-2026-12-29.md) | 第一部分规格（FR-01～FR-16、用户故事/验收）；第二部分技术设计（架构、26 表、接口、24 工具、语音/视觉、安全部署）；第三部分任务清单（F01–F22、提交追溯、测试矩阵、边界） |
| [期末提交说明](submission/README.md) | 四类提交物索引、双远端链接、本地/线上部署运行、验证命令、2 分钟演示与提词 |

> 历史记录：`docs/01-03`（v4.0）与 `docs/45`（2026-12-27 阶段性 SDD）保留用于过程追溯，其中旧工具数量/迁移号/测试数不代表最终状态。课程评阅、现场答辩和提交请以 `submission/SDD/` 的 v7.4 单一 SDD 与 `submission/PPT/` 的 v6 为准。

## 技术栈

- 后端：Python 3.11+ · FastAPI · Uvicorn · Pydantic v2
- 数据：SQLModel · SQLite
- 大模型：OpenAI 兼容接口（对话 + 多模态视觉），流式 SSE
- 智能体：Function Calling（24 个工具，含营养库 / 公共营养数据库查询、联网搜索 / 读网页、慢病规则、周 / 月统计、餐单与运动消耗、忌口档案写入；以 `app/services/tools.py` 的 TOOLS 为准）
- 语音：浏览器 MediaRecorder 录音 → 服务器离线转写（Windows 用 System.Speech，Linux 用 sherpa-onnx Paraformer 中文小模型）；服务端没有引擎时才回退浏览器识别；speechSynthesis（TTS 朗读，优先本地语音）
- 前端：原生 HTML / CSS / JS（无构建）

## 评分点对齐（速查）

- **智能体（Function Calling）**：云端模型通过 24 个白名单工具查询档案/菜谱、推荐、制定菜谱、记餐、运动、提醒、购物与记忆；有参数校验、用户隔离、多轮循环与失败兜底。
- **语音输入 + 朗读**：浏览器录音 → `/api/voice/transcribe`（或 Windows 语音快问的 `/ws/voice`）→ 服务器离线转写 → 同一 Agent → 回答 → 浏览器 `speechSynthesis` 朗读。Linux 线上使用 sherpa-onnx Paraformer 小模型，语音快问走 `POST /api/voice/ask-audio`，不依赖 WebSocket 握手 Cookie 或浏览器厂商在线语音服务。
- **视觉应用**：菜品/食材识图、营养标签 OCR、新鲜度、短视频抽帧、照片记餐、病例照片识别；识别结果作为可核对草稿，确认后写业务。
- **FastAPI / 数据库**：REST + SSE + WebSocket，Pydantic 校验，SQLModel 26 表，Alembic 到 `0018_chat_recommendations`，支持导出/删号与用户隔离。
- **技术综合度**：JWT/Cookie + CSRF、联网搜索/抓取、定时提醒扫描、WebSocket 语音、本地字词检索/菜谱 RAG（**不冒充向量数据库或 MCP**）、可观测与 token 预算。
- **个性化闭环**：BMR/TDEE 目标、过敏/忌口/慢病硬约束、蛋白证据排序、健身 20 动作/6 套课表、医疗每日小行动；训练/休息日餐单与周报。
- **1 秒体验**：常见聊天、首页建议、制定菜谱、日/周餐单走本地快路径；视觉推理和本地无法完整回答的云端开放问题不纳入 1 秒硬指标。
- **期末提交**：一份 SDD（内含规格/设计/任务清单）+ PPT v6 见 [submission/README.md](submission/README.md)；小组协作完成。

## 开发记录（按时间倒序，可跳过）

- ✅ **2026-12-20 真实模型验收通过（豆包）**：本地 `.env` 的文本/视觉模型已切到火山方舟 `doubao-seed-2-1-pro-260915`（Key 不入库），并开启只消耗免费额度的安心体验模式；`scripts/live_ai_acceptance.py` 三项全 PASS：聊天真实用了 `get_pantry` + `recommend_recipes`；菜谱生成通过 `RecipeDraft`；识图把测试图识别为「番茄炒蛋」并给出 3 条推荐。结果见 `evaluation/results/live-ai.json`。
- ✅ **首页建议适配豆包**：对豆包短文案任务使用 `reasoning_effort=low`，超时从 20 秒调到 60 秒；实测约 15 秒返回 AI 生成的问法与播报，不再因旧 20 秒超时回退规则版。全量 pytest 469 passed / 2 skipped，E2E 31/31。
- ✅ 2026-12-19 安全/性能加固：JWT 密钥缺省/示例值拒绝启动 + 可撤销 token + 登录登出；登录/注册/聊天/生成/识图/联网/语音滑动窗口限流；CSP 与安全响应头、X-Request-ID 访问日志；SQLite `foreign_keys=ON` + WAL + busy_timeout；AI 工具线程池执行避免阻塞事件循环；菜谱列表 `limit/offset` 分页；数据导出/删号与设置页入口；依赖锁定、ruff、coverage 综合 85% 与语句/分支双门槛（语句≥85%、分支≥75%）。
- ✅ 2026-12-20（全站 UI/UX 整改第一轮 / T-194）：所有登录后子页统一为与聊天首页同构的左侧栏（新对话、健康总览、减脂怎么办、我的收藏、设置）；菜谱工作台把「现在做」里三按钮与「听步骤」合并为同一组步骤控制（开始朗读/暂停/上一步/下一步）；制定菜谱页头新增可见「生成菜谱」并修正空状态；健康总览把长句拆成 4 张指标卡；周报写清分母与日均口径并加图注；冰箱添加标题/按钮改名、日期改显式 YYYY-MM-DD 文本框。全站 12 页截图重拍；无障碍 272/272。后续按试用反馈删除「更多工具」入口，a11y 185/185。再修正：左侧栏每个入口都是功能页链接（健康总览、周报、我的冰箱、购物清单、健身档案、制定菜谱、我的菜谱、菜谱步骤朗读、我的收藏、设置），不再把聊天建议词当导航；a11y 249/249。
- ✅ 2026-12-20（T-79 录屏备份收口）：新增可复现的 `e2e/demo_recording_smoke.py`，Playwright 录下 `/ui` → 菜谱 → 健康总览 → 冰箱 → 设置 → 返回首页的 33.7 秒 1280×800 静音演示（`docs/demo/fridgechef-walkthrough.webm`），并留一张菜谱页截图；加入 run_e2e 第 31 项，全量 E2E 31/31。
- ✅ 2026-12-20（T-29 收口：真实本地语音 WS 端到端）：`e2e/voice_ws_real_smoke.py` 用 Windows 本机语音引擎转写 `tests/fixtures/voice_zh.wav` 为「今天吃什么」，经真实 `/ws/voice` 音频帧返回 transcript + recipe reply，无 stub；全量 E2E 30/30。
- ✅ 2026-12-20（本地菜谱问答检索金标 / T-191）：`evaluation/retrieval_eval.py` 对 52 道内置菜谱 × 4 种问法检查 top1（208/208 命中），并验证 20 条无关/英文虚构查询全部拒答；结果 `evaluation/results/retrieval.json`，新增回归测试。不代表真实语音识别、LLM 生成或视觉质量。
- ✅ 2026-12-20（文档一致性门禁 / T-190）：新增 `tests/test_docs_consistency.py`（3 条）：任务清单状态/总数与 README 收口一致；README 与 docs/19 的最新验证数字、docs/21 与验收记录基线一致；`evaluation/README.md` 指向当前 prompt（v3）且 hash 与 latest 一致。并修正评测 README 里仍写 system.v1 的旧口径。
- ✅ 2026-12-20（步骤图字段与展示 / T-189）：`Recipe`/`RecipeDraft` 新增可选 `step_images`（与 steps 按下标对应，`/static/` 或 https 链接）；迁移 0005 与旧 SQLite 自动补列；菜谱页每步有图时显示带 alt 的 `<figure>`，缺图步骤保持纯文本。未绘制/内置步骤插图。
- ✅ 2026-12-20（WebSocket 语音前端 / T-188）：`/ws/voice` 增加 Cookie+Origin 鉴权（兼容 token 参数）；聊天页新增「语音快问」按住说按钮，走真实 `/ws/voice` 音频路径，收到 transcript/reply 后在页面显示并朗读；WAV 前导 RIFF 已由 E2E 验证。新 `voice_ws_ui_smoke.py`，全量 E2E 28/28；a11y 164/164。
- ✅ 2026-12-20（AI token 预算原子预留 / T-187）：新增 `ai_quota_reservation` + `ai_quota_lock` 表与迁移 0004；检查预算与写预留放在同一串行事务（每用户锁行，SQLite 写锁/PG 行锁）；`ai_quota_guard` 包住 chat 流 / 生成 / 识图 / 拍照估算 / 菜谱工具并在 finally 释放，崩溃时按 TTL 过期；新增并发测试。460 passed、覆盖率 93.12/83.66/90.93、E2E 27/27。
- ✅ 2026-12-20（安全默认值 / T-186）：默认 JWT 有效期 1440→60 分钟；新增 `APP_ENV=production` 启动校验（必须 `AUTH_COOKIE_SECURE=1`、TTL≤60、真实 `TRUSTED_HOSTS`，拒绝 localhost/*）；新增 `TrustedHostMiddleware`（默认 127.0.0.1/localhost/testserver）；`.env.example` 同步。456 passed、93.30/83.95/91.13、E2E 27/27。
- ✅ 2026-12-20（健康总览提醒入口 / T-185）：健康总览页新增「该看看冰箱了」卡：显示到点提醒和快过期食材（≤2天），到点提醒可点「知道了」标记已读；调用现有 `/api/reminders`，无数据时隐藏、失败显示错误。新增 `reminders_ui_smoke.py`，全量 E2E 27/27。453 passed、覆盖率 93.29/83.88/91.10。
- ✅ 2026-12-20（公开营养数据库查询 / T-184）：按用户「把上网查找改为接入大数据查找」，新增 `app/services/food_data.py` 接 USDA FoodData Central（每100g 能量/蛋白/碳水/脂肪 + fdc_id 来源）；新 `search_food_data` 工具 + `GET /api/food-data/search`；营养/成分问题优先走营养库，查询失败或无结果才用 `web_search` 兜底；新增 prompt `system.v3` 与评测 hash；无 Key 时回退（DEMO_KEY 低配额，正式使用请配 `USDA_FDC_API_KEY`）。453 passed、93.29% / 83.88% / 91.10%、E2E 26/26。
- ✅ 2026-12-19（桌面版厨房工作台 / T-183）：按用户「先做电脑版」，1280 宽以上菜谱页改为 1180 宽双栏：左用料/步骤，右「现在做」当前步卡 + 朗读这一步/上一步/下一步 + 听步骤 + 语音问答；TTS/下拉/问答同一当前步。E2E 断言 1280 右栏在步骤右侧、到第3步同步显示 3/3；375 仍单栏不溢出。a11y 163/163。截图 `ui-kitchen-mode.png` 重拍。
- ✅ 2026-12-19（复评整改第一批 / T-182）：修旧 SQLite 0001/0002/无版本库启动时漏补 `tdee_confidence` 的升级故障并加三组回归；TTS 自动推进时同步 `cookingStep`，语音提问按当前步发 `step_index`；助手回答加「有帮助 / 没帮助」反馈入口（SSE final 带 message_id），新增 `feedback_ui_smoke.py`；CI 加 PostgreSQL/Redis 服务并用 lock；文档旧数字校准。448 passed、语句 93.50% / 分支 84.58% / 综合 91.44%、E2E 26/26。
- ✅ 2026-12-19（厨房场景语音问答 / T-181）：菜谱页「做菜时，卡住就问」加大号「点一下，说问题」；再点结束→WAV 转写→填入问题并问当前步骤→回答自动朗读。步骤选择/输入/计时/朗读按钮放大到 52–60px；用料改 44px 可勾选清单（勾上划掉）。新增 `kitchen_voice_smoke.py`，E2E 25/25；445 passed。无步骤图数据字段，未伪造步骤图片。
- ✅ 2026-12-19（纯键盘主流程 / T-180）：新增 `keyboard_flow_smoke.py`，不注入 token、不用 `page.click`，从登录页 Tab 填账号密码登录 → Tab 到「健身」按 Enter → 在聊天框输入「减脂，主目标减脂」按 Enter → 健身 tab 高亮。E2E 24/24；445 passed。
- ✅ 2026-12-19（结构与键盘流程补验 / T-179）：11 页标题层级不跳级、id 唯一、aria 引用存在全过；方向切换 E2E 用 Enter/Space 键盘激活通过；E2E 23/23；445 passed。
- ✅ 2026-12-19（键盘焦点审计 / T-178）：11 页（details 展开）157 个可见控件全部 Tab 可达、焦点描边全过；修 pantry 日期输入内部子字段无焦点环（`:focus-within` 3px 绿边）；T-75 仍 ◐；E2E 23/23；445 passed。
- ✅ 2026-12-19（无障碍自动审计扩围 / T-177）：11 路由补可见文本对比度（WCAG AA，纯色背景自动）、200% 文字缩放、320px 重排；全 0 issue，passed=true；脚本 16s；E2E 23/23；T-75 仍 ◐（屏幕阅读器/完整键盘/三态未做）。
- ✅ 2026-12-19（进度页体重卡跨整行 / T-176）：`.weight-entry-card` 跨整行，体重输入和记录按钮同一行、按钮靠右，不再左侧孤零零一块；375 无溢出；E2E 23/23；445 passed。
- ✅ 2026-12-19（收藏分组工具条压缩 / T-175）：按用户截图把「收藏分组 + 新建分组」卡片从约 260px 压到 136px（padding 14×18，标题 1.2rem，新建分组标签与输入同行，分组间距收紧）；手机 198px 无溢出；E2E 加高度断言，23/23；445 passed。
- ✅ 2026-12-19（页面复审第二轮 / T-174）：档案页过敏原与忌口并排，口味偏好横跨整行（7 个 chip 5+2）；做菜历史链接改为主题绿（原为浏览器默认蓝）；重截档案与收藏页；E2E 23/23，445 passed。
- ✅ 2026-12-19（页面复审四处修补 / T-173）：档案页口味多选改 44px chip（不再被 `.field input` 撑成大方框）；拍照记餐/菜图上传改中文「选择照片 / 选择菜图」按钮+文件名；总览拍照卡标题缩短；菜谱详情 4 个操作控件合一行。E2E 加几何/文件名断言；重截 docs/screenshots/ui-polish-*.png；**E2E 23/23**，445 passed。
- ✅ 2026-12-19（首页三方向切换 / T-172，按用户反馈）：把首页「对话 / 计划」替换为 **健身 / 普通 / 医疗健康**；读 `/api/profile` 高亮当前 direction；点击走现有聊天规则真实切换（健身先选目标、普通/医疗直接切）；新 e2e direction_switch_smoke → **E2E 23/23**；445 passed；93.49% / 84.45% / 91.40%。
- ✅ 2026-12-19（WebSocket 语音后端 / T-171）：`/ws/voice?token=` 鉴权（撤销/token_version）；ping、text、audio(WAV base64) → transcript + `answer_recipe_question` reply + sources；`tests/test_ws_voice.py` 2 → **445 passed**；语句 93.49% / 分支 84.45% / 综合 91.40%；mypy 63 files；T-29 转 ◐（缺前端录音/朗读与真实语音引擎 e2e）。
- ✅ 2026-12-19（演示样例资产 / T-170）：`docs/demo/sample-meal.png` 合成餐盘图 + `sample-voice.wav` 1 秒 440Hz 样例 + README；`scripts/make_demo_assets.py` + `tests/test_demo_assets.py` → **443 passed**；T-32 ☑（合成样例，只演示格式）。
- ✅ 2026-12-19（周报体重折线 / T-169）：`weekly_report` 的 `weight.series` + report 页 SVG 折线（点/数值/日期/无障碍 desc，≥2 条记录才显示）；weekly_report_smoke 加 70→69.4 kg 断言并过 → **E2E 22/22**；442 passed；语句 93.62% / 分支 84.62% / 综合 91.54%；T-71 ☑。
- ✅ 2026-12-19（交付包与 5 分钟 PPT / T-168）：`docs/21-交付包与答辩.md`（安装运行、时间表、20 Q&A、录屏清单）、`docs/PPT提纲.md`、`docs/FridgeChef-5min.pptx`（10 页 16:9，PowerPoint 打开验证 10 页）；T-34/T-79 转 ◐（**录屏没做**）。442 passed 不变。
- ✅ 2026-12-19（菜谱检索问答 / T-167）：`recipe_rag.py` 字词二元组 TF-IDF 余弦检索 + `/api/recipe-rag/ask`（引用菜谱步骤、sources 带 url、无命中明说、只看内置+自己的）；tests 2 → **442 passed**；语句 93.62% / 分支 84.62% / 综合 91.54%；mypy 62 files。T-28 ☑（规则版非语义 embedding）。
- ✅ 2026-12-19（一键演示脚本 / T-166）：`scripts/demo.py`（TestClient + 临时 SQLite + 内置菜谱）7 步跑通健康检查→注册→冰箱→推荐→菜谱→记一餐→进度/周报/做菜历史；`tests/test_demo_script.py` 子进程回归 → **440 passed**。T-32 转 ◐（样例图片/录音未做）。
- ✅ 2026-12-19（菜图识别→填食材 / T-165）：制定菜谱页加菜图上传区；`create-recipe-image.js` 调 `/api/recipes/recognize`，把主要食材填进可编辑的食材框；非菜图提示且不清用户输入。e2e recipe_image_fill_smoke route mock → **E2E 22/22**；T-55/T-56 ☑；439 passed；93.56% / 84.51% / 92.61%。
- ✅ 2026-12-19（口味多选 + 推荐卡片 + 解馋 / T-164）：档案页 7 个口味多选 checkbox 回填/保存；推荐卡片加星级·风味·热量行；解馋 checkbox 带 `craving:true` 显示今日剩余 kcal；e2e taste_recommend_smoke → **E2E 21/21**；439 passed；语句 93.56% / 分支 84.51% / 综合 92.61%。
- ✅ 2026-12-19（做菜历史 / T-163）：`POST/GET /api/cook-history`；菜谱页「我做过这道菜」按钮；favorites 页「最近做过的菜」列表；tests 1 + e2e cook_history_smoke → **E2E 20/20**；439 passed；语句 93.56% / 分支 84.51% / 综合 92.61%；mypy 60 files。
- ✅ 2026-12-19（购物清单 / T-162）：`/api/shopping` 增删改查/勾选 + `from-recipe` 一键加缺料（去重、跳过冰箱已有）；`/ui/shopping` 待买/已买计数、手动添加、勾选完成、删除；菜谱页「缺的食材加入购物清单」按钮 + chat「更多工具」入口；tests 2 + e2e shopping_smoke → **E2E 19/19**，无障碍 11 页；438 passed；语句 93.52% / 分支 84.52% / 综合 91.44%；mypy 59 files。
- ✅ 2026-12-19（我的冰箱页 / T-161）：`/ui/pantry`（pantry.html + pantry.js）列表/手动添加/改数量·单位·到期日/删除/过期徽标/加载-空-错误态；chat「更多工具」入口；E2E `pantry_smoke` 增改删 → **E2E 18/18**，无障碍 10 页；436 passed；语句 93.46% / 分支 84.40% / 综合 91.37%。
- 📌 2026-12-19（阶段收口；数字于 2026-12-22 更新）：T-142 ~ T-160 的证据索引与边界声明见 `docs/19-差距收口清单-2026-12-19.md`、`docs/20-2026-12-19-补验与自评.md`；最终验证 745 passed / 语句 93.82% / 分支 88.16% / 综合 92.39% / E2E 31/31 / mypy 73 files 0 errors。真实用户验证、第三方审计、真正多机等外部验证仍未做，旧待办没冒充完成。发布 tag：`v1.0`（首轮收口）/ `v1.1`（T-171 后）；任务清单 53/62 完成、4 ◐、5 ☐。
- ✅ 2026-12-19（菜谱星级评分前端 / T-159）：recipe.html 加 5 星按钮/均值/人数/状态（aria-label、aria-pressed）；`recipe-rating.js` 调 `/rate` upsert；E2E `recipe_rating_smoke`（5→4 星、人数不变、无登录提示不写）→ **E2E 17/17**；顺手修掉 auth_refresh_smoke 的 logout 等待竞态。
- ✅ 2026-12-19（回答质量反馈 / T-158）：`POST /api/feedback`（helpful + 可选自己的 message_id）→ AuditEvent `feedback.helpful/unhelpful` + 进程内指标/Prometheus `fridgechef_feedback_total`；`GET /api/feedback/summary` 本人计数 → **436 passed**；语句 93.48% / 分支 84.40% / 综合 91.38%；mypy 58 files。
- ✅ 2026-12-19（拍照记餐前端 / T-157）：progress 页加拍照记餐入口与估算草稿卡（`photo-meal.js`）→ 上传/估算/置信度/免责声明/餐别与份数/确认入账/非食物固定提示；E2E `photo_meal_smoke` route mock 覆盖 0.5 份→260 kcal/11g `source=photo` → **E2E 16/16**；pytest 434 passed；语句 93.42% / 分支 84.35% / 综合 91.31%。
- ✅ 2026-12-19（周报前端页 / T-156）：新增 `/ui/report`（report.html + report.js）：最近 7 天指标卡（记录天数/日均热量/日均蛋白/体重变化）、每日摄入表、最常吃、建议、记录<3 天提示、加载/错误/重试；progress 导航加入口。E2E 新增 `weekly_report_smoke`，无障碍审计扩到 9 页 → **E2E 15/15**；pytest 434 passed；语句 93.42% / 分支 84.35% / 综合 91.31%。
- ✅ 2026-12-19（合规自评 + 秘密扫描 / T-155）：`docs/18` 安全合规与密钥管理自评（数据分类、PIPL 口径、密钥 Runbook、缺口）；`scripts/secrets_check.py` 扫描 263 文件 0 finding（脱敏输出、有命中 exit 1）；tests 3 → **434 passed**；语句 93.44% / 分支 84.35% / 综合 91.33%。
- ✅ 2026-12-19（分支覆盖 / T-154）：+83 条测试（7 个新分支测试文件 + fitness/fitness_advice 补充），**431 passed**；语句 93.44% / 分支 84.35% / 综合 91.33%；CI 分支门槛抬到 80。
- ✅ 2026-12-19（JS 单测 / T-153）：`tests/js/auth-session.test.mjs` 用 Node 内置 `node --test` + vm 桩覆盖 auth-session.js 的 CSRF 头、旧 Bearer、401 单飞刷新重试、auth 端点跳过、readCookie → **5 pass**；CI 加 `node --test tests/js/*.test.mjs`；其余 11 个 JS 文件仍仅 node --check。
- ✅ 2026-12-19（无障碍/375px 自动审计 / T-152）：新增 Playwright `e2e/accessibility_smoke.py`，检查 8 个页面 lang/title/main/h1/控件可访问名/表单 label/img alt/pageerror + 375×812 无横向溢出 → `evaluation/results/accessibility-audit.json` 全过；E2E **14/14**。未查对比度/200% 缩放/全键盘/屏幕阅读器（T-75 仍为 ◐）。
- ✅ 2026-12-19（Agent 菜谱工具 / T-151）：`generate_recipe`（草稿不写库）/ `save_custom_recipe` / `list_my_recipes` 接入工具层；system prompt 升到 `system.v2.md` 并写清「生成→展示确认→保存→我的菜谱」流程；prompt hash 重跑 → **348 passed**；语句 91.14% / 分支 76.75% / 综合 87.80%。
- ✅ 2026-12-19（mypy 全量 / T-150）：`[tool.mypy] files = ["app"]`，清零 114 个历史类型错误 → **Success: no issues found in 57 source files**；测试 345 passed；语句 91.18% / 分支 76.88% / 综合 87.85%；ruff 0。
- ✅ 2026-12-19（Prompt 版本化 / T-149）：`app/prompts/system.md` → `system.v1.md`；新增 `app/services/prompt_registry.py`（`system.v1` + sha256）；`evaluation/run_eval.py` 结果写入 `prompt` 元数据，`test_evaluation` 要求与 `latest.json` 完全一致（改 prompt 不跑评测会失败）→ **345 passed**；语句 91.20% / 分支 76.91% / 综合 87.87%。
- ✅ 2026-12-19（拍照记餐 / T-148）：`POST /api/fitness/meals/estimate`（multipart 图片 ≤10MB，AI 估算草稿，不写库，`AI 估算 ±20%` 免责声明，非食物固定提示）；`POST /api/fitness/meals` 接受 `estimated` 草稿 → `source="photo"`、份量缩放入账；依赖新增 `python-multipart` → **343 passed**；语句 91.19% / 分支 76.91% / 综合 87.86%。
- ✅ 2026-12-19（临期提醒 / T-147）：`GET /api/reminders`（reminders / due / expiring≤2天 / generated_at）、`POST /api/reminders`、`POST /api/reminders/{id}/done`；`app/services/scheduler.py` 的 `mark_due_reminders` 幂等标记到点提醒，main 新增 `reminder_scan_interval_seconds=60` 后台扫描（启动也扫一次）→ **338 passed**；语句 91.28% / 分支 77.10% / 综合 87.97%。
- ✅ 2026-12-19（自适应 TDEE / T-146）：`app/services/adaptive_tdee.py` 用最近 14 天体重趋势 + 平均摄入反推 TDEE（需 ≥10 天饮食记录、体重跨度 ≥14 天），夹在公式 TDEE ±20%，`confidence` 分级，7 天冷却；`calculate_targets` 增加 `formula_tdee/tdee_source/confidence` 并优先用了自适应目标；迁移 `0003_adaptive_tdee`（`user.tdee_confidence`，head=0003）→ **334 passed**；语句 91.28% / 分支 77.18% / 综合 87.98%。
- ✅ 2026-12-19（周报 + 菜谱评分 / T-145）：`GET /api/fitness/report/weekly?date=` 返回最近 7 天日均热量/蛋白、体重变化、记录天数、top_dish 与建议（<3 天提示数据不足）；`POST /api/recipes/{id}/rate` 支持同用户重复打分覆盖，回写 `rating_avg/count` → **331 passed**；语句 91.27% / 分支 77.08% / 综合 87.92%。
- ✅ 2026-12-19（备份恢复演练 + SLO 手册 / T-144）：`app/services/backup.py` 的 `backup_sqlite` 用 SQLite 在线 backup API（WAL 一致 → `.tmp` → integrity_check → 原子替换）、`restore_sqlite` 拒绝覆盖；`scripts/backup_restore_check.py` 删除源库后从备份恢复并原账号登录 200，7 checks 全过；`docs/17-运行手册-备份恢复与SLO.md` 含恢复 runbook、SLO 建议目标、告警处置、事故模板 → **325 passed**；语句 91.15% / 分支 76.90% / 综合 87.79%。
- ✅ 2026-12-19（安全审计追踪 / T-143）：新增 `audit_event` 表（第 16 张）+ 迁移 `0002_audit_event`；`record_audit` 记录 register/login 成功·失败/refresh/logout/logout_all/username_changed/privacy.export/privacy.account_deleted（带 request_id/client_ip，不存密码/token）；`GET /api/me/audit-log?limit=50` 可查自己的最近事件；导出含 `audit_events`；删号清本人审计后留匿名删除事件 → **322 passed**；语句 91.12% / 分支 76.91% / 综合 87.75%；E2E 13/13。
- ✅ 2026-12-19（SSRF DNS rebinding 钉 IP / T-142）：共享 web client 的连接层用 `_PinnedNetworkBackend`，`fetch_webpage` 每跳校验 URL 后把已校验公网 IP 钉进线程本地映射，`connect_tcp` 直接连该 IP（origin/SNI/Host 仍原 host，不再二次 DNS 解析）；3 条新测试（含本地 HTTP 服务器 host=example.com → 127.0.0.1 pin 集成） → **318 passed**；语句 91.03% / 分支 76.91% / 综合 87.67%；ruff/mypy 0。注入的自定义 httpx client 不在 pin 范围。
- ✅ 2026-12-19（质量门禁 v2 / T-141）：**ruff 从 4 类语法扩到 E/F/I/UP/B（自动修 127 条 + B905 `zip(strict=True)`）；mypy 起步门禁（`app/config.py` + metrics/logging_setup/tracing 4 模块，0 issue）；CI 加 mypy + `node --check`，覆盖率门槛提到语句 90 / 分支 76.5** — 315 passed；语句 92.61% / 分支 76.93% / 综合 87.64%；ruff 0；mypy 0（4 files）；12 个 static JS `node --check` 通过。类型门禁只覆盖 4 模块，其余 19 个文件 110 条历史类型错误未纳入。
- ✅ 2026-12-19（三收尾 / T-136~T-140）：**Tempo 持久 trace + tail sampling、Grafana 告警看板 + 截图、Alertmanager HA + 邮件/钉钉格式转发、Redis Cluster 故障转移/重分片、容器化多节点压测** — Collector 换 contrib，tail_sampling 50% + 错误/慢请求全留 → Tempo（`/api/traces/<X-Trace-ID>` 可查）；新 `fridgechef-alerts` 看板 + 2 张 Playwright 截图（`docs/screenshots/grafana/`）；Alertmanager 双实例 peers=2、两边都收到告警，SMTP 邮件（自建 mail-sink）主题 `[FridgeChef] FIRING: …` 与钉钉 markdown（本地 mock）都投递成功；Redis Cluster 3 master+3 replica：replica 0.53s 升主、reshard 1000 slots 后限流仍可用（8/8）；4 个容器节点 12s 压测 3278 请求 0 错误 271.6rps（**同宿主，非真正多机**）。stack-check **17/17**。315 passed（app 代码未改）。
- ✅ 2026-12-19（边界清单再续 / T-130~T-135）：**多 worker 验收 + worker_id 标签、OTel Collector + 采样、Grafana 看板、Alertmanager webhook 实际投递、按模型定价、Redis Cluster** — 3 worker × 16 客户端 15s 共 4710 请求 0 错误 313.1rps、跨 worker 限流共享（5×401+10×429）、修 SQLite 多 worker init_db `database is locked`（文件锁）、Prometheus 全样本带 `worker_id`（告警改 sum/max）；OTel Collector 0.167.0 接收 37 spans，`OTEL_SAMPLE_RATIO`；Grafana 13.4.0 看板 12 panel；alert-sink 收到 firing→resolved 两次 webhook；`AI_MODEL_PRICES_JSON` 按模型单价；`REDIS_CLUSTER=1` 3 master Redis Cluster。**315 passed**；语句 90.99% / 分支 76.93% / 综合 87.64%；E2E 13/13。
- ✅ 2026-12-19（边界清单续 / T-125~T-129）：**Redis 共享限流、token 粗估计价、OpenTelemetry 追踪、真实并发 + 120s 长时压测、Prometheus+Alertmanager 本地部署** — `RATE_LIMIT_BACKEND=redis`（Lua 固定窗口，Redis 异常退回内存）；`AI_INPUT/OUTPUT_PRICE_PER_MILLION_CNY` 配价后 `/api/me/ai-usage` 与 Prometheus 出 `estimated_cost_cny`；`OTEL_ENABLED=1` 时请求 SERVER span + W3C traceparent + `X-Trace-ID` + JSON 日志 trace_id，agent LLM/工具子 span，OTLP HTTP 导出；真实 DeepSeek 4 并发×8 请求 8/8、120s 8 并发 soak 7869 请求 0 错误 65.6rps p95 172.8ms；`ops/observability/` compose 启动 Prometheus+Alertmanager（`METRICS_SCRAPE_TOKEN` 抓取令牌），实测 429 触发 `FridgeChefRateLimitedSpike` 到 Alertmanager active。**309 passed**；语句91.19% / 分支76.87% / 综合87.77%；E2E 13/13；真实 DeepSeek 3/3。
- ✅ 2026-12-19（边界清单收尾 / T-122~T-124）：**Alembic 基线 + PostgreSQL、web 共享连接 + 容量压测、可观测性 v2** — 新增 `alembic.ini` + `migrations/`（`0001_baseline`，15 表），`init_db` 自动 stamp 基线；`postgresql://` 用 psycopg3，限流 UPSERT 与菜谱 JSON 搜索/分页按方言适配（真实 PostgreSQL 16.16 上 upgrade/查询/限流验收通过，可选测试设 `FRIDGECHEF_TEST_POSTGRES_URL`）；`web.py` 同步 client 也由 lifespan 共享；修 LLMStream `[DONE]` 提前 break 导致连接不回池，容量脚本 4 场景 7 checks 全过（`evaluation/results/pool-capacity.json`）；`LOG_JSON=1` 单行 JSON 访问日志，`GET /api/metrics/prometheus`，metrics 增 LLM 错误/工具调用耗时与错误/429/5xx。全量非语音 **295 passed**（coverage 综合 87.73%；语句 91.21%、分支 76.65%）；E2E 13/13；真实 DeepSeek 3/3。
- ✅ 2026-12-19（交接 P1-5 / T-121）：**共享 LLM / 视觉 HTTP 连接池** — lifespan 建/关进程级 `httpx.AsyncClient`（32 连接、16 keep-alive、60s）；`LLMClient` 默认复用共享池、`aclose()` 不关它、`Authorization` 逐请求带（不同实例的 key 不会串）；显式 `transport=` / `http_client=` 测试注入优先；`vision.recognize_dish` 也用共享池。全量非语音 **277 passed**（coverage 综合 87.50%；语句 91.06%、分支 76.21%）；E2E **13/13**；真实 DeepSeek 复跑 **3/3**。
- ✅ 2026-12-19（交接 P1-2 第二阶段 / T-120）：**HttpOnly Cookie + CSRF** — 登录/注册/刷新写 `fridgechef_access`、`fridgechef_refresh`（HttpOnly）和 `fridgechef_csrf`（可读，double-submit）；`SameSite=Lax`，`AUTH_COOKIE_SECURE=1` 时加 `Secure`（生产 HTTPS 必须开）。Cookie 鉴权的写请求必须带 `X-CSRF-Token`（否则 403）；Bearer 仍供 API 客户端。8 个页面脚本移除 localStorage token 与 `Authorization` 头，`auth-session.js` 统一带 CSRF 并处理 401 自动刷新重试；旧 localStorage 会话兼容迁移。全量非语音 **271 passed**（coverage 综合 86.95%；语句 90.46%、分支 75.80%）；E2E **13/13**（重写 `auth_refresh_smoke.py` 覆盖 Cookie/CSRF/复用/登出）。
- ✅ 2026-12-19（交接 P1-2 第一阶段）：**refresh 轮换 + 复用检测 + 登出全部设备 + 自动刷新** — 登录/注册额外返回 `refresh_token`（随机串，服务端只存 SHA-256，默认 30 天 `REFRESH_TOKEN_EXPIRE_DAYS`）；`POST /api/auth/refresh` 每次轮换，旧的已轮换令牌再出现就撤销整个 family 并令该用户全部 access token 立即失效（`token_version`）；`POST /api/auth/logout` 撤销当前 access 及刷新链，新增 `POST /api/auth/logout-all`；过期 `revoked_token` / `refresh_token` 启动时清理 + 后台定时清理；新增 `app/static/auth-session.js` 在 8 个页面统一做 401 → 刷新 → 重试。**仍存 localStorage，未迁 HttpOnly Cookie。** 全量非语音 **260 passed**（coverage 综合 86.87%；语句 90.43%、分支 75.57%）；E2E **13/13**（新增 `auth_refresh_smoke.py`）；真实 DeepSeek 复跑 3/3（结果写临时文件，仓库 `evaluation/results/live-ai.json` 仍为上一份）。
- ✅ 2026-12-19（交接 P1-1）：**共享限流 + AI token 预算** — 默认 SQLite 固定窗口限流（`RATE_LIMIT_BACKEND=database`，多 worker / 重启共享计数；`memory` 可回退），新增 `GET /api/me/ai-usage`，`GET /api/metrics` 增加当前用户 `ai_budget`；chat / 菜谱生成 / 识图 usage 持久写入 `ai_usage_record`；每用户日 / 月 token 预算（默认 50 万 / 500 万，`AI_DAILY_TOKEN_LIMIT` / `AI_MONTHLY_TOKEN_LIMIT` 可配，0 不限），到 80% 告警、到 100% 返回 429 + `Retry-After`。全量非语音 **246 passed**（coverage 综合 86.73%；语句 90.33%、分支 75.44%）；E2E 12/12；详细边界见 `docs/15-行业标准加固记录.md`。
- ✅ 2026-12-19：18 个 Function Calling 工具；全量非语音 **230 passed**（coverage 综合 86.56%；语句 90.21%、分支 75.37%）；18 条推荐金标全通过、top1 16/16、安全词 0 命中；49/49 菜谱标注热量与 4/4/9 宏量折算偏差在 ±15% 内（最大 10.0%，仅内部一致性）；12 条隔离 E2E 全通过。
- ⚠️ 真实用户访谈/留存尚未执行（方案见 `docs/13-用户验证方案.md`）；营养“内部自洽”不等于食物成分数据库级的绝对准确。
- ✅ SDD 三件套已定稿 + 04 标杆 + 05 无短板自评（v2.1：无短板补齐 + 质量门禁）
- ✅ T-01 Git 仓库、Gitee 远程、SDD 基线 tag `sdd-v2.1`
- ✅ T-06 FastAPI 骨架 + `GET /api/health`（pytest 3 passed）
- ✅ T-07 配置：`app/config.py` 读 `.env` + `.env.example`（pytest 5 passed）
- ✅ T-08 数据库：`app/models.py`（SQLModel 12 张业务表，后增 3 张：刷新令牌 `refresh_token`、限流桶 `rate_limit_bucket`、AI 用量账本 `ai_usage_record`，共 15 张）+ `app/database.py`（启动时 `init_db()` 建表并清理过期令牌，pytest 8 passed）
- ✅ T-09 鉴权：`register / login / me / PATCH me` + JWT + bcrypt（pytest 22 passed）
- ✅ T-11 食材 CRUD API + bulk + 过期排序/筛选 + 用户隔离（pytest 28 passed）
- ✅ T-15 内置菜谱 49 道（2026-12-21 扩至 52 道） + `data/seed.py` 幂等导入（pytest 30 passed）
- ✅ T-16 推荐引擎：匹配/缺料/目标/口味/评分/解馋预算（pytest 39 passed）
- ✅ T-17 菜谱接口：list / detail / recommend（pytest 47 passed）
- ✅ T-18 LLM 客户端：OpenAI 兼容 `chat/completions` + SSE 流 + tool_calls 累积（pytest 51 passed）
- ✅ T-19 Function Calling：7 个基础工具 + agent loop（≤3 轮）+ 本地兜底（pytest 60 passed）
- ✅ T-20 `/api/chat` SSE 接口 + 聊天窗口 `/ui`（pytest 66 passed；Playwright 冒烟通过）
- ✅ T-81/T-82 实时联网：`web_search`（Bing 网页搜索）+ `fetch_webpage` + `GET /api/web/search`；**本地找不到菜时自动联网回答，不用用户说「联网」**（pytest 77 passed）
- ✅ T-83 健身运动推荐：39 个动作、6 个目标规则；`GET /api/fitness/exercises` + `recommend_exercises` 工具 + 无 Key fallback（pytest 84 passed）
- ✅ T-84 每日健身建议：按日期 + 目标给训练日 / 恢复日、今日动作和三条提示；`GET /api/fitness/daily-advice` + `get_daily_fitness_advice` 工具（pytest 91 passed）
- ✅ T-21 语音输入：聊天框「按住说话」，浏览器 MediaRecorder 录音 → 本机 Windows System.Speech 离线转写进输入框；麦克风被拒 / 不支持提示「麦克风不可用，请用文字输入」（pytest 93 passed）
- ✅ T-22 菜谱步骤朗读：`/ui/recipe/{id}` 详情页，逐条朗读 + 高亮当前步骤 + 暂停 / 继续 / 下一步 + 读完显示「做完了」（pytest 96 passed）
- ✅ T-23 助手回复 TTS：回复完成后自动朗读 + 「自动朗读」开关 + 「停止朗读」（pytest 98 passed）
- ✅ T-36/T-37 健身档案 + 营养目标：`GET/PUT /api/profile`、`GET /api/profile/targets`；BMR / TDEE / 六模式热量调整 / 蛋白质 / 安全下限（pytest 105 passed）
- ✅ T-38 健身档案页：`/ui/profile` 身体数据 + 只读显示当前方向（健身 / 普通 / 医疗健康）/ 目标 + BMR / TDEE / 每日热量 / 蛋白质目标卡 + 空 / 加载 / 错误状态。方向和健身目标只在聊天里改（pytest 182 passed）
- ✅ T-85 设置页：`/ui/settings`；语言播报开关默认开启、音量 0–100% 默认 100%；默认普通模式
- ✅ T-86/T-88 在线必需：页面仍可本地打开，但断网或连不上服务器时显示全屏门禁并锁定操作，恢复后自动解锁；恢复外部 LLM / 联网搜索；`run_local.py` / `start_local.bat` 本地启动（pytest 182 passed）
- ✅ T-87 多语言：23 种语言字典 + 可搜索语言选择器（按中文名 / 英文名 / 本地名筛选，键盘可选，支持 RTL 与移动端）；pytest 182 passed
- ✅ T-41 饮食记录与今日进度：`POST/GET/DELETE /api/fitness/meals`、`GET /api/fitness/progress`（按餐次和份数记一餐，热量/蛋白质目标与剩余，可撤销）；pytest 182 passed
- ✅ T-42 体重记录与趋势：`POST/GET /api/fitness/weight`（历史、趋势点列、比上次变化、距目标）；pytest 182 passed
- ✅ T-43 智能体加健身：`log_meal` / `get_daily_progress` / `log_weight` + `recommend_recipes(goal=...)`，带 system prompt 与无 Key 本地兜底；pytest 182 passed
- ✅ T-44 今日进度 / 体重趋势页：`/ui/progress` 进度条、记一餐（菜谱/餐次/份数）与撤销、今日饮食记录、体重记录与 SVG 折线图、空/加载/错误态、375px；pytest 182 passed
- ✅ T-90 运动场景记忆：`User.fitness_scene` + `set_fitness_scene`；未选时同时给居家 / 健身房两套，已选时只给对应场景；每次运动推荐末尾固定再问「请选择【居家健身】或【健身房健身】。」；pytest 182 passed
- ✅ T-45 健身验收：AC-11~16 通过；补 `/ui/progress`「按目标推荐」面板（无档案门槛 + 3 张菜谱卡片）与营养免责声明；pytest 182 passed
- ✅ T-46/T-47 制定菜谱服务：复核菜谱归属字段与隔离；新增 `recipe_gen.py`（prompt + `RecipeDraft` 校验 + 重试一次 + 候选用料校验），pytest 182 passed
- ✅ T-48 制定菜谱 API：`POST /api/recipes/generate` 草稿不落库、`POST /api/recipes/custom` 保存、`GET /api/recipes/mine`、`PATCH/DELETE /api/recipes/{id}` 仅本人；pytest 182 passed
- ✅ T-49 制定菜谱 / 我的菜谱前端：`/ui/recipes/new` 勾食材 → 生成 → 可编辑预览 → 保存；`/ui/my-recipes` 列表、详情入口与确认删除；pytest 182 passed
- ✅ v3.2 联网优先 + 个性化营养：过敏原 / 忌口 / 医嘱字段；普通 / 健身 / 医疗三类营养上下文；健身按 TDEE 与目标热量 / 宏量；生成前联网检索参考并附来源；禁用食材硬校验 + 重试；营养特点；pytest 182 passed
- ✅ T-97 收藏夹模型与 API：备注、自定义分组、我的收藏、取消 / 删除、仅本人；pytest 182 passed
- ✅ T-98 收藏夹前端：`/ui/favorites` 列表 / 分组 / 备注 / 取消收藏 / 删除自建菜谱，菜谱详情可收藏；pytest 182 passed
- ✅ T-99/T-100 收藏画像 + 推荐 v4：从收藏提取口味 / 主食材 / 做法 / 营养标签；推荐收藏优先、带 `is_favorite` / `profile_fit` 与理由，结果内兼顾口味多样性；pytest 182 passed
- ✅ 健康饮食管家整体定位改版：品牌、首页文案、健康总览入口、产品定位文档、系统提示词与 API 描述统一（main f7f3318）
- ✅ 健康饮食管家首页 UI 改版：按参考图重构为白色 + 深绿侧栏界面（248px 侧栏、居中标题与输入框、三枚建议词、移动抽屉）；在受影响测试、Playwright 截图与响应式检查中通过（`docs/screenshots/health-home-redesigned.png`）
- ✅ T-101/T-102 菜谱多维查询 + 换算与替代：`GET /api/recipes?cuisine=&scene=&difficulty=`，`GET /api/recipes/filters`；`/api/recipes/{id}/scale?servings=` 等比例换算用料与营养；`/api/recipes/{id}/substitutions?have=` 给缺料替代；49 道内置菜谱补 `cuisine` 与 `meal_scenes`，旧库自动回填（全量非语音 186 passed）
- ✅ T-103 烹饪陪伴：菜谱详情「做菜时，卡住就问」面板，按步骤的原文时间计时与倒计时（含结束提示），文字回答时间 / 火候 / 调味 / 糊锅 / 熟度；不主动要求拍照（非语音全量 190 passed，Playwright 30 秒计时实测）
- ✅ T-104 健身餐单 / 采购清单：`GET /api/fitness/meal-plan`（单日四餐或单餐：早餐/午餐/晚餐/加餐、练前/练后/日常正餐），按收藏达标 → 同口味达标 → 通用达标分级；每道菜有热量/蛋白/碳水/脂肪、理由与份量；采购清单可保存并跳过冰箱已有；新增 5 条测试（全量非语音 195 passed）
- ✅ T-105 健康饮食合规：六个通用主题（控糖/控脂/降压/养胃/清淡/高纤维），收藏优先 + 同口味 + 通用，过滤高油/高糖/重口/辛辣；`GET /api/health-diet/plan`；`POST /api/health-diet/advice` 命中重症/急性/用药/处方红线只回固定话术，慢性病/孕期/术后给通用注意事项并提醒遵医嘱（非语音全量 200 passed）
- ✅ T-106 被动识图规则：聊天输入区可选发图（不主动引导拍照）；`POST /api/recipes/recognize` 识别菜品/食材后结合健身目标、忌口和收藏画像推荐 3-5 道；收藏菜带「你的收藏」排前；失败只回固定原句；新增 5 条测试（非语音全量 205 passed，真实视觉 Key 未配置，模型路径 mock 验收）
- ✅ T-107 v3.3 验收完成：核心原则、收藏画像与收藏优先、T-101~T-106 全部有测试或 Playwright 证据；T-107 当时 205 passed，12-18 收尾 213，**12-19 复核 230 passed**；验收报告见 [docs/10-v3.3-验收报告.md](docs/10-v3.3-验收报告.md)（真实视觉 Key 未配置，模型链路 mock 验收）
- ✅ 全站主题统一（2026-12-18）：健康总览、健身档案、我的收藏、制定菜谱、我的菜谱、设置、菜谱详情全部回到白底深绿主题，主按钮改深绿；新增主题守护测试；7 个页面 375px 无横溢，Playwright 通过
- ✅ 首页动态建议（2026-12-18）：移除 HTML 里写死的三枚按钮；`GET /api/chat/suggestions` 按食材、收藏、健身目标/模式动态返回对话/计划两组建议和轮播文案；加载、空数据、错误重试、正常四态；文案 6.5 秒轮播，悬停/聚焦暂停，支持 prefers-reduced-motion；侧栏也由接口动态渲染
- ✅ 自动朗读迁到设置页（2026-12-18）：聊天页移除「自动朗读」复选框，设置页「语音播报 → 自动朗读」开关即原键 `fridgechef_auto_speak`；localStorage 持久化，聊天、菜谱、设置读写同一配置并监听 storage/pageshow/visibilitychange 实时生效
- ✅ 单文件演示：`docs/11-home-dynamic-single-file.html` 含模板、样式、脚本、状态模拟与 localStorage，可离线直接打开并可用 `?state=loading|empty|error|normal` 查看各态；正式能力已接入项目页面
- ✅ 菜谱进入默认播放 + 精简收藏入口（2026-12-18）：菜谱详情一打开就是可见的 1/2/3 步骤清单；设置页「语音播报 → 自动朗读」默认开启时自动从第 1 步按顺序播放（可暂停、下一步、重新朗读），关闭时不自动播放；`autoSpeakToggle` 是唯一开关，跨标签页开启后已打开的菜谱页立即开始播放；移除菜谱页顶部与「收藏」旁的「我的收藏」链接，保留收藏开关
- ✅ 12-18 收尾时全量非语音 **213 passed**；Playwright：菜谱默认播放（全步骤顺序）、设置关闭不播、设置页开启即时生效、从收藏列表点进详情直接见步骤并自动播、375px 无横溢；首页动态三态与轮播、自动朗读跨标签页实时生效、7 个主题页 375px、单文件演示均通过
- ✅ 2026-12-19 复核整改：52 道逐菜谱审校提示；18 条推荐金标 + 52 条营养内部一致性评测；12 条 Playwright 冒烟进仓库 + 隔离 runner + GitHub Actions；DeepSeek `deepseek-flash` 真实模型三项验收通过；全量非语音 **230 passed**
- ✅ v3.3 + 健康饮食管家阶段收尾完成（2026-12-18）

## 本地运行（打开即用）

本机已有 `.venv` 时，双击项目根目录的 `start_local.bat`；或者：

```powershell
.\.venv\Scripts\python.exe run_local.py
```

启动器只监听 `127.0.0.1:8000` 并自动打开 `http://127.0.0.1:8000/ui`。换端口用 `run_local.py --port 8010`，不自动打开浏览器加 `--no-browser`。页面、静态资源、菜谱与设置都在本机，断网时照常打开使用，不再有全屏门禁；只有大模型对话需要 `.env` 里的 `LLM_API_KEY` 和网络，联网搜索同样需要外网。

运行依赖需要提前装进 `.venv`；没有 `.venv` 时先安装 `requirements.txt`（安装动作需要网络或本地包源）。

Linux / 线上服务器语音：`pip install -r requirements.txt` 会安装 `sherpa-onnx` 与 `numpy`；再运行 `python scripts/download_asr_model.py` 下载约 82MB 的 Paraformer 中文小模型（默认放在 `app/models/`，不入 Git）。Windows 本机检测到中文 `System.Speech` 时优先使用它，不需要下载该模型。

打开 <http://127.0.0.1:8000/docs>（Swagger 文档，Swagger 静态资源已本地化），健康检查 <http://127.0.0.1:8000/api/health> → `{"status":"ok"}`。

聊天窗口：<http://127.0.0.1:8000/ui>（注册 / 登录后即可聊天；有 Key 走大模型，没 Key 自动用本地规则兜底；断网时页面照常可用）。输入框旁「按住说话」用浏览器录音，再发到 `/api/voice/transcribe` 由服务器离线听写：Windows 使用系统中文语音识别包 `zh-CN`，Linux 使用 sherpa-onnx 模型；首次要允许麦克风，识别失败会提示改用文字输入。助手回复完成后会按设置页的「自动朗读」开关用 `speechSynthesis` 念出来（优先系统本地语音），可随时点「停止朗读」；自动朗读开关和音量都在设置页调，所有页面实时读取同一配置。
界面预览：![好好吃饭 聊天窗口](docs/screenshots/T-20-chat.png)

登录后右上角有「菜谱步骤朗读」入口，或直接打开 <http://127.0.0.1:8000/ui/recipe/1>：页面会用 `speechSynthesis` 逐条念步骤并高亮当前一步。

登录后右上角还有「健身档案」入口，或打开 <http://127.0.0.1:8000/ui/profile>：填身体数据、活动量并保存，右侧会算出 BMR、TDEE、每日热量与蛋白质目标。档案页只读显示当前方向与目标，要改就在聊天里点「选健身目标」或「去聊天里改」：回复「增肌、塑形，主目标增肌」「普通」或「医疗健康」。医疗健康模式只做饮食与健康信息参考，不诊断、不开药、不能替代医生；急症请及时就医。

设置页：<http://127.0.0.1:8000/ui/settings>。界面语言当前只保留简体中文（语言设置页仅显示「简体中文」，其余语言包文件保留但不加载）；语言播报默认开启，音量默认 100%，可随时关掉播报；默认模式是爱吃。首次打开就是这些默认值。

连通性标记：四个页面都加载 `/static/online-gate.js`，并调用 `GET /api/connectivity`（服务端探测公网连通性），每 15 秒及 `online` / `offline` 事件 / 页面重新可见时复检；结果只写入 `document.documentElement.dataset.connectivity`（`online` / `offline`）供诊断，不显示 `#offlineGate`、不设 `inert`、不做焦点封存，断网或连不上服务器时页面照常可操作。`#offlineGate` 静态结构保留但默认隐藏且不再被脚本显示。页面静态资源、Swagger 资源、菜谱 / 动作 / 健身数据仍都在本地，所以断网时页面本身能打开。语音输入由服务器离线听写（Windows `System.Speech` / Linux sherpa-onnx）；语音播报优先使用系统本地语音。

每日健身建议：`GET /api/fitness/daily-advice?goal=gain_muscle&date=2026-12-17`（需要 Bearer token；不传 date 就是今天）。聊天里问「我在增肌，给我今天的健身建议」也可以。

测试（Windows PowerShell）：

```powershell
# 全量测试（Windows 本机；没有语音环境的相关项自动跳过）
.\.venv\Scripts\python.exe -m pytest -q
# 最终一次全量：893 passed / 12 skipped / 0 failed

# 质量门禁（需 requirements-e2e.txt）
python -m coverage run --branch --source=app -m pytest -q --ignore=tests/test_local_speech.py
python -m coverage report --fail-under=85
python scripts/check_coverage.py --min-statements 93 --min-branches 87
python -m ruff check app tests evaluation scripts   # pyproject 规则：E/F/I/UP/B
python -m mypy                                    # 起步门禁：config + metrics + logging_setup + tracing
Get-ChildItem app/static/*.js | ForEach-Object { node --check $_.FullName }

# 固定评测：推荐金标 + 营养内部一致性
.\.venv\Scripts\python.exe evaluation\run_eval.py --write

# 隔离 E2E（需 requirements-e2e.txt 与 chromium）
python scripts/run_e2e.py

# 真实模型验收：本机 .env 已切到火山方舟豆包（见 docs/12）；换机器先填好 .env，再运行（会消耗模型额度）
.\.venv\Scripts\python.exe scripts\live_ai_acceptance.py --out evaluation/results/live-ai.json
```

### 数据库迁移与可选 PostgreSQL

- 本地默认 SQLite。`init_db` 建表后自动把 `alembic_version` stamp 为基线 `0001_baseline`；之后 `python -m alembic upgrade head` 是安全 no-op。查看：`python -m alembic current`；回退：`python -m alembic downgrade base`（再 upgrade 可重建）。数据库地址取 `ALEMBIC_DATABASE_URL`，否则用 `DATABASE_URL` / `.env`。
- 可选 PostgreSQL：`DATABASE_URL=postgresql+psycopg://user:pass@host:5432/dbname`（自动用 psycopg3；PG 引擎 `pool_pre_ping=True`）。新库先 `python -m alembic upgrade head`，不要只改 URL 就依赖 `create_all`。SQLite 旧库的自动补列 `_migrate_sqlite` 只对 SQLite 生效。
- PostgreSQL 可选集成测试（默认跳过）：设置 `FRIDGECHEF_TEST_POSTGRES_URL=postgresql+psycopg://...` 指向**专用测试库**后运行 `pytest -q tests/test_postgres_optional.py`（会清空该库的表）。本轮用 Docker `postgres:16-alpine` 实测通过。
- 连接池：`HTTP_POOL_MAX_CONNECTIONS`（默认 32）、`HTTP_POOL_MAX_KEEPALIVE`（16）、`HTTP_POOL_TIMEOUT_SECONDS`（60）、`WEB_TIMEOUT_SECONDS`（15）；每个 worker 一个进程内池。容量压测：`.\.venv\Scripts\python.exe scripts\pool_capacity_check.py` → `evaluation/results/pool-capacity.json`（本机延迟 SSE，不联网不计费）。
- 可观测性：`LOG_JSON=1` 时访问日志输出单行 JSON（`request_id/method/path/status/duration_ms/user_id/auth_source/client_ip/trace_id`，不记 query/body/token）；`GET /api/metrics`（JSON）与 `GET /api/metrics/prometheus`（Prometheus text 0.0.4）都需登录，后者也可用 `METRICS_SCRAPE_TOKEN` 的 `Authorization: Bearer` 抓取（抓取视图只有进程指标，不含用户预算）。
- Redis 共享限流：`.env` 设 `RATE_LIMIT_BACKEND=redis` 与 `REDIS_URL=redis://.../0`；Redis 不可达时记日志退回进程内限流。测试需设 `FRIDGECHEF_TEST_REDIS_URL`（会清 `fridgechef:rl:*` 测试键）。`REDIS_CLUSTER=1` 时改用 RedisCluster（`REDIS_URL` 写一个种子节点）；本地 3 节点集群启动脚本 `ops/redis-cluster/start.sh`，可选测试需 `FRIDGECHEF_TEST_REDIS_CLUSTER_URL`。
- 多 worker：`uvicorn --workers N` 时指标（`/api/metrics/prometheus`）每条样本带 `worker_id`（默认进程 pid，也可 `FRIDGECHEF_WORKER_ID`）；告警规则用 `sum(...)`/`max(...)` 聚合。SQLite 文件库多 worker 启动时 `init_db` 用 `<db>.init.lock` 跨进程文件锁串行。验收脚本 `scripts/multiworker_check.py` → `evaluation/results/multiworker-check.json`。
- 按模型定价：`AI_MODEL_PRICES_JSON='{"deepseek-flash":{"input":2,"output":8}}'` 覆盖全局价，未列出回落全局；`/api/me/ai-usage` 的 `daily.by_model` 与 `pricing.models`，Prometheus `fridgechef_ai_model_tokens_total` / `fridgechef_ai_model_estimated_cost_cny`。
- token 计价：`AI_INPUT_PRICE_PER_MILLION_CNY` / `AI_OUTPUT_PRICE_PER_MILLION_CNY`（CNY / 百万 token，默认 0=未配价）；`/api/me/ai-usage` 返回 `estimated_cost_cny` 与 `pricing`；只是粗估，不是账单。
- OpenTelemetry：`OTEL_ENABLED=1` + `OTEL_EXPORTER_OTLP_ENDPOINT=http://.../v1/traces`（compose 的 collector 映射在 `http://127.0.0.1:14318/v1/traces`），`OTEL_SAMPLE_RATIO` 0~1（ParentBased/TraceIdRatioBased）；响应带 `X-Trace-ID`，JSON 访问日志带 trace_id，可用 `traceparent` 串联。Collector 内部指标在 `http://127.0.0.1:18888/metrics`（`otelcol_receiver_accepted_spans`）。
- 压测：`.\.venv\Scripts\python.exe scripts\soak_load.py --duration 120 --concurrency 8` → `evaluation/results/soak-load.json`；`.\.venv\Scripts\python.exe scripts\live_concurrency_check.py`（真实调用 .env 当前配置的模型，产生少量用量）→ `evaluation/results/live-concurrency.json`。
- 观测栈：[ops/observability/README.md](ops/observability/README.md)（Prometheus 19090 / Alertmanager 19093 + 19095（HA 双实例）/ alert-sink 19094 / mail-sink 18026 / OTel Collector 18888、14318 / Tempo 13200 / Grafana 13000（admin / `fridgechef-admin`，看板 `fridgechef-overview` 12 panel、`fridgechef-alerts` 8 panel）；`.env` 的 `METRICS_SCRAPE_TOKEN` 与 `ops/observability/.run/scrape_token` 同值；`scripts/observability_stack_check.py` 验 17 项：targets/rules/alerts/sink/Grafana/Tempo/tail sampling/HA/邮件/钉钉）。
- 链路持久化与采样：`otel-collector` 用 contrib 镜像（tail_sampling），`otel-collector.yml` 把 traces 转发 `tempo:4317`；`ops/observability/tempo.yml` 本地存储（宿主 13200）。告警转发/邮件见 `ops/observability/{alert_sink.py,mail_sink.py}`。
- Redis Cluster 高可用：[ops/redis-cluster/start-ha.sh](ops/redis-cluster/start-ha.sh) 起 6 节点（3 master+3 replica，7001-7006）；`scripts/redis_cluster_ha_check.py` 验 failover + reshard（需要 `FRIDGECHEF_TEST_REDIS_CLUSTER_URL`）。

当前证据边界：真实 LLM/Vision 调用已通过一次豆包 `doubao-seed-2-1-pro-260915` 三项验收（2026-12-20；此前 DeepSeek `deepseek-flash` 的结果见 Git 历史），但这不等于所有模型/所有输入质量都已认证；营养数据只核对了热量与宏量标注的自洽，未逐项对照权威食物成分库；真实用户调研未做。详见 [docs/12-真实模型验收.md](docs/12-真实模型验收.md) 与 [docs/13-用户验证方案.md](docs/13-用户验证方案.md)。

## 安全与隐私

- 启动强制要求 `JWT_SECRET` 至少 32 字节随机值；缺省、示例占位符会直接启动失败。`.env` 不入库，access token 有效期默认 24 小时（`JWT_EXPIRE_MINUTES` 可调；有 refresh 后可以调短）。
- 会话：登录/注册/刷新返回 access + refresh_token（refresh 只存 SHA-256，默认 30 天），并写入浏览器 Cookie：`fridgechef_access`、`fridgechef_refresh` 为 HttpOnly，`fridgechef_csrf` 可读（double-submit）；`SameSite=Lax`，`AUTH_COOKIE_SECURE=1` 时加 `Secure`（生产 HTTPS 必须开，本地 http 调试为 0）。`get_current_user` 先看 `Authorization: Bearer`，没有则读 access Cookie；Cookie 鉴权的写请求必须带与 `fridgechef_csrf` 相等的 `X-CSRF-Token`，否则 403（Bearer 不受 CSRF 限制）。`POST /api/auth/refresh` 轮换并检测复用（旧 refresh 再用 → 撤销整条 family + 该用户全部 access 立即失效；无 body 时读 HttpOnly refresh Cookie 并要求 CSRF）；`POST /api/auth/logout` 撤销当前 access 及刷新链并清 Cookie（access 过期也能凭 refresh Cookie + CSRF 登出）；`POST /api/auth/logout-all` 登出全部设备并清 Cookie；过期撤销记录与 refresh 令牌启动 + 后台定时清理。前端 `auth-session.js` 自动带 CSRF，401 时刷新并重试一次；页面脚本不再把 token 存 localStorage（旧 localStorage 会话自动兼容迁移）。
- 登录、注册、AI 聊天/生成/识图、联网搜索、语音转写均有限流（`RATE_LIMIT_ENABLED`、`*_PER_MINUTE`、`AI_DAILY_REQUEST_LIMIT` 可配）。默认 `RATE_LIMIT_BACKEND=database`：SQLite 固定窗口桶 `rate_limit_bucket` 原子计数，多 worker / 重启共享；`memory` 为进程内滑动窗口；DB 异常时退回进程内限流。异步路由里的计数放进工作线程，不阻塞事件循环。固定窗口在边界最多允许 2× 短暂突发。
- 每用户 AI token 预算：`AI_DAILY_TOKEN_LIMIT`（默认 500000）/ `AI_MONTHLY_TOKEN_LIMIT`（默认 5000000），按 UTC 自然日 / 月汇总 prompt + completion；0 表示不限。用量入 `ai_usage_record` 账本；80% 在 `GET /api/me/ai-usage` 与 `GET /api/metrics` 的 `ai_budget` 返回 warning 并写日志；100% 时 chat / 生成 / 识图返回 429 + `Retry-After`。预算是 token 数而非金额，未做计价。
- 所有响应带 CSP、`X-Content-Type-Options`、`X-Frame-Options`、`Referrer-Policy`、`Permissions-Policy`；请求带 `X-Request-ID`，访问日志不记 query 或请求体（`LOG_JSON=1` 时还记 user_id/auth_source/client_ip）。
- 设置页提供「导出我的数据」JSON 和「删除账号」（需当前密码）；导出不包含密码哈希。健康数据属敏感信息，部署前请配置 HTTPS、备份和访问控制。
- 依赖锁定见 `requirements.lock`；许可证为 [MIT](LICENSE)。详细的数据来源、估算误差与医疗边界见 [docs/14-数据来源与估算边界.md](docs/14-数据来源与估算边界.md)。
- 可观测性 v2：`GET /api/metrics`（需登录）返回当前进程的请求总数/状态码分布/延迟 p50·p95·max、429/5xx 计数、LLM 调用次数/模型分布/prompt·completion·cached token/LLM 失败分类、工具调用次数/错误/耗时；`GET /api/metrics/prometheus` 为同源 Prometheus text 导出；`LOG_JSON=1` 时访问日志为单行 JSON（含 request_id、user_id、auth_source、client_ip）。LLM 流会请求 `stream_options.include_usage` 并捕获 `usage`。请求/延迟/工具指标仍为进程内聚合（多 worker 用 Prometheus 抓取聚合），`ai_budget` 来自持久账本（`/api/me/ai-usage` 同源）；token 粗估计价、OpenTelemetry Trace（`X-Trace-ID`/traceparent）与 Prometheus+Alertmanager 本地装配见下文/`ops/observability/README.md`。

## 目录

```
好好吃饭/
├─ app/                 # FastAPI 路由、服务、模型、静态前端
├─ submission/          # 期末四类提交物：SDD / PPT / 提词卡
├─ data/                # 菜谱、动作库、逐菜谱烹饪提示（运行时数据，不入库）
├─ evaluation/          # 推荐金标、营养核验、验收图（脚本与结果）
├─ e2e/                 # 13 条可复跑 Playwright 冒烟
├─ migrations/          # Alembic 迁移（0001_baseline 起）
├─ ops/observability/   # Prometheus + Alertmanager 本地 compose 装配
├─ scripts/             # run_e2e.py、live_ai_acceptance.py、pool_capacity_check.py
├─ tests/               # pytest 单元/契约测试
├─ docs/                # SDD 文档、验收记录、截图
├─ alembic.ini          # Alembic 配置
└─ README.md
```
