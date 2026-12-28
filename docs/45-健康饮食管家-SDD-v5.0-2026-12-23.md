# 健康饮食管家 · 软件设计说明书（SDD）

> **2026-12-28 归档说明**：本文是 2026-12-27 阶段性 v6.0 文档，文中的 31 工具、0016 迁移号等为当时状态。期末最终提交版三件套见 [submission/SDD/01-规格说明书.md](../submission/SDD/01-规格说明书.md)、[02-技术设计文档.md](../submission/SDD/02-技术设计文档.md)、[03-任务清单.md](../submission/SDD/03-任务清单.md)；当前为 23 工具、26 表、head `0018_chat_recommendations`。

> v6.0 · 2026-12-27 · 软件设计说明书（SDD）

## 1 文档说明

### 1.1 目的与范围
本文档描述健康饮食管家的架构、模块、数据、接口与安全运维设计。系统为本地 Web 应用（原生前端 + FastAPI/SQLModel）：LLM 理解意图并调度工具，确定性规则负责营养计算与安全约束；功能包含饮食建议、菜谱推荐/生成、优质蛋白证据与偏好、饮食与运动记录、周月报、病例录入、健身「今天练什么」每日课表/跟练计时/轻打卡，以及医疗「今天怎么管」每日小行动和每周风险复盘提醒。仅作通用参考，不诊断、不开处方或调整用药；本地语音仅 Windows，提醒仅站内展示；未做生产多机、外部合规审计或临床验证。

### 1.2 设计原则
安全规则优先：医疗红线、过敏原、慢病阈值和营养计算由确定性规则执行，LLM 仅负责理解与表达。数据按用户隔离：以 `user_id`、会话归属或资源可见性约束，导出与删号遵循同一清单。模型与工具解耦：模型只通过白名单工具读写业务数据，工具负责校验、隔离和副作用控制。可降级：LLM 故障走规则兜底，Redis 不可用退回数据库/内存，语音不可用退回文字。本地优先：默认 SQLite，开发与演示不依赖外部中间件。

### 1.3 术语
- **方向/目标/场景**：`profile_direction`=`fitness` 健身 / `healthy` 普通（默认）/ `medical` 医疗健康；`goal`、`fitness_goals`=`gain_weight` 增重 / `gain_muscle` 增肌 / `lose_weight` 减肥 / `lose_fat` 减脂 / `body_recomp` 塑形 / `maintain` 保持；`fitness_scene`=`home` 居家 / `gym` 健身房。
- **健康信息/记忆**：`chronic_tags` 仅 `type2_diabetes`/`hypertension`/`gout`/`hyperlipidemia`（中文归一）；`taste_prefs`=口味画像；`allergens`、`dietary_restrictions` 同义词归一后硬过滤；`memory.kind`=`fact`/`preference`/`goal`/`routine`，每条 ≤240 字、每用户 ≤20 条；`conversation` 含 `title`、`title_is_auto`、归属，自动标题可被首条用户消息设置，手动改名后固定 `false`。
- **估算与证据**：BMR/TDEE 用 Mifflin-St Jeor；GL=碳水 g×GI÷100（估算，非检测）；GI/嘌呤/添加糖按本地估算。优质蛋白主料来自 `data/protein_quality.json`（31 条来源：`usda_fdc` 20 条直接对齐、`usda_fdc_proxy` 8 条同类代理并注明、`cn_cdc` 3 条中国疾控平台网页值，`local_estimate` 0 条）；`protein_fit` 为按每份蛋白估算归一的 0–1 值，不是临床指标。

## 2 总体架构与模块

