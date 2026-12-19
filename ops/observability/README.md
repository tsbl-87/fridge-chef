# FridgeChef 可观测性装配（Prometheus / Alertmanager HA / alert-sink / mail-sink / OTel Collector / Tempo / Grafana）

本目录是一套本地可复现的观测栈（docker compose）。FridgeChef 应用仍跑在宿主机（默认 `127.0.0.1:8000`）。

| 服务 | 宿主端口 | 说明 |
|---|---|---|
| Prometheus | 19090 → 9090 | 每 5s 抓 `http://host.docker.internal:8000/api/metrics/prometheus`，加载 `alerts.yml`，同时告警到两个 Alertmanager |
| Alertmanager ×2 | 19093、19095 → 9093 | `alertmanager` / `alertmanager2` gossip 集群（peers=2）；同一个 `alertmanager.yml` |
| alert-sink | 19094 | Alertmanager webhook 接收 + 钉钉 markdown 转发（默认转到自己的 `/dingtalk-mock` 本地假端点） |
| mail-sink | 18026 → 8025（SMTP 1025 仅容器内） | 自写极简 SMTP 收件器 + `/api/v1/messages` 查看 API（替代 Mailpit） |
| OTel Collector | 14318 → 4318 (OTLP/HTTP)、14317 → 4317 (gRPC)、18888 → 8888 (内部指标) | **contrib 0.167.0**：OTLP → tail_sampling → batch → otlp/tempo + debug |
| Tempo | 13200 → 3200 | `grafana/tempo` 单体，local filesystem 持久 trace |
| Grafana | 13000 → 3000 | 13.4.0；admin / `GRAFANA_ADMIN_PASSWORD`（默认 `fridgechef-admin`）；看板 `fridgechef-overview`（12 panel）与 `fridgechef-alerts`（8 panel） |

## 步骤

1. `.env` 设 `METRICS_SCRAPE_TOKEN=<随机串>`；要让链路追踪生效再设 `OTEL_ENABLED=1`、
   `OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:14318/v1/traces`（可选 `OTEL_SAMPLE_RATIO`），然后重启应用。
2. 把同一个 token 写到 `ops/observability/.run/scrape_token`（目录 gitignore）：

   ```powershell
   New-Item -ItemType Directory -Force ops/observability/.run
   Set-Content -NoNewline ops/observability/.run/scrape_token "<token>"
   ```

3. 启动（Docker Hub 直连不稳时用镜像源覆盖）：

   ```powershell
   $env:PROMETHEUS_IMAGE="docker.m.daocloud.io/prom/prometheus:latest"
   $env:ALERTMANAGER_IMAGE="docker.m.daocloud.io/prom/alertmanager:latest"
   $env:OTEL_COLLECTOR_IMAGE="docker.m.daocloud.io/otel/opentelemetry-collector-contrib:latest"
   $env:GRAFANA_IMAGE="docker.1ms.run/grafana/grafana:latest"
   $env:PYTHON_IMAGE="docker.m.daocloud.io/library/python:3.12-alpine"
   $env:TEMPO_IMAGE="docker.m.daocloud.io/grafana/tempo:latest"
   docker compose -f ops/observability/docker-compose.yml up -d
   ```

4. 验证 → `evaluation/results/observability-stack-check.json`（要求先有一次告警已触发并在 1 分钟窗口内）：

   ```powershell
   .\.venv\Scripts\python.exe scripts\observability_stack_check.py   # 17 项 checks
   ```

   触发限流告警：注册后对同一用户连续 25 次错密码登录（默认 login 限流 10/min → 429 → `FridgeChefRateLimitedSpike`）。
5. 重新截图（需 Python314 + Playwright Chromium）：`python scripts/grafana_screenshots.py` → `docs/screenshots/grafana/*.png`。
6. 停掉：`docker compose -f ops/observability/docker-compose.yml down`（`down -v` 连数据一起删）。

## 链路追踪

- `otel-collector.yml`：OTLP → `tail_sampling`（decision_wait 3s；errors 100%、slow-requests latency>500ms 100%、baseline probabilistic **`sampling_percentage: 50`**）→ batch → `otlp/tempo`（`tempo:4317` insecure）+ debug。
  注意：新版 collector 的 probabilistic 字段是 `sampling_percentage`；内部 telemetry 用 `readers.pull.exporter.prometheus`。
