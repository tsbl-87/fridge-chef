# 健康饮食管家 · 软件设计说明书（SDD）

| 项目 | 内容 |
|---|---|
| 文档版本 | v5.1 |
| 日期 | 2026-12-24 |
| 文档类型 | 软件设计说明书（SDD） |
| 系统名称 | 健康饮食管家 |

## 1. 文档说明

### 1.1 目的与范围

本文档描述健康饮食管家的总体架构、模块划分、数据设计、接口设计与安全运维设计，供开发、维护和评审使用。系统是本地运行的 Web 应用：浏览器端使用原生 HTML/CSS/JS，服务端使用 FastAPI + SQLModel，将大语言模型的自然语言理解与确定性业务规则结合，提供饮食建议、菜谱推荐与生成、饮食/运动记录、周月报、病例录入及慢病饮食提醒。

设计范围与边界：系统提供通用饮食与运动参考，不做疾病诊断、处方、药物调整或检查结果解读；本地语音转写仅支持 Windows 本机；尚未实现生产级多机部署、外部合规审计或临床验证。

### 1.2 设计原则

- **安全规则优先**：医疗红线、过敏原、慢病阈值和营养计算由确定性规则执行，大语言模型负责理解意图与组织回答。
- **数据按用户隔离**：业务数据以 `user_id`、会话归属或资源可见性约束，导出与删号遵循同一数据清单。
- **模型与工具解耦**：模型只通过白名单工具读写业务数据；工具负责参数校验、用户隔离与副作用控制，模型不直接访问数据库。
- **可降级**：模型不可用时由规则引擎兜底；Redis 不可用时退回数据库/内存限流；语音不可用时退回文字输入。
- **本地优先**：默认 SQLite；开发与演示不依赖外部中间件即可启动。

### 1.3 术语

| 术语/字段 | 值域与定义 |
|---|---|
| `profile_direction` | `fitness` 健身 / `healthy` 普通（默认） / `medical` 医疗健康；三者同级 |
| `goal`、`fitness_goals` | `gain_weight` 增重、`gain_muscle` 增肌、`lose_weight` 减肥、`lose_fat` 减脂、`body_recomp` 塑形、`maintain` 保持 |
| `fitness_scene` | `home` 居家 / `gym` 健身房 |
| `chronic_tags` | `type2_diabetes` 2 型糖尿病、`hypertension` 高血压、`gout` 痛风、`hyperlipidemia` 高血脂（支持中文别名归一） |
| `taste_prefs` | 香辣、清淡、酸甜、烧烤、汤羹等口味标签，用于推荐画像 |
| `allergens`、`dietary_restrictions` | 过敏原与忌口；同义词归一并作为硬过滤条件 |
| 记忆类型 `kind` | `fact` 事实 / `preference` 偏好 / `goal` 目标 / `routine` 习惯；每条 ≤240 字，每用户 ≤20 条 |
| BMR / TDEE | Mifflin-St Jeor 基础代谢率 / 总能量消耗估算 |
| GL | 估算血糖负荷 = 碳水克数 × GI ÷ 100；不是临床检测值 |
| 证据等级 | `fdc_matched` USDA 匹配 / `fdc_proxy` USDA 近似 / `local_estimate` 本地估算；GI、嘌呤、添加糖按本地估算口径 |
| `conversation` | 每条对话有标题、`title_is_auto` 标记和归属；`title_is_auto=true` 时可被首条用户消息自动命名，手动改名后固定为 `false` |

---

## 2. 总体架构与模块

### 2.1 架构图

```
浏览器（原生 HTML/CSS/JS，无构建步骤）
  ├─ /ui 聊天（模式标签、SSE、多对话侧栏、语音/图片输入）
  ├─ /ui/profile /ui/progress /ui/report /ui/shopping /ui/tools /ui/health-rules
  ├─ /ui/recipes/new /ui/my-recipes /ui/favorites /ui/recipe/{id} /ui/settings
  ├─ fetch JSON/SSE/multipart、WebSocket /ws/voice、speechSynthesis TTS
  └─ 固定底部输入区；已打开页面的 online-gate 断网门禁
                │
FastAPI（app/main.py）+ 中间件：request_id、脱敏访问日志、连通性 /api/connectivity
  ├─ deps：Cookie/Bearer 鉴权、CSRF（Cookie 写请求）、限流
  ├─ routers（23）：auth / profile / chat / memory / consent / recipes / pantry（遗留兼容）/ fitness /
  │   medical / health-diet / vision / voice / ws / shopping / reminders / cook_history / feedback / recipe_rag /
  │   food_data / web / exercise / me / metrics
  ├─ 智能体：agent.run_agent ← prompt_registry(system.v4) + tools(31) + turn_planner + user_memory
  │    └─ LLMClient（OpenAI 兼容、流式、用量/重试）→ 外部文本/视觉模型
  ├─ services：见 §2.3；业务规则、推荐、营养、医疗安全、视觉、语音、RAG、限流与预算
  └─ 持久化：SQLModel → SQLite（本地默认）或 PostgreSQL；Alembic 0001~0011；可选 Redis（限流/预算/WS 共享状态）
外部：LLM、视觉模型、USDA FDC、web_search/fetch_webpage；本机：Windows System.Speech（D0 转写）
```

