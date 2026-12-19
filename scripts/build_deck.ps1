# T-168 用本机 PowerPoint COM 生成 5 分钟答辩 PPT（16:9，10 页）。
param([string]$Out = "")
$ErrorActionPreference = "Stop"
if (-not $Out) { $Out = Join-Path (Resolve-Path (Join-Path $PSScriptRoot "..")) "docs\FridgeChef-5min.pptx" }

$slides = @(
  @{ kicker = "FRIDGECHEF · 5 分钟答辩"; title = "FridgeChef 健康饮食管家"; subtitle = "把冰箱里的下一顿，先想好";
     bullets = @("中文家常菜 × 健身目标 × 拍照记餐 × 周报", "2026-12-19 · main e649aa5 · 一键演示 scripts/demo.py") },
  @{ kicker = "01 / 问题"; title = "冰箱里有菜，下一顿却还是不知道吃什么";
     bullets = @("有菜不会配：番茄、鸡蛋、葱，只能想到老三样", "健康目标难坚持：减脂/增肌不知道吃多少", "记录太麻烦：估热量、记体重、看趋势", "菜谱与个人情况脱节：口味、过敏原、预算、时间") },
  @{ kicker = "02 / 方案"; title = "一餐闭环：从冰箱到下一周的周报";
     bullets = @("我的冰箱 → 推荐（目标/口味/解馋/缺料）", "→ 菜谱 → 做过/收藏/评分 → 拍照或手动记餐", "→ 今日进度 → 周报 → 缺料加购物清单", "所有数据按用户隔离，可导出，可删号") },
  @{ kicker = "03 / DEMO 1"; title = "从冰箱到菜谱：点两下就能开做";
     bullets = @("/ui/pantry 食材列表、添加、改数量/到期日、删除", "/ui/progress 推荐卡片：★ 好吃 · 风味 · kcal · 缺料", "菜谱页：收藏、评分、做菜历史、缺料一键加购物单", "菜图上传 → 识别主料 → 自动填「冰箱里没有的」") },
  @{ kicker = "04 / DEMO 2"; title = "拍照记餐：先估算，确认后才入账";
     bullets = @("拍照 → 估算草稿（菜名/份量/热量/蛋白/±20%）", "草稿不落库；改份数（0.5 份）再确认", "今日进度与周报立即更新（记录天数、日均、体重变化）", "周报页 /ui/report：指标卡 + 7 天表 + 建议 + 记录<3 天提示") },
  @{ kicker = "05 / AI 与个性化"; title = "规则打底，AI 锦上添花";
     bullets = @("Agent 菜谱工具：generate_recipe / save_custom_recipe / list_my_recipes", "prompt v2 + hash 绑定评测；改 prompt 不重跑评测会失败", "口味多选、过敏原/忌口、自适应 TDEE、解馋剩余热量", "菜谱 RAG：TF-IDF 字词向量检索，回答引用步骤与出处") },
  @{ kicker = "06 / 工程质量"; title = "用数字说话（T-167 之后）";
     bullets = @("442 passed · 语句 93.62% · 分支 84.62% · 综合 91.54%", "E2E 22/22 · 无障碍审计 11 页 · Node 单测 5 pass", "mypy 62 files 0 error · ruff 0 · 秘密扫描 0 finding", "推荐金标 18/18 · 营养内部一致性 49/49 · CI 门槛 语句90/分支80") },
  @{ kicker = "07 / 安全 · 可观测 · 运维"; title = "安全与运维不是一句口号";
     bullets = @("HttpOnly Cookie + CSRF；refresh 轮换/复用检测；限流 + AI token 预算", "审计追踪、SSRF DNS rebinding pin IP、上传/视觉输入校验", "备份恢复演练、SLO/告警手册、Prometheus/Grafana 可观测栈", "合规自评 docs/18 + 密钥 Runbook + 仓库秘密扫描") },
  @{ kicker = "08 / 边界与不足"; title = "不敢说「无短板」：这些还没做";
     bullets = @("真实用户访谈 / 7 日留存 / 商业验证：未做", "第三方审计、等保/合规认证、第三方渗透：未做", "真正多机/跨机故障转移：未做；CI 未在云端实跑", "旧待办 4 ☐（WebSocket 双向语音等）、6 ◐ 未冒充完成") },
  @{ kicker = "09 / 收尾"; title = "本机可落地的主线已做完并验证";
     bullets = @("任务清单：153 / 165 完成 · 6 ◐ · 4 ☐ · 2 ⊘", "最新 main e649aa5 · tag v1.0 发布快照", "复现：scripts/demo.py（临时库 7 步）", "证据与边界：docs/19、docs/20、docs/21 · 谢谢") }
)