### 2.1 架构
```
浏览器（原生 HTML/CSS/JS）：/ui 聊天（模式标签、SSE、多对话侧栏、语音/图片）、profile、progress、report、
  shopping、tools、fitness（今天练什么）、health-rules（今天怎么管/病例录入）、recipes/new、my-recipes、favorites、recipe/{id}、settings；
  fetch(JSON/SSE/multipart)、WS /ws/voice、speechSynthesis、固定底部输入区、online-gate
FastAPI（app/main.py）：request_id、脱敏日志、/api/connectivity；deps 做 Cookie/Bearer 鉴权、CSRF、限流；
  routers(25)：认证/档案/对话/记忆/同意/菜谱/健身/健身教练/医疗/医疗提醒/视觉/语音/WS/购物/提醒/数据权/指标等，pantry 仅兼容；
  agent.run_agent ← prompt_registry(system.v6)+tools(31)+turn_planner+user_memory → LLMClient（OpenAI 兼容、流式、重试/用量）；
  services 提供业务规则、推荐/营养/优质蛋白证据、医疗安全/每日行动、健身教练、视觉/语音、RAG、预算/审计；
  SQLModel metadata 26 表 → SQLite（默认）或 PostgreSQL；Alembic 0001~0016；Redis 可选（限流/预算/WS 共享）
外部：LLM、视觉模型、USDA FDC / 中国疾控营养平台、web_search/fetch_webpage；本机：Windows System.Speech。
```
`/api/pantry` 和 `pantry_item` 表仅为已下架冰箱功能保留历史兼容，无界面入口且不在 Agent 工具白名单中；新功能不读取该表。

### 2.2 部署与配置
- **本地开发/Windows 演示**：`APP_ENV=development`，SQLite 或临时库，Redis 可选；`run_local.py --no-browser` 启动，无自动 reload。演示含全部功能，语音转写依赖 Windows System.Speech，不可用退文字。
- **Docker/Linux**：SQLite 或 PostgreSQL（非 root 镜像）；Redis 可选，多 worker 需共享限流/WS/预算；不含 Windows 本地语音，未做多机验证；生产需强 `JWT_SECRET`、TrustedHost、HTTPS 反代。**生产（不在本期）**：建议 PostgreSQL+Redis，`APP_ENV=production`，缺敏感同意时拦截档案写入，无 SLA 或外部合规签署。
- **配置**：`app/config.py` 从环境读 `DATABASE_URL`、`LLM_*`、`VISION_*`、`JWT_*`、`AUTH_COOKIE_ENABLED`、`APP_ENV`、`RATE_LIMIT_BACKEND`/`REDIS_URL`、`AI_*_TOKEN_LIMIT`、`METRICS_SCRAPE_TOKEN`；`.env` 不入库，密钥仅环境注入，不写日志/响应。

### 2.3 模块划分
- **入口/基础**（`main`、`config`、`database`、`deps`、`models`、`schemas`）：路由/静态页、配置、连接、迁移补列与旧消息回填、鉴权/CSRF、SQLModel/Pydantic。
- **路由层**（`app/routers`）：只处理 HTTP/WS/SSE 参数、权限与响应，不承载业务规则；模块清单见 §2.1。
- **智能体**（`agent`、`llm`、`prompt_registry`、`tools`、`turn_planner`、`user_memory`、`home_suggestions`）：循环、流式/重试/用量、prompt hash、31 工具与确认、计划校验、记忆、首页建议。
- **业务服务**（`app/services`）：健身营养与 `workout_coach`（动作库/课表/打卡/提醒）；菜谱与健康（recipe_*、protein_quality、medical_rules、medical_reminder、medical_today、health_diet、food_nutrition、food_data）；视觉与语音（vision、video_meal、local_speech、voice_commands、transcribe_wav.ps1）；平台（auth_cookies、tokens、rate_limit、ai_usage、audit、metrics、tracing、backup、connectivity、scheduler、web、conversations）。
- **前端**（`app/static`）：chat、settings、profile、progress、report、shopping、create-recipe、my-recipes、favorites、recipe、tools、fitness、health-rules 页面及 JS/CSS；公共 app-nav、i18n、locales、tts-voice、online-gate；侧栏对话记录在功能链接下方。