说明：`/api/pantry` 与 `pantry_item` 表仅为已下架冰箱功能保留历史数据兼容，不再有界面入口，也不在 Agent 工具白名单中；新功能不从该表读取数据。

### 2.2 部署与配置矩阵

| 环境 | 数据库 | 限流/缓存 | `APP_ENV` | 用途与注意 |
|---|---|---|---|---|
| 本地开发 | SQLite 文件（`data/fridgechef.db`）或临时库 | 默认 database；Redis 可选 | development（默认） | `run_local.py --no-browser` 启动；无自动 reload，改代码后重启 |
| Windows 本机演示 | SQLite | 默认 database 或 Redis | development | 全部功能；本地语音转写依赖 Windows System.Speech，不可用时退文字输入 |
| Docker/Linux | SQLite 或 PostgreSQL（非 root 镜像） | Redis 可选；多 worker 需 Redis 共享限流/WS/预算 | 按部署设置 | 不含 Windows 本地语音；未做多机生产验证；生产需强 JWT_SECRET、TrustedHost、HTTPS 反代 |
| 生产（不在本期） | 建议 PostgreSQL | 需 Redis 共享状态 | production | 敏感同意缺失时拦截档案写入；无正式 SLA 或外部合规签署 |

配置：`app/config.py` 读取环境（`DATABASE_URL`、`LLM_BASE_URL/API_KEY/MODEL`、`VISION_*`、`JWT_SECRET`、`JWT_EXPIRE_MINUTES`、`AUTH_COOKIE_ENABLED`、`APP_ENV`、`RATE_LIMIT_BACKEND/REDIS_URL`、`AI_DAILY_TOKEN_LIMIT`、`AI_MONTHLY_TOKEN_LIMIT`、`METRICS_SCRAPE_TOKEN` 等）；`.env` 不入库。密钥只通过环境/Secret 注入，不写日志/响应。

### 2.3 模块划分

| 层/文件 | 职责 |
|---|---|
| `app/main.py`、`app/config.py`、`app/database.py`、`app/deps.py`、`app/models.py`、`app/schemas.py` | 入口/路由挂载/静态/文档页；配置校验；连接与迁移/补列/旧消息回填；鉴权依赖/CSRF；SQLModel 模型与 Pydantic schema |
| **routers**：`auth.py` `profile.py` `chat.py` `memory.py` `consent.py` `recipes.py` `fitness.py` `medical.py` `health_diet.py` `vision.py` `voice.py` `ws.py` `shopping.py` `reminders.py` `cook_history.py` `feedback.py` `recipe_rag.py` `food_data.py` `web.py` `exercise.py` `me.py` `metrics.py`；`pantry.py` 仅保留旧数据兼容接口 | HTTP/WS/SSE 接口层；参数/权限/响应；不承载业务规则 |
| **services**：`agent.py` `llm.py` `prompt_registry.py` `tools.py` `turn_planner.py` `user_memory.py` `home_suggestions.py` | 智能体循环、模型流式/重试/用量、prompt hash、31 个工具及确认、计划验证、记忆、首页建议 |
| `fitness.py` `adaptive_tdee.py` `fitness_advice.py` `fitness_plan.py` `exercise_engine.py` `nutrition_context.py` `diet_stats.py` `weekly_report.py` | 档案目标/自适应 TDEE、动作库/建议、餐单、运动消耗、营养上下文、日报/周报/月报 |
| `recipe_engine.py` `recipe_gen.py` `recipe_helper.py` `recipe_rag.py` `recipe_replace.py` `recipe_research.py` `cooking_companion.py` `favorite_profile.py` `food_nutrition.py` `food_data.py` `health_diet.py` `medical_rules.py` | 推荐/生成/检索/替换/陪伴、收藏画像、本地营养库、USDA/联网研究、慢病规则与安全护栏 |
| `vision.py` `video_meal.py` `local_speech.py` `voice_commands.py` `transcribe_wav.ps1` | 图片校验/OCR/新鲜度、视频抽帧、Windows System.Speech 转写、语音命令 |
| `auth_cookies.py` `tokens.py` `rate_limit.py` `ai_usage.py` `audit.py` `metrics.py` `tracing.py` `logging_setup.py` `backup.py` `connectivity.py` `scheduler.py` `web.py` `conversations.py` | Cookie/CSRF、JWT/刷新、限流、AI 预算/锁、审计/指标/追踪/日志、备份、连通性、定时提醒扫描、联网、对话标题与归属 |
| **前端页面**：`app/static/chat.html`、`settings.html`、`profile.html`、`progress.html`、`report.html`、`shopping.html`、`create-recipe.html`、`my-recipes.html`、`favorites.html`、`recipe.html`、`tools.html`、`health-rules.html`（病例录入）及对应 `.js/.css`；公共 `app-nav.js`、`i18n.js`、`locales/`、`tts-voice.js`、`online-gate.js` | 页面、交互、SSE/WS、导出入口；侧栏对话记录位于功能链接下方 |

### 2.4 关键时序图（Mermaid）

