# FridgeChef 健康饮食管家 · 软件设计说明书（SDD）

| 项目 | 内容 |
|---|---|
| 文档 | 期末提交版 · 单一 SDD（规格说明书 + 技术设计文档 + 任务清单） |
| 版本 | v7.3 · 2026-12-29 |
| 功能基线 | `f9fc7e9`（功能冻结）；2026-12-29 HTTP Origin 安全加固 + 服务器侧离线语音识别（本轮待上传） |
| 线上版本 | 待本轮上传（线上仍 `deploy=a0b261cf`） |
| 归档说明 | 历史 v4.0 三册稿与 2026-12-27 阶段稿（见 `docs/` 目录）仅作过程追溯；本文是最终提交的唯一 SDD。 |

> 本文一份文档包含三部分：第一部分回答“做什么、给谁做、如何验收”；第二部分回答“怎么设计、如何实现与部署”；第三部分回答“做了哪些任务、证据在哪里、哪些边界没有做”。三部分使用同一版本与同一代码基线。

## 阅读导航

| 部分 | 重点 | 对应评分 |
|---|---|---|
| 第一部分 · 规格说明书 | 选题价值、功能需求 FR-01～FR-16、用户故事/Given-When-Then、非功能需求 | 需求与方案、规格说明书 |
| 第二部分 · 技术设计文档 | 架构、模块、关键流程、26 张表、接口、23 个工具、语音/视觉、安全部署 | 技术设计、技术实现、工程规范 |
| 第三部分 · 任务清单与实施跟踪 | F01–F22 WBS、提交记录、需求→设计→任务→测试追踪、未完成边界 | 任务拆解、过程追溯、答辩 |


---

## 第一部分　规格说明书

> 需求、范围、用户故事与验收标准

| 项目 | 内容 |
|---|---|
| 文档 | 第一部分：规格说明书（Specification） |
| 版本 | v7.3 · 期末提交版 |
| 基线日期 | 2026-12-29 |
| 代码基线 | `f9fc7e9`（功能冻结）+ 2026-12-29 HTTP Origin 安全加固 + 服务器侧离线语音识别（本轮待上传），最终提交见仓库历史 |
| 线上版本 | 待本轮上传（线上仍 `deploy=a0b261cf`） |
| 适用课程 | 《智能体开发技术（Python+FastAPI版）》期末考核 |

> 历史版本 `docs/01-规格说明书.md`（v4.0）与技术设计、任务清单已归档，仅用于过程追溯；本文档是本次期末提交的唯一 SDD，本部分即最终规格基线。

### 1. 选题与用户价值

FridgeChef 面向“想吃得合适，但没时间做营养计算”的个人用户。用户常常知道要控糖、减脂、增肌或避开过敏原，却不知道下一顿具体吃什么、怎么把目标落到一餐和一步行动。项目把“健康档案 → 推荐/菜谱 → 跟做 → 记餐/运动 → 复盘”做成一个连续闭环，并在同一条对话里接入健身与医疗健康两个受约束场景。

核心价值：

1. **把约束变成可执行结果**：过敏原、忌口、慢病标签、口味、健身目标和可用时间共同参与推荐与餐单规划，风险规则由确定性代码兜底。
2. **把推荐接到做法**：每条推荐在聊天气泡下方给出“看做法 · 菜名”按钮，直接进入完整菜谱步骤，形成“推荐 → 跟做”的行动闭环。
3. **把智能体放进业务闭环**：大模型不是只聊天，而是通过白名单 Function Calling 工具查询档案/菜谱、推荐、生成、记餐、记体重和运动、管理提醒与长期记忆。
4. **把常用入口做快**：常见问答与餐单、首页建议、制定菜谱走本地快路径或“本地先返回 + 后台刷新”，实测非图片入口稳定在 1 秒内；保留云端模型处理开放问题。
5. **把数据权交还给用户**：支持导出、修改、撤销和删除账号；新用户从空档案、空菜谱、空营养库开始，不预置参考画像或内置菜谱。

### 2. 用户与场景

| 用户 | 主要目标 | 典型痛点 | 对应能力 |
|---|---|---|---|
| 普通健康饮食用户 | 吃得清淡、均衡、少浪费 | 不知道吃什么，营养信息难懂 | 普通模式、推荐、菜谱、记餐、周月报 |
| 健身用户 | 增肌/减脂/塑形，按目标吃和练 | 热量、蛋白、训练日与休息日难协调 | 健身档案、目标推荐、周餐单、今天练什么、运动记录 |
| 慢病自我管理用户 | 控制钠、糖、嘌呤、脂肪 | 禁忌多，容易误吃 | 医疗健康模式、病例/慢病标签、风险提示、今天怎么管 |
| 手机/语音使用者 | 少打字、快速问、听回答 | 做饭时手不方便 | 语音输入、同一 Agent 处理、TTS 朗读 |
| 不会准确描述菜品的人 | 拍一张图快速记录 | 手工估算麻烦、容易编造 | 菜品/营养标签照片识别、确认后入账 |

### 3. 产品范围

#### 3.1 本期范围

- 三种对话方向：普通（`healthy`）、健身（`fitness`）、医疗健康（`medical`）。
- 用户档案：性别、年龄、身高、体重、活动量、目标、口味、过敏原、忌口、慢病标签。
- 菜谱：推荐、制定/生成草稿、保存自定义菜谱、查看做法、份量换算、收藏、评分、做菜历史。
- 饮食与身体：记餐、修正/撤销、体重记录、今日进度、周报、月报。
- 健身：每日建议、训练/休息日餐单、周餐单、今天练什么、动作跟练与打卡、站内提醒。
- 医疗健康：病例录入、慢病标签、每日上限与风险提示、今天怎么管、每周风险复盘提醒。
- 智能体：本地常见问答优先，云端模型流式 Function Calling 兜底，23 个工具，长期记忆，首页动态建议。
- 多模态：语音输入与 TTS；菜品/食材识图、营养标签 OCR、新鲜度识别、短视频抽帧分析、照片记餐、病例照片识别。
- 数据权与安全：JWT/Cookie 会话、CSRF、限流、AI token 预算、审计、数据导出、账号删除。
- 无障碍与国际化：键盘操作、焦点描边、移动端重排、23 种界面语言。

#### 3.2 明确不做

- 不做诊断、处方、调药或急症监护；医疗内容为通用饮食与风险提示。
- 不做后台推送或原生 App；提醒只在站内展示，且健身/医疗提醒默认关闭、仅在对应方向生效。
- 不做移动端本地离线识别。桌面浏览器录音上传服务器：Windows 用 System.Speech，Linux 用 sherpa-onnx 小模型离线转写；浏览器 `SpeechRecognition` 只作为服务器没有引擎时的最后兜底。
- 不声称所有回答都由大模型实时生成；安全与高频入口优先由确定性规则或本地快速路径完整回答。
- 不默认加载课程演示参考画像、内置菜谱或食物营养库种子；没有数据时如实提示用户补充。