### 2.4 关键流程
- **SSE 对话**：`POST /api/chat` → 鉴权/归属 → 配额预留 → 读最近 10 条（或 `history`）→ `stream_chat(system.v6+memory+plan+tools)` → LLM 输出 text/tool_calls（最多 3 轮，显式计划 4 轮）→ 工具校验/按 `current_user` 执行/回灌并实时发 `tool_call` → 最终文本过健康输出守卫 → 写 assistant、释放预留 → `final`→`[DONE]`；首条用户消息自动命名。
- **模式切换/新对话**：点方向 → `POST /api/profile/direction`（仅模式切换）→ `activeConversationId=null; clearMessages(); showModeGuide()`；发首条消息前 `POST /api/chat/conversations` 建会话，再 `POST /api/chat {message, conversation_id}`。旧消息不删除，首条消息自动命名。
- **优质蛋白优先**：推荐候选先接受过敏原/忌口/慢病/目标/口味硬约束；`data/protein_quality.json` 识别优质蛋白主料并按每份估算 `protein_fit`，偏好开启（默认）时排序加 `0.08 × protein_fit`，理由/徽标只在 `protein_badge` 返回；关闭后 `pfit=0`、不加分、不返回蛋白理由。偏好读写走 `GET/PATCH /api/me/preferences`。
- **今天练什么**：`GET /api/fitness/coach/today` 结合方向/目标、10 秒状态自评（精力/酸痛/疼痛）与可用时长，从 `recovery_10`/`express_10`/`starter_15`/`fatburn_30`/`strength_30`/`daily_30` 选择课表；疼痛/胸闷等返回 `kind=rest` 不排训练并给红旗。20 个动作、6 套课表来自 `data/workout_library.json`；`POST /api/fitness/coach/checkins` 训练或主动恢复日轻打卡（同日 upsert）；`GET /summary` 统计连续天数、周目标、14 天日历与徽章。
- **今天怎么管**：`GET /api/medical/today` 仅 `profile_direction=="medical"` 激活；按 `chronic_tags` 从 `data/medical_actions.json`（糖尿病/高血压/痛风/高脂血症各 3 条通用饮食行动）取最多 4 项，复用 `day_limits`/`day_totals`/`evaluate_day_totals` 生成今日 flag 与状态；`POST /api/medical/today/checkins` 只接受当前动作集合、同日 upsert；返回近 7 天有行动的天数。
- **站内提醒与归档**：健身提醒仅在当前方向 `fitness`、用户主动启用且未归档时显示；医疗每周风险复盘提醒仅在 `medical`、主动启用、未归档且本周未确认时显示（默认周一 09:00，`last_acknowledged_on` 只静音本周）。`POST /api/fitness/coach/archive` 或 `POST /api/medical/archive` 立即关提醒（医疗同时清本周确认），保留历史/打卡/病例/复盘；`restore` 只解除归档，提醒保持关闭，须用户重新启用。两者均写审计；每餐风险 flag 与急症红旗不纳入可关提醒。

### 2.5 连通性与离线门禁
`online-gate.js` 在已加载页监听 `offline`/`online`，每 15s 查 `/api/connectivity`；`navigator.onLine===false` 或服务器不可达时显示 `#offlineGate`，把其它 body 子元素设 `inert` 并启用焦点陷阱，恢复后解除；`/api/connectivity` 仅检查服务器可达性。**无 Service Worker/离线缓存**，新标签页断网不能冷启动；仅覆盖已打开页面的短暂断网。

## 3 数据模型

### 3.1 实体关系
`USER` 1—N 拥有业务记录（会话/消息、记忆、菜谱、收藏、评分、做菜历史、餐食、体重、运动、购物、提醒、AI 用量/预留、审计、RefreshToken、限流桶等），1—1 `AI_QUOTA_LOCK`；`CONVERSATION` 1—N `CHAT_MESSAGE`（应用层关联，`conversation_id` 有索引但无 DB FK）；`RECIPE` 1—N `FAVORITE`/`RECIPE_RATING`/`COOK_HISTORY`；`FOOD_NUTRITION` 为无 user 的全局表；`REVOKED_TOKEN` 仅存 jti。已下架冰箱的 `pantry_item` 为遗留表，仅用于历史兼容、导出与删号。`workout_preference`/`medical_preference` 各与 USER 1—1；`workout_checkin`/`medical_action_checkin` 各按 `(user_id, checkin_date)` 唯一，一人一天一条。