**SSE 对话时序（契约见 §4.3）**

```mermaid
sequenceDiagram
    participant B as 浏览器
    participant A as FastAPI /api/chat
    participant C as Conversation/ChatMessage DB
    participant L as LLM（兼容流式）
    participant T as tools（31）
    B->>A: POST {message, conversation_id?} (Cookie+Bearer/CSRF)
    A->>A: 鉴权/归属校验 → AI 配额原子预留
    A->>C: 取 conversation 最近 10 条上下文（或 payload.history）
    A-->>B: 200 SSE（delta/tool_call/final/error + [DONE]）
    A->>C: 首条用户消息：maybe_set_auto_title + 写用户消息 + updated_at
    A->>L: stream_chat(system.v4 + history + memory + plan + tools)
    L-->>A: text / tool_calls（最多 3 轮；有 plan 4 轮）
    A->>T: schema 校验 → current_user 执行 → 结果回灌
    A-->>B: data:{"type":"tool_call","name":...}
    L-->>A: 最终文本 → 健康输出守卫
    A->>C: 写 assistant（conversation_id）、更新 updated_at
    A-->>B: data:{"type":"final","conversation_id":...}
    A-->>B: data:[DONE]
    A->>A: finally release_ai_reservation_async（TTL 过期兜底）
```

**模式切换/新对话时序（保留旧对话）**

```mermaid
sequenceDiagram
    participant U as 用户
    participant J as chat.js
    participant P as /api/profile/direction
    participant C as /api/chat/conversations
    U->>J: 点击 健身/普通/医疗健康（或 新对话）
    J->>P: POST {direction}（仅模式切换；新对话不调）
    P-->>J: direction
    J->>J: activeConversationId=null; clearMessages(); showModeGuide()
    J->>J: renderConversations（旧对话仍在侧栏，无 active）
    U->>J: 发送首条问题
    J->>C: POST /api/chat/conversations → 新会话 id
    J->>J: POST /api/chat {message, conversation_id}
    Note over J,C: 旧会话消息不被删除；首条消息自动生成新会话标题
```

### 2.5 连通性与离线门禁

`app/static/online-gate.js` 在已经加载并运行的页面中监听 `offline`/`online`，每 15 秒检查 `/api/connectivity`；当 `navigator.onLine === false` 或服务器不可达时显示 `#offlineGate`，将其它 body 子元素设为 `inert`、启用焦点陷阱，恢复连接后自动解除。`/api/connectivity` 只用于检测服务器是否可达，不用于离线启动。

设计边界：没有 Service Worker 或离线缓存，新标签页在断网时无法冷启动；离线能力仅覆盖“已打开页面短暂断网”场景。页面脚本未加载时门禁不可用。

## 3. 数据模型

### 3.1 ER 图（实体-关系主图；箭头方向=外键指向）

```mermaid
erDiagram
    USER ||--o{ CONVERSATION : has
    USER ||--o{ CHAT_MESSAGE : owns
    CONVERSATION ||--o{ CHAT_MESSAGE : groups
    USER ||--o{ USER_MEMORY : remembers
    USER ||--o{ SHOPPING_ITEM : lists
    USER ||--o{ REMINDER : sets
    USER ||--o{ FAVORITE : saves
    USER ||--o{ RECIPE_RATING : rates
    USER ||--o{ COOK_HISTORY : cooked
    USER ||--o{ MEAL_LOG : eats
    USER ||--o{ WEIGHT_LOG : weighs
    USER ||--o{ EXERCISE_LOG : trains
    USER ||--o{ AI_USAGE_RECORD : consumes
    USER ||--o{ AI_QUOTA_RESERVATION : reserves
    USER ||--|| AI_QUOTA_LOCK : locks
    USER ||--o{ AUDIT_EVENT : audits
    USER ||--o{ REFRESH_TOKEN : refreshes
    USER ||--o{ RATE_LIMIT_BUCKET : limits
    USER ||--o{ RECIPE : owns
    RECIPE ||--o{ FAVORITE : favorited
    RECIPE ||--o{ RECIPE_RATING : rated
    RECIPE ||--o{ COOK_HISTORY : cooked
```

> 说明：`CONVERSATION ||--o{ CHAT_MESSAGE` 是**应用层逻辑关联**；`chat_message.conversation_id` 建了索引/可空，但迁移 0011 未加数据库外键约束（应用在切换/清理/删除时保证归属），见 §3.4。未画出的一对多如 `REVOKED_TOKEN` 仅存 jti，不依赖用户外键。`food_nutrition` 为无 user 的全局参考表；`ai_*` / `audit_event` 不随用户删除的匿名审计需看 §3.4。 另有已下架冰箱功能的遗留表 `pantry_item`，仅用于历史数据兼容、导出与账号删除，不属于现行设计范围。

### 3.2 表清单、键与索引（摘自 SQLModel metadata）