### 4. 功能需求

| 编号 | 需求 | 验收要点 |
|---|---|---|
| FR-01 | 账号、会话与数据隔离 | 注册/登录/刷新、Cookie 或 Bearer、CSRF、用户只能访问自己的数据 |
| FR-02 | 三方向与档案 | 普通/健身/医疗切换；普通不能查看健身档案或病例；健身不能查看病例 |
| FR-03 | 个性化推荐 | 按目标、口味、过敏原、忌口、慢病约束推荐；推荐后带“看做法”入口 |
| FR-04 | 菜谱生成与保存 | 用户给出食材后生成完整可编辑草稿，过敏/忌口冲突须阻断，不编造未匹配营养 |
| FR-05 | 餐单规划 | 支持今天/明天/下周三餐；按训练/休息日与慢病上限分配；未达标须标 `partial` 或说明原因 |
| FR-06 | 饮食与体重记录 | 记餐、撤销、体重记录、今日进度、周/月统计；数据可导出 |
| FR-07 | 健身闭环 | 10 秒自评 → 课表/恢复建议 → 计时跟练 → 轻打卡；提醒默认关、归档即停 |
| FR-08 | 医疗每日行动 | 按确认过的慢病标签给每日小行动；轻打卡；风险提示与急症红旗不被提醒开关屏蔽 |
| FR-09 | Function Calling 智能体 | 云端模型可调用 23 个白名单工具；参数校验、用户隔离、失败恢复、规则兜底、流式 SSE |
| FR-10 | 本地快答与 1 秒响应 | 高频聊天、首页建议、制定菜谱、常见餐单等非图片入口本地完整回答或本地先返回 |
| FR-11 | 语音输入与朗读 | 浏览器录音 → 服务器离线转写（Windows System.Speech / Linux sherpa-onnx）→ 同一问答链路 → 浏览器 TTS；浏览器识别仅最后兜底；可停止、可调开关 |
| FR-12 | 视觉识别 | 图片/视频上传受控；识别结果为待确认草稿；确认后写餐食/推荐等业务 |
| FR-13 | 长期记忆 | 显式记住可查/改/删的稳定事实或偏好；可关闭记忆；不编造用户信息 |
| FR-14 | 首页与导航 | 动态建议、合并工作区 `/ui/health`、`/ui/fitness`、`/ui/recipes`，旧地址兼容跳转 |
| FR-15 | 查询与工具 | 营养查询、菜谱搜索、菜谱内问答、联网搜索、周/月统计、购物清单、提醒 |
| FR-16 | 数据权与安全 | 导出、删除账号、密码确认、审计、敏感同意、限流与 AI 预算、无密钥泄露 |

### 5. 非功能需求

- **性能**：常见非图片入口目标 <1 秒。当前线上（`a0b261cf`）实测：首页建议 300ms、制定菜谱 314ms、推荐 581ms、周餐单 593ms、普通问候 365ms；进度 325ms、明天餐单 240ms；本地浏览器聊天 30–179ms。服务器 sherpa 模型预热后 2–3 秒语音离线解码约 95–124ms（本机 2 线程）；上传后需重测线上入口。视觉/识别模型推理不纳入该硬指标。
- **可用性**：LLM 无 Key、超时或失败时，本地规则仍可回答可确定的饮食/记录/进度问题；首页建议模型刷新失败不影响先返回的规则版。
- **正确性**：营养/慢病/过敏约束由确定性规则计算；餐单只在达到原热量、蛋白、碳水、脂肪容差与上限时标为达标；不可达时保留 partial 并说明。
- **隐私与安全**：密钥只在环境变量；密码 bcrypt；会话与 CSRF；工具以 `current_user` 执行；导出不含密码哈希/token；图片 EXIF/GPS 不保留；网页抓取防 SSRF。
- **可维护性**：FastAPI + Pydantic v2 + SQLModel；Alembic 迁移到 `0018_chat_recommendations`；核心规则有单元/契约/属性测试和 E2E。
- **无障碍**：13 个代表路由通过标题层级、表单标签、焦点可见、Tab 可达、375/320px 重排、200% 文字缩放、AA 对比度检查，0 issue。

### 6. 用户故事与验收标准

#### US-01 首次建档并得到目标

**作为**新用户，**我想**填写身体数据和目标，**以便**得到每日热量与蛋白质参考。

- **Given** 用户已登录且档案为空，**When** 打开档案页，**Then** 不显示预置参考画像或虚构目标，提示先填写真实数据。
- **Given** 用户填写合法的性别、年龄、身高、体重、活动量、目标并保存，**When** 查询目标，**Then** 返回 BMR、TDEE、每日热量/蛋白目标和依据。

#### US-02 推荐后直接看做法

**作为**正在纠结下一顿的用户，**我想**看到推荐后一键打开做法，**以便**真的做出来。

- **Given** 用户已保存档案且已有可见菜谱，**When** 在聊天中请求推荐，**Then** 回答给出菜名、理由与“看做法 · 菜名”按钮。
- **When** 用户点击按钮，**Then** 跳转到 `/ui/recipe/{id}` 并显示该菜的完整步骤。
- **Given** 用户刷新或重新进入对话，**When** 历史消息回放，**Then** 按钮仍存在且 ID 有效；无效或重复 ID 被过滤。

#### US-03 过敏/忌口不能出现在菜谱生成中

**作为**对花生过敏的用户，**我想**生成菜谱时被硬拦截，**以便**避免危险建议。

- **Given** 档案过敏原含花生，**When** 生成食材含花生的草稿，**Then** 返回 400 并说明冲突，不生成可保存草稿。
- **Given** 用户仅输入一个有效主食材，**When** 走本地快速生成，**Then** 自动补足至少两个合法食材并输出至少三步可编辑做法。

#### US-04 本地快速回答，云端保留

**作为**在厨房里的用户，**我想**常问的问题立即得到完整回答，**以便**不等待模型。

- **Given** 用户问“你好”“今天还能吃多少”“帮我规划明天三餐”“推荐几道高蛋白的家常菜”等常见问题，**When** 发送消息，**Then** 由本地引擎返回完整回答，`engine=local`，线上实测 <1 秒。
- **Given** 问题超出本地可完整回答范围，**When** 云端可用，**Then** 继续交给云端模型，不把回答截成占位；云端失败时规则兜底。

#### US-05 语音与朗读

**作为**做饭时双手不方便的用户，**我想**用语音提问并听回答，**以便**继续操作。

- **Given** Windows 本机有中文 System.Speech 语音包且允许麦克风，**When** 用户按住说话并松开，**Then** 音频转写为文字并进入同一个聊天/餐单链路，回答完成后可按设置自动朗读或手动停止。
- **Given** 服务器没有 System.Speech（如 Linux）且已安装 sherpa-onnx 中文模型，**When** 用户按住说话或语音快问，**Then** 由服务器离线转写；语音快问上传 WAV 到 `POST /api/voice/ask-audio`，不依赖 WebSocket 握手 Cookie 或外部语音服务。
- **Given** 服务器没有任何离线语音引擎，**Then** 仅在浏览器支持时尝试浏览器识别并明确提示其依赖；否则页面不崩溃，提示改用文字输入，不伪造成功。

