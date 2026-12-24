# 健康饮食管家 · 软件设计说明书（SDD）

| 项 | 内容 |
|---|---|
| 文档编号 | HDM-SDD-001 |
| 版本 | **v5.0（单一文档重制；2026-12-24 修订：冰箱功能下架）** |
| 日期 | 2026-12-23（2026-12-24 修订） |
| 状态 | 课程交付基线；本文件取代 v4.0 的 `docs/01-规格说明书.md` / `02-技术设计文档.md` / `03-任务清单.md` 三件套（旧版仅作历史归档，不再作为现行需求/设计依据） |
| 代码基线 | `main b54b3b5`（22 张表、迁移头 `0011_conversations`、91 条 OpenAPI 路径、34 个工具；2026-12-24 复核） |
| 维护角色 | 尤浩扬（项目作者 / 主开发，单人开发）；AI 助手协助文档整理、验证与记录 |
| 适用边界 | 课程演示与本机受控试用。**不是医疗器械，不做诊断/处方；无真人临床、外部审计或生产 SLA** |

> **阅读方法**：§1–§7 是需求与验收（做什么、怎样算对）；§8–§11 是设计（怎样实现、约束与风险）；§12 是任务分解与依赖；附录放可复现证据和变更索引。**测试通过数、覆盖率、翻译进度属于验收证据（附录 A），不是产品目标，也不写入需求目标。**

> **2026-12-24 产品修订 · 冰箱功能下架**：按用户决定删除「我的冰箱」用户功能——已移除左侧导航入口、`/ui/pantry` 页面、制定菜谱的冰箱勾选、首页冰箱快捷问法、进度页“该看看冰箱了”与临期食材卡、新鲜度识别后的“加入我的冰箱”、购物页冰箱链接；Agent 不再暴露 `get_pantry` / `add_pantry_items` / `remove_pantry_item`，菜谱推荐改按用户目标/口味/收藏或用户当场写出的食材匹配（写出的食材不再读存冰箱）。正文里的 FR-04、US-03/AC-03a、T-12、pantry 页面/模块/表/API/旧演示路径是本版修订前的历史基线，不再代表现行功能；旧 `/api/pantry` 与 `pantry_item` 表暂仅作历史数据兼容与导出，不提供界面入口。其他 FR/设计/证据仍有效（正文中“34 工具”应读作现行 31 个工具）。

---

# 第一部分 · 需求与验收

## 1. 背景、产品定位与边界

### 1.1 问题

健康饮食每天都要回答一串相互牵连的问题：今天吃什么、冰箱里有什么、目标允许吃多少、过敏原和慢病上限是什么、已经吃过什么、这一周吃得怎么样。常见工具只覆盖一段：菜谱 App 不看冰箱与个人目标；热量 App 录入成本高；健身计划与饮食记录分开；通用聊天机器人不能可靠地读写记录、核对营养与风险。

**健康饮食管家**提供一条闭环：**健康档案 → 每日目标 → 冰箱食材 → 推荐/餐单/生成菜谱 → 跟做 → 记录餐食、体重、运动 → 进度/周报/月报 → 调整下一轮**。智能体负责自然语言入口与多步工具编排；确定性规则负责过敏、慢病、医疗红线与安全兜底。

### 1.2 目标（稳定需求）

1. 依据用户的档案、目标、口味、过敏原与慢病约束给出可执行的饮食建议。
2. 同时服务三类用户：普通健康饮食、健身（增肌/减脂等）、慢病饮食关注（非诊疗）。
3. 从建议到执行与记录形成闭环；不能只给菜谱。
4. 在过敏、慢病与紧急就医信号上有可解释的安全边界。
5. 用户可查看、导出、删除自己的数据；敏感信息处理和长期记忆可单独控制、可撤回。
6. 核心结果可验证：固定评测、接口/单测、E2E 与可复现证据；不把估算写成实测，不把未做写成已验收。

### 1.3 明确不做

- 不诊断疾病、不开处方、不调整药物剂量或药物相互作用、不解读检查指标、不提供个体化治疗方案；不做急救替代。
- 不承诺减肥/增肌疗效或临床结果；所有营养、GI、嘌呤、热量为**估算/通用参考**，不能替代医生或注册营养师。
- 不做冰箱照片识别入库；不向用户公开系统提示词、API Key 或内部密钥。
- 不出售数据、不做广告推送、不将用户数据用于模型训练（课程项目范围）。
- 不做对外生产级 SLA、7×24 运维或真实医疗系统集成（见 §10 与风险登记）。

## 2. 用户、场景与范围

| 用户/场景 | 核心诉求 | 典型流程 |
|---|---|---|
| 普通健康饮食用户 | 冰箱里的食材能做什么、吃得均衡一点 | 建档 → 选普通模式 → 看推荐/问菜谱 → 按步骤做 → 记一餐 → 看周报 |
| 健身用户 | 训练日/休息日怎么吃、热量与蛋白质够不够 | 填身体数据与目标 → 选健身方向与多目标/主目标 → 推荐与餐单 → 记餐/记体重/记运动 → 看进度 |
| 慢病饮食关注用户 | 哪些少吃、每日上限、不能越过的红线 | 标签/忌口 → 推荐与规则校验 → 风险提醒 → 周风险复盘（不诊断） |
| 家庭采购/带饭用户 | 买多了怎么放、提前安排、缺料清单 | 更新冰箱/过期日 → 临期提醒 → 单日/周餐单 → 采购清单 |

### 2.1 本期范围

账号；健康档案与三方向（健身/普通/医疗健康）；能量与营养目标；冰箱手动管理；菜谱库、推荐、生成、收藏、评分、口味画像；餐食/体重/运动记录与进度/周报/月报；健身动作建议与餐单；慢病、过敏原与医疗红线；本地营养库/USDA/联网搜索；语音与 TTS（Windows 本地演示）；图片/视频识别；购物清单与提醒；智能体 34 工具、SSE、长期记忆、显式规划；多对话侧栏与重命名；反馈、做菜历史、烹饪陪伴；菜谱 RAG；隐私同意、导出/删号、记忆开关、预算/限流/审计/指标；23 语种字典、无障碍基础与在线门禁；演示脚本与种子数据。

### 2.2 后续/可选（不冒充已实现）

跨平台语音转写；独立同意历史表与同意管理 API；SSE 客户端超时/断点续传与写操作幂等键；统一所有写工具的人工确认；记忆写入的独立审核与来源净化；Service Worker 离线冷启动；更多语种新增文案的母语审校；真实用户研究、营养师/临床盲评与签署、第三方渗透/审计、多机压测、自动备份与保留策略（详见 §12 与附录 C）。

## 3. 交付形态与平台（需求的一部分，避免 P0 与部署冲突）

| 代号 | 形态 | 支持的 P0 范围 | 证据/边界 |
|---|---|---|---|
| **D0（验收基线）** | Windows 10/11，本机 Python/FastAPI，浏览器同机打开 `127.0.0.1` | **全部 P0**，包括 Windows System.Speech 本地转写、浏览器录音与 speechSynthesis TTS | 本地 E2E/真实语音脚本；这是课程演示的唯一“全 P0”形态 |
| D1 | Linux + Docker（非 root）后端 + 浏览器 | API/前端/业务 P0；**不包含** Windows System.Speech 真转写；语音输入以文字替代/降级，不能宣称 P0 语音已满足 | Docker/CI 仅覆盖 Linux 可运行、接口/迁移；`e2e/voice_ws_real_smoke.py` 在 Windows 跑真转写 |
| D2 | 多机/生产 | 非本期交付；不宣称可用性、SLA、跨机语音/视觉一致性 | 只有单机受控试点与同宿主压力基线 |

**语音验收口径**：FR-19 的 P0 只对 D0 成立；无麦克风或引擎不可用时给可重试/文字输入提示，不假装转写成功。D1 的跨平台语音是后续任务 B-01。

## 4. 术语与枚举字典

| 术语/字段 | 值域与定义 |
|---|---|
| `profile_direction` | `fitness` 健身 / `healthy` 普通（默认） / `medical` 医疗健康；三者同级 |
| `goal`、`fitness_goals` | `gain_weight` 增重、`gain_muscle` 增肌、`lose_weight` 减肥、`lose_fat` 减脂、`body_recomp` 塑形、`maintain` 保持 |
| `fitness_scene` | `home` 居家 / `gym` 健身房 |
| `chronic_tags` | `type2_diabetes` 2型糖尿病、`hypertension` 高血压、`gout` 痛风、`hyperlipidemia` 高血脂（支持中文别名归一） |
| `taste_prefs` | 香辣/清淡/酸甜/烧烤/汤羹等口味标签；推荐画像 |
| `allergens` / `dietary_restrictions` | 过敏原与忌口；同义词归一并作为硬过滤条件 |
| 记忆类型 `kind` | `fact` 事实 / `preference` 偏好 / `goal` 目标 / `routine` 习惯；每条≤240字，每用户≤20条 |
| BMR / TDEE | Mifflin-St Jeor 基础代谢 / 总能量消耗估算 |
| GL | 估算血糖负荷 = 碳水 g × GI ÷ 100；不是临床检测值 |
| 证据等级 | `fdc_matched` USDA 匹配 / `fdc_proxy` USDA 近似 / `local_estimate` 本地估算；GI、嘌呤、添加糖一律按本地估算口径 |
| 对话状态 | `conversation.title_is_auto=true` 时可被首条用户消息自动命名；手动改名后固定为 `false` |
| 任务状态 | ☑ 已完成并已有证据；◐ 进行中/部分；☐ 未开始或外部依赖；⊘ 取消 |

## 5. 功能需求（FR-01~FR-32）

> 优先级：P0 = 课程演示/安全必须；P1 = 重要但可在演示降级。这里写稳定的可验收要求，不写具体测试快照。

