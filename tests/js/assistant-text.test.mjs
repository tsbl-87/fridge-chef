// 聊天纯文本整理器：模型偶尔输出 Markdown，聊天气泡必须显示可读文字而不是 # / ** / 反引号。
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { markdownToPlain } = require("../../app/static/assistant-text.js");

test("去掉标题前的 #，保留 emoji 与正文", () => {
  const input = [
    "## 🍳 早餐（约 900 kcal，蛋白 36 g）",
    "香蕉燕麦饼（菜谱 id 42，3 人份）",
    "- 燕麦 150g、香蕉、鸡蛋等，无糖少油",
    "- **蛋白来源**：鸡蛋 + 燕麦，约 36 g",
    "### ✅ 午餐",
    "## 加餐 ##",
  ].join("\n");
  assert.equal(
    markdownToPlain(input),
    [
      "🍳 早餐（约 900 kcal，蛋白 36 g）",
      "香蕉燕麦饼（菜谱 id 42，3 人份）",
      "• 燕麦 150g、香蕉、鸡蛋等，无糖少油",
      "• 蛋白来源：鸡蛋 + 燕麦，约 36 g",
      "✅ 午餐",
      "加餐",
    ].join("\n"),
  );
});

test("只处理行首列表/分隔线，不误伤普通连字符和数字编号", () => {
  const input = "低钠-低糖配方更适合\n* 粗粮一份\n+ 温水一杯\n1. 全天钠偏高\n---\nomega-3 保留";
  assert.equal(markdownToPlain(input), "低钠-低糖配方更适合\n• 粗粮一份\n• 温水一杯\n1. 全天钠偏高\n\nomega-3 保留");
});

test("清理加粗、反引号与代码围栏，压缩多余空行；不执行 HTML", () => {
  const input = "```markdown\n## 今日建议\n**适量** 吃 `蔬菜`\n\n\n<script>alert(1)</script>\n```";
  assert.equal(markdownToPlain(input), "今日建议\n适量 吃 蔬菜\n\n<script>alert(1)</script>");
});

test("空值和非字符串输入安全返回文本", () => {
  assert.equal(markdownToPlain(null), "");
  assert.equal(markdownToPlain(undefined), "");
  assert.equal(markdownToPlain(42), "42");
});
