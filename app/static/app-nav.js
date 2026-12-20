/* 登录后子页共享的左侧导航壳；聊天首页的侧栏由 chat.js 驱动，使用同一组入口。 */
(() => {
  "use strict";
  const path = window.location.pathname;

  function buildMobileToolsNav() {
    if (document.getElementById("appMobileNav")) return;
    const headerInner = document.querySelector(".site-header .header-inner");
    if (!headerInner) return;
    const nav = document.createElement("nav");
    nav.id = "appMobileNav";
    nav.className = "app-mobile-nav";
    nav.setAttribute("aria-label", "常用工具导航");
    for (const [href, text] of [["/ui/tools", "识图与录入"], ["/ui/health-rules", "慢病规则"]]) {
      const anchor = document.createElement("a");
      anchor.href = href;
      anchor.textContent = text;
      if (path === href) anchor.setAttribute("aria-current", "page");
      nav.appendChild(anchor);
    }
    headerInner.appendChild(nav);
  }

  if (!document.getElementById("sharedAppNav")) {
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
      link("/ui/report", "周报"),
      link("/ui/pantry", "我的冰箱"),
      link("/ui/shopping", "购物清单"),
      link("/ui/profile", "健身档案"),
      link("/ui/tools", "识图与录入"),
      link("/ui/health-rules", "慢病规则"),
      link("/ui/recipes/new", "制定菜谱"),
      link("/ui/my-recipes", "我的菜谱"),
      link("/ui/recipe/1", "菜谱步骤朗读"),
      link("/ui/favorites", "我的收藏"),
      '<div class="app-nav-foot">',
      link("/ui/settings", "设置"),
      '</div>',
    ].join("");
    aside.inert = document.documentElement.dataset.connectivity === "offline";
    document.body.prepend(aside);
    const skipLink = document.querySelector("body > .skip-link");
    if (skipLink) document.body.prepend(skipLink);
    document.body.classList.add("has-shared-nav");

    for (const anchor of aside.querySelectorAll("a.app-nav-link")) {
      const url = new URL(anchor.href, window.location.href);
      if (!url.search && url.pathname === path) anchor.setAttribute("aria-current", "page");
    }
  }
  buildMobileToolsNav();
})();