### 3.2 表与键（SQLModel metadata）
| 表 | 键/字段 |
|---|---|
| 账户/安全 | `user`：PK id、UNIQUE `username`(1–20)、自增防 id 复用，含档案/目标/方向/敏感同意版本与时间/`memory_enabled`/`prefer_high_quality_protein`（优质蛋白优先，默认 true）；`refresh_token`：UNIQUE token_hash、user/family 索引（轮换检测重用）；`revoked_token`：PK jti；`rate_limit_bucket`：PK key、过期索引；`audit_event`：PK id、user/action/时间索引，脱敏，含 `feedback.helpful/unhelpful`（无独立 feedback 表） |
| 对话/记忆 | `conversation`：PK id、user 索引，title(40)/title_is_auto/时间；`chat_message`：PK id、user/conversation 索引，role/content/created_at；`user_memory`：PK id、user 索引，kind/content(240)/source/source_message_id/时间，≤20 条由服务层校验 |
| 菜谱 | `recipe`：PK id、owner 索引（内置 NULL、自定义归用户），含 steps/step_images JSON、营养/口味/过敏/慢病字段；`favorite`、`recipe_rating`：UNIQUE(user_id,recipe_id)；`cook_history`：user/recipe 索引、cooked_at |
| 记录/生活 | `meal_log`：user、user+eaten_at 索引，餐次/份数/宏量/扩展营养/风险 flags/来源/图片；`weight_log`：user 索引，kg/时间；`exercise_log`：user、user+logged_at、logged_at 索引，时长/强度/消耗 kcal；`shopping_item`：PK id、user 索引，名称/数量/单位/勾选；`reminder`：PK id、user 索引，文本/时间/完成 |
| 健身习惯（0013–0014） | `workout_preference`：PK id、UNIQUE user_id、`reminder_enabled`(默认 False)、`reminder_time`(默认 19:30)、`reminder_days` JSON(周一至周日 1–7，默认 [1,3,5])、`weekly_goal`(1–7，默认 3)、`archived_at`、时间；`workout_checkin`：PK id、UNIQUE(user_id, checkin_date)、`kind`(workout/rest)、`workout_id`/`workout_name`、`minutes`、`energy_before`、`soreness_before`、`completed_items` JSON、`note`、时间 |
| 医疗行动（0015–0016） | `medical_preference`：PK id、UNIQUE user_id、`reminder_enabled`(默认 False)、`reminder_time`(默认 09:00)、`reminder_weekday`(1–7，默认 1)、`archived_at`、`last_acknowledged_on`、时间；`medical_action_checkin`：PK id、UNIQUE(user_id, checkin_date)、`action_ids` JSON（服务层校验：仅当前计划内、最多 4 项）、时间 |
| 营养/配额 | `food_nutrition`：PK id、UNIQUE `food_name`，每 100g 营养/source/version/证据等级/估算标记；`ai_usage_record`：user/operation/时间索引，token/模型/操作；`ai_quota_reservation`：user/expires/created 索引，原子预扣、TTL；`ai_quota_lock`：PK user_id，行锁 |

`data/protein_quality.json` 是版本化数据文件而非数据库表：31 条来源含别名、每 100g 蛋白、单位克重、默认份量、证据说明/编号与排除词；`protein_fit` 只在推荐时计算，不落库。

时间用带时区 `UTCDateTime`（UTC），前端显示本地时区；JSON 用 `Column(JSON)`（PG 为 jsonb）。`role ∈ user/assistant`；`meal_log.source ∈ manual/voice/ocr/photo/video/recipe 等`；`ai_usage.operation` 为操作名（如 chat/vision/search/recipe_generate）。唯一约束含 `user.username`、`favorite(user_id,recipe_id)`、`recipe_rating(user_id,recipe_id)`、`refresh_token.token_hash`、`food_nutrition.food_name`、`workout_preference.user_id`、`medical_preference.user_id`、`workout_checkin(user_id,checkin_date)`、`medical_action_checkin(user_id,checkin_date)`；数值由 Pydantic 校验；非法 422、权限 401/403、不存在/非本人 404。