#### US-06 拍照记餐需确认

**作为**不想逐项输入的用户，**我想**上传餐盘照片生成估算草稿，**以便**核对后入账。

- **Given** 用户上传合法图片，**When** 请求识别/估算，**Then** 返回菜名、主料与营养估算并标注“待确认/估算”，不自动写入记录。
- **When** 用户确认份数和餐别，**Then** 才创建餐食记录；非食物或无法识别时明确提示，不编造结果。

#### US-07 模式访问边界

**作为**重视隐私的用户，**我想**健身档案和医疗病例只在对应对话开放。

- **Given** 当前是普通对话，**When** 调用健身档案或病例接口/聊天工具，**Then** 返回受限提示或 403，前端也不展示入口。
- **Given** 当前是健身对话，**When** 查询病例，**Then** 拒绝；切换医疗健康并满足同意条件后才可录入和查看。

#### US-08 不可行餐单快速返回并诚实标注

**作为**只有少量菜谱的用户，**我想**系统在目标不可达时快速说明，**以便**补充菜谱而不是长时间等待。

- **Given** 只有少量自定义菜谱且宏量目标不可达，**When** 请求周餐单，**Then** 1 秒内返回 7 天参考（或明确失败），`overall_status=partial` 并给出原因，不假称达标。

#### US-09 隐私导出与删号

**作为**用户，**我想**导出和删除自己的数据，**以便**掌握数据权。

- **Given** 用户登录并确认密码，**When** 请求导出，**Then** 返回个人数据且不含密码哈希/token。
- **When** 删除账号，**Then** 删除本人从属记录、清 Cookie，旧凭证不能再访问；返回 204。

### 7. 可度量验收汇总

| 维度 | 指标 | 最终证据 |
|---|---|---|
| 回归 | 全量 pytest | **871 passed / 12 skipped / 0 failed** |
| 评测 | 推荐金标 / 营养一致性 / 蛋白来源 | 18/18、52/52、31/31 |
| 性能 | 非图片常用入口 | 线上 240–594ms；浏览器 30–179ms |
| 无障碍 | 代表路由 | 13 路由、0 issue、0 page error |
| 端到端 | 聊天、按钮、首页、制定菜谱、无障碍 | Playwright 通过 |
| 视觉/语音 | 菜品与营养标签识别、服务器离线语音、TTS | 本地真实浏览器假麦克风+真实后端验证；Windows System.Speech 与 Linux sherpa 离线引擎均覆盖，线上服务器版待上传 |

### 8. 双创与竞品视角（加分项）

- **竞品差异**：普通菜谱 App 重“内容库”，通用聊天机器人重“回答”，FridgeChef 把档案、约束、餐单、记录、跟做和健身/医疗行动串成可追溯闭环，并把高风险营养判断放在确定性规则中。
- **用户画像**：时间紧的上班族、增肌/减脂者、需要控盐控糖的慢病自我管理者、做饭时不便打字的用户。
- **商业模式设想**：个人订阅（高级个性化/多设备同步）、营养师或健身房 B2B 工作台、合规食材/设备联盟推荐；课程版本不接支付，不采集真实用户健康数据做商业用途。
- **社会价值**：降低健康饮食执行门槛；明确医疗边界、无障碍与数据权，避免把生成式模型当作医生或营养师。


---

## 第二部分　技术设计文档

> 架构、模块、数据、接口、工具、安全与部署

| 项目 | 内容 |
|---|---|
| 文档 | 第二部分：技术设计文档（Technical Design） |
| 版本 | v7.3 · 期末提交版（2026-12-29） |
| 功能基线 | `f9fc7e9` + 2026-12-29 HTTP Origin 安全加固 + 服务器侧离线语音识别（本轮待上传） |
| 线上版本 | 待本轮上传（线上仍 `deploy=a0b261cf`） |
| 规格对应 | 第一部分（规格说明书） |

> 历史 `docs/02-技术设计文档.md`（v4.0）已归档；本文按最终代码重新核对。工具数量以 `app/services/tools.py` 的 `TOOLS` 为准，数据表以 `SQLModel.metadata.tables` 为准。

### 1. 架构总览

```mermaid
flowchart LR
    U[浏览器：聊天/档案/菜谱/健身/医疗/设置] -->|HTTP + SSE / WebSocket| F[FastAPI]
    F --> A[鉴权/限流/CSRF/审计]
    F --> R[REST / SSE 路由]
    F --> C[聊天任务与 SSE]
    C --> AG[Agent 编排]
    AG -->|高频确定问题| L[本地快路径 local_chat]
    AG -->|开放问题/工具调用| M[LLM OpenAI 兼容流式 API]
    M -->|Function Calling| T[23 个白名单工具]
    T --> S[业务服务：推荐/餐单/记录/健身/医疗/记忆]
    R --> S
    S --> DB[(SQLModel：26 表 / SQLite 或 PostgreSQL)]
    S --> V[视觉模型：识图/OCR/视频帧/病例照片]
    S --> SEARCH[受控联网搜索/抓取]
    U -->|录音 WAV| F
    U -->|兼容 WS| WS[/ws/voice/]
    F --> SP[服务器离线转写：Windows System.Speech / Linux sherpa-onnx]
    WS --> SP
    SP --> AG
    U -->|speechSynthesis| TTS[TTS 朗读]
```

设计原则：

- **确定性安全优先**：过敏原、忌口、热量/宏量、慢病上限、医疗红线、权限与写入边界不交给模型自由发挥。
- **流式与可降级**：`/api/chat` 使用 SSE；模型不可用、超时、无 Key 时降级为本地规则；本地无法完整回答时保留云端兜底。
- **单用户隔离**：工具执行时注入 `current_user`，数据库查询按 user_id/资源可见性过滤。
- **本地优先与空数据诚实**：默认 SQLite；新用户不加载参考画像、菜谱或营养库种子，缺数据时明确提示。
- **性能预算**：常见非图片入口 1 秒内；耗时搜索必须有预算上限，不截断用户可见回答。

### 2. 技术选型