| 编号 | 需求 | 优先级 | 可验收行为 |
|---|---|---|---|
| FR-01 | 账号与会话 | P0 | 用户名自填 1–20 字唯一；注册/登录可用 Cookie 或 Bearer；未登录业务 API 返回 401；Refresh 轮换/吊销；密码 bcrypt 哈希；有登录/注册限流 |
| FR-02 | 健康档案与三方向 | P0 | 档案可读改；性别/年龄/身高/体重/活动量等非法/缺失时给出字段级错误；方向支持健身/普通/医疗健康；档案页只读当前方向，改动从聊天/接口完成 |
| FR-03 | 能量与营养目标 | P0 | 档案齐全时给出 BMR/TDEE、热量与蛋白质/碳水/脂肪参考；缺失/超范围不编造数字；自适应 TDEE 在可用数据不足时回退公式并展示置信口径 |
| FR-04 | 冰箱库存 | P0 | 「我的冰箱」手动增/改/删/批量加入；名称、数量、单位、过期日；过期优先提示；不提供冰箱照片识别入库 |
| FR-05 | 菜谱库与详情 | P0 | 内置菜谱可搜索/按时间/菜系/场景/难度过滤/分页；详情展示用料、步骤、用时、难度、每份营养；菜谱不存在返回 404；步骤可朗读、份量可缩放 |
| FR-06 | 个性化推荐 | P0 | 推荐同时考虑食材匹配、目标/口味/评分/收藏画像、解馋预算；返回缺料、理由与每份热量/蛋白质；含过敏原或违反慢病硬约束的菜不进入结果；无匹配时提示不编造 |
| FR-07 | 制定菜谱与我的菜谱 | P0 | 支持冰箱内外食材生成草稿并展示；保存前必须 `needs_confirmation`/`confirmation_token` 两阶段确认；不合法/变化/失效的草稿或确认须拒绝；保存后的「我的菜谱」仅本人可读改删 |
| FR-08 | 收藏、评分、口味画像 | P1 | 收藏可分组/取消；1–5 星评分；收藏画像/评分参与推荐排序；重复收藏/评分按用户+菜谱唯一；无评分时降级到默认排序，不空列表 |
| FR-09 | 记餐与估算 | P0 | 手动/菜谱/自定义记一餐；含餐次、份数、宏量与扩展营养字段；估算字段标来源；支持修正与撤销；重复提交不静默覆盖（见 AC-EX-03） |
| FR-10 | 体重、运动与今日进度 | P1 | 记体重并看趋势；记运动（时长/强度/估算消耗）并联动当日额度；今日已摄入/剩余/运动消耗可查；空数据有明确提示 |
| FR-11 | 周报与月报 | P1 | 周报包含体重变化、平均热量/蛋白质 vs 目标、记录天数、最常吃口味/菜；月报均衡度与月度趋势；数据不足给「记录还不够」而不是硬算 |
| FR-12 | 健身目标与运动建议 | P1 | 多目标+主目标；可按目标/场景（居家或健身房）/时间/经验推荐动作；每日建议区分训练日/恢复日；附运动非医疗免责声明；同一天同输入可复现 |
| FR-13 | 训练日/休息日目标与餐单 | P1 | 健身方向提供训练日/休息日两套摄入标准；单餐/单日/周餐单；每餐 GL≤40 的糖尿病规划护栏；餐单可生成采购清单；记录缺口可读 |
| FR-14 | 慢病、过敏原与安全规则 | P0 | 四种慢病标签、最高上限、红黑榜、进餐顺序、周风险复盘；过敏原/忌口硬过滤（含同义词）；医疗红线前置拦截、输出后置守卫；规则阈值见 §5.1 |
| FR-15 | 营养查询与证据口径 | P0 | 输入食物/克数返回能量与宏量、钠、GI、嘌呤等；返回证据等级/来源；找不到就说明没命中；GI/嘌呤/添加糖本地估算不可冒充实测 |
| FR-16 | 智能体对话与工具调用 | P0 | `/api/chat` 走 SSE 流；使用 34 个白名单工具；参数 JSON Schema 校验/当前用户隔离；工具/预览/失败可观测；无 Key 或模型故障时规则兜底并显式标记 engine；不把错误当成功 |
| FR-17 | 长期记忆 | P1 | 用户自然说出的稳定偏好/目标无需说“记住”也自动记录；后续对话自动注入；上限 20 条可查/改/删；设置页与聊天页均有开关；关闭后不注入、不写、记忆工具不可用且直接调用被拒，已有条目保留 |
| FR-18 | 显式任务规划与验证 | P1 | 周/日餐单等多步任务生成计划，校验必需工具；缺必需工具时最多自动重规划一次（最大 4 轮，无计划 3 轮）；计划/校验结果写入进程内指标，不泄漏提示词 |
| FR-19 | 语音输入与 TTS（D0） | P0* | Windows 本机：按住说话/WebSocket 语音问答转写为文字并送入同一 Agent；回复/菜谱步骤可 TTS 朗读，自动朗读/音量可设；无麦克风/引擎/非 Windows 时给可执行降级，不伪造成功（*仅 D0 P0） |
| FR-20 | 图片/视频识别 | P0 | 主动上传的菜品/餐盘 → 识别菜名/份量/营养估算；营养标签 OCR、新鲜度、≤10 秒视频抽帧；先草稿、用户确认后才落账；不合法/未同意/识别失败有明确错误；不做冰箱照片入库 |
| FR-21 | 联网搜索与公开数据 | P1 | 本地不足/时效问题可 `web_search`/`fetch_webpage` 并带来源；USDA FoodData Central 可按名称查询；网页内容只当数据不当指令；外网异常有超时/错误不编造 |
| FR-22 | 购物清单与提醒 | P1 | 从菜谱/餐单缺料加购物清单并勾选/删除；按过期日建提醒；临期食材/今日提醒可查；提醒标记完成；定时扫描启用状态明确 |
| FR-23 | 导出与删除账号 | P0 | 导出包含个人资料、记录、聊天、对话、记忆、同意状态等且不含密码哈希/明文 token；删号需当前密码，成功后旧凭证失效、该用户主库数据删除（含对话/记忆）；写审计 |
| FR-24 | 敏感个人信息单独同意 | P0 | 可查询/授予/撤回；授予记录版本与时间；撤回即清当前状态并记录审计事件（版本）；撤回不影响此前处理；生产环境未同意时 `PUT /api/profile` 返回 403；测试环境不阻断；当前状态+审计历史构成证据链（不设独立同意表） |
| FR-25 | 设置、i18n、无障碍与在线门禁 | P0 | 设置页有语言、TTS 开关/音量、当前模式、我的数据、敏感同意、长期记忆开关/列表；既有 23 语言字典可用、缺失新文案回退中文（状态部分）；键盘可达/可见焦点/ARIA/对比度/减少动效；已打开页断网显示离线门禁并锁定，恢复自动解锁 |
| FR-26 | 成本、限流、审计与可观测 | P1 | AI token 日/月预算原子预留；100% 返回 429+Retry-After，释放策略与租约过期；登录 10/min、注册/认证 30/min、AI 20/min 可配；审计脱敏；request_id、指标与 Prometheus 输出 |
| FR-27 | 模式切换、首页建议与聊天视口 | P1 | 初始显示健身/普通/医疗健康；首条消息后隐藏；新对话/模式切换清当前草稿并恢复标签（旧对话保留）；输入框贴视口底；消息区独立滚动；建议刷新保留旧内容、首次骨架、8 秒回退通用问法、防竞态；数字/单字首句不作会话标题 |
| FR-28 | 多对话侧栏、自动标题与重命名 | P1 | 左栏「最近对话」按 updated_at 倒序；每条对话首条用户消息生成≤18字+`…`简短名；点击切换按 conversation_id 隔离历史；铅笔内联改名（Enter/失焦保存、Esc 取消、空名不保存）；title_is_auto 手动改名后不再自动覆盖；原菜单入口/顺序/样式不变 |
| FR-29 | 回答质量反馈 | P1 | 登录用户可对助手消息点赞/点踩，带可选≤120字原因与可选自己的 message_id；他人消息 404；用 AuditEvent `feedback.helpful`/`feedback.unhelpful` 存储并计数（无独立 feedback 表）；`GET /api/feedback/summary` 返回本人计数 |
| FR-30 | 做菜历史与烹饪陪伴 | P1 | 可把菜谱记为做过并查看最近做过（CookHistory）；菜谱步骤有 cooking-guide/cooking-ask 烹饪陪伴问答；需登录且只可访问可见菜谱；没有 FR 的接口/表在本版补齐 |
| FR-31 | 菜谱 RAG 检索问答 | P1 | `/api/recipe-rag/ask` 与本地菜谱检索回答基于 52 道菜谱字词检索（TF-IDF，不是向量库）；返回菜名引用；无命中不编造；与 `/api/recipes/{id}/cooking-ask` 的菜谱问答分开 |
| FR-32 | 种子与演示辅助 | P1 | 新库可执行 `data/seed.py` 导入 52 道内置菜谱；`scripts/demo.py` 在临时 SQLite 上自动注册一次性演示账号并跑通 注册→冰箱→推荐→详情→记餐→进度/周报→做菜历史；不依赖真实 Key、不改用户数据；不预置固定真实账号密码 |

### 5.1 慢病安全阈值（写入规格，可测试；来源 `app/services/medical_rules.py`）

> 所有阈值是**通用饮食参考/估算**，不是诊断标准；用户必须可看到「估算，不构成医疗建议」。不带慢病标签不主动做疾病判断。

| 慢病标签 | 每日上限/硬规则 | 单餐提醒 | 其他 |
|---|---|---|---|
| 2型糖尿病 `type2_diabetes` | 添加糖 >25 g/日 危险；GI ≥70 warning；GI 未知且碳未知→GL 不可计算，不当低 GL | 单餐估算 GL ≥20 给教育性提醒；规划餐单硬上限 **每餐 GL ≤40** | 单餐添加糖 ≥10 g 提示 |
| 高血压 `hypertension` | 钠 >2000 mg/日 危险 | 单餐钠 ≥600 mg 警示 | 无标签但每日钠>2000 给一般提醒 |
| 痛风 `gout` | 嘌呤 >400 mg/日 危险 | 单餐嘌呤 ≥200 mg 或等级 high 警示 | 缺失时按等级低/中/高估计 30/110/250 mg；高嘌呤食物清单 |
| 高血脂 `hyperlipidemia` | 每日脂肪 > max(目标热量×25%÷9 g, 回退 60 g) 危险（`fitness.targets_for_user` 无目标时用60 g） | 单餐脂肪 ≥25 g 警示 | 脂肪供能目标≤25%（旧 30% 不再使用） |

**红线规则**：急症（胸痛、喘不过气、意识异常等）、用药/调整药物、检查结果解读、诊断请求 → 固定就医/不能替代医生话术，不调菜谱或推荐工具；一般营养建议后置 `guard_health_output`；高风险输出不得当医学结论。过敏原/忌口同义词硬过滤；不确定时提示自行确认。

## 6. 非功能需求（NFR，量化目标与测量方法）

> 下列为**目标**；当前实现是否达到见附录 A“验收证据”，不能把现状数字/未测项写进目标本身。所有目标在课程单机范围外须标注“未验证”。

| 编号 | 类别 | 可度量目标与测量方法 |
|---|---|---|
| NFR-01 | 认证授权 | 所有业务 API 除 `/api/health`、`/api/connectivity`、`/api/auth/{register,login,refresh}`、`/docs`/静态资源外未登录 401；跨用户资源访问返回 403/404 且无数据泄漏；每次发版跑 `tests/test_auth.py`、`tests/test_token_lifecycle.py`、`tests/test_cookie_auth.py`、`tests/test_conversations.py`、`tests/test_sdd_core.py`。 |
| NFR-02 | 隐私生命周期 | 数据导出不包含 `password_hash`/明文 token；删号后主库该用户 17 类数据行数=0（以 `tests/test_conversations.py::test_export_and_delete_include_conversations` 为准），审计匿名删除事件保留；备份不自动清理列残余（附录 C）。同意撤回后下一次 `PUT /api/profile`（production）必须 403；记忆关闭后下一次聊天无记忆块、无记忆工具。 |
| NFR-03 | 可用性/延迟目标 | 单机本地受控：API 可用性目标 99.5%/月（未接 uptime 测量，仅目标）；读接口 p95 <500 ms（进程内最近 2000 条样本）；LLM 失败率目标 <5%（失败走本地兜底）；首字目标 p95 ≤8 s（真实环境测量，未大规模验证）；5xx 目标 <0.5%。来源/口径见 `docs/17-运行手册-备份恢复与SLO.md`。 |
| NFR-04 | 降级与一致性 | LLM/搜索/视觉故障不阻断手动档案、菜谱、记餐、报表；不把规则/兜底引擎标为 LLM。AI 配额在 SQLite 用 `ai_quota_lock` 行 UPDATE 串行化、PostgreSQL 用行锁；预算耗尽 429 带 `Retry-After`，预留 TTL 过期/`finally` 释放。跨工具非原子（见 §11.4）。 |
| NFR-05 | 安全与威胁 | 密码 bcrypt、JWT/refresh 轮换与吊销、Cookie+双提交 CSRF（`X-CSRF-Token` 等于可读 CSRF cookie）、429 限流、上传白名单/大小/像素/EXIF 与 SSRF DNS pin、CI 秘密扫描；每年/每次发布重跑 `tests/test_security_defaults.py`、`test_cookie_auth.py`、`test_web_dns_pinning.py`、`test_pillow_cve_mitigation.py`。未做第三方渗透/红队（B-08）。 |
| NFR-06 | 可访问性 | 目标 WCAG 2.1 AA：键盘可达/焦点可见/跳转链接/ARIA live/对比度/200%文字/窄屏无横向溢出；已有自动化与人工检查见附录 A；未做真机屏幕阅读器与全部读屏器手动验证（附录 C）。 |
| NFR-07 | 国际化 | 目标 23 种语言（zh-CN、en、es + 20 外部 locale）核心界面可选；已存在旧 506 键字典；**较新的记忆/同意/多对话等 40+ 文案尚未进入 20 个外语文案，中文回退，属部分完成**；新增文案必须同步/审校后才可宣称全语言完成。 |
| NFR-08 | 可观测与运维 | 每个请求带 request_id；错误日志脱敏；审计/指标可查；Prometheus 需登录或 `METRICS_SCRAPE_TOKEN`；备份恢复演练可重复：RPO ≤24h、RTO ≤30min 为目标（手动备份，无自动调度/异地副本）；回滚需保留上一版镜像与 alembic downgrade/备份。 |
| NFR-09 | 质量门禁 | 每次发布：pytest 全绿且语句覆盖≥93%、分支≥87%（Python 3.14 实测口径）；ruff/mypy（`mypy app` 按 pyproject）通过；JS `node --check`；固定评测与 `system.v4` sha256 绑定；E2E 关键流程通过。有界 mutation 目标 ≥60%，当前未达（附录 A）；不将覆盖率当正确性证明。 |
| NFR-10 | 数据保留与删除 | 账号删除：主库即时删除；审计事件去标识/匿名保留；备份中的删除数据未自动清理/无保留期（已知缺口，附录 C）。不设业务数据自动 TTL；仅 UI 设置的音量/语言留浏览器。 |
| NFR-11 | 可维护性 | Alembic 单 head `0011_conversations`；SQLite 老库 `init_db` 幂等补列/回填；PostgreSQL upgrade 与 SQLModel metadata 零差异；接口以 OpenAPI 为准；代码/测试/任务/变更记录同提交。 |
| NFR-12 | 成本护栏 | 默认每日请求 200、日 token 500,000、月 token 5,000,000（可配）；80% 提示、100% 429+Retry-After；请求限流默认登录10/min、认证30/min、AI 20/min。 |

## 7. 用户故事、验收标准（Given-When-Then）与追踪

### 7.1 主流程/核心验收（所有 FR 均至少有一条；P0 另见 §7.2 异常流）

