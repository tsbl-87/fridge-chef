# 好好吃饭 · 期末提交说明

对照文件：`《智能体开发技术（Python+FastAPI版）》期末考核评审细则`。

本目录把**四类提交物**集中索引，提交时可直接按本页操作。如果拿到的是 zip 压缩包，先看包根目录的 `提交物清单.txt`（四类提交物定位 + 三步运行 + 验证数字），再回来看本页细节。

## 1. 四类提交物

| 细 则 清 单 | 本次提交位置 | 说明 |
|---|---|---|
| 1. Git 远程仓库链接（含完整提交历史） | Gitee：<https://gitee.com/tsbl-87/fridge-chef>；GitHub：<https://github.com/tsbl-87/fridge-chef> | 主分支 `main`；完整历史用 `git log --oneline --decorate --all` 查看。小组协作完成，提交历史与分支见远端。 |
| 2. SDD 文档 | [好好吃饭 期末 SDD（单一文档）](SDD/好好吃饭-期末SDD-2026-12-29.md) | 只有这一份 SDD，内含规格说明书、技术设计文档、任务清单三部分；2026-12-29 最终版 v7.4，以仓库 `main` 最新提交为基线（含 HTTP Origin 安全加固、服务器侧离线语音识别、品牌/模式/语言收敛）。 |
| 3. 项目源码 + README + 部署运行说明 | 仓库根目录、[根 README](../README.md)、本页“部署运行” | 源码、静态资源、迁移、测试、Docker/Compose 与运行手册都在仓库内。 |
| 4. 汇报 PPT | [PPTX](PPT/好好吃饭-5min-v6-2026-12-29.pptx)、[PDF 预览](PPT/好好吃饭-5min-v6-2026-12-29.pdf)、[有声演示视频](PPT/好好吃饭-5min-v6-2026-12-29.mp4)、[5 分钟提词卡](PPT/5分钟答辩提词卡.md) | 13 页、16:9、每页含时间标记的讲稿备注；第 4 页含最终版 SDD 文档与真实 Git 提交记录截图；按 3 分钟讲解 + 2 分钟演示设计，配套 4 分 12 秒有声视频。 |
| 附加：产品演示视频 | [好好吃饭-产品演示（真实界面 + 中文旁白）](PPT/好好吃饭-产品演示-3min-2026-12-29.mp4) | 约 3 分 20 秒、20 段，覆盖全部功能面：标题 → 三种模式与推荐问法 → 真实提问与本地快答 → 看做法详情页 → 制定菜谱 → 我的菜谱 → 我的收藏 → 今天练什么（真实课表）→ 健身档案 → 今日总览 → 周报 → 购物清单 → 识图与录入 → 病例录入 → 七天风险复盘 → 设置（通用/个人主页/外观/隐私与数据）→ 收尾数字。画面全部取自当前版本的 1600×900 真实界面（2 倍图），数据由演示账号真实写入，不是设计稿。 |

## 2. 一句话与功能范围

好好吃饭是一个“日常饮食 → 健身 → 医疗健康”三线合一的个人健康智能体：从档案、过敏/忌口、口味和目标出发，完成菜谱推荐/生成、餐单、记餐、体重/运动、今天练什么、今天怎么管、周/月复盘，并用语音输入/朗读与图片/视频识别把能力嵌进真实流程。

最终功能与验收以这一份 SDD 为准，关键实现事实：

- 云端大模型：OpenAI 兼容接口，流式 SSE，Function Calling **24 个工具**（含忌口档案写入 `update_diet_profile`）。
- 语音：浏览器录音 → 服务器离线转写。Windows 用 `System.Speech`；Linux 线上用 `sherpa-onnx` Paraformer 中文小模型（82MB，纯离线推理）。聊天按住说话与菜谱语音走 `/api/voice/transcribe`，聊天语音快问走 `POST /api/voice/ask-audio`（HTTP WAV，不依赖反代后的 WebSocket Cookie）；再由浏览器 TTS 朗读。浏览器 `SpeechRecognition` 只在服务器完全没有引擎时作为最后兜底。
- 视觉：菜品/食材识图、营养标签 OCR、新鲜度、短视频抽帧、照片记餐、病例照片识别；结果先确认再写入业务。
- 数据库：SQLModel **26 张表**，Alembic 到 `0018_chat_recommendations`；支持 SQLite / PostgreSQL 可选。
- 性能：高频非图片入口本地快答或本地先返回；线上上一轮实测（`a0b261cf`）239.7–593.3 ms，本地浏览器 30–179 ms；视觉推理不纳入该 1 秒指标。
- 数据权：导出、修改、删除账号；新用户从空档案、空菜谱、空营养库开始，不预置参考画像或内置菜谱。
- 访问边界：爱吃对话不能看健身档案/医疗病例；健身对话不能看病例；病例仅在医疗健康对话开放。
- 推荐口径：默认按普通成年人的日常搭配给建议，不要求先填完整档案；菜谱库为空时给常见家常菜具体菜名并过滤过敏原/忌口；推荐时主动问忌口并写回档案。
- 界面语言：仅简体中文（其余语言包文件保留但不加载）。
- 跨站防护：HTTP/WS 共用同源校验；跨站或同站子域请求在路由前 403，反代改写 Host 时以浏览器 `Sec-Fetch-Site: same-origin` 兜底。
- 推荐后可直接点「看做法 · 菜名」进入完整步骤；按钮随 SSE 和聊天历史持久化。

