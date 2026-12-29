# Git 评分自检（初始快照截至 T-19，main `62e2cd0`）

> **2026-12-29 口径更正**：最终按**小组**申报（组长 + 组员）。下文「1 人组」是 2026-12-17 的阶段性判断，已不适用；多人协作项（PR/MR、双人评审）以远端实际记录为准，仓库不补造评审记录。

> **2026-12-28 期末提交口径**：按 **1 人组** 申报（2026-12-17 已确认），不强制 PR/MR。最终功能链 `feat/protein-quality-hardening` 与文档提交合并回 `main` 后推送 Gitee/GitHub 双远端；远程、HEAD、合并记录以文末命令的实时输出为准。最终提交说明见 [submission/README.md](../submission/README.md)。

> 2026-12-19 复核：本表「43 个 commit / 12 个分支」是 T-19 时点的历史快照，不是当前计数。完整计数看 `git log`；当前工作分支 `fix/review-followups` 的复核整改 5 个提交见 `docs/03-任务清单.md` 的 2026-12-19 变更记录。

依据评审细则：Git 版本管理与协作 10 分 = 仓库规范 3 + 提交质量 4 + 分支与协作 3。
2026-12-17 已确认：**按 1 人组申报**。

| 评分点 | 分值 | 现状 | 证据 |
|---|---|---|---|
| 仓库规范 | 3 | ✅ | 远程仓库 `https://gitee.com/tsbl-87/fridge-chef`；`.gitignore` 忽略 `.env` / `*.db` / `.venv`；README 有运行说明；历史扫描没有真实 API Key；`.env` 从未入库，只有 `.env.example` 占位 |
| 提交质量 | 4 | ✅ | 43 个 commit：`feat 10 / docs 17 / fix 2 / chore 2 / merge 12`；任务提交带 `T-xx`；代码 → 验收文档 → merge 分开提交，没有一次性打包 |
| 分支与协作 | 3 | ✅（1 人组） | 12 个 `feat/`、`fix/` 分支与 `main` 都在远程；每次用 `--no-ff` merge 保留合并记录；1 人组不强制 PR/MR 与双人评审 |

## 复查命令

```powershell
git log --format='%h %s' -20
git ls-remote --heads origin
git ls-files | Select-String -Pattern '^\.env$'
git log --all -G 'sk-[A-Za-z0-9]{20,}' --oneline
```

## 说明

- 1 人组合规依据：课程允许 1~2 人一组，PR/MR 与代码评审只对 2 人组强制。
- 如果以后改成 2 人组：要让另一位成员加入仓库、实际看 diff 并留下评审，再补上 PR/MR 记录；不能伪造。
- 每次任务仍写清楚 `docs/03-任务清单.md` 的变更记录和 `docs/验收记录.md` 的证据。