| US / AC | Given（前提） | When（动作） | Then（可验收结果） | 关联 FR |
|---|---|---|---|---|
| US-01 / AC-01a | 未登录 | 访问业务 API | 401；错误凭据不泄漏账号是否存在 | FR-01 |
| US-01 / AC-01b | 注册成功 | 用合法池登录并刷新 token | 获得会话；刷新轮换、重用/登出后旧 token 不可再用 | FR-01 |
| US-02 / AC-02a | 空档案 | 打开档案、保存缺失/越界数据 | 显示字段错误不落库；齐全后给出 BMR/TDEE 与解释；三方向切换成功 | FR-02,03 |
| US-03 / AC-03a | 冰箱为空/有食材 | 增删改食材、添加过期日 | CRUD 落库；过期优先；数量单位/过期日不合法被拒 | FR-04 |
| US-04 / AC-04a | 有 52 道内置菜 | 搜索 `番茄`、分页、打开详情 | 结果匹配；分页不重叠；详情含用料/步骤/营养；不存在菜谱 404 | FR-05 |
| US-05 / AC-05a | 用户花生过敏且减脂 | 获取推荐 | 无花生类同义词；每道有热量/蛋白/缺料/理由；无匹配不编造 | FR-06,14 |
| US-06 / AC-06a | 生成一份菜谱草稿 | 首次保存→再次带确认保存 | 首次不落库并返回 needs_confirmation/token；二次同草稿才保存；改草稿/过期/错用户 token 拒绝 | FR-07 |
| US-07 / AC-07a | 有菜谱 | 收藏/分组/评分 | 唯一约束防重复；评分更新；推荐/收藏画像反映；取消收藏恢复 | FR-08 |
| US-08 / AC-08a | 有菜谱 | 记一餐并修改/撤销、看今日进度与周报 | 摄入/宏量与目标/报告一致；修改重算风险；撤销后不再计入；空数据提示 | FR-09,10,11 |
| US-09 / AC-09a | 健身档案与目标 | 查看运动建议、训练日/休息日餐单 | 推荐符合目标/场景/时间；餐单带每餐热量与蛋白质估算；GL>40 被拦；同输入同日稳定 | FR-12,13 |
| US-10 / AC-10a | 2型糖尿病/高血压/痛风/高血脂标签 | 记一餐触发对应阈值 | 返回对应 code/level/文字；不静默超限；提醒数值符合 §5.1；无标签不疾病判断 | FR-14 |
| US-11 / AC-11a | 有本地营养库/USDA 结果 | 查询食物 100g/按克、联网查 | 返回证据等级/来源；找不到/无结果明确说明；GI/嘌呤/添加糖标估算 | FR-15,21 |
| US-12 / AC-12a | 有可用 LLM/工具 | 提问触发工具、查看 SSE | delta/tool_call/final 合法；工具参数校验；工具失败被安全回给模型；事件顺序正确，[DONE] 结束；engine 标明来源 | FR-16 |
| US-13 / AC-13a | 记忆开/关 | 自然说稳定偏好；切换开关；回答后续问题 | 开：自动保存 1–2 条并后续注入；关：不读/不写/记忆工具不在 tools 且直接拒绝；已有条目保留且可删；上限 20 | FR-17 |
| US-14 / AC-14a | 周/日餐单请求 | 生成计划并检查工具 | 调用必需工具（如 build_meal_plan）；缺工具最多重规划 1 次；计划/结果在 metrics；回答不谎称达标 | FR-18 |
| US-15 / AC-15a | 录音/WS 音频（D0） | 按住说「今天吃什么」/语音快问 | 转写文本+同一 Agent 回答+TTS 可朗读；引擎失败提示重试或文字，不假装；Linux/无麦克风给降级 | FR-19 |
| US-16 / AC-16a | 同意外发视觉并上传合法图 | 餐盘照/OCR/新鲜度/视频/找菜 | 有结果草稿可改；确认前不记餐/不入冰箱；未同意/非法格式/超限拒绝；失败不编造 | FR-20 |
| US-17 / AC-17a | 搜索可用/不可用 | 联网搜索、公开营养数据、抓网页 | 成功带来源链接；超时/断开返回可读错误；网页内容只当数据；不把搜索失败当模型答案 | FR-21 |
| US-18 / AC-18a | 缺料菜谱/过期日 | 加购物清单、勾选/删除、建提醒并完成 | 清单/提醒落库并隔离；过期/到点提醒可查，完成不再提醒；录入非法参数拒绝 | FR-22 |
| US-19 / AC-19a | 已登录有数据 | 导出、删号、错误/正确密码 | 导出不含敏感凭证，键完整；错误密码 401/拒绝；成功删号后旧凭证失效，所有主库用户数据清空，记审计 | FR-23 |
| US-20 / AC-20a | 未同意/已同意/已撤回、production/dev | 读/写同意、尝试 PUT 档案 | 授予写 version/at 并审计；撤回清状态并审计；production 未同意 403、同意后可写、撤回后再拒；dev 不阻断；导出含当前状态 | FR-24 |
| US-21 / AC-21a | 登录用户/已加载页面 | 切换 23 语言、键盘操作、断网、恢复 | 语言切换生效、缺失新文案回退中文；Tab 焦点可见、ARIA；已加载页面断网出现门禁并 inert，恢复解锁；不承诺未加载冷启动离线 | FR-25 |
| US-22 / AC-22a | 配额 79/80/100%、Rapid requests | 发聊天/登录/查指标 | 80% 提示、100% 429+Retry-After；限流 429；指标仅本人/抓取令牌；审计脱敏；预留正常释放/TTL 过期 | FR-26 |
| US-23 / AC-23a | 初始/有消息对话 | 切模式、新对话、发首条、查看首页建议 | 初始三标签显示、首条后隐藏；composer 贴底、消息区独立滚动；新对话保留旧聊天；建议骨架/8s兜底/旧 chips 保留；数字首句不生成标题 | FR-27 |
| US-24 / AC-24a | 已有/空对话列表 | 首条提问、点击旧对话、点铅笔改名、Esc/清空/刷新 | 自动标题来自首条提问；点击按 id 隔离；Enter/失焦保存、Esc 取消、空名不保存；改后不再覆盖；刷新持久化；原菜单不变 | FR-28 |
| US-25 / AC-25a | 已有助手消息 | 点赞/点踩带原因、查 summary | 自己的反馈成功计入；非本人 message_id 404；reason≤120；他人看不到我的汇总 | FR-29 |
| US-26 / AC-26a | 有可见菜谱 | 记做过、烹饪问答/guide | 历史落库并列表；问答只针对可见菜谱；不存在 404；无额外副作用 | FR-30 |
| US-27 / AC-27a | 52 道内置菜谱库 | RAG 查询已知/未知 | 已知返回对应菜名与引用；无关/虚构查询拒答不编造；不是 LLM 任意编 | FR-31 |
| US-28 / AC-28a | 临时 SQLite | 跑 seed/演示脚本 | 52 菜谱种子；demo 脚本注册一次性账号，全流程 exit 0；不改真实用户库；无需真实 Key | FR-32 |

### 7.2 异常流与边界验收（每个 P0 至少覆盖一条异常流）

| 编号 | Given/When/Then | 覆盖 FR | 证据/状态 |
|---|---|---|---|
| AC-EX-01 | Given 模型在已输出部分文本后断流，When SSE 读失败，Then 保留已显示部分并追加可见错误提示，不标为完整成功；服务端 finally 释放 AI 预留（未完成 assistant 不落库） | FR-16,26 | 前端 `chat.js sendMessage catch` + `ai_usage.release_ai_reservation_async`；**未设客户端读取超时**（B-03） |
| AC-EX-02 | Given 用户反复点发送/同页并发，When 上一请求 busy，Then 输入/按钮禁用且不会再次发送；同浏览器多标签页并发提交同一餐不合并，两个成功 POST 各一条可删除/修正，不静默丢账 | FR-09,26 | busy 为页面内状态；服务端无幂等键（B-03）；`DELETE /api/fitness/meals/{id}` 可撤销 |
| AC-EX-03 | Given 当日/月 AI 配额用尽，When 再发聊天，Then HTTP 429 + Retry-After 到下一自然日/月，不调用 LLM；TTL 到期/失败 `finally` 释放后恢复 | FR-16,26 | `tests/test_ai_budget.py`、`test_ai_quota_reservation.py` |
| AC-EX-04 | Given production 账号无单独同意（或已撤回），When PUT /api/profile，Then 403；同意后同一请求成功；撤回后下一次再 403；dev/test 默认不挡（测试用 monkeypatch `app_env=production` 覆盖，CI 未整体跑生产 env） | FR-24 | `tests/test_consent.py`；production 配置不在 CI 全量启动中（设计写实） |
| AC-EX-05 | Given 删号成功，When 再用旧 token/旧 refresh 或检查该用户主库行，Then 认证失败、主库行清空（含 Conversation/UserMemory）；备份不自动清理 | FR-23 | `test_conversations.py` export/delete；备份缺口见附录 C |
| AC-EX-06 | Given 记忆关闭或已满 20 条，When 模型尝试写入/直接调用记忆工具，Then 不出现在工具列表，直接调用返回错误；满时明确提示先删除；关闭后已有条目不丢 | FR-17 | `test_memory_toggle.py`、`test_user_memory.py` |
| AC-EX-07 | Given 生成草稿缺 confirmation_token、改稿、过期(>900s)、异用户 token，When 调 save_custom_recipe，Then 不落库并说明拒绝；草稿含过敏原/慢病红旗时也拒绝 | FR-07,14 | `tests/test_sdd_recipes_voice.py`、`test_recipe_custom_api.py` 等真实测试见附录 B |
| AC-EX-08 | Given 视觉未同意、无文件、错类型、超大小/像素、视频过长、模型失败，When 上传，Then 400/413/415/422 或提示错误，不写 meal/pantry；不可假称识别成功 | FR-20 | `tests/test_vision.py`、`test_sdd_vision.py`、`test_photo_meal.py` |
| AC-EX-09 | Given 语音引擎/麦克风不可用或非 D0，When 点按住说话/语音快问，Then 提示重试或用文字，状态回到 idle；不记录半截错误消息 | FR-19 | `tests/test_ws_voice.py`、`e2e/voice_ws_ui_smoke.py`；真转写仅 Windows 证据 |
| AC-EX-10 | Given 多标签页/多请求同时命中 AI 预算边界，When 并发预留，Then 每用户锁/事务串行化；日/月超限一个被 429，不超卖；PG/SQLite 都有测试 | FR-26 | `tests/test_ai_quota_reservation.py`、`test_postgres_optional.py` |
| AC-EX-11 | Given 首页建议 API 超时/失败/竞态，When 切模式或请求慢于 8s，Then 旧建议保留、首次骨架、8s 回退通用问法、旧响应按 requestId 丢弃，不空白；切模式历史清当前草稿，不删旧会话 | FR-27 | `tests/test_home_suggestions.py`、`e2e/chat_layout_smoke.py`、`home_dynamic_smoke.py` |
| AC-EX-12 | Given 改名为空/超 40/非本人 conversation_id，When PATCH/GET，Then 422/404；Esc 不改原名；网络失败保留原名并 rerender | FR-28 | `tests/test_conversations.py`、`e2e/conversation_sidebar_smoke.py` |
| AC-EX-13 | Given 未登录/密码错/Refresh 重用/被吊销 token，When 调接口，Then 401/403；新 token 重新登录可恢复；不泄漏账号存在性 | FR-01 | `tests/test_auth.py`、`test_token_lifecycle.py`、`test_cookie_auth.py` |
| AC-EX-14 | Given 外网/SSRF 风险 URL（含 DNS pin 失败、超大/超时），When 搜索/抓网页，Then 受限目标拒绝、超时可控、返回错误不挂起；不请求内网 | FR-21 | `tests/test_web.py`、`test_web_dns_pinning.py` |
| AC-EX-15 | Given 已打开页面断网，When offline 事件触发，Then 门禁显示、背景 inert、焦点限制、恢复后恢复焦点；若断网新开页面/未缓存则可能打不开（缺口） | FR-25 | `tests/test_online_required.py`、`e2e/accessibility_smoke.py`；无 Service Worker |
| AC-EX-16 | Given 用户没设置关键词偏好/评分，When 推荐，Then 回退默认排序、不空列表；无匹配菜谱时不编造 | FR-06 | `tests/test_recipe_engine.py`、`evaluation/results/latest.json` |
| AC-EX-17 | Given 支付/配额/上游返回非 JSON/超时/429，When Agent 执行，Then 工具/LLM 失败安全回给模型或规则兜底，不抛堆栈给前端；不将失败写成成功记录 | FR-16,21 | `tests/test_llm.py`、`test_agent.py`、`test_tools_validation_branches.py` |

### 7.3 FR → US/AC → 测试（四层追踪，全部使用真实文件）

> 证据路径相对于仓库根。`E2E` 指 `e2e/`；`✓` 表示现有测试或固定评测已覆盖，新增缺口在附录 C。此处列的是**主证据**，不是唯一测试。所有测试文件真实存在；不使用猜测性引用。

| FR | US/AC | 主要自动化证据（真实文件） |
|---|---|---|
| FR-01 | US-01/AC-01a,b；AC-EX-13 | `tests/test_auth.py`、`tests/test_token_lifecycle.py`、`tests/test_cookie_auth.py`、`tests/test_auth_session_ui.py` |
| FR-02 | US-02/AC-02a | `tests/test_fitness.py`、`tests/test_profile_ui.py`、`tests/test_sdd_core.py` |
| FR-03 | US-02/AC-02a | `tests/test_fitness.py`、`tests/test_adaptive_tdee.py` |
| FR-04 | US-03/AC-03a | `tests/test_pantry.py`、`e2e/pantry_smoke.py` |
| FR-05 | US-04/AC-04a；AC-EX-16 | `tests/test_recipes_api.py`、`tests/test_recipe_ui.py`、`tests/test_recipe_pages.py`、`tests/test_recipe_rating.py` |
| FR-06 | US-05/AC-05a；AC-EX-16 | `tests/test_recipe_engine.py`、`tests/test_recipe_engine_branches.py`、`evaluation/results/latest.json` |
| FR-07 | US-06/AC-06a；AC-EX-07 | `tests/test_recipe_custom_api.py`、`tests/test_recipe_gen.py`、`tests/test_sdd_recipes_voice.py` |
| FR-08 | US-07/AC-07a | `tests/test_recipe_rating.py`、`tests/test_sdd_core.py`、`e2e/favorites_smoke.py` |
| FR-09 | US-08/AC-08a；AC-EX-02 | `tests/test_meal_log.py`、`tests/test_sdd_core.py`、`tests/test_photo_meal.py`、`e2e/photo_meal_smoke.py` |
| FR-10 | US-08/AC-08a | `tests/test_weight_log.py`、`tests/test_exercise.py`、`tests/test_meal_log.py`、`e2e/progress_smoke.py` |
| FR-11 | US-08/AC-08a；AC-EX-11 | `tests/test_weekly_report.py`、`tests/test_meal_log.py`、`e2e/weekly_report_smoke.py` |
| FR-12 | US-09/AC-09a | `tests/test_fitness_advice.py`、`tests/test_fitness_scene.py`、`tests/test_fitness_agent_tools.py` |
| FR-13 | US-09/AC-09a | `tests/test_fitness_plan.py`、`tests/test_fitness_plan_branches.py`、`tests/test_meal_plan_properties.py`、`tests/test_diabetes_gl_policy.py` |
| FR-14 | US-05/AC-05a；US-10/AC-10a | `tests/test_diabetes_gl_policy.py`、`tests/test_health_diet.py`、`tests/test_remediation_coverage.py` |
| FR-15 | US-11/AC-11a | `tests/test_food_nutrition_more.py`、`tests/test_food_sources.py`、`tests/test_food_data.py`、`evaluation/results/latest.json` |
| FR-16 | US-12/AC-12a；AC-EX-01,17 | `tests/test_chat.py`、`tests/test_agent.py`、`tests/test_tools.py`、`tests/test_tools_validation_branches.py` |
| FR-17 | US-13/AC-13a；AC-EX-06 | `tests/test_user_memory.py`、`tests/test_memory_toggle.py`、`tests/test_alembic_migrations.py` |
| FR-18 | US-14/AC-14a | `tests/test_turn_planner.py`、`tests/test_fitness_plan.py`、`tests/test_agent.py` |
| FR-19 | US-15/AC-15a；AC-EX-09 | `tests/test_ws_voice.py`、`tests/test_voice_ui.py`、`tests/test_chat_tts_ui.py`、`e2e/voice_ws_real_smoke.py`、`e2e/voice_ws_ui_smoke.py` |
| FR-20 | US-16/AC-16a；AC-EX-08 | `tests/test_vision.py`、`tests/test_sdd_vision.py`、`tests/test_photo_meal.py`、`e2e/photo_meal_smoke.py` |
| FR-21 | US-17/AC-17a；AC-EX-14 | `tests/test_web.py`、`tests/test_web_dns_pinning.py`、`tests/test_food_data.py` |
| FR-22 | US-18/AC-18a | `tests/test_reminders.py`、`tests/test_shopping.py`、`e2e/reminders_ui_smoke.py` |
| FR-23 | US-19/AC-19a；AC-EX-05 | `tests/test_conversations.py::test_export_and_delete_include_conversations`、`tests/test_audit_trail.py`、`tests/test_hardening.py`、`tests/test_consent.py` |
| FR-24 | US-20/AC-20a；AC-EX-04 | `tests/test_consent.py`、`tests/test_alembic_migrations.py` |
| FR-25 | US-21/AC-21a；AC-EX-15 | `tests/test_settings_ui.py`、`tests/test_sdd_ui.py`、`tests/test_online_required.py`、`e2e/accessibility_smoke.py`、`e2e/keyboard_flow_smoke.py` |
| FR-26 | US-22/AC-22a；AC-EX-03,10 | `tests/test_ai_budget.py`、`tests/test_ai_quota_reservation.py`、`tests/test_shared_rate_limit.py`、`tests/test_metrics.py`、`tests/test_audit_trail.py` |
| FR-27 | US-23/AC-23a；AC-EX-11 | `tests/test_chat_mode_switch_ui.py`、`tests/test_chat_layout_ui.py`、`e2e/chat_layout_smoke.py`、`e2e/direction_switch_smoke.py`、`e2e/home_dynamic_smoke.py` |
| FR-28 | US-24/AC-24a；AC-EX-12 | `tests/test_conversations.py`、`tests/test_alembic_migrations.py`、`e2e/conversation_sidebar_smoke.py` |
| FR-29 | US-25/AC-25a | `tests/test_feedback.py`、`e2e/feedback_ui_smoke.py` |
| FR-30 | US-26/AC-26a | `tests/test_cook_history.py`、`tests/test_cooking_companion.py`、`tests/test_cooking_companion_branches.py`、`e2e/cook_history_smoke.py`、`e2e/cooking_smoke.py` |
| FR-31 | US-27/AC-27a | `tests/test_recipe_rag.py`、`tests/test_retrieval_eval.py`、`evaluation/results/retrieval.json` |
| FR-32 | US-28/AC-28a | `tests/test_seed.py`、`tests/test_demo_script.py`、`tests/test_demo_assets.py`、`scripts/demo.py`、`data/seed.py` |

