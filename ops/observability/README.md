# FridgeChef 可观测性装配（Prometheus + Alertmanager）

本目录是一套本地可复现的最小观测栈（docker compose）：

| 服务 | 端口 | 说明 |
|---|---|---|
| Prometheus | 19090 → 9090 | 每 5s 抓 `http://host.docker.internal:8000/api/metrics/prometheus`，加载 `alerts.yml` |
| Alertmanager | 19093 → 9093 | 接收 Prometheus 告警（单组、默认 null receiver，不真发通知） |

FridgeChef 应用本身仍跑在宿主机（默认 `127.0.0.1:8000`）。

## 步骤

1. 在 `.env` 设置 `METRICS_SCRAPE_TOKEN=<随机串>` 并重启应用。
2. 把同一个 token 写到 `ops/observability/.run/scrape_token`（目录已 gitignore，不要提交：
   `New-Item -ItemType Directory -Force ops/observability/.run; Set-Content -NoNewline ops/observability/.run/scrape_token "<token>"`）。
3. 启动（本机访问 Docker Hub 不稳时用镜像源覆盖镜像名）：

   ```powershell
   $env:PROMETHEUS_IMAGE="docker.m.daocloud.io/prom/prometheus:latest"
   $env:ALERTMANAGER_IMAGE="docker.m.daocloud.io/prom/alertmanager:latest"
   docker compose -f ops/observability/docker-compose.yml up -d
   ```

4. 验证：

   ```powershell
   .\.venv\Scripts\python.exe scripts\observability_stack_check.py
   # → evaluation/results/observability-stack-check.json
   ```

   脚本查询 Prometheus targets / rules / alerts、Alertmanager alerts 并写入证据。
5. 停掉：

   ```powershell
   docker compose -f ops/observability/docker-compose.yml down
   ```

## 告警规则（alerts.yml）

| 告警 | 表达式（简写） | 含义 |
|---|---|---|
| `FridgeChefServerErrors` | `increase(fridgechef_server_errors_total[1m]) > 0` | 出现 5xx |
| `FridgeChefHighLatencyP95` | `fridgechef_request_duration_ms{quantile="0.95"} > 1000` | 进程内 p95 超过 1s |
| `FridgeChefRateLimitedSpike` | `increase(fridgechef_rate_limited_total[1m]) > 5` | 429 限流激增 |
| `FridgeChefLLMErrors` | `increase(fridgechef_llm_errors_total[1m]) > 2` | LLM 调用失败增多 |
| `FridgeChefLLMTokenSurge` | `increase(fridgechef_llm_tokens_total{kind="prompt"}[5m]) > 100000` | prompt token 5 分钟偏高 |

## 已验证（2026-12-19）

- 应用以 `DATABASE_URL=<临时库>`、`RATE_LIMIT_ENABLED=1`、`LOG_JSON=1`、`METRICS_SCRAPE_TOKEN=…` 跑在 8000；
  `docker compose up -d` 后 Prometheus `targets` → `fridgechef` `health=up`、`lastError=""`；
  `alertmanagers.activeAlertmanagers=1`；`fridgechef_requests_total` 有 4 条序列。
- 对 `obsalertuser` 连续 25 次错误密码登录 → 前 10 个 401、后 15 个 429；
  约 8 秒后 `FridgeChefRateLimitedSpike` 在 Prometheus `state=firing`，
  Alertmanager `/api/v2/alerts` 收到同名 `status=active` 告警。
- 证据：`evaluation/results/observability-stack-check.json`（checks 全 true）。

## 边界

- 指标是**每进程**的（每个 uvicorn worker 各自一份）；多 worker 时 Prometheus 会抓到多个 series，
  告警表达式若需要全局口径应改成 `sum by (alertname/...)` 或 `sum(increase(...))`。
- 抓取令牌视图只含进程指标（不含任何用户 AI 预算）；用户预算指标只在登录用户访问时出现。
- Alertmanager 配置是最小示例（null receiver），没有接邮件/钉钉/webhook 真实通知；
  Prometheus 数据卷保留在本 compose 的 named volume 里，`down` 不删数据。
- 该装配为本机 Docker Desktop 验证，未部署到公网或 Kubernetes。