| 层 | 选型 | 说明 |
|---|---|---|
| 后端 | Python 3.11+、FastAPI、Uvicorn、Pydantic v2 | REST + SSE + WebSocket；参数验证、OpenAPI |
| 数据 | SQLModel、SQLite / PostgreSQL(psycopg3)、Alembic | 26 张模型表；迁移到 `0018_chat_recommendations` |
| 模型 | OpenAI 兼容 Chat Completions（流式）、多模态视觉接口 | 通过 `LLMClient` 封装；流式、用量、超时、重试 |
| 智能体 | Function Calling + 白名单 Schema + 显式计划 | 23 个工具，多轮工具循环，结果回灌 |
| 语音 | 浏览器 MediaRecorder、HTTP WAV、WebSocket、Windows System.Speech、sherpa-onnx Paraformer、浏览器 SpeechRecognition 最后兜底、speechSynthesis | 服务器离线优先；Linux 线上用 82MB Paraformer 小模型；浏览器厂商在线识别不再作为主路径 |
| 前端 | 原生 HTML/CSS/JS，无构建步骤 | 聊天、健康/健身/菜谱工作区、设置、档案、进度 |
| 质量 | pytest、Playwright、Ruff、node --check、固定评测 | 全量 871 passed / 12 skipped；固定评测 18/18、52/52、31/31；sherpa 真模型测试在强制引擎下通过 |
| 部署 | 本地启动器；Docker/Compose 可选；WorkBuddy 线上站点 | Windows 用 System.Speech；Linux 用 sherpa-onnx 离线模型（模型由下载脚本或部署副本提供） |

### 3. 模块划分

| 目录 | 模块与职责 |
|---|---|
| `app/main.py`、`app/config.py`、`app/database.py` | 应用入口、环境配置、数据库连接、建表/迁移补列/种子策略 |
| `app/models.py` | 26 张 SQLModel 表与核心列 |
| `app/schemas.py` | 请求/响应 Pydantic 模型 |
| `app/routers/` | 认证、档案、聊天、菜谱、健身/记录、医疗、视觉、语音、购物、提醒、数据权等路由 |
| `app/services/agent.py` | 对话主循环、云端流式 Function Calling、工具事件、失败/规则兜底 |
| `app/services/local_chat.py` | 高频问题的完整本地回答、模式/权限校验、餐单与推荐本地编排 |
| `app/services/chat_jobs.py`、`app/routers/chat.py` | 后台聊天任务、SSE 续订、`final.recommendations` 收集与持久化 |
| `app/services/tools.py` | `TOOLS` 单一注册表、参数校验、写操作确认、工具实现 |
| `app/services/fitness_plan.py`、`weekly_menu.py` | 单日/周餐单、份量优化、达标判定、缓存与搜索预算 |
| `app/services/recipe_gen.py`、`recipe_engine.py` | 菜谱草稿生成、推荐排序、营养/过敏/慢病约束 |
| `app/services/protein_quality.py`、`food_nutrition.py` | 31 条优质蛋白来源匹配、营养库匹配与估算标记 |
| `app/services/home_suggestions.py` | 首页规则建议 + 后台模型刷新缓存 |
| `app/services/vision.py`、`video_meal.py` | 菜品/营养标签/新鲜度/视频帧/病例照片识别 |
| `app/services/local_speech.py`、`transcribe_wav.ps1`、`app/routers/voice.py` | 语音转写与 WebSocket |
| `app/static/` | 聊天与工作区页面、菜谱、“看做法”按钮、TTS、会话、导航、23 语言 |
| `migrations/versions/` | Alembic 迁移 0001 → 0018 |

### 4. 关键流程

#### 4.1 聊天请求：本地优先 + 云端兜底

1. 前端创建/复用会话，`POST /api/chat` 返回后台任务 ID 和 SSE 流。
2. 服务端先做健康红线、模式访问、限流、配额预留。
3. `run_agent` 先尝试 `local_chat_answer`：
   - 能完整处理：返回完整文本，`done.engine=local`，可带 `recommendations`/`meal_plan`；
   - 不能完整处理：保留云端模型链路，不返回半截占位。
4. 云端路径运行 LLM 流式工具循环；工具结果回灌模型，SSE 事件 `delta/tool_call/final`。
5. `chat_jobs` 保存用户/助手消息、`meal_plan`、`recommendations`；历史回放可重绘餐单卡与做法按钮。

高频本地能力包括问候、模式切换、档案/病例摘要（按权限）、今天/明天/下周餐单、进度、营养、记餐、推荐、本地菜谱做法等。

#### 4.2 推荐与“看做法”按钮

- 推荐工具返回 `{recipe: {id,title}, ...}`；本地推荐与图片推荐也都保留菜谱 ID。
- `chat_jobs._recipe_actions` 统一提取为 `{id,title}`，去重、过滤无效 ID、最多 8 个。
- `ChatMessage.recommendations`（JSON 列）保存按钮数据；SSE `final` 与 `/api/chat/history` 同名字段下发。
- 前端 `renderRecipeActions` 在回答文字后生成链接 `/ui/recipe/{id}`；实时流、历史、图片推荐共用。
- 迁移 `0018_chat_recommendations`；SQLite 旧库启动自动补列；PostgreSQL 走 `alembic upgrade head`。

#### 4.3 餐单与 1 秒预算

- 目标：热量 ±10%、蛋白 ±5%、碳水 ±12%、脂肪 ±12%，并叠加钠/糖/嘌呤/脂肪等慢病约束。
- 份量坐标上惩罚函数为平方残差与平方铰链约束之和（凸），用黄金分割求极小点；完整 18 次迭代、快速 12 次，比 47 点网格约少一半打分。
- 同一周计划复用推荐记录和餐位候选排序（`session.info` 中的 `_fitness_recommendation_rows` / `_options_cache`）。
- 搜索预算：日餐单随机重启最多 250 次（“1.0 份”单起点、单轮、快速模式）；周计划最多 48 个 variant，连续 8 次无新达标方案提前停，总扫描预算 0.95 秒。
- 预算仅限制穷举深度，不放宽达标阈值；不可达保留安全方案并标 `partial`。

#### 4.4 首页建议与制定菜谱

- `GET /api/chat/suggestions` 先返回规则版；有模型且开启时单飞后台刷新，结果写入原缓存；显式传 client 的测试/受控调用走同步模型路径。
- `POST /api/recipes/generate` 默认走 `generate_recipe_draft_local`：使用用户食材、至少补足两食材、生成 3–4 步做法、校验过敏/忌口/慢病、仅在本地营养库匹配时估算营养，否则写“未估算”。
- 云端生成路径保留：`RECIPE_GENERATE_FAST_PATH=0` 恢复联网检索与模型。

#### 4.5 语音与视觉

- 语音：`GET /api/voice/status` 返回实际引擎。Windows 有 `System.Speech` 时走 `MediaRecorder → /api/voice/transcribe（或兼容的 /ws/voice）→ System.Speech 离线转写 → 同一 Agent/工具 → 回答 → 可选自动 TTS`；Linux 无 `System.Speech` 时走 sherpa-onnx Paraformer 离线模型，聊天语音快问上传 WAV 到 `POST /api/voice/ask-audio`，菜谱问答仍走 `/api/voice/transcribe`。浏览器 `SpeechRecognition` 仅在服务器完全没有引擎时作为最后兜底；本轮实测浏览器厂商在线识别在当前网络返回 `network`，不作为线上主路径。模型路径可由 `VOICE_ASR_MODEL_DIR` 覆盖，服务启动时后台预热；没有引擎时提示文字输入，不伪造成功。
- 视觉：图片/视频先校验大小、类型、时长，再调用视觉模型；结果作为可核对草稿，确认后才写餐食/推荐等业务。识别失败明确提示，不编造。