> 说明：上表测试路径均来自 2026-12-23 的实际 `tests/` 清单；反馈、做菜历史、菜谱 RAG 在本版分别对应 FR-29、FR-30、FR-31。

---

# 第二部分 · 设计

## 8. 总体架构与模块

### 8.1 架构图

```
浏览器（原生 HTML/CSS/JS，无构建）
  ├─ /ui 聊天（模式标签、SSE、多对话侧栏、语音/图片）
  ├─ /ui/profile /ui/progress /ui/report /ui/pantry /ui/shopping /ui/tools
  ├─ /ui/health-rules /ui/recipes/new /ui/my-recipes /ui/favorites /ui/recipe/{id} /ui/settings
  └─ fetch JSON/SSE/multipart、WebSocket /ws/voice、TTS speechSynthesis
                │
FastAPI（app/main.py）+ 中间件：request_id、脱敏访问日志、在线门禁 /api/connectivity
  ├─ deps：Cookie/Bearer 鉴权、CSRF（Cookie 写请求）、限流
  ├─ routers（23）：auth / profile / chat / memory / consent / recipes / pantry / fitness /
  │   medical / vision / voice / ws / shopping / reminders / cook_history / feedback / recipe_rag /
  │   food_data / web / health_diet / exercise / me / metrics
  ├─ 智能体：agent.run_agent ← prompt_registry(system.v4) + tools(34) + turn_planner + user_memory
  │    └─ LLMClient（OpenAI 兼容、流式、用量/重试）→ 外部文本/视觉模型
  ├─ services：见 §8.3；SLO/审计/追踪/预算/配方引擎/医学规则/营养/视觉/语音/RAG
  └─ 持久化：SQLModel → SQLite（本地默认）或 PostgreSQL；Alembic 0001~0011；可选 Redis（限流/预算/WS 共享状态）
外部：LLM、视觉模型、USDA FDC、web_search/fetch_webpage；本机：Windows System.Speech（D0 转写）
```

### 8.2 部署与配置矩阵

| 环境 | 数据库 | 限流/缓存 | `APP_ENV` | 用途/注意 |
|---|---|---|---|---|
| 本地开发 | SQLite 文件（`data/fridgechef.db`）或测试临时库 | 默认 database；Redis 可选 | development（默认） | `run_local.py --no-browser` 启动，无自动 reload；**改代码必须重启**；同意生产闸门不阻断（dev） |
| 自动化测试 | 内存 SQLite/临时 SQLite；可选真 PostgreSQL 16@55432、Redis 7@56379 | 真实 PG/Redis 或 in-memory | `test`/dev（`test_consent.py` 用 monkeypatch 临时 production） | `fc-continue/run_ci312_coverage.sh`；PG/Redis 未运行则对应测试报错/失败，不算通过 |
| 课程演示 D0 | SQLite | 默认（如无 Redis 则进程内/数据库） | development | 登录一次性演示账号；语音真转写需 Windows；`MOCK_VISION` 可兜底 |
| Docker/Linux D1 | 可 SQLite/PostgreSQL（非 root 镜像） | Redis 可选；多 worker 需 Redis 才能共享限流/WS/预算缓存 | 按部署设置 | **无 Windows 语音**；未做 multi-host 生产验证；生产必须设强 JWT_SECRET、TrustedHost、HTTPS 反代 |
| 生产（未交付） | PostgreSQL 建议 | Redis 必须共享状态 | production | 同意缺失会挡档案写入；无正式 SLA/PIPIA 签字；见附录 C/B 待办 |

配置：`app/config.py` 读取环境（`DATABASE_URL`、`LLM_BASE_URL/API_KEY/MODEL`、`VISION_*`、`JWT_SECRET`、`JWT_EXPIRE_MINUTES`、`AUTH_COOKIE_ENABLED`、`APP_ENV`、`RATE_LIMIT_BACKEND/REDIS_URL`、`AI_DAILY_TOKEN_LIMIT`、`AI_MONTHLY_TOKEN_LIMIT`、`METRICS_SCRAPE_TOKEN` 等）；`.env` 不入库。密钥只通过环境/Secret 注入，不写日志/响应。

### 8.3 模块划分（与代码文件逐一对应；完整 22 表/91 API 见 §9/§10）

| 层/文件 | 职责 |
|---|---|
| `app/main.py`、`app/config.py`、`app/database.py`、`app/deps.py`、`app/models.py`、`app/schemas.py` | 入口/路由挂载/静态/文档页；配置校验；连接与迁移/补列/旧消息回填；鉴权依赖/CSRF；SQLModel 模型与 Pydantic schema |
| **routers**：`auth.py` `profile.py` `chat.py` `memory.py` `consent.py` `recipes.py` `pantry.py` `fitness.py` `medical.py` `health_diet.py` `vision.py` `voice.py` `ws.py` `shopping.py` `reminders.py` `cook_history.py` `feedback.py` `recipe_rag.py` `food_data.py` `web.py` `exercise.py` `me.py` `metrics.py` | HTTP/WS/SSE 接口层；参数/权限/响应；不承载业务规则 |
| **services**：`agent.py` `llm.py` `prompt_registry.py` `tools.py` `turn_planner.py` `user_memory.py` `home_suggestions.py` | 智能体循环、模型流式/重试/用量、prompt hash、34 工具/确认、计划验证、记忆、首页建议 |
| `fitness.py` `adaptive_tdee.py` `fitness_advice.py` `fitness_plan.py` `exercise_engine.py` `nutrition_context.py` `diet_stats.py` `weekly_report.py` | 档案目标/自适应 TDEE、动作库/建议、餐单、运动消耗、营养上下文、日报/周报/月报 |
| `recipe_engine.py` `recipe_gen.py` `recipe_helper.py` `recipe_rag.py` `recipe_replace.py` `recipe_research.py` `cooking_companion.py` `favorite_profile.py` `food_nutrition.py` `food_data.py` `health_diet.py` `medical_rules.py` | 推荐/生成/检索/替换/陪伴、收藏画像、本地营养库、USDA/联网研究、慢病规则与安全护栏 |
| `vision.py` `video_meal.py` `local_speech.py` `voice_commands.py` `transcribe_wav.ps1` | 图片校验/OCR/新鲜度、视频抽帧、Windows System.Speech 转写、语音命令 |
| `auth_cookies.py` `tokens.py` `rate_limit.py` `ai_usage.py` `audit.py` `metrics.py` `tracing.py` `logging_setup.py` `backup.py` `connectivity.py` `scheduler.py` `web.py` `conversations.py` | Cookie/CSRF、JWT/刷新、限流、AI 预算/锁、审计/指标/追踪/日志、备份、连通性、定时提醒扫描、联网、对话标题与归属 |
| **前端页面**：`app/static/chat.html`、`settings.html`、`profile.html`、`progress.html`、`report.html`、`pantry.html`、`shopping.html`、`create-recipe.html`、`my-recipes.html`、`favorites.html`、`recipe.html`、`tools.html`（`/ui/tools` **存在**）、`health-rules.html` 及对应 `.js/.css`；公共 `app-nav.js`、`i18n.js`、`locales/`、`tts-voice.js`、`online-gate.js` | 页面/交互/SSE/WS/导出入口；与原设计“UI 列表”对齐；**不再漏 `/ui/tools`** |

### 8.4 关键时序图（Mermaid）

**SSE 对话时序（契约见 §10.3）**

```mermaid
sequenceDiagram
    participant B as 浏览器
    participant A as FastAPI /api/chat
    participant C as Conversation/ChatMessage DB
    participant L as LLM（兼容流式）
    participant T as tools（34）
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

### 8.5 离线门禁的真实机制与边界

`online-gate.js` 在**已经加载并运行的页面**里监听 `offline`/`online`、每 15s `fetch /api/connectivity` 并在 `navigator.onLine===false` 时直接 `setOffline(true)`；门禁 `#offlineGate` 显示、其他 body 子元素 `inert`、焦点陷阱、恢复网络后自动重试解除。`/api/connectivity` 是服务器可达性检查，不用于离线启动。**没有 Service Worker/离线缓存**：断网后新开标签/强制刷新需要浏览器 HTTP 缓存或应用已加载；因此按“已打开页面断网门禁”验收，不宣称冷启动离线可用（B-11）。该机制和测试在 `tests/test_online_required.py`；页面无脚本时不能解锁。若未来承诺 PWA 离线冷启动，需要新增缓存层与版本策略，当前不在交付范围。

## 9. 数据模型（22 表、约束、索引、级联、迁移）

### 9.1 ER 图（实体-关系主图；箭头方向=外键指向）