### 3.3 删除、事务与保留
- **删除与保留**：`DELETE /api/me`（密码确认）由 `routers/me.py` 显式删全部从属记录（含遗留 PantryItem、健身偏好/打卡、医疗偏好/每日行动打卡）、自有 Recipe 及引用，最后删 User 并 commit，清 auth cookie，写匿名 `privacy.account_deleted`；**无数据库 ON DELETE CASCADE**，会话归属由应用层保证。删号清主库但不清备份（手动、无自动轮换，RPO 目标 ≤24h）；匿名审计保留；无个人数据 TTL。DB 时间 UTC，慢病规则按本地日期统计。
- **迁移与事务**：Alembic 单 head `0016_medical_action_loop`（0001–0016）；0012 给 `user` 加 `prefer_high_quality_protein`；0013 建 `workout_preference`/`workout_checkin`；0014 给 `workout_preference` 加 `archived_at`；0015 建 `medical_preference`（含 `archived_at`/`last_acknowledged_on`）；0016 建 `medical_action_checkin`。SQLite `init_db` 幂等补列/建表并执行 `backfill_legacy_conversations`；旧 `DELETE /api/chat/history` 无参仍可全清。每个工具/路由同一 Session 提交；**跨工具/记录无分布式事务**（`log_meal` 成功后辅助失败不回滚）；通用写不保证幂等；同一天健身/医疗轻打卡按 `(user_id, checkin_date)` 唯一键 upsert；重复餐食不静默合并，可 DELETE 撤销。
- **同意与反馈**：敏感同意状态在 `user.sensitive_consent_version/at`；每次 grant/revoke 写 `audit_event` 的 `privacy.sensitive_consent_granted/revoked`（detail 含 version）。撤回清状态，历史查 `/api/me/audit-log`，**无独立同意历史表/已授予版本列表 API**；撤回不影响此前处理，production 会影响下一次 `PUT /api/profile`（403），dev 不阻断。反馈存为 AuditEvent `feedback.helpful/unhelpful`（detail 可含 message_id/reason），`GET /api/feedback/summary` 按本人事件聚合。

## 4 接口设计

### 4.1 通用约定与错误码
前缀 `/api`；除注册/登录/刷新/health/connectivity/静态外需 Cookie 或 Bearer；Cookie 写请求须 `X-CSRF-Token`=`fridgechef_csrf` Cookie；JSON UTF‑8；成功 2xx/201/204；错误 `{"detail":...}`（422 为 loc/msg/type 数组）；分页 limit/offset（默认 1..200/0..）；429 带 `Retry-After`。路径暂无版本前缀，破坏性变更须新路径或版本头。错误：400 语义；401 认证失败并清 Cookie；403 无权（production 未同意写档案/CSRF 失败）；404 不存在或非本人；413 过大；415 类型不支持；422 校验失败；429 限流/配额；500/503 异常或上游失败，不返堆栈/密钥。

### 4.2 关键端点
- **对话 `POST /api/chat`**：请求 `{message, conversation_id?}`（id 可省，续最新或新建；`history`≤20 条仅兼容）。响应 SSE 帧 `data: <JSON>\n\n`，终止 `[DONE]`。事件：`delta{content}`；`tool_call{name,args,summary}`（已执行工具与脱敏摘要，失败回灌 result）；`final{content,tools_used[],engine:"llm|rule|web",message_id|null,conversation_id,conversation_title}`；`error{message}`（后仍 `[DONE]`，流前错误走 HTTP JSON）。`final` 后必 `[DONE]`，缺 final 不算成功；`tool_call` 不并行，工具完成后发。`run_agent` 的 text/tool_call/done 映射为 delta/tool_call/final（failed→error/规则兜底）；`args` 解析失败转为错误结果；不暴露内部事件，旧客户端忽略新增字段。
- **会话**：`GET /api/chat/conversations`（本人，updated_at desc,id desc）；`POST` 无 body→201「新对话」且 `title_is_auto=true`；`PATCH /{id} {title}`（trim 1..40）→200 且 `title_is_auto=false`，空/超长 422，非本人 404；`GET /api/chat/history?limit=50&conversation_id=12`（缺省最新，他人/不存在 404，limit 1..200）；`DELETE /api/chat/history[?conversation_id=]`（无参全清，带参仅删本人该会话）；`/api/chat/suggestions` 返回 suggestions/plan_suggestions/rotating_copy。
- **反馈/做菜/RAG/同意/数据权**：`POST /api/feedback`→201，`GET /api/feedback/summary` 返回本人计数；`POST/GET /api/cook-history` 记录/列表；`POST /api/recipe-rag/ask` 本地检索，`/api/recipes/{id}/cooking-ask`、`/cooking-guide` 为烹饪陪伴；`GET/POST /api/consent/sensitive` 查/改同意并写审计；`GET /api/me/export` 导出个人数据（不含密码哈希/token）；`DELETE /api/me {password}`→204/401，清 Cookie 并失效旧凭证；`/api/me/audit-log`、`/api/me/ai-usage` 查审计与预算；`/api/metrics` 与 prometheus 需登录（后者也可用 `METRICS_SCRAPE_TOKEN`），抓取视图无个人预算。
- **其他资源组**（完整见 `/openapi.json`）：认证、档案（profile/direction/targets）、推荐偏好（`GET/PATCH /api/me/preferences` 读写 `prefer_high_quality_protein`）、菜谱（查询/推荐/生成/自制/我的/识别、收藏/评分/缩放/替代/替换/烹饪问答）、健身记录（meals/weight/workouts/progress/report/exercises/daily-advice/day-targets/meal-plan/shopping-list）、健身教练（`/api/fitness/coach/exercises|today|summary|checkins|preferences|archive|restore`）、医疗（`/api/medical/reminder|reminder/preferences|reminder/acknowledge|archive|restore|today|today/checkins`）、营养搜索、视觉、语音（含 WS /ws/voice）、购物/提醒、health、connectivity。

