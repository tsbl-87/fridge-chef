# FridgeChef 可观测性装配（Prometheus / Alertmanager / alert-sink / OTel Collector / Grafana）

本目录是一套本地可复现的观测栈（docker compose）。FridgeChef 应用仍跑在宿主机（默认 `127.0.0.1:8000`）。

| 服务 | 宿主端口 | 说明 |
|---|---|---|
| Prometheus | 19090 → 9090 | 每 5s 抓 `http://host.docker.internal:8000/api/metrics/prometheus`，加载 `alerts.yml` |
| Alertmanager | 19093 → 9093 | 接收告警并通过 webhook 发给 alert-sink |
| alert-sink | 19094 | 最小 webhook 接收器：`POST /fridgechef-alert`、`GET /alerts`、`GET /health` |
| OTel Collector | 14318 → 4318 (OTLP/HTTP)、14317 → 4317 (gRPC)、18888 → 8888 (内部指标) | 接收 OTLP → batch → debug 导出（v0.167.0） |
| Grafana | 13000 → 3000 | 13.4.0；admin 密码 `GRAFANA_ADMIN_PASSWORD`（默认 `fridgechef-admin`），看板 `fridgechef-overview` |

## 步骤

1. 在 `.env` 设置 `METRICS_SCRAPE_TOKEN=<随机串>`；要让链路追踪生效再设
   `OTEL_ENABLED=1`、`OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:14318/v1/traces`（可选 `OTEL_SAMPLE_RATIO`），然后重启应用。
2. 把同一个抓取 token 写到 `ops/observability/.run/scrape_token`（目录已 gitignore，不要提交）：

   ```powershell
   New-Item -ItemType Directory -Force ops/observability/.run
   Set-Content -NoNewline ops/observability/.run/scrape_token "<token>"
   ```

3. 启动（本机访问 Docker Hub 不稳时用镜像源覆盖镜像名）：

   ```powershell
   $env:PROMETHEUS_IMAGE="docker.m.daocloud.io/prom/prometheus:latest"
   $env:ALERTMANAGER_IMAGE="docker.m.daocloud.io/prom/alertmanager:latest"
   $env:OTEL_COLLECTOR_IMAGE="docker.m.daocloud.io/otel/opentelemetry-collector:latest"
   $env:GRAFANA_IMAGE="docker.1ms.run/grafana/grafana:latest"
   $env:PYTHON_IMAGE="docker.m.daocloud.io/library/python:3.12-alpine"
   docker compose -f ops/observability/docker-compose.yml up -d
   ```

4. 验证（脚本查询 targets / rules / alerts / Alertmanager / sink / Grafana / Collector）：

   ```powershell
   .\.venv\Scripts\python.exe scripts\observability_stack_check.py
   # → evaluation/results/observability-stack-check.json
   ```

   要触发一次限流告警可用：注册后对同一用户连续 25 次错误密码登录（默认 login 限流 10/min → 出现 429 → `FridgeChefRateLimitedSpike`）。
5. 打开 Grafana：<http://127.0.0.1:13000>（admin / `fridgechef-admin`），看板在 `FridgeChef` 文件夹的「FridgeChef 运行概览」。
6. 停掉：`docker compose -f ops/observability/docker-compose.yml down`（要连数据一起删用 `down -v`）。

## 看板（grafana/dashboards/fridgechef-overview.json，12 panel）

- 4 个 stat：HTTP 请求总数、在线 worker 数、当前请求速率、最长 worker 运行时间
- 8 个 timeseries：按状态码请求速率、延迟 p50/p95/max、429/5xx、LLM 失败按异常类、LLM 调用按模型、LLM token 按类型、工具调用与工具错误、各 worker 运行时长
- datasource provision：`fridgechef-prom` → `http://prometheus:9090`（`timeInterval: 5s`）

看板用 `sum(...)` / `max(...)` 聚合多 worker；抓取令牌视图没有 per-user AI 预算，所以看板不含预算面板（登录 `/api/metrics` 才有）。

## 告警规则（alerts.yml）

| 告警 | 表达式（聚合后） | 含义 |
|---|---|---|
| `FridgeChefServerErrors` | `sum(increase(fridgechef_server_errors_total[1m])) > 0` | 出现 5xx |
| `FridgeChefHighLatencyP95` | `max(fridgechef_request_duration_ms{quantile="0.95"}) > 1000` | 任一 worker p95 超过 1s |
| `FridgeChefRateLimitedSpike` | `sum(increase(fridgechef_rate_limited_total[1m])) > 5` | 429 限流激增 |
| `FridgeChefLLMErrors` | `sum(increase(fridgechef_llm_errors_total[1m])) > 2` | LLM 调用失败增多 |
| `FridgeChefLLMTokenSurge` | `sum(increase(fridgechef_llm_tokens_total{kind="prompt"}[5m])) > 100000` | prompt token 5 分钟偏高 |

## 已验证（2026-12-19）

`evaluation/results/observability-stack-check.json`：10 项 checks 全 true ——
target `fridgechef` up（lastError 空）、`activeAlertmanagers=1`、5 条 rules loaded、`fridgechef_requests_total` 有序列、
`FridgeChefRateLimitedSpike` firing → Alertmanager active、**alert-sink 收到 webhook 投递**、
Grafana health ok / dashboard 12 panel / datasource 代理查询值 40、**Collector 收到 37 spans**
（`otelcol_receiver_accepted_spans{receiver="otlp",transport="http"} 37`）。

另外 `evaluation/results/alert-delivery-firing-resolved.json` 记录了告警恢复后的两条投递：
08:08:17Z `status=firing`、08:09:17Z `status=resolved`（`send_resolved: true`）。

## 边界

- 指标是**每进程**的：每个 worker 的样本带 `worker_id` 标签，多 worker 时 Prometheus 通过抓取到多个 `worker_id` series 自动聚合。
- 抓取令牌视图只含进程指标（不含任何用户 AI 预算）；用户预算指标只在登录用户访问 `/api/metrics/prometheus` 时出现。
- alert-sink 只是本地 webhook 接收器（不真发邮件/钉钉/企业微信）；Alertmanager 单副本、无 HA。
- OTel Collector 只做了 debug 导出（没有 Tempo/Jaeger 持久化后端）、无 tail sampling、OTLP 端口无 TLS/鉴权；Collector 自身指标没接进 Prometheus。
- 本机 Docker Desktop 验证，未部署到公网或 Kubernetes；Grafana 默认密码仅本地用。