| 表 | 主键/唯一/索引（关键） | 说明 |
|---|---|---|
| `user` | PK id；UNIQUE `username`(1–20)；`ix_user_username`；SQLite AUTOINCREMENT 防 id 复用 | 账号、档案、偏好、目标、方向、同意状态（version/at）、memory_enabled 等宽表 |
| `conversation` | PK id；`ix_conversation_user_id` | user_id、title VARCHAR(40)、title_is_auto、created_at/updated_at（UTC） |
| `chat_message` | PK id；`ix_user_id`；`ix_conversation_id`；无 DB FK | role user/assistant、content、created_at；按 conversation_id 隔离 |
| `user_memory` | PK id；`ix_user_id` | kind/content(240)/source(来源标记)/source_message_id/created_at/updated_at；20 条上限由服务层校验 |
| `recipe` | PK id；`ix_owner_id` | 内置 owner_id NULL，自定义 owner_id 用户；steps/step_images JSON、营养、口味/过敏/慢病字段 |
| `favorite` | PK id；UNIQUE(user_id,recipe_id)；索引 user/recipe | group_name/note；重复收藏冲突 |
| `recipe_rating` | PK id；UNIQUE(user_id,recipe_id)；索引 user/recipe | 1–5 星与评分反馈 |
| `cook_history` | PK id；`ix_user_id`；`ix_recipe_id` | 做菜记录 cooked_at |
| `meal_log` | PK id；`ix_user_id`；`ix_user_eaten_at` | 餐次/份数/宏量与扩展营养/风险 flags/来源/图片 |
| `weight_log` | PK id；`ix_user_id` | kg/时间 |
| `exercise_log` | PK id；`ix_user_id`；`ix_user_logged_at`；`ix_logged_at` | 时长/强度/消耗 kcal 等 |
| `shopping_item` | PK id；`ix_user_id` | 名称/数量/单位/已勾选 |
| `reminder` | PK id；`ix_user_id` | 文本/时间/完成状态 |
| `food_nutrition` | PK id；UNIQUE `food_name` | 每 100g 营养、source/version/证据等级/估算标记 |
| `ai_usage_record` | PK id；索引 user/operation/created_at | token 用量、模型、operation |
| `ai_quota_reservation` | PK id；索引 user/expires_at/created_at | 原子预扣 token、TTL |
| `ai_quota_lock` | PK user_id | 用户行锁串行化预算预留 |
| `audit_event` | PK id；索引 user/action/created_at | 脱敏审计，含反馈 `feedback.helpful/unhelpful`（无独立 feedback 表） |
| `refresh_token` | PK id；UNIQUE token_hash；索引 user/family_id | 刷新轮换检测重用 |
| `revoked_token` | PK jti | access token 吊销 |
| `rate_limit_bucket` | PK key；`ix_expires_at` | DB 限流计数窗口 |
| `user_memory`、`recipe` 等表的时间均使用 UTC 带时区 `UTCDateTime`（模型注释/`utcnow()` 默认 UTC）；JSON 字段由 SQLModel `Column(JSON)`（PG jsonb) 保存 |  |  |

### 3.3 枚举/约束字典（与代码一致）

`role ∈ user/assistant`；`conversation.title_is_auto` 布尔；`memory.kind ∈ fact/preference/goal/routine`；`profile_direction ∈ fitness/healthy/medical`；`goal/fitness_goals ∈`（见 §1.3）；`chronic_tags` 仅四种归一码（中文别名归一）；`source` meal_log ∈ manual/voice/ocr/photo/video/recipe 等；`ai_usage.operation` 为实际调用操作名（如 chat/vision/search/recipe_generate）；唯一约束只有 `user.username`、`favorite(user_id,recipe_id)`、`recipe_rating(user_id,recipe_id)`、`refresh_token.token_hash`、`food_nutrition.food_name` 等（详见模型定义与 §3.2）。数值字段均非负/范围由 Pydantic 输入层校验；业务不合法返回 422，权限失败 401/403，资源不存在/非本人 404。

### 3.4 删除级联、事务与保留

- **账号删除（`DELETE /api/me`，密码确认）**：应用层在 `app/routers/me.py` 显式 `delete(...)`：Favorite、PantryItem（遗留兼容表）、ShoppingItem、Reminder、CookHistory、ChatMessage、Conversation、UserMemory、MealLog、ExerciseLog、WeightLog、RecipeRating、AIUsageRecord、AIQuotaReservation、AIQuotaLock、RefreshToken、AuditEvent，再删自有 Recipe 及引用、最后 `session.delete(user)`、commit；清除 auth cookies，随后写一条无 user_id 的匿名 `privacy.account_deleted`。**不是数据库 ON DELETE CASCADE**：SQLite 外键不依赖级联；Conversation→ChatMessage 逻辑外键由应用保证。
- **旧数据迁移**：`0011_conversations` 建 `conversation`，加 `chat_message.conversation_id`+索引，把 null conversation_id 的旧消息按 user 分组插入「历史对话」并回填；SQLite `init_db` 幂等补列 + `backfill_legacy_conversations`。旧版本 `DELETE /api/chat/history` 无参仍可全清；前端新对话不再调它。
- **事务边界**：每个工具/路由用 SQLModel Session 同一事务 commit；**跨工具/跨记录没有分布式事务**（如 `log_meal` 成功而之后的辅助更新失败，不会自动回滚前一步）。重试不保证写操作幂等；调用方应查看工具结果，不自动重试已成功写操作。用户重复提交的餐食不静默合并，可由 DELETE 撤销。
- **时间**：DB 时间一律 UTC；前端显示本地时区；慢病规则按用户本地日期统计（`medical_rules` 按本地日期处理）。
- **保留**：主库删号即清；备份保留/轮换未实现（手动备份，RPO 目标 ≤24h）；审计匿名删除事件保留；不设个人数据自动 TTL 或账户休眠删除。
- **同意历史**：当前状态在 `user.sensitive_consent_version/at`；每次 grant/revoke 写 `audit_event` 的 `privacy.sensitive_consent_granted/revoked`（detail 含 version，created_at 为事件时间）。撤回清 user 两字段；历史需查 `/api/me/audit-log`，**无独立同意历史表/已授予版本列表 API**。撤回不影响此前处理；在 production 下影响下一次 `PUT /api/profile` 的 403，dev 不阻断。
- **反馈**：无独立 feedback 表；AuditEvent `feedback.helpful`/`feedback.unhelpful`，detail 可含 message_id/reason；`feedback/summary` 从本人的这些审计事件聚合。

