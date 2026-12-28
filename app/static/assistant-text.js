/*
 * 小胜聊天回答的纯文本整理器。
 *
 * 模型偶尔会用 Markdown 输出（例如「## 🍳 早餐」「- 燕麦」「**重点**」）。
 * 聊天气泡固定用 textContent 渲染，不会执行 HTML，所以这里把常见 Markdown
 * 标记转成可读的纯文本，而不是把它们原样显示给用户。无 DOM 依赖，Node 可直接单测。
 */
(function (root, factory) {
  "use strict";

  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.FridgeChefAssistantText = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  function markdownToPlain(text) {
    let out = String(text == null ? "" : text).replace(/\r\n?/g, "\n");

    // 围栏代码块的起止行本身不是内容；块内文字保留。
    out = out.replace(/^\s{0,3}```[^\n]*$/gm, "");

    out = out
      .split("\n")
      .map(function (line) {
        let row = line;
        // ATX 标题：## 🍳 早餐 → 🍳 早餐；支持无空格的 ##标题，也清理尾部 ###。
        row = row.replace(/^\s{0,3}#{1,6}\s*/, "");
        row = row.replace(/\s+#+\s*$/, "");
        // 引用块前缀。
        row = row.replace(/^(\s{0,3})>\s?/, "$1");
        // 无序列表：- / * / + 改成圆点，保留缩进。
        row = row.replace(/^(\s*)[-*+]\s+/, "$1• ");
        // 单独一行的 --- / *** / ___ 是分隔线，不显示成文字。
        row = row.replace(/^\s*([-*_])(?:\s*\1){2,}\s*$/, "");
        return row.replace(/[ \t]+$/, "");
      })
      .join("\n");

    // 强调、删除线、行内代码符号；聊天正文用纯文本。普通文字中的 * 不保留。
    out = out.replace(/\*\*|__|~~|`/g, "").replace(/\*/g, "");
    return out.replace(/\n{3,}/g, "\n\n").trim();
  }

  function stripServingMentions(text) {
    // 回答按“一餐一份菜”的口径展示，不把菜谱 id、总份数或放大倍数甩给用户。
    let out = String(text == null ? "" : text);
    out = out.replace(
      /[（(][^（）()\n]{0,80}?(?:菜谱\s*id|人份|约\s*\d+(?:\.\d+)?\s*份)[^（）()\n]{0,80}?[）)]/gi,
      "",
    );
    // 括号外的漏网“3 人份 / 约 2.4 份”也去掉；记餐确认里的“2 份 / 1.5 份”是实际份数，保留。
    out = out.replace(/约?\s*(?:\d+(?:\.\d+)?|[一二两三四五六七八九十半]+)\s*人份/g, "");
    out = out.replace(/约\s*\d+(?:\.\d+)?\s*份/g, "");
    return out.replace(/[ \t]+([，。；：、])/g, "$1").replace(/[ \t]+$/gm, "");
  }

  return { markdownToPlain: markdownToPlain, stripServingMentions: stripServingMentions };
});