### 5. 数据模型

`SQLModel.metadata.tables` 共 26 张表：

| 领域 | 表 | 关键设计 |
|---|---|---|
| 身份/安全 | `user`、`refresh_token`、`revoked_token`、`rate_limit_bucket`、`audit_event` | 密码哈希、JWT、刷新轮换与重用检测、CSRF、限流、审计；`user` 自增防 ID 复用 |
| 对话/记忆 | `conversation`、`chat_message`、`user_memory` | 会话归属；消息含 `meal_plan`/`recommendations` JSON；记忆可查改删、数量上限 |
| 菜谱 | `recipe`、`favorite`、`recipe_rating`、`cook_history` | 自定义菜谱 owner_id 隔离；收藏/评分唯一约束；菜谱步骤与营养 |
| 饮食/身体 | `meal_log`、`weight_log`、`exercise_log`、`shopping_item`、`reminder` | 餐食宏量与扩展营养、来源、时间索引；体重/运动/购物/提醒 |
| 健身 | `workout_preference`、`workout_checkin` | 提醒开关/时间/周目标/归档；每人每天唯一轻打卡 |
| 医疗 | `medical_preference`、`medical_action_checkin` | 周提醒开关/归档/本周确认；按天唯一、仅接受当前动作集合 |
| 数据/配额 | `food_nutrition`、`ai_usage_record`、`ai_quota_reservation`、`ai_quota_lock` | 营养库可选；token 用量/原子预扣/行锁；预算护栏 |
| 遗留兼容 | `pantry_item` | 冰箱功能已下架，仅保留历史数据兼容、导出与删号 |

迁移：`0001_baseline` → `0018_chat_recommendations`；SQLite 启动自动补列/回填，PostgreSQL fail-fast 提示执行真实迁移。新库不默认导入参考画像、52 道测试菜谱或营养库；默认数据只在测试夹具中按需加载。

### 6. 接口设计

#### 6.1 约定

- 前缀 `/api`；JSON UTF-8；静态/健康/连通性/登录注册等无需登录。
- Cookie 写请求必须带 `X-CSRF-Token`（Bearer 不受 CSRF）；密码 8–72；错误 `{"detail": ...}`，401/403/404/422/429 语义明确。
- SSE 帧 `data: <JSON>\n\n`，结束 `[DONE]`；事件：`delta`、`tool_call`、`final`、`error`。`final` 可携带 `message_id`、`conversation_id`、`meal_plan`、`recommendations`。

#### 6.2 关键端点

| 组 | 代表端点 |
|---|---|
| 认证/账号 | `/api/auth/register|login|refresh|logout|logout-all`、`/api/me`、`/api/me/export`、`/api/me/audit-log` |
| 档案/方向 | `GET/PUT /api/profile`、`POST /api/profile/direction`、`GET /api/profile/targets`、`GET/PATCH /api/me/preferences` |
| 聊天 | `POST /api/chat`、`GET /api/chat/conversations`、`GET/DELETE /api/chat/history`、`GET /api/chat/suggestions` |
| 菜谱 | `/api/recipes` 查询/推荐/生成/识图、`/api/recipes/custom`、`/api/recipes/mine`、`/{id}/scale|substitutions|rate|favorite`、烹饪问答 |
| 饮食/身体 | `/api/fitness/meals`、`/api/fitness/weight`、`/api/fitness/workouts`、`/progress`、`/report/weekly`、`/report/monthly`、`/meal-plan` |
| 健身教练 | `/api/fitness/coach/exercises|today|summary|checkins|preferences|archive|restore` |
| 医疗健康 | `/api/medical/today`、`/api/medical/today/checkins`、`/api/medical/reminder`、`/api/medical/archive|restore`、病例照片识别 |
| 多模态 | `/api/recipes/recognize`、`/api/vision/*`、`GET /api/voice/status`、`POST /api/voice/transcribe|ask|ask-audio`、`WS /ws/voice` |
| 数据/工具 | `/api/foods`、`/api/web/*`、`/api/shopping`、`/api/reminders`、`/api/cook-history`、`/api/feedback`、`/api/recipe-rag/ask` |

完整 schema 以运行时 `/openapi.json` 和 `/docs` 为准。

### 7. Function Calling 设计

#### 7.1 工具清单（23 个）

`add_shopping_items`、`build_meal_plan`、`create_reminder`、`generate_recipe`、`get_day_targets`、`get_fitness_advice`、`get_fitness_profile`、`get_health_report`、`get_recipe`、`health_rules`、`list_my_recipes`、`log_exercise`、`log_meal`、`log_weight`、`lookup_nutrition`、`manage_memory`、`recommend_recipes`、`replace_recipe_ingredient`、`save_custom_recipe`、`set_fitness_goals`、`set_fitness_scene`、`set_health_mode`、`web_lookup`。

#### 7.2 约束与可靠性

- 模型只能从注册表白名单中选择工具；名称/参数 JSON Schema 服务端校验。
- 工具执行使用当前认证用户；资源归属不匹配返回错误，不泄漏他人数据。
- 多轮工具循环，失败结果回灌模型；周计划执行必需工具校验和重规划；云端整体失败时规则兜底。
- 重要写入有确认/边界：生成菜谱先草稿后保存；餐食/记录等按业务校验；提醒/记忆可撤销；模型与数据库之间不共享未校验参数。
- 医疗问题的红线在调用模型前拦截，输出再做健康守卫；慢病上限与过敏/忌口为硬过滤或硬阈值。

### 8. 安全与隐私

- 会话：短时 access JWT + refresh 轮换/重用检测 + HttpOnly Cookie + CSRF double-submit；登录/注册/限流/审计。
- 模式访问：普通不能查看健身档案和医疗病例；健身只能看健身档案；医疗只开放医疗相关接口。前端、API、聊天工具三层一致。
- 跨站来源：HTTP 与 WebSocket 共用同源判断。带 `Origin` 的 HTTP 请求必须 Host 一致，或由浏览器不可伪造的 `Sec-Fetch-Site: same-origin` 证明同源（用于反代改写 Host）；跨站/同站子域在路由前返回 403。即使托管网关回显任意 `Access-Control-Allow-Origin`，应用也不执行跨站请求。详见 `docs/64-HTTP跨站Origin防护-2026-12-29.md`。
- 输入/外发：视觉/语音上传受 MIME/大小/时长限制；图片不保留 EXIF/GPS；网页抓取仅 http/https、拒私网/元数据、DNS pin 与重定向校验。
- 账号删除显式清理从属数据、清 Cookie；导出不含密码哈希/token；匿名审计保留。
- 观测：请求 ID、结构化日志、Prometheus 指标、AI token 预算；日志不记密码/token 或健康正文全文。