## 4. 接口设计

通用：前缀 `/api`；除注册/登录/刷新/health/connectivity/静态之外需 Cookie（Access）+ 写请求 `X-CSRF-Token`（等于 `fridgechef_csrf` Cookie）或 Bearer；JSON UTF-8（推荐响应含 UTF-8）；成功 2xx/201/204，错误用 FastAPI `{"detail": ...}`（校验错误 `detail` 为数组 `loc/msg/type`）；分页 `limit`/`offset` 边界见每端点（默认 1..200/0..）；列表按 id 升序或注明；限流 429 带 `Retry-After` 秒；**当前路径未带版本前缀；未来破坏性变更须使用新路径或版本头，当前未实现版本协商策略。**

### 4.1 错误码矩阵

| HTTP | 情形 | 响应体示例 |
|---|---|---|
| 400 | 参数语义不合法/业务错误（如未命中搜索） | `{"detail":"..."}` |
| 401 | 未登录、token 过期/吊销、密码错误 | `{"detail":"登录已过期..."}`, 清除 auth cookie（随实现） |
| 403 | 已登录但无权（如 production 未敏感同意写档案、CSRF 失败） | `{"detail":"请先在设置页勾选..."}` |
| 404 | 资源不存在或不属于当前用户（聊天对话/消息/菜谱/运动记录等） | `{"detail":"对话不存在"}`, `{"detail":"聊天消息不存在或不属于你"}` |
| 413/415/422 | 上传过大/类型不支持/校验失败 | 413/415 `{"detail":...}`；422 `{"detail":[{"type":"...","loc":["body","field"],"msg":"...","input":...}]}` |
| 429 | 限流/配额/锁占用 | `{"detail":"AI 额度..."}` + `Retry-After: <seconds>`（自然日/月/窗口） |
| 500/503 | 未预期异常/预算锁暂不可用/上游不可用 | 不返回堆栈/密钥；`{"detail":"...请稍后再试"}` |

### 4.2 关键端点契约（示例）

**A. 对话：`POST /api/chat`（SSE）**
Request：
```json
{"message":"今天晚餐吃什么？","conversation_id":12}
```
`conversation_id` 可省略（兼容旧：续最新会话；若都无则新建）。`history` 可显式传≤20 条（仅兼容旧客户端，正常前端不传）。
Response `text/event-stream`；每个帧 `data: <JSON>\n\n`，终止 `data: [DONE]\n\n`；事件：

| type | 字段 | 说明 |
|---|---|---|
| `delta` | `content:string` | 模型流式文本片段，可多条 |
| `tool_call` | `name:string,args:object,summary:string` | 已执行工具与脱敏摘要；失败也以 result 回灌，不直接向客户端抛栈 |
| `final` | `content:string,tools_used:string[],engine:"llm"|"rule"|"web",message_id:int|null,conversation_id:int,conversation_title:string` | 最终内容与来源/落库 id/所属会话 |
| `error` | `message:string` | 流内可恢复/降级提示；之后仍有 `[DONE]`（最终以 `final` 或没有 final 的 error+DONE 结束） |

**B. 对话列表与重命名**（全部需登录，只能访问自己的 conversation）：
- `GET /api/chat/conversations` → `200 [{"id":1,"title":"今天吃什么","title_is_auto":true,"created_at":"2026-12-23T02:59:09Z","updated_at":"..."}]`（按 updated_at desc,id desc）。
- `POST /api/chat/conversations`（无 body）→ `201 {"id":..,"title":"新对话","title_is_auto":true,...}`。
- `PATCH /api/chat/conversations/{conversation_id}` body `{"title":"我的早餐记录"}`（trim 后 1..40）→ `200 {...title_is_auto:false}`；空/超长 422；非本人 404。
- `GET /api/chat/history?limit=50&conversation_id=12` → `200 [ChatMessage...]`（缺 conversation_id 回退最新；不存在的自有/他人 id 均 404；limit 1..200）；`DELETE /api/chat/history[?conversation_id=]`：无参全清旧语义；带参只删本人该会话；`/api/chat/suggestions` → 首页建议，返回 `suggestions`、`plan_suggestions`、`rotating_copy` 等字段。

