/* 登录后子页共享的左侧导航壳；聊天首页的侧栏由 chat.js 驱动，使用同一组入口。 */
(() => {
  "use strict";
  if (document.getElementById("sharedAppNav")) return;

  const link = (href, label) =>
    `<a class="app-nav-link" href="${href}">${label}</a>`;
  const aside = document.createElement("aside");
  aside.id = "sharedAppNav";
  aside.className = "app-nav-rail";
  aside.setAttribute("aria-label", "主要导航");
  aside.innerHTML = [
    '<div class="app-nav-head">',
    '  <a class="app-nav-brand" href="/ui">',
    '    <span class="brand-mark" aria-hidden="true">FC</span>',
    '    <span class="app-nav-brand-text"><strong>FridgeChef</strong><span>健康饮食管家</span></span>',
    '  </a>',
    '</div>',
    link("/ui", "新对话"),
    link("/ui/progress", "健康总览"),
    link("/ui?prompt=" + encodeURIComponent("减脂怎么办"), "减脂怎么办"),
    link("/ui/favorites", "我的收藏"),
    '<details class="app-nav-more">',
    '  <summary>更多工具</summary>',
    '  <div class="app-nav-sub">',
    link("/ui/report", "每周周报"),
    link("/ui/pantry", "我的冰箱"),
    link("/ui/shopping", "购物清单"),
    link("/ui/profile", "健身档案"),
    link("/ui/recipes/new", "制定菜谱"),
    link("/ui/my-recipes", "我的菜谱"),
    link("/ui/recipe/1", "菜谱步骤朗读"),
    '  </div>',
    '</details>',
    '<div class="app-nav-foot">',
    link("/ui/settings", "设置"),
    '</div>',
  ].join("");
  document.body.prepend(aside);
  document.body.classList.add("has-shared-nav");

  const path = window.location.pathname;
  for (const anchor of aside.querySelectorAll("a.app-nav-link")) {
    const url = new URL(anchor.href, window.location.href);
    if (!url.search && url.pathname === path) anchor.setAttribute("aria-current", "page");
  }
  const current = aside.querySelector('[aria-current="page"]');
  if (current) {
    const details = current.closest("details");
    if (details) details.open = true;
  }
})();
