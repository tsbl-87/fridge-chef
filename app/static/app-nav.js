/* 登录后子页共享的左侧导航壳；聊天首页的侧栏由 chat.js 驱动，使用同一组入口。 */
(() => {
  "use strict";
  const path = window.location.pathname;
  const TOP_NAV = [
    ["/ui", "新对话"],
    ["/ui/health", "健康"],
    ["/ui/fitness", "健身"],
    ["/ui/recipes", "菜谱"],
    ["/ui/health-rules", "病例录入"],
    ["/ui/tools", "识图与录入"],
  ];
  const FOOT_NAV = [["/ui/settings", "设置"]];
  const isCurrent = (href) => href === path
    || (href === "/ui/recipes" && path.startsWith("/ui/recipe/"));

  function buildMobileToolsNav() {
    if (document.getElementById("appMobileNav")) return;
    const headerInner = document.querySelector(".site-header .header-inner");
    if (!headerInner) return;
    const nav = document.createElement("nav");
    nav.id = "appMobileNav";
    nav.className = "app-mobile-nav";
    nav.setAttribute("aria-label", "常用工具导航");
    for (const [href, text] of [...TOP_NAV, ...FOOT_NAV]) {
      const anchor = document.createElement("a");
      anchor.href = href;
      anchor.textContent = text;
      if (isCurrent(href)) anchor.setAttribute("aria-current", "page");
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
      ...TOP_NAV.map(([href, label]) => link(href, label)),
      '<div class="app-nav-foot">',
      ...FOOT_NAV.map(([href, label]) => link(href, label)),
      '</div>',
    ].join("");
    document.body.prepend(aside);
    const skipLink = document.querySelector("body > .skip-link");
    if (skipLink) document.body.prepend(skipLink);
    document.body.classList.add("has-shared-nav");

    for (const anchor of aside.querySelectorAll("a.app-nav-link")) {
      const url = new URL(anchor.href, window.location.href);
      if (!url.search && isCurrent(url.pathname)) anchor.setAttribute("aria-current", "page");
    }
  }
  buildMobileToolsNav();
})();