**C. 反馈/做菜/RAG/同意/数据权**：
- `POST /api/feedback` body `{"helpful":true,"message_id":123,"reason":"清楚"} ` → `201 {"ok":true,"helpful":true,"message_id":123}`；他人 message_id 404；`GET /api/feedback/summary` → `{"helpful":1,"unhelpful":0,"total":1}`。
- `POST /api/cook-history` `{"recipe_id":1}` → 201 `{"id":..,"recipe_id":1,"recipe_title":"...","cooked_at":"..."}`；`GET /api/cook-history?limit=20` → `{"count":..,"items":[...]}`；菜谱 no visible → 404。
- `POST /api/recipe-rag/ask`（按 `app/routers/recipe_rag.py` 的请求模型，返回检索回答/引用）；`POST /api/recipes/{id}/cooking-ask` / `GET /api/recipes/{id}/cooking-guide`（烹饪陪伴/步骤；与 RAG 分开）。
- `GET /api/consent/sensitive` → `{"type":"sensitive_personal_information","policy_version":"...","granted":false,"granted_at":null,"consent_text":"..."}`；`POST /api/consent/sensitive {"granted":true|false}` → 同上当前状态（并写审计）。
- `GET /api/me/export` → JSON 对象：`exported_at, account, profile, pantry_items`（遗留兼容字段）、`custom_recipes, favorites, meal_logs, weight_logs, exercise_logs, shopping_items, reminders, cook_history, chat_messages, conversations, user_memory, recipe_ratings, ai_usage, audit_events`（无 password_hash/密码/token 明文；`audit_events` 为本人脱敏事件）；`DELETE /api/me {"password":"..."}` → 204/401，成功后旧凭证失效（随 Cookie 清）。
- `GET /api/me/audit-log?limit=50` → `{"count":..,"events":[...]}`；`GET /api/me/ai-usage` → 日/月预算摘要。
- `GET /api/metrics` → 当前进程指标 + 本人 ai_budget（需登录）；`GET /api/metrics/prometheus` → text，需登录或 `METRICS_SCRAPE_TOKEN` Bearer；抓取令牌视图不含个人预算（`app/routers/metrics.py`）。

**D. 其他资源契约（组索引，完整字段由 Pydantic schema/OpenAPI `/docs` 定义）**：
- 认证：`POST /api/auth/register`（username 1–20、password 8–72）201 `TokenResponse`；`POST /api/auth/login`；`POST /api/auth/refresh`；`POST /api/auth/logout`；`POST /api/auth/logout-all`；`GET /api/auth/me`。422 校验错误、401 错误凭据、429 限流。
- 档案：`GET/PUT /api/profile`（PUT 生产同意闸门；未同意 403）；`GET/POST /api/profile/direction`；`GET /api/profile/targets`。
- 菜谱：`GET/POST /api/recipes`；`GET /api/recipes?query&max_time&cuisine&scene&difficulty&limit(1..200)&offset`；`GET /api/recipes/{id}`（404）；`POST /api/recipes/recommend`；`POST /api/recipes/generate`；`POST /api/recipes/custom`；`GET /api/recipes/mine`；`POST /api/recipes/recognize`；`{id}/favorite|rate|scale|alternatives|substitutions|replace-ingredient|replace-options|cooking-guide|cooking-ask`；收藏组 `/api/recipes/favorites/*`。
- 记录：`POST/GET/PATCH/DELETE /api/fitness/meals[/{id}]`；`/api/fitness/meals/estimate`；`/api/fitness/weight`；`/api/fitness/workouts[/{id}]`；`/api/fitness/progress`；`/api/fitness/report/{weekly,monthly}`；`/api/fitness/exercises`；`/api/fitness/daily-advice`；`/api/fitness/day-targets`；`/api/fitness/meal-plan`、`/api/fitness/meal-plan/shopping-list`；`/api/fitness/shopping-list`。
- 医疗/健康：`/api/medical/chronic-tags`、`/day-targets`、`/progress-extra`、`/red-black-list`、`/risk-review`、`/rules`、`/validate-meal`；`/api/health-diet/{advice,plan}`；`/api/medical/validate-meal` 只做通用规则。
- 营养/搜索：`GET /api/food-data/search?query=`；`POST /api/web/search`；工具 `query_nutrition`（服务层，不是独立 GET）。
- 视觉/语音：`POST /api/vision/{meal-photo,ocr,freshness,video-meal}`；`POST /api/voice/transcribe`；`WS /ws/voice`（首帧/音频、Origin+鉴权、滑动窗口）。
- 购物/提醒/账本：`/api/shopping/items[/{id}]`、`/api/shopping/from-recipe/{recipe_id}`、`/api/reminders[/{id}/done]`。`/api/health`、`/api/connectivity`；完整路径与字段以 `/openapi.json` 为准。

### 4.3 SSE 与内部事件协议（正式定义，不以代码代替）

