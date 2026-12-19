# 端到端冒烟（Playwright）

这些脚本从仓库根运行，默认连接 `http://127.0.0.1:8000`；设置 `FRIDGECHEF_BASE_URL`
可换到其他实例。截图写到 `docs/screenshots/`，可用 `FRIDGECHEF_E2E_SCREENSHOTS` 改到临时目录。

推荐用隔离运行器：它会建临时 SQLite、执行 `python -m data.seed`、用随机端口启动服务、
运行全部脚本，不污染开发数据库，也不覆盖仓库截图。

```powershell
python -m pip install -r requirements-e2e.txt
python -m playwright install chromium
python scripts/run_e2e.py
```

## 当前收集的 13 条

| 文件 | 覆盖 |
|---|---|
| `auth_refresh_smoke.py` | HttpOnly Cookie 会话、localStorage 无 token、access 过期自动刷新重试、CSRF 403/放行、旧 refresh 复用被拒、登出清三枚 Cookie |
| `cooking_smoke.py` | 菜谱烹饪引导、30 秒倒计时、文字答疑、375px |
| `favorites_smoke.py` | 收藏分组、备注、取消收藏 |
| `fitness_acceptance_smoke.py` | 健身目标、热量/蛋白卡、推荐与免责声明 |
| `health_ui_smoke.py` | 新首页、模式切换、侧栏、抽屉、响应式 |
| `home_dynamic_smoke.py` | 首页动态建议四态、轮播、自动朗读跨标签页 |
| `personalized_nutrition_smoke.py` | 画像忌口/医嘱与生成预览来源 |
| `profile_medical_smoke.py` | 医疗健康模式只读档案与安全文案 |
| `progress_smoke.py` | 记一餐、撤销、体重趋势、空/错状态、375px |
| `recipe_autoplay_smoke.py` | 菜谱默认播放、设置门控、收藏进入、375px |
| `recipe_studio_smoke.py` | 制定菜谱、编辑、保存、删除、502 错误保留 |
| `single_file_smoke.py` | 单文件首页演示四态与 375px |
| `theme_consistency_smoke.py` | 7 个主题页计算样式与 375px |

`scripts/run_e2e.py` 是当前唯一收集清单。

## 没入库的历史脚本

workspace 里还有 13 个旧的、只属于当时迭代的检查脚本，已经不对应当前界面：
旧的 Web Speech 语音输入、档案页仍有目标/方向控件的版本、完全离线版本、旧设置 id、
旧英文文案、单独的 8765 端口 demo 等。它们不是本轮能工作的测试，没有复制进来；
当前能力以 `tests/` 的单测和上面 13 条为准。`tests/test_local_speech.py` 依赖本机
Windows PowerShell 语音识别，保留为本地专项测试，不进入 CI 默认门禁。

## CI

`.github/workflows/ci.yml` 会安装 `requirements-e2e.txt` 与 Chromium，然后运行：

1. `python -m pytest -q --ignore=tests/test_local_speech.py`
2. `python scripts/run_e2e.py`

当前 `origin` 在 Gitee。Gitee 不会自动执行 `.github/workflows`；需要把仓库镜像到 GitHub、
配置 GitHub Actions，或在可用 Python 3.11+ 的 CI runner 上执行同样的两条命令。
本地用 `python scripts/run_e2e.py` 就是同一条可复现门禁。
