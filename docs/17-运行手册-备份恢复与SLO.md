# FridgeChef 运行手册：备份 / 恢复演练 + SLO 与告警处置（T-144）

> 口径：这是**本地 SQLite 部署**的最小可执行运行手册。SLO 是建议目标，不是已达成的事实——目前仍是单机、
> 单进程/少量 worker 的受控试点级别，没有 7×24 值班，也没有真实生产流量。

## 一、备份

### 备份方式（SQLite 在线备份 API）

`app/services/backup.py` 的 `backup_sqlite(engine, dest)`：

- 用 Python `sqlite3.Connection.backup()` 做**在线一致性备份**（WAL 已提交数据也包含），不阻塞读、不需要停服务；
- 先写到 `<dest>.tmp`，`PRAGMA integrity_check` 为 `ok` 后原子 `os.replace` 到目标；
- 返回 `{source, destination, bytes, integrity}`；
- 只支持 SQLite **文件库**（`:memory:` / PostgreSQL 不支持——PostgreSQL 请用 `pg_dump`，未在本轮演练）。

PowerShell 最小用法（在项目根目录，先停掉正在写的进程或选低峰）：

```powershell
.\.venv\Scripts\python.exe -c "from app.database import engine; from app.services.backup import backup_sqlite; print(backup_sqlite(engine, 'data/backups/fridgechef-20261219.db'))"
```

建议：每天一次 + 每次发布前手动一次；备份文件放独立目录/另一块盘（本轮未做自动调度与异地副本）。

### 恢复步骤（Runbook）

1. **保全现场**：停止应用（避免写库）；把当前坏的 `data/fridgechef.db`、`.db-wal`、`.db-shm` 改名备份，不要直接删。
2. **验证备份**：`python -c "from app.services.backup import sqlite_integrity; print(sqlite_integrity(r'data/backups/xxx.db'))"` 应为 `ok`。
3. **恢复**：把备份复制为 `data/fridgechef.db`（`restore_sqlite` 只允许写到不存在的目标，避免误覆盖）。
4. **迁移对齐**：`alembic upgrade head`（或启动应用让 `init_db` 检查 / stamp head；两者都安全）。
5. **冒烟**：健康检查 `/api/health`；注册/登录一个测试账号；`/api/recipes` 读一下；看 `/api/metrics` 的请求计数在涨。
6. **通知**：记录事件时间线（见下方事故模板），必要时按数据保护要求通知用户。

### 已演练（2026-12-19，证据 `evaluation/results/backup-restore-check.json`）

`scripts/backup_restore_check.py`：

- 建临时 SQLite 源库（WAL）：16 张表、49 道菜谱、1 个测试用户；`backup_sqlite` 备份 → integrity `ok`、**245760 字节**；
- **模拟丢失**：把源库 `.db/.db-wal/.db-shm` 全部删掉，只用备份 `restore_sqlite` 恢复；
- 恢复后：17 张表（含 alembic_version）行数与源一致（`recipe=49`、`user=1`、audit_event=0 等）、`alembic_version=0002_audit_event`；
- 用恢复库跑 `TestClient` + 依赖覆盖：原账号密码 `POST /api/auth/login` → **200**、`GET /api/auth/me` → **200** 且用户名一致；
- 7 项 checks 全 true、`passed=true`。

单元测试 `tests/test_backup_restore.py` 3 条：WAL 下 backup 保数据、恢复库可读、拒绝覆盖已存在目标、仅支持文件 SQLite。

## 二、SLO（建议目标，尚未有真实流量测量）

| SLI | 建议目标（内测） | 数据来源 |
|---|---|---|
| API 可用性 | 99.5%/月（生产目标 99.9%） | Prometheus `fridgechef_requests_total` 5xx/总请求；uptime 探针（未接） |
| 读接口延迟 | p95 < 500ms | `fridgechef_request_duration_ms{quantile="0.95"}`（**进程内最近 2000 条样本**） |
| 5xx 错误率 | < 0.5% | `fridgechef_server_errors_total` 与请求总数 |
| LLM 失败率 | < 5%（失败会走本地兜底） | `fridgechef_llm_errors_total` / `fridgechef_llm_calls_total` |
| 备份 RPO / RTO | RPO ≤ 24h；RTO ≤ 30min | 本手册备份演练（手动，无自动化） |

> 这些是**待测量目标**，不是承诺。当前压测证据只有单机结果：3 worker/16 客户端 15s 313rps（T-130）、
> 120s soak 7869 请求 0 错（T-128）、容器化 4 节点 3278 请求 271.6rps（T-140，同宿主非多机）。

## 三、告警处置（对应 `ops/observability/alerts.yml`）

| 告警 | 先看什么 | 第一动作 |
|---|---|---|
| `FridgeChefServerErrors`（5xx>0/1m） | Grafana 告警看板 / `observability-stack-check`、应用日志（`LOG_JSON=1` 带 request_id） | 按 request_id 找异常栈；确认是否 LLM/DB 下游；必要时回滚最近发布 |
| `FridgeChefRateLimitedSpike`（429>5/1m） | `/api/metrics` by_status 429、来源 IP/账号审计（audit-log）、登录失败事件 | 判断爆破还是正常高峰；临时调限流/封 IP；看 audit_event 的 auth.login failure |
| `FridgeChefLLMErrors`（LLM 失败>2/1m） | `fridgechef_llm_errors_total{kind}`、DeepSeek 状态、Key 余额 | 暂停重试/切兜底；检查 Key；看 `services/llm.py` 日志 |
| `FridgeChefHighLatencyP95`（p95>1s） | 指标按 worker、DB 锁/慢查询、线程池 | 看是否 SQLite 写锁或上游慢；重启 worker / 调低并发 |
| `FridgeChefLLMTokenSurge`（prompt token 5min>100k） | `/api/me/ai-usage`、`fridgechef_ai_tokens_used_daily` | 检查是否滥用/循环工具调用；必要时降级或限流 |

值班（小团队最低限度）：告警 → 10 分钟内认领 → 30 分钟内给出第一条用户可见状态更新 → 事后 24h 内写复盘。
本仓库**没有** PagerDuty/电话值班，也没有真实通知渠道（钉钉/邮件只到本地 mock/SMTP，T-138）。

## 四、事故记录模板

```
事故标题：
开始/发现/恢复时间（UTC）：
影响面（用户数/功能/数据）：
时间线（谁做了什么）：
根因：
恢复动作：备份是否使用（文件名/时间）：
后续改进（负责人/截止）：
```

## 五、边界（不冒算）

- 只演练了 **SQLite** 在线备份 + 恢复 + 登录/读数据；PostgreSQL 的 `pg_dump`/PITR 未演练；
- 备份是**手动**、单机同盘示例；没有定时任务、异地副本、加密、保留期/轮换与访问控制；
- 恢复演练用的是小临时库（49 菜谱/1 用户），**没有测大库/高写入时的 RTO**；
- SLO 只有**目标与查询口径**，没有真实历史可用性统计、没有错误预算燃烧率告警、没有值班系统；
- 事故响应流程是文档约定，未经真实事故检验。