- **对客户端协议**：HTTP 200 且 `Content-Type: text/event-stream`；帧为 `data: {json}\n\n`；JSON `type` 只允许 `delta|tool_call|final|error`；`final` 后必须 `data: [DONE]\n\n`；流开始前错误用常规 JSON HTTP 错误（401/402/404/422/429/503）；流中错误用 `error` 事件；客户端不应把缺少 `final` 的流视为成功。`final.engine` 必须如实 `llm|rule|web`。`delta` 可 0..N 条，`tool_call` 可 0..N 条（发生在 final 前）；不并行穿插 tool_call 的最终落库时机：工具执行完成即发 tool_call，final 在末尾。
- **服务端内部事件**（`run_agent`）为 `text`→`delta`、`tool_call`→`tool_call`、`done`→`final`（failed/异常→`error`或规则兜底）；内部事件不直接暴露给浏览器，由 `app/routers/chat.py` 映射为客户端 SSE 事件。
- **类型/字段示例**：见 §4.2 A 表；`tool_call.args` 已解析为对象（JSON 解析失败会变成错误结果回灌，不发给前端堆栈）；`message_id` 可能为 null（失败/无最终内容）；会话 id 与 title 必须在成功 final 出现。旧客户端忽略新增字段。

### 4.4 幂等/并发/限流说明（现状边界）

- 目前**没有**请求级 Idempotency-Key 或重试幂等映射；前端 `busy` 仅同页防连点。多标签页/网络重试可能重复写 meal 等；此类接口返回 201 与新 id，可用对应 DELETE/PATCH 撤销/修正。
- AI 配额并发：以 `ai_quota_lock` 行锁和 reservation TTL 串行化；超过限额返回 429，并带 `Retry-After` 到下次重置。
- 限流：注册等 30/min、登录 10/min、AI 20/min，可通过配置覆盖；数据库默认、Redis 可选、不可用时退回内存；超限返回 429 与 `Retry-After`。当前未提供 `X-RateLimit-Limit/Remaining` 响应头。
- API 版本：路径当前无版本段；破坏性契约改动未来须引入 `/api/v2` 或版本头；调用方以 `/openapi.json` 当前契约为准。

## 5. 安全、隐私与运维设计

### 5.1 信任边界与威胁模型

| 威胁 | 典型入口 | 设计控制 | 残余风险 |
|---|---|---|---|
| 身份冒用/会话重放 | 盗 token、Refresh 重用、CSRF | bcrypt 哈希；短时 Access JWT；Refresh 轮换与重用检测；token_version 支持全局登出；Cookie HttpOnly/SameSite + CSRF double-submit；Bearer 或 Cookie | 无 MFA；TLS/反向代理与 Cookie 安全属性由部署配置决定 |
| 越权/IDOR | 修改他人对话、消息、菜谱或记录 | 查询按 current_user/conversation_id 过滤，不满足归属返回 404；资源操作先校验可见性 | `conversation_id` 是应用层约束，无数据库外键；新增接口需延续归属校验 |
| 提示注入 | 网页内容、上传图片文字、历史消息 | 外部内容只作为数据；系统提示和输出守卫；医疗红线；工具白名单、JSON Schema 与当前用户隔离；`recipe_rag` 仅做本地菜谱检索 | 仍依赖模型遵循约束，缺少独立自动化对抗评估；OCR 文本需人工审阅 |
| 记忆投毒 | 模型将网页/用户输入误导写入长期记忆 | `memory_enabled=False` 时不注入且不暴露记忆工具；用户可查看、删除、关闭；每用户最多 20 条；有 source 标记 | 记忆写入无独立审核、来源净化或可信度校验，不可当作可信医疗/身份信息 |
| 工具副作用滥用 | 模型直接调用写库工具（`log_meal`、`set_chronic_tags` 等） | 参数 schema、白名单、用户隔离、服务层约束；`save_custom_recipe` 两阶段确认，token 绑定用户和草稿 fingerprint，TTL 900s | 除保存菜谱外尚无统一人工确认；确认 token 存进程内字典，重启/多 worker 会丢失 |
| 预算/成本滥用 | 批量或并发调用 LLM | 每用户 `ai_quota_lock` 行锁；日/月 token 限额；原子 reservation；超限 429 + `Retry-After`；请求限流 | 客户端中断/超时可能使已消耗 token 未入账；无供应商账单核对 |
| 上传/SSRF | 恶意图片、超大文件、内网 URL | Pillow 安全解码；拒绝 TIFF；限制 EXIF/尺寸；上传白名单、大小/像素/时长限制；抓取 URL 仅允许 http/https，拒绝 localhost/私网/元数据地址，解析后 pin IP，检查重定向并设超时 | Pillow CVE-2026-137940 为已记录豁免的已知风险；无恶意文件沙箱；外部服务不可控 |
| 数据泄漏/密钥 | 日志、响应、导出、未授权 metrics | 访问日志脱敏；导出排除密码哈希和 token 明文；`.env` 不入库；metrics 需登录或 scrape token；上传不保留 EXIF，原图临时处理 | 未做外部合规审计或签署 DPA；备份未加密；属于本地课程演示边界 |
| 医疗安全 | 急症、用药、诊断、严重慢病 | `screen_health_question` 前置拦截；`guard_health_output` 后置守卫；慢病阈值与过敏原过滤；固定就医话术与免责声明 | 无临床签署；GI/嘌呤等值为估算；不能覆盖真实共病、孕期或术后；真实用户仍可能误读 |
| 外网失败 | 搜索或抓网页超时、恶意重定向 | 超时、URL/DNS pin 校验；失败显式报错并降级 | 外部服务可用性不由本系统控制 |