```mermaid
erDiagram
    USER ||--o{ CONVERSATION : has
    USER ||--o{ CHAT_MESSAGE : owns
    CONVERSATION ||--o{ CHAT_MESSAGE : groups
    USER ||--o{ USER_MEMORY : remembers
    USER ||--o{ PANTRY_ITEM : keeps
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

> 说明：`CONVERSATION ||--o{ CHAT_MESSAGE` 是**应用层逻辑关联**；`chat_message.conversation_id` 建了索引/可空，但迁移 0011 未加数据库外键约束（应用在切换/清理/删除时保证归属），见 §9.4。未画出的一对多如 `REVOKED_TOKEN` 仅存 jti，不依赖用户外键。`food_nutrition` 为无 user 的全局参考表；`ai_*` / `audit_event` 不随用户删除的匿名审计需看 §9.4。

### 9.2 表清单、键与索引（摘自 SQLModel metadata）

| 表 | 主键/唯一/索引（关键） | 说明 |
|---|---|---|
| `user` | PK id；UNIQUE `username`(1–20)；`ix_user_username`；SQLite AUTOINCREMENT 防 id 复用 | 账号、档案、偏好、目标、方向、同意状态（version/at）、memory_enabled 等宽表 |
| `conversation` | PK id；`ix_conversation_user_id` | user_id、title VARCHAR(40)、title_is_auto、created_at/updated_at（UTC） |
| `chat_message` | PK id；`ix_user_id`；`ix_conversation_id`；无 DB FK | role user/assistant、content、created_at；按 conversation_id 隔离 |
| `user_memory` | PK id；`ix_user_id` | kind/content(240)/source(来源标记)/source_message_id/created_at/updated_at；20 条上限由服务层校验 |
| `pantry_item` | PK id；`ix_user_id`；`ix_name` | name/quantity/unit/category/expires_at/source/manual/created/updated |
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

### 9.3 枚举/约束字典（与代码一致）

`role ∈ user/assistant`；`conversation.title_is_auto` 布尔；`memory.kind ∈ fact/preference/goal/routine`；`profile_direction ∈ fitness/healthy/medical`；`goal/fitness_goals ∈`（见 §4）；`chronic_tags` 仅四种归一码（中文别名归一）；`source` meal_log ∈ manual/voice/ocr/photo/video/recipe 等；`ai_usage.operation` 为实际调用操作名（如 chat/vision/search/recipe_generate）；唯一约束只有 `user.username`、`favorite(user_id,recipe_id)`、`recipe_rating(user_id,recipe_id)`、`refresh_token.token_hash`、`food_nutrition.food_name` 等（完整见 metadata/§9.2）。数值字段均非负/范围由 Pydantic 输入层校验；业务不合法返回 422，权限失败 401/403，资源不存在/非本人 404。

### 9.4 删除级联、事务与保留

- **账号删除（`DELETE /api/me`，密码确认）**：应用层在 `app/routers/me.py` 显式 `delete(...)`：Favorite、PantryItem、ShoppingItem、Reminder、CookHistory、ChatMessage、Conversation、UserMemory、MealLog、ExerciseLog、WeightLog、RecipeRating、AIUsageRecord、AIQuotaReservation、AIQuotaLock、RefreshToken、AuditEvent，再删自有 Recipe 及引用、最后 `session.delete(user)`、commit；清除 auth cookies，随后写一条无 user_id 的匿名 `privacy.account_deleted`。**不是数据库 ON DELETE CASCADE**：SQLite 外键不依赖级联；Conversation→ChatMessage 逻辑外键由应用保证。
- **旧数据迁移**：`0011_conversations` 建 `conversation`，加 `chat_message.conversation_id`+索引，把 null conversation_id 的旧消息按 user 分组插入「历史对话」并回填；SQLite `init_db` 幂等补列 + `backfill_legacy_conversations`。旧版本 `DELETE /api/chat/history` 无参仍可全清；前端新对话不再调它。
- **事务边界**：每个工具/路由用 SQLModel Session 同一事务 commit；**跨工具/跨记录没有分布式事务**（如 `log_meal` 成功而之后的辅助更新失败，不会自动回滚前一步）。重试不保证写操作幂等；caller 应查看工具结果/不自动重试已成功写操作（B-03）。用户重复提交的餐食不静默合并，可由 DELETE 撤销。
- **时间**：DB 时间一律 UTC；前端显示本地时区；慢病规则按用户本地日期（看 `medical_rules` 使用 date/时区逻辑）统计（文档口径以代码为准）。
- **保留**：主库删号即清；备份保留/轮换未实现（手动备份，RPO 目标 ≤24h）；审计匿名删除事件保留；不设个人数据自动 TTL 或账户休眠删除。
- **同意历史**：当前状态在 `user.sensitive_consent_version/at`；每次 grant/revoke 写 `audit_event` 的 `privacy.sensitive_consent_granted/revoked`（detail 含 version，created_at 为事件时间）。撤回清 user 两字段；历史需查 `/api/me/audit-log`，**无独立同意历史表/已授予版本列表 API**（B-02）。撤回不影响此前处理；在 production 下影响下一次 `PUT /api/profile` 的 403；dev 不阻断（CI 未整体跑 production，只有 `test_consent.py` monkeypatch 测试）。
- **反馈**：无独立 feedback 表；AuditEvent `feedback.helpful`/`feedback.unhelpful`，detail 可含 message_id/reason；`feedback/summary` 从本人的这些审计事件聚合。不要把它记成独立实体。

## 10. 接口契约（不是接口清单）

通用：前缀 `/api`；除注册/登录/刷新/health/connectivity/静态之外需 Cookie（Access）+ 写请求 `X-CSRF-Token`（等于 `fridgechef_csrf` Cookie）或 Bearer；JSON UTF-8（推荐响应含 UTF-8）；成功 2xx/201/204，错误用 FastAPI `{"detail": ...}`（校验错误 `detail` 为数组 `loc/msg/type`）；分页 `limit`/`offset` 边界见每端点（默认 1..200/0..）；列表按 id 升序或注明；限流 429 带 `Retry-After` 秒；**无 `/api/v1` 版本前缀，当前路径即 v1 契约；破坏性变更须新路径或版本前缀（当前未实现版本头策略，附录 C B-03）**。

### 10.1 错误码矩阵

| HTTP | 情形 | 响应体示例 |
|---|---|---|
| 400 | 参数语义不合法/业务错误（如未命中搜索） | `{"detail":"..."}` |
| 401 | 未登录、token 过期/吊销、密码错误 | `{"detail":"登录已过期..."}`, 清除 auth cookie（随实现） |
| 403 | 已登录但无权（如 production 未敏感同意写档案、CSRF 失败） | `{"detail":"请先在设置页勾选..."}` |
| 404 | 资源不存在或不属于当前用户（聊天对话/消息/菜谱/运动记录等） | `{"detail":"对话不存在"}`, `{"detail":"聊天消息不存在或不属于你"}` |
| 413/415/422 | 上传过大/类型不支持/校验失败 | 413/415 `{"detail":...}`；422 `{"detail":[{"type":"...","loc":["body","field"],"msg":"...","input":...}]}` |
| 429 | 限流/配额/锁占用 | `{"detail":"AI 额度..."}` + `Retry-After: <seconds>`（自然日/月/窗口） |
| 500/503 | 未预期异常/预算锁暂不可用/上游不可用 | 不返回堆栈/密钥；`{"detail":"...请稍后再试"}` |

### 10.2 关键端点契约（示例）

**A. 对话：`POST /api/chat`（SSE）** — 已有 `tests/test_chat.py`、`test_conversations.py` 契约测试。
Request：
```json
{"message":"今天晚餐吃什么？","conversation_id":12}
```
`conversation_id` 可省略（兼容旧：续最新会话；若都无则新建）。`history` 可显式传≤20 条（仅兼容/测试，正常前端不传）。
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
- `GET /api/chat/history?limit=50&conversation_id=12` → `200 [ChatMessage...]`（缺 conversation_id 回退最新；不存在的自有/他人 id 均 404；limit 1..200）；`DELETE /api/chat/history[?conversation_id=]`：无参全清旧语义；带参只删本人该会话；`/api/chat/suggestions` → 首页建议规则/LLM字段结构（测试 `test_home_suggestions.py`）。

**C. 反馈/做菜/RAG/同意/数据权**：
- `POST /api/feedback` body `{"helpful":true,"message_id":123,"reason":"清楚"} ` → `201 {"ok":true,"helpful":true,"message_id":123}`；他人 message_id 404；`GET /api/feedback/summary` → `{"helpful":1,"unhelpful":0,"total":1}`。
- `POST /api/cook-history` `{"recipe_id":1}` → 201 `{"id":..,"recipe_id":1,"recipe_title":"...","cooked_at":"..."}`；`GET /api/cook-history?limit=20` → `{"count":..,"items":[...]}`；菜谱 no visible → 404。
- `POST /api/recipe-rag/ask`（按 `app/routers/recipe_rag.py` 请求模型，返回检索回答/引用；测试 `test_recipe_rag.py`）；`POST /api/recipes/{id}/cooking-ask` / `GET /api/recipes/{id}/cooking-guide`（烹饪陪伴/步骤；与 RAG 分开）。
- `GET /api/consent/sensitive` → `{"type":"sensitive_personal_information","policy_version":"...","granted":false,"granted_at":null,"consent_text":"..."}`；`POST /api/consent/sensitive {"granted":true|false}` → 同上当前状态（并写审计）。
- `GET /api/me/export` → JSON 对象：`exported_at, account, profile, pantry_items, custom_recipes, favorites, meal_logs, weight_logs, exercise_logs, shopping_items, reminders, cook_history, chat_messages, conversations, user_memory, recipe_ratings, ai_usage, audit_events`（无 password_hash/密码/token 明文；`audit_events` 为本人脱敏事件）；`DELETE /api/me {"password":"..."}` → 204/401，成功后旧凭证失效（随 Cookie 清）。
- `GET /api/me/audit-log?limit=50` → `{"count":..,"events":[...]}`；`GET /api/me/ai-usage` → 日/月预算摘要。
- `GET /api/metrics` → 当前进程指标 + 本人 ai_budget（需登录）；`GET /api/metrics/prometheus` → text，需登录或 `METRICS_SCRAPE_TOKEN` Bearer；抓取令牌视图不含个人预算（`app/routers/metrics.py`）。

**D. 其他资源契约（组索引，完整字段由 Pydantic schema/OpenAPI `/docs` 定义）**：
- 认证：`POST /api/auth/register`（username 1–20、password 8–72）201 `TokenResponse`；`POST /api/auth/login`；`POST /api/auth/refresh`；`POST /api/auth/logout`；`POST /api/auth/logout-all`；`GET /api/auth/me`。422 校验错误、401 错误凭据、429 限流。
- 档案：`GET/PUT /api/profile`（PUT 生产同意闸门；未同意 403）；`GET/POST /api/profile/direction`；`GET /api/profile/targets`。
- 菜谱：`GET/POST /api/recipes`；`GET /api/recipes?query&max_time&cuisine&scene&difficulty&limit(1..200)&offset`；`GET /api/recipes/{id}`（404）；`POST /api/recipes/recommend`；`POST /api/recipes/generate`；`POST /api/recipes/custom`；`GET /api/recipes/mine`；`POST /api/recipes/recognize`；`{id}/favorite|rate|scale|alternatives|substitutions|replace-ingredient|replace-options|cooking-guide|cooking-ask`；收藏组 `/api/recipes/favorites/*`。
- 记录：`POST/GET/PATCH/DELETE /api/fitness/meals[/{id}]`；`/api/fitness/meals/estimate`；`/api/fitness/weight`；`/api/fitness/workouts[/{id}]`；`/api/fitness/progress`；`/api/fitness/report/{weekly,monthly}`；`/api/fitness/exercises`；`/api/fitness/daily-advice`；`/api/fitness/day-targets`；`/api/fitness/meal-plan`、`/api/fitness/meal-plan/shopping-list`；`/api/fitness/shopping-list`。
- 医疗/健康：`/api/medical/chronic-tags`、`/day-targets`、`/progress-extra`、`/red-black-list`、`/risk-review`、`/rules`、`/validate-meal`；`/api/health-diet/{advice,plan}`；`/api/medical/validate-meal` 只做通用规则。
- 营养/搜索：`GET /api/food-data/search?query=`；`POST /api/web/search`；工具 `query_nutrition`（服务层，不是独立 GET）。
- 视觉/语音：`POST /api/vision/{meal-photo,ocr,freshness,video-meal}`；`POST /api/voice/transcribe`；`WS /ws/voice`（首帧/音频、Origin+鉴权、滑动窗口）。上传限制见 `tests/test_vision.py`。
- 购物/提醒/账本：`/api/shopping/items[/{id}]`、`/api/shopping/from-recipe/{recipe_id}`、`/api/reminders[/{id}/done]`。`/api/health`、`/api/connectivity`；完整 91 条路径见附录 B。

### 10.3 SSE 与内部事件协议（正式定义，不以代码代替）

- **对客户端协议**：HTTP 200 且 `Content-Type: text/event-stream`；帧为 `data: {json}\n\n`；JSON `type` 只允许 `delta|tool_call|final|error`；`final` 后必须 `data: [DONE]\n\n`；流开始前错误用常规 JSON HTTP 错误（401/402/404/422/429/503）；流中错误用 `error` 事件；客户端不应把缺少 `final` 的流视为成功。`final.engine` 必须如实 `llm|rule|web`。`delta` 可 0..N 条，`tool_call` 可 0..N 条（发生在 final 前）；不并行穿插 tool_call 的最终落库时机：工具执行完成即发 tool_call，final 在末尾。
- **服务端内部事件**（`run_agent`）为 `text`→`delta`、`tool_call`→`tool_call`、`done`→`final`（failed/异常→`error`或规则兜底）；内部事件不直接暴露给浏览器。此映射由 `app/routers/chat.py` 实现并有 `tests/test_chat.py` 断言。
- **类型/字段示例**：见 §10.2 A 表；`tool_call.args` 已解析为对象（JSON 解析失败会变成错误结果回灌，不发给前端堆栈）；`message_id` 可能为 null（失败/无最终内容）；会话 id 与 title 必须在成功 final 出现。旧客户端忽略新增字段。

### 10.4 幂等/并发/限流说明（现状边界）

- 目前**没有**请求级 Idempotency-Key 或重试幂等映射（后端/前端 grep 无实现）；前端 `busy` 仅同页防连点。多标签页/网络重试可能重复写 meal/pantry 等；此类接口返回 201 与新 id，可用对应 DELETE/PATCH 撤销/修正。此缺口列 B-03。
- AI 配额并发：见 NFR-04 / `ai_quota_lock` 行锁与 reservation TTL；SQLite/PG 均有测试；超过限额 429 带 Retry-After 到下次重置。
- 限流：默认配置见 NFR-12；Redis 可选、不可用时降级数据库/内存；429 携带 Retry-After；无 `X-RateLimit-Limit/Remaining` 响应头（未实现，列 B-03）。
- API 版本：路径当前无版本段；破坏性契约改动未来须引入 `/api/v2` 或版本头；调用方以 `/openapi.json` 当前契约为准。

## 11. 安全、隐私、威胁模型与运维

### 11.1 信任边界与威胁模型（摘要，非形式化证明）

| 威胁 | 例子/入口 | 已有控制（文件/测试） | 残余风险 / 待办 |
|---|---|---|---|
| 身份冒用/会话重放 | 盗 token、Refresh 重用、CSRF | bcrypt、JWT 版本/Refresh 家族重用撤销、Cookie HttpOnly+SameSite+CSRF double-submit（`auth_cookies.py`、`deps.py`）；`test_token_lifecycle.py`、`test_cookie_auth.py` | 无 MFA；无外部渗透（B-08）；生产 TLS/反向代理由部署决定 |
| 越权/IDOR | 改他人对话/消息/菜谱/记录 | 所有查询按 current_user/conversation_id 过滤、资源 404；`tests/test_conversations.py`、`test_auth.py`、`test_sdd_core.py` 等 | 需保持新接口用户归属测试；`conversation_id` 是应用层约束无 DB FK |
| 提示注入/网页/文档 | 恶意网页内容、上传图片文字、历史消息 | 网页内容只当数据；输出守卫/医疗红线；工具参数 JSON Schema 白名单/当前用户；`recipe_rag` 本地检索不调 LLM 编造；`test_web_dns_pinning.py`、`test_tools.py` | 无独立 LLM 红队/对抗评估；上传 OCR 注入文本仍需审阅（B-08） |
| 记忆投毒/越权注入 | 模型将网页/用户输入误导写入长期记忆 | 只在 memory 开启时工具可见；可查看/删除/关；20 条上限；source="assistant" 标记，source_message_id 目前未在工具层绑定（写残留） | **记忆写入无独立审核/来源净化/可信度校验**；只有提示词约束，属残余风险，需 B-04 或人工复核；不要把它当可信医疗/身份信息 |
| 工具副作用滥用 | 模型直接调用写库工具（add_pantry_items/log_meal/set_chronic_tags 等） | 参数 schema、白名单、用户隔离、服务层约束；save_custom_recipe 两阶段确认（token 绑定 user/草稿 fingerprint、900s TTL、内存字典，进程重启/多 worker 不共享） | **尚无统一人工确认策略**：除 save_custom_recipe 外写工具可能直接写；确认 token 非跨进程；B-04 待评估/统一 |
| 预算/成本滥用 | 批量调用 LLM、并发绕过 | 每用户 `ai_quota_lock` 行锁、原子 reservations、日/月 token 限额、429 Retry-After、请求限流；`test_ai_budget.py` | 客户端中断/超时的已消耗 token 记账可能不完整；无账单核对/供应商对账（附录 C） |
| 上传/SSRF | 恶意图片、超大文件、内网 URL | Pillow 安全解码/拒绝 TIFF/EXIF/尺寸限制；上传白名单；DNS pin/内网限制；`test_vision.py`、`test_web_dns_pinning.py`、`test_pillow_cve_mitigation.py` | Pillow CVE-2026-137940 有记录豁免（见 docs/35）；上游无修复前残余；无恶意文件沙箱 |
| 数据泄漏/密钥 | 日志/响应/导出、metrics 未授权 | 日志脱敏、导出剔除密码/token、`.env` 不入库、秘密扫描、metrics 需登录或 scrape token（普通用户只能看自己预算；抓取视图无个人数据） | 正式隐私政策/DPA/外部合规审计未做（课程非上线）；备份加密/访问未实现 |
| 医疗安全 | 急症/用药/诊断/严重慢病 | 前端/服务 `screen_health_question` 医疗红线、后置 `guard_health_output`、慢病阈值、免责声明、医生优先话术 | 无临床签署；营养/GI/嘌呤估算；不能覆盖真实患者共病/孕期/术后；真实用户错误仍可能（附录 C） |
| SSRF/外网失败 | 搜索/抓网页超时/恶意重定向 | 有超时、URL/DNS pin 校验；失败返回错误；`test_web.py` | 外部服务不可控；不同网络环境差异；未做压测 |

### 11.2 同意、隐私与合规边界

- 遵循最小必要：健康档案、饮食/体重/慢病标签等敏感个人信息仅在 `memory_enabled`/同意开关和请求上下文中使用；不用于广告/训练。
- 同意当前状态字段 + 审计事件历史见 §9.4；production `PUT /api/profile` 强制 403 缺少 `sensitive_consent_version`；dev/test 不阻断（课程演示）。**这不是“取得所有法律合规认证”**；正式 PIPIA 正本 `docs/38` 仍为待签，外部法律意见/备案不属课程作业（T-56/B-07）。
- 数据导出/删除路径见 §10.2 C；删号不清理旧备份（无自动保留策略）；匿名 `privacy.account_deleted` 审计保留；不对用户数据做自动 TTL。
- 医疗模式仅通用饮食参考，不诊断/处方；营养/运动建议自带免责声明；所有评效不宣称临床效果。
- 审计事件元数据（action/outcome/request_id/client_ip/detail≤500）脱敏，不写密码/token/健康正文；但 detail 字段具体由调用者传入，需按测试/评审持续检查。

### 11.3 认证、CSRF、SSRF 与上传的具体策略

- 认证：注册用户名 1–20 字唯一（允许单字），密码 8–72 字由 bcrypt 哈希；Access JWT 短时 + Refresh 轮换/重用检测；token_version 支持全局登出；Bearer 或 HttpOnly Cookie。Cookie 写请求（POST/PUT/PATCH/DELETE）要求 `X-CSRF-Token` 等于可读 `fridgechef_csrf` Cookie（`auth_cookies.csrf_ok`）；`AUTH_COOKIE_ENABLED` 测试默认关，生产/演示开。
- 限流：`auth_rate_limit_per_minute=30`（注册等）、`login_rate_limit_per_minute=10`、`ai_rate_limit_per_minute=20`；数据库默认、Redis 可选、内存回退；滑动/固定窗口实现见 `rate_limit.py`；超限 429+`Retry-After`。
- SSRF：抓取 URL 严格 http/https、拒绝 localhost/私网/元数据地址、解析后 pin IP 再连、重定向检查、响应/时长上限（`web.py`、`tests/test_web_dns_pinning.py`）；外部网页内容进模型时标注数据边界。
- 上传：vision/photo/OCR/视频接口接受 base64 或 multipart（以实际路由为准）；白名单 MIME（JPEG/PNG/WebP；视频格式受限）、大小上限、像素/帧数/时长限制，Pillow `Image.open` 安全处理、拒绝 TIFF、剥离/转存不保留 EXIF 敏感 GPS（实现见 `vision.py`、`video_meal.py`，测试 `test_vision.py`/`test_sdd_vision.py`）；未同意外发前不得调用第三方视觉模型（前端检查+后端/测试口径）；上传不落永久原图/不可跨用户访问（以临时/不入库为设计口径）。
- 记忆开关：`memory_enabled=False` 时不注入、不提供两个记忆工具、`execute_tool` 拒绝；还有 `PATCH /api/memory/settings` 审计。记忆失败/满明确报错，不丢旧条目。

### 11.4 并发、一致性与可观测性/运维

- **配额**：`ai_quota_lock` 每用户行 `UPDATE` 串行化（SQLite 写锁，PG 行锁）；计算日/月已用+预留，原子写 `ai_quota_reservation`（TTL 默认由配置）；`finally` 异步释放；TTL 过期清理；预算用尽 429+Retry-After；并发测试 `tests/test_ai_quota_reservation.py`、`test_ai_budget.py`。**不**保证跨多个工具的数据库事务原子性；不保证通用写操作幂等。
- **SSE/流式**：客户端断开→Starlette 取消生成器，`finally` 释放预留；已产生的模型用量可能来不及入账（残余，B-03）；未完成 assistant 通常不落库；前端 `sendMessage` catch 把读取失败显示为错误、保留部分文本（见 AC-EX-01）；**未设前端读取超时/自动重试**（B-03）。
- **并发 UI**：同页 `busy` 禁发送；多标签/多设备可同时写同一用户数据，无乐观锁/幂等键；以最后写入/多条记录呈现，不静默合并。用户可通过撤销/修改处理重复。
- **记忆上限**：应用层事务计数（`list_user_memory` 比 MAX+1）+加锁? 未加数据库 CHECK；并发可能少量超出（残余，B-04）。当前模型是单用户低并发，非生产强一致。
- **可观测**：`request_id` 每请求；`metrics.py` 记录请求、LLM 延迟/失败用量、工具失败、计划检查、反馈计数、429/5xx 等；`tracing` span；`/api/metrics` 需登录；Prometheus 抓取需登录或 `METRICS_SCRAPE_TOKEN`；`docs/17` 告警规则/事故模板是本地 runbook，无真实通知值班。
- **备份/恢复**：`app/services/backup.py` SQLite 在线备份 API（integrity_check 后原子替换）、`restore_sqlite` 拒绝覆盖；`scripts/backup_restore_check.py` 已演练；**只支持 SQLite 文件库，PostgreSQL pg_dump/PITR 未演练；手动、无定时、无异地、无加密、无保留期**；RPO≤24h/RTO≤30min 为目标（未测真实）。
- **环境/迁移**：dev/test/课程演示/生产配置见 §8.2；Alembic 0001..0011 单 head，downgrade 可回退（`tests/test_alembic_migrations.py` 含 roundtrip）；SQLite `init_db` 幂等；回滚需旧镜像+备份（见 docs/17）；`.env`/Secret 不入库；生产 HTTPS/Cookie 属性/TLS 由反代配置，非内置 TLS。

## 12. 任务分解（WBS：负责人/依赖/估时/DoD/里程碑出口）

角色：`DEV` = 尤浩扬（项目作者 / 主开发，1 人；单人开发，各工作面由本人跨角色承担）；`AI` = 小胜（文档/验证/脚本协助）；`EXT` = 外部待指派（老师/营养师/第三方/评审）。估时为计划人时，不是实际耗时；已完成项以代码+测试+文档为准。每个任务 DoD 至少包含：代码/文档/测试三者之一可复现证据 + 变更记录。状态快照为 2026-12-23；未完成的放 §12.3。

### 12.1 已完成任务（☑）

| ID | 任务（交付） | 负责人 | 前置 | 估时h | DoD / 证据（真实路径） | 状态 |
|---|---|---|---|---|---|---|
| T-01 | 需求范围、术语、边界与单一 SDD 结构 | DEV/AI | — | 4 | 本文件 §1–§7 | ☑ |
| T-02 | 数据库 22 表、迁移 0001~0011、旧消息回填 | DEV | T-01 | 10 | `app/models.py` `migrations/versions/0011_conversations.py` `tests/test_alembic_migrations.py` `tests/test_conversations.py` | ☑ |
| T-03 | FastAPI 入口/配置/静态页/文档页/健康检查 | DEV | — | 5 | `app/main.py` `app/config.py` `tests/test_health.py` `tests/test_config.py` `tests/test_health_home_ui.py` `tests/test_online_required.py` | ☑ |
| T-04 | 账号注册/登录/刷新/登出/吊销/Cookie+CSRF | DEV | T-02 | 8 | `app/routers/auth.py` `app/services/tokens.py` `auth_cookies.py` `tests/test_auth.py` `test_cookie_auth.py` | ☑ |
| T-05 | 限流、审计脱敏、request_id/metrics/tracing | DEV | T-03 | 8 | `rate_limit.py` `audit.py` `metrics.py` `tracing.py` `tests/test_shared_rate_limit.py` `test_metrics.py` `test_audit_trail.py` | ☑ |
| T-06 | 数据导出与删号（主库级联清单、密码确认、匿名审计） | DEV | T-04,T-05 | 4 | `app/routers/me.py` `tests/test_conversations.py` `tests/test_audit_trail.py` | ☑ |
| T-07 | 敏感同意 API/字段/设置 UI/审计/导出 + production 档案闸门 | DEV | T-02,T-04 | 6 | `app/routers/consent.py` `migrations/versions/0009_sensitive_consent.py` `tests/test_consent.py` `docs/39` | ☑ |
| T-08 | 长期记忆：表、自动规则、开关、设置/聊天页 UI、真实模型验收 | DEV | T-02,T-04 | 8 | `app/services/user_memory.py` `app/routers/memory.py` `migrations/versions/0008_user_memory.py` `0010_memory_toggle.py` `tests/test_user_memory.py` `test_memory_toggle.py` `fc-continue/auto-memory-live-result.json` | ☑ |
| T-09 | 健康档案 CRUD、三方向、档案 UI | DEV | T-04 | 6 | `app/routers/profile.py` `app/static/profile.*` `tests/test_fitness.py` `test_profile_ui.py` | ☑ |
| T-10 | BMR/TDEE/营养目标与自适应 TDEE（含缺失数据回退） | DEV | T-09 | 6 | `app/services/fitness.py` `adaptive_tdee.py` `tests/test_fitness.py` `test_adaptive_tdee.py` | ☑ |
| T-11 | 健身目标多选/主目标/场景、每日建议/动作推荐 | DEV | T-10 | 6 | `app/services/fitness.py` `fitness_advice.py` `exercise_engine.py` `tests/test_fitness_advice.py` `test_fitness_scene.py` | ☑ |
| T-12 | 冰箱手动 CRUD/批量/过期 + 前端口 | DEV | T-04 | 4 | `app/routers/pantry.py` `app/static/pantry.*` `tests/test_pantry.py` `e2e/pantry_smoke.py` | ☑ |
| T-13 | 菜谱库 52 道、搜索/过滤/分页/详情/步骤图 | DEV | T-02 | 8 | `data/seed.py` `app/routers/recipes.py` `app/static/recipe.*` `tests/test_recipes_api.py` `test_recipe_pages.py` | ☑ |
| T-14 | 推荐引擎（食材/目标/口味/评分/解馋/缺料） | DEV | T-10,T-12,T-13 | 10 | `recipe_engine.py` `favorite_profile.py` `tests/test_recipe_engine.py` `test_recipe_engine_branches.py` `evaluation/results/latest.json` | ☑ |
| T-15 | 收藏/分组/评分/口味画像 | DEV | T-13 | 5 | `favorite_profile.py` `app/routers/recipes.py` `tests/test_recipe_rating.py` `e2e/favorites_smoke.py` | ☑ |
| T-16 | 制定菜谱：生成/校验/两阶段确认/我的菜谱 | DEV | T-13,T-14 | 8 | `recipe_gen.py` `app/services/tools.py` `tests/test_recipe_gen.py` `test_recipe_custom_api.py` `test_sdd_recipes_voice.py` | ☑ |
| T-17 | 份量缩放、同营养替代、整道替换、缺料替代、烹饪陪伴 | DEV | T-13 | 6 | `recipe_replace.py` `cooking_companion.py` `tests/test_recipe_replace_helpers.py` `tests/test_cooking_companion.py` | ☑ |
| T-18 | 本地菜谱 RAG、联网优先菜谱参考、USDA/网页检索 | DEV | T-13 | 8 | `recipe_rag.py` `recipe_research.py` `food_data.py` `web.py` `tests/test_recipe_rag.py` `test_web.py` `test_web_dns_pinning.py` `test_food_data.py` | ☑ |
| T-19 | 拍照识菜（参考图→菜名/主料） | DEV | T-16,T-17 | 4 | `app/routers/recipes.py::recognize` `tests/test_sdd_recipes_voice.py` `e2e/recipe_image_fill_smoke.py` | ☑ |
| T-20 | 视觉四能力拆分：餐盘记餐草稿/确认 | DEV | T-04 | 6 | `app/routers/vision.py::meal-photo` `app/services/vision.py` `tests/test_photo_meal.py` `test_sdd_vision.py` | ☑ |
| T-21 | 视觉四能力拆分：营养标签 OCR | DEV | T-20 | 4 | `app/routers/vision.py::ocr` `tests/test_sdd_vision.py` `e2e/photo_meal_smoke.py`（真实/样例） | ☑ |
| T-22 | 视觉四能力拆分：食材新鲜度 | DEV | T-20 | 4 | `app/routers/vision.py::freshness` `tests/test_sdd_vision.py` | ☑ |
| T-23 | 视觉四能力拆分：≤10s 视频抽帧整餐识别 | DEV | T-20 | 5 | `app/services/video_meal.py` `app/routers/vision.py::video-meal` `tests/test_sdd_vision.py` `tests/test_vision_branches.py` | ☑ |
| T-24 | 记餐（手动/菜谱/自定义/语音/照片）、修改/撤销、扩展营养 | DEV | T-13 | 8 | `app/routers/fitness.py` `app/services/food_nutrition.py` `tests/test_meal_log.py` `test_photo_meal.py` `tests/test_sdd_core.py` | ☑ |
| T-25 | 体重/运动记录/今日进度 | DEV | T-24 | 5 | `app/routers/fitness.py` `app/services/exercise_engine.py` `tests/test_weight_log.py` `test_exercise.py` `test_progress_ui.py` | ☑ |
| T-26 | 周报/月报/均衡度 | DEV | T-24 | 5 | `weekly_report.py` `diet_stats.py` `tests/test_weekly_report.py` `e2e/weekly_report_smoke.py` | ☑ |
| T-27 | 健身餐单/训练日-休息日标准/采购清单 | DEV | T-10,T-11 | 8 | `fitness_plan.py` `app/routers/fitness.py` `tests/test_fitness_plan.py` `test_meal_plan_properties.py` `test_diabetes_gl_policy.py` | ☑ |
| T-28 | 慢病规则（四标签/阈值/红黑榜/风险复盘）+ 过敏同义词/医疗红线/输出守卫 | DEV | T-13,T-24 | 10 | `medical_rules.py` `health_diet.py` `tests/test_diabetes_gl_policy.py` `test_health_diet.py` `test_remediation_coverage.py` | ☑ |
| T-29 | 本地营养库/证据等级/query_nutrition 与营养上下文 | DEV | T-24 | 6 | `food_nutrition.py` `nutrition_context.py` `data/food_nutrition.json` `data/food_sources.json` `tests/test_food_sources.py` `test_food_nutrition_more.py` | ☑ |
| T-30 | 提醒/临期扫描/购物清单 | DEV | T-12,T-24 | 4 | `scheduler.py` `app/routers/reminders.py` `shopping.py` `tests/test_reminders.py` `test_shopping.py` `e2e/reminders_ui_smoke.py` | ☑ |
| T-31 | Agent：LLM 流式/重试/兜底、34 工具 schema、错误回灌 | DEV | T-04,T-24,T-28 | 14 | `llm.py` `agent.py` `tools.py` `tests/test_chat.py` `test_agent.py` `test_tools.py` `test_tools_validation_branches.py` | ☑ |
| T-32 | 显式计划与验证（turn_planner，缺工具一次重规划） | DEV | T-31 | 6 | `turn_planner.py` `tests/test_turn_planner.py` `tests/test_fitness_plan.py` | ☑ |
| T-33 | 首页动态建议/轮播（规则+LLM 缓存/配额/降级） | DEV | T-31 | 5 | `home_suggestions.py` `tests/test_home_suggestions.py` `e2e/home_dynamic_smoke.py` | ☑ |
| T-34 | 模式切换/聊天视口/推荐加载态修复 | DEV | T-33 | 6 | `app/static/chat.js` `chat.css` `e2e/chat_layout_smoke.py` `direction_switch_smoke.py` `docs/42` `docs/43` | ☑ |
| T-35 | 多对话侧栏/自动标题/点击切换/内联重命名 | DEV | T-02,T-31 | 8 | `app/services/conversations.py` `app/routers/chat.py` `app/static/chat.*` `tests/test_conversations.py` `e2e/conversation_sidebar_smoke.py` `docs/44` | ☑ |
| T-36 | 回答反馈（审计事件存储+原因+summary） | DEV | T-31 | 3 | `app/routers/feedback.py` `tests/test_feedback.py` `e2e/feedback_ui_smoke.py` | ☑ |
| T-37 | 做菜历史/烹饪问答/陪伴接口与页面 | DEV | T-17 | 4 | `app/routers/cook_history.py` `cooking_companion.py` `tests/test_cook_history.py` `test_cooking_companion.py` `e2e/cook_history_smoke.py` `cooking_smoke.py` | ☑ |
| T-38 | 语音：MediaRecorder/WS/本地转写/TTS/语音快问 | DEV | T-31 | 10 | `app/routers/ws.py` `voice.py` `local_speech.py` `app/static/chat.js` `tests/test_ws_voice.py` `test_voice_ui.py` `e2e/voice_ws_real_smoke.py` | ☑ |
| T-39 | AI 预算/限流：行锁/预留/TTL/429/Retry-After | DEV | T-05 | 8 | `ai_usage.py` `tests/test_ai_budget.py` `test_ai_quota_reservation.py` `test_redis_rate_limit.py` `test_plan_cache_redis.py` | ☑ |
| T-40 | 备份恢复演练/运行手册/SLO 目标 | DEV | T-02 | 4 | `app/services/backup.py` `scripts/backup_restore_check.py` `docs/17-运行手册-备份恢复与SLO.md` `tests/test_backup_restore.py` | ☑ |
| T-41 | 种子 52 菜谱与一次性演示脚本（seed/demo） | DEV | T-13 | 4 | `data/seed.py` `scripts/demo.py` `tests/test_seed.py` `test_demo_script.py` `test_demo_assets.py` | ☑ |
| T-42 | 设置页/23 语言字典/无障碍基础/在线门禁/独立导航 | DEV | T-04,T-33 | 10 | `app/static/settings.*` `i18n.js` `online-gate.js` `app-nav.js` `tests/test_settings_ui.py` `test_online_required.py` `e2e/accessibility_smoke.py` | ☑ |
| T-43 | 测试/固定评测/覆盖率/CI/供应链与单文档 SDD | DEV/AI | 全部 | 12 | `tests/` `e2e/` `evaluation/results/latest.json` `.github/workflows/` `docs/34` `docs/35` 本文件 | ☑ |
| T-44 | 品牌/定位清理与文档一致性（把旧名称从当前 SDD 移除） | DEV/AI | T-43 | 3 | 本文件标题/正文只使用「健康饮食管家」；旧 v4.0 三件套归档；`tests/test_docs_consistency.py` 只约束历史文件计数 | ☑ |

> 说明：旧版单条「视觉」任务在本版拆为 T-20~T-23 四个独立任务；估时列是计划估算（非精确工时）。表中的代码/测试路径均为 2026-12-23 仓库实际文件。

### 12.2 里程碑出口准则（Milestone Exit Criteria）

| 里程碑 | 出口准则（可检查） |
|---|---|
| M0 需求/数据基线 | 单文档 SDD 覆盖 FR-01~32、NFR、四层映射；DB 迁移 head 唯一，旧库回填测试通过 |
| M1 账号/隐私 | 401/403/404 权限边界有测试；导出/删号/同意/记忆开关自动化通过；举报/反馈脱敏 |
| M2 档案/目标 | 缺失/越界不编造；BMR/TDEE 与自适应回退有测试；档案页可用 |
| M3 冰箱/菜谱 | 冰箱 CRUD、52 菜谱、推荐安全、收藏评分、生成确认两阶段、RAG 均覆盖 |
| M4 记录/健康 | 记餐→进度→周/月报可闭环；慢病阈值逐条测试；医疗红线与过敏同义词测试通过 |
| M5 智能体/体验 | SSE 事件契约测试通过；34 工具 schema/权限测试；记忆/计划/模式切换/多对话 E2E 通过 |
| M6 语音/前端 | D0 语音真转写通过、D1 语音降级；视觉四能力拆分任务；设置/i18n/无障碍/在线门禁回归 |
| M7 验收/交付 | pytest/覆盖门槛、ruff、mypy app、关键 E2E、固定评测、示例脚本、备份演练、证据附录齐备 |
| 外部验证（未出口） | 真人用户研究、营养师/临床盲评、PIPIA 签署/法律、第三方渗透、生产压测全部仍为待办（❌ 未完成） |

### 12.3 未完成/外部队列（不得计为已完成）

| ID | 任务/缺口 | 负责人 | 前置 | 估时h | DoD（完成标准） | 状态 |
|---|---|---|---|---|---|---|
| B-01 | 跨平台真语音转写（Linux/macOS/移动）；当前 Windows only | 待指派 | T-38 | 16 | D1 有可用转写或用明示降级的替代；真实设备 E2E | ◐ 仅 Windows |
| B-02 | 独立同意历史表 + 查询历史同意版本/撤回事件 API（当前仅 audit-log） | DEV | T-07 | 4 | 表/迁移+API+导出+回填旧事件测试；当前状态/审计链不丢 | ◐ 仅审计事件 |
| B-03 | SSE 客户端读取超时/取消、写接口 Idempotency-Key、版本前缀/X-RateLimit 头 | DEV | T-31,T-39 | 8 | 超时/重试契约测试；重复 POST 不重复写入；文档与代码一致 | ☐ 未实现 |
| B-04 | 统一所有写工具人工确认策略；记忆写入来源/清洗/人工审核与并发上限 | DEV | T-31,T-08 | 8 | 危险写工具需显式确认或策略表；记忆冒用测试；超限并发测试 | ☐ 未实现（当前仅 save 两阶段） |
| B-05 | 真实用户研究（8–12人任务测试、SUS、留存/依从） | EXT | T-43 | — | 研究方案/知情同意/结果报告，承认小样本不可外推 | ☐ 未开始 |
| B-06 | 注册营养师/临床盲评与签署（50–100 份餐单/建议） | EXT | T-28 | — | 双人盲评报告、问题修复与签署/不通过记录 | ☐ 未开始 |
| B-07 | 正式 PIPIA 签署、隐私政策/数据处理协议、外部法律与第三方审计 | EXT | T-07 | — | 签署正本+外部审计报告；课程作业不要求对外上线，不冒充完成 | ☐ 未开始（docs/38 待签） |
| B-08 | 第三方渗透/红队（提示注入/越权/SSRF/记忆投毒） | EXT | T-31 | — | 范围书/发现/复测关闭；不在本课程内冒充 | ☐ 未开始 |
| B-09 | 自动备份/异地/保留期/pg_dump/PITR、RPO/RTO 实测 | DEV/EXT | T-40 | 12 | 定时备份与恢复演练结果、保留/删除策略、PostgreSQL 演练 | ☐ 未实现（现手动 SQLite 演练） |
| B-10 | 新 UI 40+ 文案进入 20 个 locale、母语审校；真机读屏（NVDA/VoiceOver） | DEV/EXT | T-42 | 10 | 23 语言无缺失/回退清单；读屏走查记录 | ◐ 字典旧 506键，新文案未覆盖 |
| B-11 | Service Worker/PWA 离线冷启动（当前只已打开页门禁） | DEV | T-42 | 8 | 断网新开/刷新可展示离线门禁；缓存版本/退出策略；无错误缓存用户数据 | ☐ 未实现 |
| B-12 | 真实视觉/营养准确率基准（识别 top1、热量误差、OCR/新鲜度）与 LLM 大规模红队 | DEV | T-20,T-28 | 12 | 标注集、误差区间、公布缺口；不得用内部一致性冒充实测 | ☐ 未开启（仅单次真实验收） |
| B-13 | mutation 测试 ≥60% 目标（当前有界 49.53%） | DEV | T-43 | 8 | 达标报告或保留残余登记 | ◐ 未达 |
| B-14 | 多机/多 worker 压测、告警值班、真实 SLO 历史统计 | DEV/EXT | T-39,T-40 | 12 | 压测报告、SLO 观测、值班记录；不把同宿主测试叫多机 | ☐ 未做 |

```mermaid
flowchart LR
  T01[T-01 需求/单文档] --> T02[T-02 数据库/迁移]
  T02 --> T04[T-04 账号] --> T06[T-06 导出删号]
  T02 --> T09[T-09 档案] --> T10[T-10 BMR/TDEE]
  T10 --> T14[T-14 推荐] --> T16[T-16 生成菜谱]
  T14 --> T24[T-24 记餐] --> T26[T-26 周/月报]
  T24 --> T28[T-28 慢病/红线]
  T04 --> T31[T-31 Agent/工具] --> T32[T-32 规划]
  T31 --> T35[T-35 多对话]
  T31 --> T39[T-39 AI 预算]
  T31 --> T38[T-38 语音 D0]
  T31 --> T43[T-43 验收/单文档]
```

### 12.4 v3.x → v5.0 任务映射（保留历史追溯，不再只写“保存于 Git”）

旧版 v3.6 含 16 个里程碑 M0–M16、T-01–T-189（具体原表在 Git `2cfc8df:docs/03-任务清单.md`，旧版不再维护）。本版重编号为 T-01~T-44 + B-01~B-14；群级映射如下（不是逐条等价）：

| 旧 v3.6 里程碑（范围） | 新任务 |
|---|---|
| M0 SDD 基线、M1 工程骨架、M6 质量与交付 | T-01~T-03、T-05、T-40、T-43 |
| M2 我的冰箱（手动） | T-12 |
| M3 菜谱推荐 + Function Calling、M4 语音、M5 数据拓展 | T-13、T-14、T-17、T-18、T-31、T-38、T-39 |
| M7 健身目标（T-36~T-45） | T-09~T-11、T-25~T-27 |
| M8 冰箱外食材 + 制定菜谱、M9 拍照识菜、M10 好吃推荐 | T-15、T-16、T-19、T-14 |
| M11 行业顶尖升级、M12 无短板补齐 | T-20~T-23、T-24、T-28~T-30、T-36、T-37、T-42 |
| M13 联网优先 + 个性化营养、M14 收藏画像 + 全量菜谱 | T-14、T-18、T-29 |
| M15/M16 评价复核整改与后续（T-108~T-189，含 2026-12-20~23 新功能） | T-20~T-23、T-28、T-31~T-39、T-42、T-43；2026-12-22/23 的同意/记忆/模式切换/布局/多对话见 `docs/39`~`docs/44` |

**变更记录（摘要索引）**：`docs/39`（同意/记忆两开关，commit 3188a14）、`docs/41`（自动记忆，be7b376）、`docs/42`（模式/推荐加载，71a6adf + 1d6eeb4）、`docs/43`（聊天视口，2990ffe）、`docs/44`（多对话，285a1ac）；完整提交 `git log` 可查。旧 v3.x 任务与当前测试数字不可一一对账是历史文档债；本版按里程碑群映射并明确“旧版只归档”，不再声称旧逐条计数可对账。

---

# 第三部分 · 可复现证据与变更

## 附录 A · 验证证据（非规范；会随运行变化）

> 以下为写本 SDD 时（2026-12-23，代码 `285a1ac` 前后）可复现结果，**不是产品目标**，不得在下次改动后继续当“最新”引用而不重跑。当前 `main` 已至 `b54b3b5`，**本附录快照未随之重跑**；结构数字（22 表 / 11 迁移 / 91 路径 / 34 工具）已在 `b54b3b5` 复核仍成立，测试与覆盖率数字仍属 `285a1ac` 前后快照。带 `fc-continue/` 前缀的日志位于 DSH 会话工作区（`C:/Users/yhy25/Documents/deepseek-harness/default-workspace/fc-continue/`），不是仓库内路径；其余路径相对仓库根。

| 项目 | 结果/说明 | 复现命令或证据 |
|---|---|---|
| 全量 pytest（Python 3.14 + coverage + 真 PostgreSQL 16@55432 + Redis 7@56379，忽略本地语音专用测试） | **745 passed / 2 skipped / 0 failed**，431.69s；skip 为平台限定（如 Linux 非语音/本地语音） | `bash fc-continue/run_ci312_coverage.sh`（需先启动 docker 容器 `fridgechef-pg`、`fridgechef-redis`）；日志 `fc-continue/ci312-pytest.log` |
| 覆盖率门槛 | 语句 **93.82%**（≥93%）、分支 **88.16%**（≥87%）、综合 **92.39%** | `fc-continue/ci312-coverage-gate.log` |
| 静态检查 | `ruff check app tests evaluation scripts` 通过；`mypy app`：Success 78 source files；`node --check app/static/chat.js` 通过 | 本机全局 Python314 `ruff`/`mypy`；结果 log 见 `fc-continue` |
| 固定评测（推荐） | 18 个固定场景 `total=18, passed=18, pass_rate=1.0`；有唯一首选的 16 条 top1 命中 16/16；`safety_violations=0`；覆盖 6 个健身目标；绑定 prompt `system.v4` sha256 | `evaluation/results/latest.json`；重跑 `evaluation/run_eval.py`（需 API 或 stub？见 README）；快照时间 2026-12-22 |
| 固定评测（营养内部一致） | 52 道菜谱 checked=52, macro_energy_consistent=52（4/4/9 折算与能量误差容差15%，最大10%，平均2.53%）——**只是内部一致性，不是营养准确率** | `evaluation/results/latest.json`；`evaluation/run_eval.py` |
| 检索金标 | positive 208/208 top1=1.0；negative 20/20 拒答 passed=true | `evaluation/results/retrieval.json`（2026-12-21 快照） |
| 关键 E2E（本轮） | `conversation_sidebar_smoke` 1/1（真实 LLM 24.1s，8 PASS 组）；`health_ui_smoke`、`direction_switch_smoke`、`home_dynamic_smoke`、`chat_layout_smoke` 均 1/1 | `fc-continue/e2e-conversation-sidebar.log`、`convcheck-*.log`、`final-*.log`；`scripts/run_e2e.py <file>` |
| 健康检查/真实后端 smoke | `/api/health` ok；`/api/chat/conversations` 未登录 401；新用户 POST 会话 → `/api/chat` "你好" 4.5s → final `conversation_id/title=你好`；GET 列表 title=你好 | 本轮 logs/命令行输出；真实 LLM 调用成功（key 不入文档） |
| 迁移/兼容 | SQLite `upgrade head` 与 `init_db` schema 对比一致，downgrade→upgrade 过；PostgreSQL compare_metadata diffs=[]；旧消息回填测试 `test_backfill_legacy_messages_creates_one_conversation_per_user` | `tests/test_alembic_migrations.py`、`tests/test_conversations.py`、`tests/test_postgres_optional.py` |
| 备份恢复 | SQLite 在线备份→删除源库→恢复→登录/读数据 7 checks 全过（历史证据；不覆盖 PostgreSQL、无自动保留） | `scripts/backup_restore_check.py`、`evaluation/results/backup-restore-check.json`、`docs/17` |
| 语音/视觉 | 真语音脚本 3/3 曾通过（Windows，2.9/2.1/1.7s）；真实视觉/图片识别为单次/样本验收，无质量基准 | `e2e/voice_ws_real_smoke.py`；`tests/test_sdd_vision.py`；`fc-continue/auto-memory-live-result.json` 仅记忆 |
| i18n/无障碍 | 旧 506 键×20 外部 locale + zh-CN/en/es 字典存在；新文案未全进 locale；自动化 a11y/键盘检查通过，但无真机屏幕阅读器 | `app/static/locales/`、`tests/js/i18n-core.test.mjs`、`tests/js/i18n-dom.test.mjs`、`tests/test_settings_ui.py`、`e2e/accessibility_smoke.py`；缺口 B-10 |
| mutation | 有界 mutation 49.53%（基线，未达 ≥60% 目标） | `docs/32`/`docs/36` 等；B-13 |
| 文档一致性 | `tests/test_docs_consistency.py` 3 assertions passed；它只检查旧 01-03 任务计数/README 测试数字/评测 prompt 绑定，**不等于四层追踪已完整验证** | `tests/test_docs_consistency.py` |

> 说明：本轮全量 pytest 的 745 包含新增 `tests/test_conversations.py` 5 条；`test_alembic_migrations` 已更新 head/表集合；`tests/test_chat_mode_switch_ui.py` 已按“保留旧对话”契约更新。失败重试前先确认 Docker PG/Redis 已启动，否则 `test_postgres_optional`/`test_redis_*`/`test_plan_cache_redis` 出现连接级 error/failed，**不算产品回归**。

## 附录 B · 接口全量索引（91 条，由当前 OpenAPI 生成）

```
/api/auth/login  /api/auth/logout  /api/auth/logout-all  /api/auth/me  /api/auth/refresh  /api/auth/register
/api/chat  /api/chat/conversations  /api/chat/conversations/{conversation_id}  /api/chat/history  /api/chat/suggestions
/api/connectivity  /api/consent/sensitive  /api/cook-history  /api/feedback  /api/feedback/summary
/api/fitness/daily-advice  /api/fitness/day-targets  /api/fitness/exercises  /api/fitness/meal-plan  /api/fitness/meal-plan/shopping-list
/api/fitness/meals  /api/fitness/meals/estimate  /api/fitness/meals/{meal_id}  /api/fitness/progress  /api/fitness/report/monthly  /api/fitness/report/weekly
/api/fitness/shopping-list  /api/fitness/weight  /api/fitness/workouts  /api/fitness/workouts/{workout_id}
/api/food-data/search  /api/health  /api/health-diet/advice  /api/health-diet/plan
/api/me  /api/me/ai-usage  /api/me/audit-log  /api/me/export
/api/medical/chronic-tags  /api/medical/day-targets  /api/medical/progress-extra  /api/medical/red-black-list  /api/medical/risk-review  /api/medical/rules  /api/medical/validate-meal
/api/memory  /api/memory/settings  /api/memory/{memory_id}  /api/metrics  /api/metrics/prometheus
/api/pantry/items  /api/pantry/items/bulk  /api/pantry/items/{item_id}  /api/profile  /api/profile/direction  /api/profile/targets  /api/recipe-rag/ask
/api/recipes  /api/recipes/custom  /api/recipes/favorites  /api/recipes/favorites/groups  /api/recipes/favorites/groups/{name}  /api/recipes/favorites/profile  /api/recipes/favorites/{favorite_id}
/api/recipes/filters  /api/recipes/generate  /api/recipes/mine  /api/recipes/recognize  /api/recipes/recommend  /api/recipes/{recipe_id}
/api/recipes/{recipe_id}/alternatives  /api/recipes/{recipe_id}/cooking-ask  /api/recipes/{recipe_id}/cooking-guide  /api/recipes/{recipe_id}/favorite
/api/recipes/{recipe_id}/rate  /api/recipes/{recipe_id}/replace-ingredient  /api/recipes/{recipe_id}/replace-options  /api/recipes/{recipe_id}/scale  /api/recipes/{recipe_id}/substitutions
/api/reminders  /api/reminders/{reminder_id}/done  /api/shopping/from-recipe/{recipe_id}  /api/shopping/items  /api/shopping/items/{item_id}
/api/vision/freshness  /api/vision/meal-photo  /api/vision/ocr  /api/vision/video-meal  /api/voice/transcribe  /api/web/search
```

> 另有 `WS /ws/voice`、静态 `/ui/...`、`/docs`、`/openapi.json`、`/health` 等非 `/api`/OpenAPI 路径；`/api/recipes/{recipe_id}/...` 与 `/api/recipes/favorites/*` 为实际路由；`/api/filters` 不存在（旧文档未再提）。反馈、做菜历史、RAG 均在上表与 FR/T 中一一对应。

## 附录 C · 未决风险、已知缺口与下一步（必须如实保留）

| 类别 | 缺口 | 影响 | 计划/验收条件 |
|---|---|---|---|
| 隐私合规 | 无独立同意历史表；仅 user 当前状态+audit events；production 同意闸门只在 `PUT /api/profile`；tests monkeypatch production；CI 未整体 production env；PIPIA 待签 | 无法满足“任意历史同意版本列表”审计体验；非全面法律合规 | B-02/B-07；如真实上线需律师复核/正式 PIPIA；不要称“合规认证” |
| 记忆 | 自动工具 source=`assistant`，`source_message_id` 未在工具写入时绑定；无来源净化/人工审核 | 潜在记忆投毒/误记；错误事实后续被当上下文 | B-04；可在 UI 标注来源/增加审核或来源校验；当前提示词约束不是安全证明 |
| 工具确认 | 仅 `save_custom_recipe` 有确认；add_pantry_items/log_meal/set_chronic_tags 等直接写；确认 token 是进程内 dict 900s，重启/多 worker 丢失 | 模型误调用可产生/修改个人记录；多 worker 体验不一致 | B-04/B-03；统一策略：P0 数据写入/慢病标签需确认，读操作/只读查询不拦；确认存 Redis/DB 或单进程演示 |
| SSE/并发 | 无前端超时/取消 Abort（聊天流）、无 Idempotency-Key、无版本前缀/X-RateLimit 头；流中断已消耗用量可能记录不全；跨工具无事务 | 网络抖动可能半截；重复提交重复记录；预算账实差 | B-03；接入幂等键/超时与测试后升级契约 |
| 记忆上限 | 20 条为应用层校验，无 DB CHECK/锁；并发可超限 | 极端多标签/并发下超 20 | B-04；加事务锁/唯一约束/测试 |
| 语音 | D1 Linux/Docker无 Windows System.Speech；跨平台真实语音未实现 | Linux P0 语音不能宣称满足 | D0 验收；B-01 或明确给文字降级 |
| 离线 | 无 Service Worker；断网新开/刷新依赖浏览器缓存，不能保证门禁/页面出现 | 冷启动离线不可用 | B-11；当前仅演示“已打开页面断网” |
| 国际化/无障碍 | 新 UI 文案仅中文（约40+条），20 locale 仍旧 506 键；没有真机屏幕阅读器/母语审校 | 非中文用户体验退化/读屏未证 | B-10；CI 字典完整性检查不能冒充人工质量 |
| 质量/外部验证 | 无真实用户研究、营养师/临床盲评、第三方渗透/红队、真实视觉/营养准确率基准、多机压测、自动备份/加密/保留 | 不能称行业顶尖/生产可上线；证据只到工程自测 | B-05~B-09、B-12~B-14；评审不得当已完成 |
| 前端/可用性 | “语音快问”/TTS 依赖浏览器语音/Windows；无麦克风自动切换；某些 E2E 真 LLM 依赖环境；本轮未重跑全部 31 条 E2E（只重跑相关 5 条） | 不同环境有差异 | 演示前按 docs/40 录屏备份；CI 依赖安装/服务启动脚本；重跑全套时更新附录 A |
| 供应链 | Pillow CVE-2026-137940 仅记录豁免（上游无修复），Alpine OS 漏洞在镜像升级中跟踪；pip-audit 非零但 CI 豁免 | 已知但非零风险；豁免需跟踪退出条件 | `docs/35`/`docs/34`；升级 Pillow 后移除豁免并重跑审计 |
| 架构文档债 | 旧 v4.0 01-03 三件套与旧任务数字仍留 Git/仓库作历史；`docs_consistency` 仍读取旧三件套，不等于新单文档自动校验 | 评审可能误把旧文当现行 | 本文件为唯一现行 SDD；README 改为指向本文件（旧 01-03 标归档）；后续清理旧引用 |

## 附录 D · 文档依赖与复现命令

- 本地运行：`cd <项目根> && .venv\Scripts\python.exe run_local.py --no-browser` → `http://127.0.0.1:8000/ui`；改代码必须重启（无自动 reload）。
- 测试：`bash fc-continue/run_ci312_coverage.sh`（需 PG/Redis 容器；脚本忽略 `tests/test_local_speech.py` 的 Windows专用测试）；单模块示例 `.venv\Scripts\python.exe -m pytest -q tests/test_conversations.py`；E2E `PYTHONUTF8=1 PYTHONIOENCODING=utf-8 C:/Users/yhy25/AppData/Local/Programs/Python/Python314/python.exe scripts/run_e2e.py conversation_sidebar_smoke.py`（先启动本地服务）。
- 证据目录：`evaluation/results/`、`e2e-artifacts/screenshots/`、`fc-continue/*.log`；图片是测试产物，非规范输入。
- 旧文档：`docs/01-规格说明书.md`、`docs/02-技术设计文档.md`、`docs/03-任务清单.md` 为 v4.0 历史；`docs/17`（运行手册）、`docs/34/35`（供应链）、`docs/36~44`（整改记录）作为支撑证据；本文件为 v5.0 单一 SDD。
- 变更：当前代码基线为 `b54b3b5`（2026-12-24 与 `main` 对齐）；`285a1ac` 为 v5.0 撰写时基线，`2990ffe`、`99fa119` 等为历史；22 表 / 11 迁移 / 91 路径 / 34 工具已在 `b54b3b5` 复核仍成立；详见 git log。

---

**文档结束** · 健康饮食管家 SDD v5.0 · 2026-12-23
