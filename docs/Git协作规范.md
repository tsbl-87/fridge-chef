# Git 协作规范（当前：小组）

> **2026-12-29 口径更正**：最终按**小组**申报（组长 + 组员）；下文的「1 人组」判断已被取代。协作仍按 feature/fix 分支 → 合并回 `main` → 推送双远端，保留可追溯记录；不补造 PR/MR 评审记录。

> 依据评审细则：Git 版本管理与协作 10 分 = 仓库规范 3 + 提交质量 4 + 分支与协作 3。
> 2026-12-17 确认：**先按 1 人组申报**。1 人组不强制 PR/MR 与双人评审，但仍走 feature 分支 → merge commit → main，保留可追溯的合并记录。
> 如果以后改为 2 人组，必须补上 Gitee PR/MR 与另一位成员的评审记录（见 §3 的 2 人组部分）。

## 1. 分支约定

- `main` 永远可运行（随时能演示）。
- 每个任务从 `main` 拉分支：`feat/T-xx-短描述`（例：`feat/T-06-fastapi-skeleton`）。
- 不直接往 `main` 提交；从 feature 分支合并。**1 人组**用本地 `git merge --no-ff`；**2 人组**必须走 Pull Request。
- 合并后删除该任务分支。

```bash
git switch main
git pull
git switch -c feat/T-06-fastapi-skeleton
# ...干活...
git add .
git commit -m "feat(api): T-06 FastAPI 骨架 + /api/health"
git push -u origin feat/T-06-fastapi-skeleton
```

## 2. 提交信息

`<type>(<scope>): T-xx <做了什么>`

- type：`feat` / `fix` / `docs` / `test` / `chore` / `refactor`
- 例：`feat(api): T-11 食材 CRUD API`、`docs(sdd): T-05 冻结 SDD v2.1`
- **一个任务一个提交（或几个小提交）**；严禁最后一次性打包提交。
- 提交前确认：没有 `.env`、API Key、`*.db`、`data/uploads/`。

## 3. PR / 代码评审（当前 1 人组不强制）

**当前 1 人组**：没有另一位成员，不做 PR/MR 与双人评审；按 §1 走 feature 分支 → `--no-ff` merge → push `main` 并保留 merge commit 即可。**禁止伪造评审记录。**

**若改为 2 人组，必须补：**
1. 把任务分支 push 到远程仓库。
2. 在 Gitee 提交 **Pull Request → `main`**（标题带 `T-xx`，描述用 PR 模板）。
3. **另一位成员**看 diff、跑 `pytest -q`、核对任务清单状态，留下至少 1 条 review 评论 → 通过。
4. 通过后才 merge（推荐 squash 或 merge commit，保留 PR 痕迹）。
5. merge 后删分支，PR 链接记进任务清单的变更记录。

> 一个人写的代码，另一个人必须看过；评语写具体（「这里边界没处理」），别只写 LGTM。

## 4. 每次合并前的完成检查（DoD）

- [ ] 代码 + 测试通过（`pytest -q`）
- [ ] 对应的 AC 已跑过
- [ ] `docs/03-任务清单.md`：状态改 ☑ + 日期；变更记录加一行（带 commit hash / PR 链接）
- [ ] `docs/验收记录.md` 补证据（被测 AC、结果、日期）
- [ ] 如果改了需求/接口 → 同步改 01 规格 / 02 设计
- [ ] 没有敏感信息 / 运行期文件进 git

## 5. 远程仓库 / 成员

- 远程：Gitee —— https://gitee.com/tsbl-87/fridge-chef （`origin` 已指到它；main 已推送）
- 小组：**1 人组（老大）**，2026-12-17 确认先按 1 人组申报。
- 合作伙伴暂不加入；如果以后加入并改为 2 人组，要改成 PR/MR + 评审流程并补记录。
- 1 人组需要自己承担全部工作：后端、智能体、前端、语音 / 视觉。

## 6. 每天的最低动作

- 至少推进 1 个 T-xx → 1 个 commit；
- 每天结束前把任务状态、变更记录更新；
- 演示前保持 `main` 可用。