### 5.2 同意、隐私与合规边界

- 遵循最小必要原则：健康档案、饮食/体重/慢病标签等敏感个人信息仅在 `memory_enabled`、同意开关及请求上下文中使用；不用于广告或模型训练。
- 敏感同意状态保存在 `user.sensitive_consent_version/at`；每次授权或撤回写入 `audit_event`（`privacy.sensitive_consent_granted/revoked`，detail 含版本）；production 环境缺少同意时 `PUT /api/profile` 返回 403，开发/演示环境不阻断。
- 提供数据导出与账号删除接口；删号不清理旧备份（当前无自动保留策略）；匿名 `privacy.account_deleted` 审计事件保留；不设个体数据自动 TTL。
- 医疗健康模式仅提供通用饮食参考，不诊断、不开处方；营养/运动建议带免责声明，不宣称临床效果。
- 审计事件记录 action/outcome/request_id/client_ip/detail（≤500 字符）并脱敏，不记录密码、token 或健康正文；detail 由调用方传入。

### 5.3 认证、CSRF、SSRF 与上传策略

- **认证**：用户名 1–20 字唯一，密码 8–72 字经 bcrypt 哈希；Access JWT 短时有效，Refresh 轮换并检测重用；`token_version` 支持全局登出；支持 Bearer 或 HttpOnly Cookie。
- **CSRF**：Cookie 写请求（POST/PUT/PATCH/DELETE）要求 `X-CSRF-Token` 等于可读的 `fridgechef_csrf` Cookie；`AUTH_COOKIE_ENABLED` 在本地默认关闭，演示/生产开启。
- **限流**：注册等 30 次/分钟、登录 10 次/分钟、AI 20 次/分钟，可配置；数据库默认，Redis 可选，不可用时退回内存；超限返回 429 与 `Retry-After`。
- **SSRF 防护**：抓取 URL 仅允许 http/https，拒绝 localhost、私网和元数据地址；DNS 解析后 pin IP 再连接，检查重定向，限制响应体和时长。网页内容进入模型前标注数据边界。
- **上传**：视觉/语音接口接受 multipart 或 base64（按路由定义）；白名单 MIME（JPEG/PNG/WebP 及受限视频格式）、大小上限、像素/帧数/时长限制；Pillow `Image.open` 安全处理，拒绝 TIFF，不把 EXIF 敏感 GPS 持久化；未同意外发前不调用第三方视觉模型。
- **记忆开关**：`memory_enabled=False` 时不注入记忆，也不暴露记忆工具；`PATCH /api/memory/settings` 写审计；记忆失败或已满时明确报错，不丢旧条目。

### 5.4 并发、一致性与运维

- **AI 配额**：`ai_quota_lock` 对每用户行做 `UPDATE` 串行化（SQLite 写锁、PostgreSQL 行锁）；计算日/月已用与预留量，原子写入 `ai_quota_reservation`；`finally` 中异步释放，过期 reservation 会被清理；预算耗尽返回 429 + `Retry-After`。跨多个工具不保证同一个数据库事务，通用写操作也不保证幂等。
- **SSE 流式**：客户端断开时 Starlette 取消生成器，`finally` 释放在途 reservation；已经产生的模型用量可能来不及入账；未完成的 assistant 消息通常不落库；前端收到读取错误时显示错误并保留已到达的部分文本。前端没有读取超时或自动重试。
- **并发 UI**：同页用 `busy` 状态禁止重复发送；多标签页或多设备可能同时写同一用户的数据，没有乐观锁或幂等键；写入以最后写入/多条记录呈现，不静默合并，用户可通过撤销或删除处理重复。
- **记忆上限**：应用层在写入前以事务计数并串行化，未添加数据库 CHECK 约束；在并发场景下限额仍属尽力保证。当前为单机低并发模型，不提供生产级强一致。
- **可观测性**：每个请求生成 `request_id`；`metrics.py` 记录请求、LLM 延迟/失败/用量、工具失败、计划检查、反馈计数、429/5xx 等；`tracing` 输出 span；`/api/metrics` 需要登录，Prometheus 抓取需要登录或 `METRICS_SCRAPE_TOKEN`。
- **备份与恢复**：`app/services/backup.py` 提供 SQLite 在线备份（integrity_check 后原子替换），`restore_sqlite` 拒绝覆盖已有库。仅支持 SQLite 文件库，未实现 PostgreSQL 备份/PITR；备份为手动，无定时、异地、加密或保留期策略。
- **迁移与配置**：Alembic 0001–0011，单 head，downgrade 可回退；SQLite `init_db` 幂等，并回填旧消息会话。`.env`/Secret 不入库，密钥仅通过环境变量注入；生产环境的 HTTPS、Cookie 属性和 TLS 由反向代理配置。