### 4.3 并发、幂等与限流
无请求级 Idempotency-Key 或重试幂等映射；前端 `busy` 只防同页连点。多标签/网络重试可重复写 meal 等；接口返回 201 与新 id，可用 DELETE/PATCH 撤销/修正。健身/医疗每日轻打卡按唯一 `(user_id, checkin_date)` upsert（医疗仅接受当前计划内动作）；提醒偏好/本周确认/归档为幂等状态更新。AI 配额用 `ai_quota_lock` 行锁与 reservation TTL 串行化，超限 429+`Retry-After`。限流：注册等 30/min、登录 10/min、AI 20/min，可配置；默认数据库，Redis 可选，不可用退回内存；未提供 `X-RateLimit-Limit/Remaining` 响应头。

## 5 安全、隐私与运维设计

### 5.1 信任边界与威胁模型
| 威胁 | 设计控制与残余风险 |
|---|---|
| 身份冒用/越权 | bcrypt、短时 Access JWT、Refresh 轮换与重用检测、`token_version` 全局登出、Cookie HttpOnly/SameSite + CSRF double-submit；查询按 `current_user`/`conversation_id` 过滤，非本人 404 并校验可见性。残余：无 MFA，TLS/反代/Cookie 属性由部署配置，`conversation_id` 为应用层约束（无 DB FK）。 |
| 提示注入/记忆投毒/工具滥用 | 外部内容只当数据；系统提示+输出守卫+医疗红线；工具白名单、JSON Schema、用户隔离；`recipe_rag` 只做本地检索；记忆可查/删/关、≤20 条、带 source；`save_custom_recipe` 两阶段确认（token 绑用户/草稿 fingerprint，TTL 900s）。残余：模型不保证遵循约束，缺独立对抗评估；记忆无独立审核/来源净化，不可当可信医疗信息；除保存菜谱外无统一人工确认；确认 token 在进程内，重启/多 worker 丢失。 |
| 预算/成本滥用 | 每用户 `ai_quota_lock` 行锁、日/月 token 限额、原子 reservation、429+`Retry-After`、请求限流。残余：断连/超时已消耗 token 可能未入账；无供应商账单核对。 |
| 上传/SSRF/外网 | 上传白名单（JPEG/PNG/WebP 及受限视频）、大小/像素/帧数/时长限制；Pillow 安全解码、拒 TIFF、限 EXIF；抓取仅 http/https、拒 localhost/私网/元数据、DNS pin、查重定向、限时；失败显式报错并降级。残余：Pillow CVE-2026-137940 为已记录豁免风险，无恶意文件沙箱，外网可用性不可控。 |
| 数据泄漏/密钥/医疗安全 | 日志脱敏；导出不含密码哈希/token；`.env` 不入库；metrics 需登录或 scrape token；不保留 EXIF/GPS，原图临时处理。`screen_health_question` 前置拦截、`guard_health_output` 后置守卫、慢病阈值与过敏原过滤、固定就医话术与免责声明；健身对疼痛/胸闷等只返回休息与红旗提示；医疗小行动为通用自我管理，不诊断/不改药；每周提醒默认关闭且仅站内，每餐风险 flag 与急症红旗始终即时展示。残余：无外部合规审计/DPA，备份未加密；无临床签署，GI/嘌呤为估算，不能覆盖真实共病/孕期/术后，用户仍可能误读。 |