### 9. 部署与配置

- 开发/演示：`python -m venv .venv` → 安装 `requirements.txt` → 复制 `.env.example` 为 `.env` → 配 `JWT_SECRET`（≥32 字节）；需要云端时配 `LLM_API_KEY`；启动 `.venv\Scripts\python.exe run_local.py --no-browser` → `http://127.0.0.1:8000/ui`。
- 线上已有入口：<https://fridgechef-health.app.workbuddy.host/?sharecode=7YOC6MA6VD>，当前线上仍为 `a0b261cf`；本轮服务器离线语音版待用户授权上传。
- 语音：Windows 使用系统中文 System.Speech 离线包；Linux 使用 sherpa-onnx Paraformer 中文小模型（约 82MB，纯离线；仓库不入模型，运行 `python scripts/download_asr_model.py` 获取，部署副本已放置）。语音快问在 Linux 走同源 HTTP `/api/voice/ask-audio`，不依赖反代后的 WS Cookie；TTS 由浏览器 `speechSynthesis` 完成。
- Docker/PostgreSQL/Redis 可选：见根 README 的数据库与运维章节；生产需 HTTPS、强密钥、可信主机、长时共享限流/缓存；本课程版本不宣称已完成临床或第三方合规审计。

### 10. 性能与验证

| 项目 | 结果 |
|---|---|
| 全量 pytest | 871 passed / 12 skipped / 0 failed |
| 固定评测 | 推荐 18/18（top1 16/16）、营养一致 52/52、蛋白优先级 6/6、来源 31/31 |
| 线上非图片入口 | 首页建议 300ms、制定菜谱 314ms、问候 365ms、推荐 581ms、周餐单 593ms、日餐单 240ms、进度 325ms、病例权限拒绝 485ms |
| 本地浏览器 | 聊天 30.1–178.8ms；按钮跳转 `/ui/recipe/31` |
| 无障碍 | 13 路由、0 issue、0 page error |
| 数据库迁移 | SQLite 从 0017 升级补 `recommendations`，head=0018 回归通过 |
| 语音（本地验证） | 强制 sherpa 的语音定向测试 16 passed；全量 JS 38 passed；真实 Chromium `MediaRecorder` + 假麦克风音频 + 真实后端完成聊天按住说话、语音快问（`/api/voice/ask-audio`，无 `/ws/voice`）与菜谱语音问答，临时账号删除 204；真实 Windows System.Speech 旧链路 E2E 通过 |

边界：视觉模型推理不计入 1 秒硬指标；本地无法完整回答的开放问题仍走云端，耗时取决于模型；Linux 服务器使用 sherpa-onnx 离线小模型而不是 Windows System.Speech；本轮语音验证用假麦克风音频，仍需真机麦克风现场试一次；线上服务器版待上传。


---

## 第三部分　任务清单与实施跟踪

> 最终 WBS、提交追溯、需求—设计—任务—测试矩阵

| 项目 | 内容 |
|---|---|
| 文档 | 第三部分：任务清单（Tasks） |
| 版本 | v7.3 · 期末提交版（2026-12-29） |
| 功能基线 | `f9fc7e9`（功能冻结）+ 2026-12-29 HTTP Origin 安全加固 + 服务器侧离线语音识别（本轮待上传） |
| 线上版本 | 待本轮上传（线上仍 `deploy=a0b261cf`） |
| 规格/设计 | 第一部分（规格说明书） · 第二部分（技术设计文档） |

> 早期 T-01～T-62 的逐条历史保留在 `docs/03-任务清单.md` 与 Git 历史中；本表是最终提交阶段的 WBS 与需求—设计—任务—测试追踪。状态只写真实完成情况，不把外部验证写成已完成。

### 1. 实施方式

1. **规格先行**：最终规格按用户价值、功能需求、非功能需求、用户故事/Given-When-Then 验收组织。
2. **设计落位**：技术设计明确架构、模块、数据表、接口、工具、安全与部署；与规格同版本提交。
3. **小步实现**：按主题在 feature/fix 分支开发；每个功能或修复先写/更新测试，提交信息写清主题。
4. **验收留痕**：单元/契约/属性测试 + 真实浏览器 E2E + 线上临时账号验证 + 文档记录；证据保存在 `docs/`、`evaluation/results/` 或测试输出。
5. **变更同步**：需求、代码、测试、文档一起更新；本清单记录每项实现与验证路径。

### 2. 最终交付 WBS