- `tempo.yml`：local backend，`/var/tempo/blocks` + `/var/tempo/wal`；Grafana 数据源 `fridgechef-tempo`。
- 查一条 trace：请求响应头 `X-Trace-ID`，`GET http://127.0.0.1:13200/api/traces/<trace_id>`；或 Grafana Explore 选 `fridgechef-tempo`。
- 边界：Tempo 单节点 local 存储，无对象存储/多租户/retention 配置；tail_sampling 只在单个 Collector 实例。

## 告警 / 通知

- `alerts.yml`：5 条规则（5xx、p95>1s、429 激增、LLM 失败、prompt token 5 分钟高），都以 `sum(increase(...))`/`max(...)` 聚合多 worker。
- `alertmanager.yml` receiver `fridgechef-notify`：
  - `webhook_configs` → `http://alert-sink:19094/fridgechef-alert`（send_resolved）；
  - `email_configs` → SMTP `mail-sink:1025`，to `ops@fridgechef.local`，主题 `[FridgeChef] {{ .Status | toUpper }}: {{ .CommonLabels.alertname }}`；可用 `GET http://127.0.0.1:18026/api/v1/messages` 查看；
  - 两个实例通过 `--cluster.listen-address=0.0.0.0:9094` / `--cluster.peer` 组成 gossip 集群。
- **钉钉**：`alert_sink.py` 的 `build_dingtalk_payload()` 把 Alertmanager 载荷转成钉钉 markdown 机器人报文（`msgtype=markdown`）；`DINGTALK_WEBHOOK_URL` 默认 `http://alert-sink:19094/dingtalk-mock`（本地假端点，`GET /dingtalk` 查看）。要接真实钉钉群机器人，设 `DINGTALK_WEBHOOK_URL=https://oapi.dingtalk.com/robot/send?access_token=...` 即可（未做加签）。
- 已实测：firing → alert-sink 收到；之后 resolved 也收到（`evaluation/results/alert-delivery-firing-resolved.json`）；邮件主题 `[FridgeChef] FIRING: FridgeChefRateLimitedSpike`；`/dingtalk` 收到 markdown 载荷且转发返回 errcode 0。

## 看板 / 截图

- `fridgechef-overview`（12 panel）：请求总数、在线 worker、请求速率、uptime；按状态码速率、p50/p95/max 延迟、429/5xx、LLM 失败、LLM 调用按模型、token 按类型、工具调用与错误、各 worker 运行时长。
- `fridgechef-alerts`（8 panel）：firing/pending 计数、近 1 分钟 429/5xx、ALERTS 时序、firing 明细表、429/5xx 速率、LLM 失败速率。
- 截图：`docs/screenshots/grafana/fridgechef-overview.png`、`fridgechef-alerts.png`，元数据 `evaluation/results/grafana-screenshots.json`。
- 已知：无头截图的 overview 画面里 8 个时序面板有时空白（顶部 stat 与告警看板的曲线正常；同刻 Prometheus rate 查询有数据），属于截图渲染瑕疵，未影响数据。

## 已验证（2026-12-19）

`evaluation/results/observability-stack-check.json` **17 项 checks 全 true**：target up、activeAlertmanagers=2、rules loaded、
`FridgeChefRateLimitedSpike` firing/active、webhook delivered、grafana healthy + 两看板 loaded（12/8 panel）+
datasource query、collector accepted spans、tail_sampling active、Tempo trace persisted（`/api/traces/<X-Trace-ID>` 有 batches）、
Alertmanager HA peers（两边 peers=2、都看到 alert）、email delivered、dingtalk forward ok。

另有：`redis-cluster-ha.json`（failover 0.53s + reshard 1000 slots）、`distributed-load-check.json`（4 容器节点、3278 请求 0 错、271.6rps、注明同宿主非多机）、`grafana-screenshots.json`。

## 边界

- 指标每进程一份（带 `worker_id` 标签；告警用 sum/max 聚合）；抓取令牌视图不含用户 AI 预算。
- alert-sink 的钉钉只验证到本地 mock 与载荷格式（没有真实群 access_token/加签）；邮件只到本地 SMTP 收件器；Alertmanager HA 仅在单机 compose 双实例上验证。
- 所有容器都在同一台宿主机上；多节点压测为容器化模拟，**不是真正多机**。
- 本地 Docker Desktop 验证，未部署到公网或 Kubernetes；Grafana 默认密码仅本地用。