### 5.2 同意、隐私与合规边界
遵循最小必要：敏感信息仅在 `memory_enabled`、同意开关与请求上下文中使用，不用于广告或训练。同意状态在 `user.sensitive_consent_version/at`；grant/revoke 写 `audit_event` 的 `privacy.sensitive_consent_granted/revoked`（detail 含 version）；撤回清状态，历史查 `/api/me/audit-log`；production 缺同意时 `PUT /api/profile` 403，开发/演示不阻断。导出/删号见 §4.2；删号不清旧备份，匿名 `privacy.account_deleted` 审计保留，无个人 TTL。医疗模式仅通用参考，不诊断/处方；审计元数据 action/outcome/request_id/client_ip/detail（≤500）脱敏，不记密码/token/健康正文。

### 5.3 认证、CSRF、SSRF 与上传策略
用户 1–20 字唯一，密码 8–72 字 bcrypt；Access JWT 短时，Refresh 轮换并检测重用，`token_version` 支持全局登出；Bearer 或 HttpOnly Cookie；Cookie 写请求须 `X-CSRF-Token`=`fridgechef_csrf` Cookie；`AUTH_COOKIE_ENABLED` 本地默认关、演示/生产开。限流：注册等 30/min、登录 10/min、AI 20/min；DB 默认，Redis 可选，不可用退回内存；超限 429+`Retry-After`。SSRF：抓取仅 http/https，拒 localhost/私网/元数据，DNS pin 后连，查重定向并限时，网页内容进模型前标注数据边界。上传：vision/voice 接受 multipart/base64，白名单 MIME、大小/像素/帧数/时长限制；Pillow 安全处理，拒 TIFF，不持久化 EXIF GPS；未同意外发前不调第三方视觉模型。`memory_enabled=False` 不注入且不暴露记忆工具；`PATCH /api/memory/settings` 写审计；失败/满明确报错，不丢旧条目。

### 5.4 并发、一致性与运维
AI 配额：`ai_quota_lock` 行锁 `UPDATE` 串行化（SQLite 写锁/PG 行锁），日/月已用+预留原子写 `ai_quota_reservation`（TTL），`finally` 异步释放，过期清理，预算耗尽 429+`Retry-After`。跨工具无同一事务，通用写不保证幂等。客户端断开时 Starlette 取消生成器并释放 reservation；已产生用量可能来不及入账，未完成 assistant 通常不落库；前端出错保留已到达文本；无读取超时/自动重试。同页 `busy` 防重；多标签/多设备可并发写同一用户数据，无乐观锁/幂等键，不静默合并，可撤销/删除。记忆写入应用层事务计数/串行化，无 DB CHECK，并发下为尽力保证；单机低并发，非生产强一致。每请求 `request_id`；`metrics.py` 记录请求、LLM 延迟/失败/用量、工具失败、计划检查、反馈计数、429/5xx；`tracing` 输出 span；`/api/metrics` 需登录，Prometheus 需登录或 `METRICS_SCRAPE_TOKEN`。`backup.py` 做 SQLite 在线备份（integrity_check 后原子替换），`restore_sqlite` 拒覆盖；仅 SQLite，未做 PG 备份/PITR；备份手动、无定时/异地/加密/保留。Alembic 0001–0016 单 head，downgrade 可回退；`init_db` 幂等并回填旧消息；`.env`/Secret 不入库，密钥仅环境注入；生产 HTTPS/Cookie 属性/TLS 由反代配置。站内健身/医疗提醒不做后台或原生推送，不构成医疗监护。
