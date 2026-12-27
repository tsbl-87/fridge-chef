// 聊天纯文本整理器：模型偶尔输出 Markdown，聊天气泡必须显示可读文字而不是 # / ** / 反引号。
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { markdownToPlain, stripServingMentions } = require("../../app/static/assistant-text.js");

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

test("回答里不保留菜谱 id、几人份和分数份数（一餐按一份菜展示）", () => {
  assert.equal(stripServingMentions("香蕉燕麦饼（菜谱 id 42，3 人份）"), "香蕉燕麦饼");
  assert.equal(stripServingMentions("蛋炒饭（菜谱 id 37，约 2.3 份）"), "蛋炒饭");
  assert.equal(stripServingMentions("酸奶水果杯（菜谱 id 41，3 人份）"), "酸奶水果杯");
  assert.equal(stripServingMentions("晚餐大概 3 人份，按 2.5 份准备"), "晚餐大概，按 2.5 份准备");
  assert.equal(stripServingMentions("这份晚餐约两人份"), "这份晚餐");
  // 记餐确认里的实际份数是给用户看的真数据，不能被当成菜谱份数删掉。
  assert.equal(stripServingMentions("已记录午餐：米饭（2 份）。"), "已记录午餐：米饭（2 份）。");
  assert.equal(stripServingMentions("已记录：米饭 1.5 份。"), "已记录：米饭 1.5 份。");
  assert.equal(stripServingMentions("今日午餐：米饭 1 碗、鸡胸肉 2 份"), "今日午餐：米饭 1 碗、鸡胸肉 2 份");
  assert.equal(stripServingMentions("早餐（约 900 kcal，蛋白 36 g）"), "早餐（约 900 kcal，蛋白 36 g）");
  assert.equal(stripServingMentions("1. 全天钠约 3036 mg，偏高。"), "1. 全天钠约 3036 mg，偏高。");
});