| 编号 | 任务 | 实现落点 | 验收证据 | 状态 |
|---|---|---|---|---|
| F01 | 账号、会话、JWT/Cookie 与 CSRF | `app/routers/auth.py`、`app/services/auth_cookies.py`、`app/deps.py` | `tests/test_auth.py`、`test_cookie_auth.py`、`e2e/auth_refresh_smoke.py` | 完成 |
| F02 | 用户档案、营养目标与三方向 | `app/routers/profile.py`、`app/services/fitness.py` | `tests/test_fitness.py`、`e2e/direction_switch_smoke.py` | 完成 |
| F03 | 推荐引擎、收藏画像与蛋白优先级 | `recipe_engine.py`、`protein_quality.py`、`recipe_gen.py` | 固定评测 18/18、营养 52/52、蛋白优先级 6/6 | 完成 |
| F04 | 菜谱详情、缩放、替代、做菜历史 | `app/routers/recipes.py`、`app/static/recipe.js`、`recipe-*.js` | `tests/test_recipes_api.py`、`test_sdd_recipes_voice.py`、`e2e/recipe_studio_smoke.py` | 完成 |
| F05 | 记餐、体重、运动、进度、周/月报与购物 | `app/routers/fitness.py`、`shopping.py`、`app/static/progress.js` 等 | `tests/test_fitness.py`、`test_sdd_*.py`、进度/报告 E2E | 完成 |
| F06 | 餐单规划、训练/休息日与份量优化 | `app/services/fitness_plan.py`、`weekly_menu.py` | `tests/test_fitness_plan*.py`、`test_meal_plan_*.py`、`test_diabetes_gl_policy.py`；107 passed/1 skipped 定向集 | 完成 |
| F07 | 健身「今天练什么」与提醒/归档闭环 | `app/services/workout_coach.py`、`app/routers/workout.py` | `tests/test_workout_coach.py`、健身提醒测试、Playwright | 完成 |
| F08 | 医疗病例、慢病规则、今天怎么管与归档 | `app/routers/medical.py`、`app/routers/medical_reminder.py`、`app/services/medical_rules.py`、`app/services/medical_today.py` | `tests/test_medical_reminder.py`、`tests/test_medical_today.py`、病例照片 E2E、13 路由无障碍 | 完成 |
| F09 | 23 个 Function Calling 工具与多轮循环 | `app/services/tools.py`、`agent.py`、`turn_planner.py` | `tests/test_agent.py`、`test_fitness_agent_tools.py`、`test_chat.py` | 完成 |
| F10 | 云端流式 SSE 与失败/降级 | `app/services/llm.py`、`chat_jobs.py`、`app/routers/chat.py` | `tests/test_chat.py`、`test_agent.py`；`evaluation/results/live-ai.json`（历史真实调用记录） | 完成 |
| F11 | 本地聊天快答（不联网、完整回答） | `app/services/local_chat.py`、`app/config.py` | `tests/test_local_chat.py`、`e2e/local_chat_speed_smoke.py`；线上 12 条 275–638ms（前序部署） | 完成 |
| F12 | 首页建议先规则版、模型后台刷新 | `app/services/home_suggestions.py` | `tests/test_one_second_services.py::test_home_suggestions_fast_path_*` | 完成 |
| F13 | 制定菜谱本地草稿、冲突校验与营养诚实 | `app/services/recipe_gen.py`、`app/routers/recipes.py`、`tools.py` | `tests/test_one_second_services.py::test_recipe_generate_*`；线上 245ms | 完成 |
| F14 | 餐单搜索预算与快速优化 | `app/services/fitness_plan.py` | `tests/test_one_second_services.py::test_weekly_plan_with_only_a_few_recipes_is_bounded_and_reports_partial`；线上 764ms | 完成 |
| F15 | 推荐结果持久化“看做法”按钮 | `app/models.py`、`app/services/chat_jobs.py`、`app/static/chat.js`、`app/static/chat.css`、迁移 0018 | `tests/test_local_chat.py`、`test_chat.py`、`test_alembic_migrations.py`；E2E 按钮跳转 | 完成 |
| F16 | 移除默认参考画像、内置菜谱与营养库种子 | `app/database.py`、`data/seed.py`；测试夹具移入 `test_support/` | `tests/test_seed.py`、`tests/test_data_reset.py`、`tests/test_local_chat.py::test_fast_answers_without_default_recipe_or_nutrition_seed`；线上新用户首次注册与空数据验证记录 | 完成 |
| F17 | 普通/健身/医疗模式访问规则 | `app/deps.py`、profile/medical/chat 路由、前端入口、工具层 | `tests/test_mode_access.py`（及定向回归）、线上病例拒绝 343ms | 完成 |
| F18 | 语音输入/TTS、视觉/视频识别与前端上传 | `/ws/voice`、`local_speech.py`、`vision.py`、`video_meal.py`、聊天/工作区 JS | `tests/test_ws_voice.py`、`test_local_speech.py`、`test_vision.py`、`test_sdd_vision.py`、语音/图片 E2E；Windows System.Speech 与 Linux sherpa 离线引擎均覆盖 | 完成 |
| F19 | 工作区融合、共享侧栏、长会话与移动端 | `/ui/health`、`/ui/fitness`、`/ui/recipes`、`app-nav.js`、`conversations.py` | 工作区 E2E、无障碍审计 13 路由 0 issue、13 路由移动/200% 文本检查 | 完成 |
| F20 | 最终测试、提交物与线上验收 | `tests/`、`submission/`、`docs/62-其他非图片入口一秒响应-2026-12-28.md`、`docs/63-推荐菜看做法按钮-2026-12-28.md`、PPT v5 | 全量 871 passed/12 skipped；当前线上 `a0b261cf`；README、SDD v7.3 与提交说明（本轮服务器语音版待上传） | 完成 |
| F21 | HTTP 跨站 Origin 防护 | `app/services/request_origin.py`、`app/middleware.py`、`app/routers/ws.py` | `tests/test_http_origin_guard.py`；线上 Cookie 跨站 403、同源 200；Chromium 同源通过；见 `docs/64` | 完成 |
| F22 | 在线语音识别可用：服务器离线转写 + 浏览器最后兜底 | `app/services/local_speech.py`、`app/routers/voice.py`、`app/main.py`、`app/static/chat.js`、`app/static/browser-speech.js`、`scripts/download_asr_model.py`、`requirements.txt` | 全量 871 passed/12 skipped；强制 sherpa 的定向 16 passed；真实浏览器 `MediaRecorder` + 假麦克风 + 真实后端验证按住说话/语音快问/菜谱语音；Windows 旧链路 E2E 通过；见 `docs/65`、`docs/66`；线上服务器版待上传 | 完成（本地） |

### 3. 交付阶段时间线与提交追溯

| 时间 | 提交/发布 | 内容 | 对应文档/任务 |
|---|---|---|---|
| 2026-12-19～23 | 多个早期 feature/T 任务提交（见 Git 历史） | 账号、推荐、餐单、语音、视觉、健身、医疗、工作区底座 | `docs/01-规格说明书.md`、`docs/02-技术设计文档.md`、`docs/03-任务清单.md`（历史稿）、README 历史记录 |
| 2026-12-24 | `3a12b02b` 等 | 部署副本热修回灌、工作区脚本按标签加载、导航预取、无障碍补齐 | `docs/58-功能融合-2026-12-27.md` 收尾加固 |
| 2026-12-24 | `cf530af` 及前序 | 移除默认画像/菜谱/营养库种子，线上清理数据 | `docs/59-移除默认数据-2026-12-28.md`、F16 |
| 2026-12-28 | `eec6354` | 普通不能看健身档案/病例，健身不能看病例；前后端与工具一致 | `docs/60-模式访问规则-2026-12-28.md`、F17 |
| 2026-12-28 | `e91da0e` / `3b38cfc5` | 本地聊天快答上线，常见问答不调用模型 | `docs/61-本地快答与一秒响应-2026-12-28.md`、F11 |
| 2026-12-28 | `f9fc7e9` / `f5334a94` | 首页/菜谱/周餐单 1 秒快路径，推荐“看做法”按钮与迁移 0018 | `docs/62-其他非图片入口一秒响应-2026-12-28.md`、`docs/63-推荐菜看做法按钮-2026-12-28.md`、F12–F15 |
| 2026-12-28 | 本次提交 | 单一最终 SDD（含规格/设计/任务清单）、README、PPT v5、提交说明 | `submission/`、F20 |
| 2026-12-29 | 安全加固 / `c607dc9f` | 应用层 HTTP Origin 防护：跨站/同站子域拒绝，反代场景用 Sec-Fetch-Site 同源兜底 | `docs/64-HTTP跨站Origin防护-2026-12-29.md`、F21 |
| 2026-12-29 | 语音兜底 / `a0b261cf` | 浏览器 SpeechRecognition 兜底 + `/api/voice/status` + `/api/voice/ask`；线上 WebSocket Cookie 不兼容时语音快问走 HTTP | `docs/65-在线语音识别兜底-2026-12-29.md`、F22 |
| 2026-12-29 | 服务器离线语音（本轮本地上传前） | 浏览器识别在当前网络 `network` 失败；Linux 改用 sherpa-onnx Paraformer 离线模型，`/api/voice/ask-audio` 走 HTTP，模型后台预热；真实浏览器本地链路通过，待上传 | `docs/66-服务器离线语音识别-2026-12-29.md`、F22 |