function Set-Rgb($shape, [int]$r, [int]$g, [int]$b) {
  $shape.TextFrame.TextRange.Font.Color.RGB = $r + ($g * 256) + ($b * 65536)
}

$app = New-Object -ComObject PowerPoint.Application
$app.Visible = -1
$pres = $app.Presentations.Add()
$pres.PageSetup.SlideWidth = 960
$pres.PageSetup.SlideHeight = 540

for ($i = 0; $i -lt $slides.Count; $i++) {
  $data = $slides[$i]
  $slide = $pres.Slides.Add($i + 1, 12)
  $slide.FollowMasterBackground = 0
  $slide.Background.Fill.Solid()
  if ($i -eq 0) {
    $slide.Background.Fill.ForeColor.RGB = 31 + (78 * 256) + (59 * 65536)
  } else {
    $slide.Background.Fill.ForeColor.RGB = 247 + (249 * 256) + (244 * 65536)
  }

  $kicker = $slide.Shapes.AddTextbox(1, 50, 26, 860, 24)
  $kicker.TextFrame.TextRange.Text = $data.kicker
  $kicker.TextFrame.TextRange.Font.Name = "Microsoft YaHei"
  $kicker.TextFrame.TextRange.Font.Size = 12
  if ($i -eq 0) { Set-Rgb $kicker 187 222 195 } else { Set-Rgb $kicker 46 125 91 }

  $title = $slide.Shapes.AddTextbox(1, 50, 68, 860, 72)
  $title.TextFrame.TextRange.Text = $data.title
  $title.TextFrame.TextRange.Font.Name = "Microsoft YaHei"
  $title.TextFrame.TextRange.Font.Bold = -1
  $title.TextFrame.TextRange.Font.Size = $(if ($i -eq 0) { 40 } else { 28 })
  if ($i -eq 0) { Set-Rgb $title 255 255 255 } else { Set-Rgb $title 30 43 37 }

  $y = 150
  if ($i -eq 0) {
    $sub = $slide.Shapes.AddTextbox(1, 50, 170, 860, 60)
    $sub.TextFrame.TextRange.Text = $data.subtitle
    $sub.TextFrame.TextRange.Font.Name = "Microsoft YaHei"
    $sub.TextFrame.TextRange.Font.Size = 28
    $sub.TextFrame.TextRange.Font.Bold = -1
    Set-Rgb $sub 255 255 255
    $y = 280
  }

  $body = $slide.Shapes.AddTextbox(1, 50, $y, 860, 320)
  $body.TextFrame.WordWrap = -1
  $body.TextFrame.TextRange.Text = ($data.bullets | ForEach-Object { "• " + $_ }) -join "`n"
  $body.TextFrame.TextRange.Font.Name = "Microsoft YaHei"
  $body.TextFrame.TextRange.Font.Size = $(if ($i -eq 0) { 18 } else { 19 })
  if ($i -eq 0) { Set-Rgb $body 238 245 239 } else { Set-Rgb $body 44 58 52 }
  $body.TextFrame.TextRange.ParagraphFormat.SpaceAfter = 12

  $page = $slide.Shapes.AddTextbox(1, 860, 505, 70, 22)
  $page.TextFrame.TextRange.Text = ("" + ($i + 1) + " / " + $slides.Count)
  $page.TextFrame.TextRange.Font.Name = "Microsoft YaHei"
  $page.TextFrame.TextRange.Font.Size = 11
  if ($i -eq 0) { Set-Rgb $page 187 222 195 } else { Set-Rgb $page 104 120 112 }
}

$pres.SaveAs($Out, 24)
$pres.Close()
$app.Quit()
Write-Output "saved $Out ($((Get-Item $Out).Length) bytes)"