## 3. 部署运行

### 3.1 本地运行（Windows，打开即用）

要求：Python 3.11+（本次验证环境为 Python 3.14）、可联网安装依赖（或使用已有 `.venv`）。Windows 本机语音优先用 System.Speech；Linux/线上首次需要运行 `python scripts/download_asr_model.py` 下载约 82MB 的 Paraformer 中文小模型（默认放在 app/models 的 sherpa-onnx-paraformer-zh-small-2024-03-09 子目录，不入 Git）。

```powershell
# 1) 在仓库根目录创建/使用虚拟环境并安装依赖
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2) 复制配置模板，填入自己的密钥；不要提交 .env
Copy-Item .env.example .env
# 必填：JWT_SECRET（至少 32 字节随机值）
# 需要云端对话/视觉时：LLM_API_KEY（以及对应 LLM_* / VISION_* 配置）

# 3) 启动并打开浏览器
.\.venv\Scripts\python.exe run_local.py
```

Linux / macOS 等价命令（同一份代码，无需改配置）：

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env        # 填 JWT_SECRET，可选 LLM_API_KEY
python scripts/download_asr_model.py   # 仅首次，下载 sherpa-onnx 中文小模型
.venv/bin/python run_local.py --no-browser
```

默认地址：

- 页面：<http://127.0.0.1:8000/ui>
- 健康检查：<http://127.0.0.1:8000/api/health> → `{"status":"ok"}`
- Swagger：<http://127.0.0.1:8000/docs>
- 换端口：`run_local.py --port 8010`；不自动打开浏览器：`--no-browser`

说明：没有 LLM Key 时，常见本地快答、记录、进度、推荐（已有菜谱时）与部分制定菜谱仍可使用；开放问题会走本地规则或明确提示。首次使用建议先填真实档案，再在菜谱工作区自定义/生成菜谱；**没有默认参考画像、内置菜谱和营养库种子**。

### 3.2 线上演示入口

<https://fridgechef-health.app.workbuddy.host/?sharecode=7YOC6MA6VD>

**本地最新版（品牌统一「好好吃饭」、模式改为爱吃/健身/医疗健康、界面仅简体中文、推荐问法与忌口记忆）已完成修改与验证，按用户要求尚未上传**；当前线上仍是 `deploy=1e0b35c7`。线上 Linux 用 `sherpa-onnx` Paraformer 小模型离线识别，通过 `/api/voice/transcribe`、`/api/voice/ask-audio` 完成语音输入与语音快问；上传后的部署版本号在上传后回填。

### 3.3 Docker / PostgreSQL（可选）

仓库根目录提供 `Dockerfile`、`docker-compose.yml`、`.dockerignore`，数据库迁移与 PostgreSQL 运行见根 README 的“数据库迁移与可选 PostgreSQL”。课程本地演示默认 SQLite 即可；生产部署需 HTTPS、强 `JWT_SECRET`、可信主机与备份策略，本课程版本不宣称已完成临床/第三方合规审计。

## 4. 验证与复现

在仓库根目录执行（使用自己的可用 Python 环境）：

```powershell
.\.venv\Scripts\python.exe -m pytest -q
# 最终结果：893 passed / 12 skipped / 0 failed

# 常见非图片入口 1 秒回归（需先启动本地测试服务 8144，见 e2e 脚本说明）
python e2e\local_chat_speed_smoke.py
python e2e\other_speed_smoke.py