> 说明：以上为便于答辩追溯列出的代表性提交；完整历史以 `git log --oneline --decorate` 与双远端为准。截图中的 `f9fc7e9` 是功能冻结提交，最终文档提交在其后。

### 4. 需求 → 设计 → 任务 → 测试追踪

| 规格需求 | 设计落点 | 任务 | 验证 |
|---|---|---|---|
| FR-01 账号/会话 | §8 安全；`auth.py`、Cookie/CSRF | F01 | 认证单测、Cookie e2e、401/403/429 契约 |
| FR-02 三方向/档案 | §3.3、§4.1；`profile.py`、`deps.py` | F02/F17 | 模式访问单测、方向切换 E2E、线上病例拒绝 |
| FR-03 推荐/看做法 | §4.2；`chat_jobs.py`、`chat.js`、`models.py` | F03/F15 | 推荐评测 18/18；SSE/历史/按钮单测；浏览器点击 `/ui/recipe/31` |
| FR-04 菜谱生成 | §4.4；`recipe_gen.py`、recipes 路由 | F03/F13 | 本地草稿单测、冲突 400、营养未估算边界；线上 245ms |
| FR-05 餐单 | §4.3；`fitness_plan.py` | F06/F14 | 达标阈值/慢病/多样性/partial 测试；不可达 5 菜 0.485s 本地、764ms 线上 |
| FR-06 记录/报表 | §3、§6；fitness 路由与 progress/report 前端 | F05 | 记餐/撤销/体重/进度/周月报单测与 E2E |
| FR-07 健身 | §4、数据表 workout_*；workout_coach | F07 | 自评/课表/计时/打卡/提醒/归档测试 |
| FR-08 医疗 | §4、数据表 medical_*；medical_today/rules | F08 | 慢病上限、风险提示、行动打卡、归档、照片识别测试 |
| FR-09 Function Calling | §7；`tools.py`、`agent.py` | F09/F10 | 工具白名单/参数/隔离/多轮/SSE 单测；线上工具推荐返回 3 个动作 |
| FR-10 本地快答/1 秒 | §4.1–4.4；`local_chat.py`、`home_suggestions.py`、`fitness_plan.py` | F11–F14 | `test_one_second_services.py`、`test_local_chat.py`、本地 E2E 30–179ms、线上 170–778ms |
| FR-11 语音/TTS | §4.5；`/ws/voice`、`/api/voice/transcribe|ask|ask-audio`、System.Speech、sherpa-onnx、最后兜底浏览器 SpeechRecognition、speechSynthesis | F18/F22 | WS 协议单测、真实 Windows 语音 e2e；sherpa 真模型测试；真实浏览器录音 + 假麦克风 + 真实后端本地 E2E；线上服务器版待上传 |
| FR-12 视觉 | §4.5；`vision.py`、`video_meal.py` | F18 | 图片/OCR/视频帧/确认入账单测与 E2E |
| FR-13 长期记忆 | 数据表 user_memory；工具/路由 | F09 | 记忆增删改查、关闭记忆不注入；用户数据导出/删除 |
| FR-14 首页/导航 | §3、`home_suggestions.py`、工作区前端 | F12/F19 | 规则版即时返回、后台刷新缓存、工作区 E2E、13 路由无障碍 |
| FR-15 查询/工具 | §6–7；web/nutrition/shopping/reminder | F09/F18 | 工具单测、SSRF/营养/购物/提醒测试 |
| FR-16 数据权/安全 | §8；`/api/me/export`、`DELETE /api/me` | F01/F16 | 导出不含密钥、删除 204、旧凭证失效、审计；线上临时账号已删除 |

### 5. 变更同步记录

| 日期 | 变更 | 同步文档/测试 | 状态 |
|---|---|---|---|
| 2026-12-28 | 移除默认空库数据，避免新用户看到虚构画像与菜谱 | `docs/59-移除默认数据-2026-12-28.md`、`tests/test_seed.py`、`tests/test_data_reset.py`、README 顶部更新块 | 完成 |
| 2026-12-28 | 模式访问规则（普通/健身/医疗） | `docs/60-模式访问规则-2026-12-28.md`、`tests/test_mode_access.py`、聊天工具/前端校验 | 完成 |
| 2026-12-28 | 本地聊天快答与 1 秒响应 | `docs/61-本地快答与一秒响应-2026-12-28.md`、`test_local_chat.py`、`local_chat_speed_smoke.py` | 完成 |
| 2026-12-28 | 首页/菜谱/餐单一秒快路径与预算 | `docs/62-其他非图片入口一秒响应-2026-12-28.md`、`test_one_second_services.py`、`other_speed_smoke.py` | 完成 |
| 2026-12-28 | 推荐菜“看做法”按钮与历史持久化 | `docs/63-推荐菜看做法按钮-2026-12-28.md`、迁移 0018、推荐按钮单测/E2E | 完成 |
| 2026-12-28 | 整理最终三件 SDD、README、PPT v5 与提交说明 | `submission/`、README 顶部提交入口、PPT 验收图 | 完成 |
| 2026-12-29 | HTTP 跨站 Origin 防护 | `docs/64-HTTP跨站Origin防护-2026-12-29.md`、`tests/test_http_origin_guard.py`、线上 403/200 验证 | 完成 |
| 2026-12-29 | 服务器侧离线语音识别（本轮待上传） | `docs/66-服务器离线语音识别-2026-12-29.md`、`tests/test_local_speech.py`、`tests/test_sherpa_speech.py`、`tests/test_ws_voice.py`、`e2e/voice_server_http_smoke.py`、README | 本地完成，待上传 |

### 6. 未完成/边界（不冒充完成）

| 项 | 当前状态 | 诚实说明 |
|---|---|---|
| 真实用户访谈/可用性研究 | 未做 | 课程演示使用临时账号与受控夹具，不代表真实用户留存 |
| 临床/注册营养师逐条审校 | 未做 | 蛋白来源 31 条可追溯不等于临床处方；部分 USDA 代理值与疾控网页值需专家复核 |
| 语音跨平台 | Windows 用 System.Speech；Linux 用 sherpa-onnx 离线小模型 | 模型约 82MB，不入 Git，由 `scripts/download_asr_model.py` 获取；部署副本已放置模型。浏览器厂商在线识别经实测在当前网络不可用，仅保留为服务器无引擎时的最后兜底；本轮真实浏览器音频验证尚未上传线上，需用户授权后部署并现场真机麦克风试一次 |
| 后台推送/原生 App/药物提醒 | 未做 | 仅站内提醒，关闭/归档规则明确；不构成医疗监护 |
| 生产级多机/备份加密/合规审计 | 未做/课程外 | Docker/PostgreSQL/Redis 可选能力有测试，但不宣称生产 SLA 或第三方认证 |