# 路由无障碍审计（需 Playwright/Chromium 与本地服务）
python e2e\accessibility_smoke.py
```

最终已验证证据：

- 全量 pytest：**893 passed / 12 skipped**；Node 前端测试 39 passed。
- 固定评测：推荐金标 18/18（top1 16/16）、营养一致性 52/52、蛋白优先级 6/6、蛋白来源 31/31。
- 线上非图片入口（在线语音兜底版本复测）：首页建议 300.4ms、制定菜谱 314.4ms、普通问候 364.9ms、推荐 580.9ms、下周餐单 593.3ms、明天餐单 239.7ms、进度 324.6ms、病例权限拒绝 484.5ms。
- 本地浏览器 E2E：聊天 30.1–178.8ms、周餐单 178.8ms、首页建议 5.8ms、制定菜谱 65.1ms；推荐“看做法”跳转 `/ui/recipe/31`。
- 无障碍：13 个路由、0 issue、0 page error。
- 迁移：`0017_chat_meal_plan_artifact` → `0018_chat_recommendations`，SQLite 自动补列并通过。
- HTTP 跨站防护：安全相邻回归 14 passed；线上有效 Cookie 跨站/同站子域 403、同源 200；真实 Chromium 同源访问通过。
- 服务器离线语音（本地验证，尚未上传）：强制 `VOICE_ASR_ENGINE=sherpa` 的语音测试 16 passed；真实 Chromium `MediaRecorder` + 假麦克风 WAV + 真实后端完成聊天按住说话、语音快问（`/api/voice/ask-audio`，无 `/ws/voice` 连接）与菜谱语音问答；临时账号删除 204。假麦克风音频替代人工对着物理麦克风说话，真机麦克风仍需现场试一次。

证据详见根 README 顶部更新块、`docs/62-其他非图片入口一秒响应-2026-12-28.md`、`docs/63-推荐菜看做法按钮-2026-12-28.md`、`docs/65-在线语音识别兜底-2026-12-29.md`、`docs/66-服务器离线语音识别-2026-12-29.md` 与 `docs/` 下各阶段记录。

## 5. 现场演示建议（2 分钟）

1. **语音**：在 `/ui` 按住说话「今天吃什么」→ 转写 → 回答 → 自动/手动朗读（Windows 本机走 System.Speech；线上上传后走服务器 sherpa-onnx 离线识别；备用 WAV 或录屏）。
2. **Agent 工具**：输入「鸡胸肉西兰花，减脂，推荐一道菜」→ 工具事件 → 回答下方点「看做法 · 菜名」→ 进入完整步骤。
3. **视觉**：在菜谱/工具工作区上传 `evaluation/fixtures/tomato-scrambled-eggs.jpg` → 识别草稿 → 确认后入账/保存。
4. **数据与记忆**：说「记住：我不吃香菜」→ 设置页查看/删除；或展示今天练什么/今天怎么管轻打卡。
5. 若现场网络或麦克风异常，播放**自备的 2 分钟完整录屏**（必须包含真实语音输入/朗读与图片识别），不硬赌现场。仓库现有 `docs/demo/fridgechef-walkthrough.webm` 只有 33.7 秒且静音、只覆盖旧页面流程，**不能当成本次要求的 2 分钟语音+视觉备份**；请在答辩前用当前版本另录并检查可播放。

规则提醒：不要展示 `.env`、API Key 或真实患者隐私；演示只用测试账号并演示后删除。

## 6. 过程追溯怎么讲

- 打开仓库：`git log --oneline --decorate -20`。
- 选 4 个节点：
  - `f34d2c2`：健康/健身/菜谱工作区融合与工具 API 收敛；
  - `cf530af`：移除默认演示数据，线上清理验证账号；
  - `eec6354`：爱吃/健身/医疗模式访问边界；
  - `e91da0e` → `f9fc7e9`：本地快答、1 秒路径、推荐“看做法”按钮。
- 对应单一 SDD：第一部分的 FR/US，第二部分的架构/接口/工具，第三部分的 F11–F20 与提交追溯表。

## 7. 小组口径与边界

- 组队：**小组协作** —— 组长 尤浩扬，组员 秦智能。协作方式为按主题在 `feat/` / `fix/` 分支开发、合并回 `main` 并推送 Gitee/GitHub 双远端，提交历史可逐条追溯；不编造未发生的评审记录。
- 边界：未做真实用户访谈/长期留存、临床/营养师逐条审校、第三方合规审计；医疗仅是通用饮食参考，不诊断、不处方、不调药；服务器离线识别在 Linux 用 82MB sherpa-onnx 小模型，模型不在 Git 中（下载脚本获取）；视觉推理耗时不计入 1 秒指标。
