/* 登录后子页共享的左侧导航壳；聊天首页的侧栏由 chat.js 驱动，使用同一组入口。 */
(() => {
  "use strict";
  const path = window.location.pathname;
  const TOP_NAV = [
    ["/ui", "新对话"],
    ["/ui/health", "医疗健康"],
    ["/ui/fitness", "健身"],
    ["/ui/recipes", "菜谱"],
    ["/ui/health-rules", "病例录入"],
  ];
  const FOOT_NAV = [["/ui/settings", "设置"]];
  const MODE_REQUIRED = {"/ui/health-rules": "medical"};
  let currentMode = "healthy";
  // 肌肉手臂线稿参考 Lucide Icons (ISC) 的 biceps-flexed；医生图标为本项目线稿。
  const ICON_PATHS = {
    "/ui": '<path d="M12 5v14M5 12h14"/>',
    "/ui/health": '<circle cx="12" cy="7" r="3.2"/>'
      + '<path d="M5 21v-1.8A5.7 5.7 0 0 1 10.7 13.5h2.6A5.7 5.7 0 0 1 19 19.2V21"/>'
      + '<path d="M12 15.5v4M10 17.5h4"/>',
    "/ui/fitness": '<path d="M12.409 13.017A5 5 0 0 1 22 15c0 3.866-4 7-9 7-4.077 0-8.153-.82-10.371-2.462-.426-.316-.631-.832-.62-1.362C2.118 12.723 2.627 2 10 2a3 3 0 0 1 3 3 2 2 0 0 1-2 2c-1.105 0-1.64-.444-2-1"/>'
      + '<path d="M15 14a5 5 0 0 0-7.584 2"/>'
      + '<path d="M9.964 6.825C8.019 7.977 9.5 13 8 15"/>',
    "/ui/recipes": '<path d="M4 12h16a8 8 0 0 1-16 0ZM8 12c0-3 8-3 8-7M6 20h12"/>',
    "/ui/health-rules": '<path d="M5 20V10M12 20V4M19 20v-7M3 20h18"/>',
    "/ui/settings": '<circle cx="12" cy="12" r="3"/><path d="M19 12a7 7 0 0 0-.1-1l2-1.5-2-3.4-2.4 1a7 7 0 0 0-1.7-1l-.4-2.5h-4l-.4 2.5a7 7 0 0 0-1.7 1l-2.4-1-2 3.4 2 1.5a7 7 0 0 0 0 2l-2 1.5 2 3.4 2.4-1a7 7 0 0 0 1.7 1l.4 2.5h4l.4-2.5a7 7 0 0 0 1.7-1l2.4 1 2-3.4-2-1.5c.1-.3.1-.7.1-1Z"/>',
  };
  const isCurrent = (href) => href === path
    || (href === "/ui/recipes" && path.startsWith("/ui/recipe/"));

  function iconMarkup(href) {
    return '<svg class="app-nav-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">'
      + (ICON_PATHS[href] || "") + "</svg>";
  }

  function likelySignedIn() {
    if (document.cookie.split("; ").some((part) => part.startsWith("fridgechef_csrf="))) return true;
    try {
      return Boolean(localStorage.getItem("fridgechef_token") || localStorage.getItem("fridgechef_refresh_token"));
    } catch (_error) {
      return false;
    }
  }

  function renderConversations(rows) {
    const section = document.getElementById("appConversations");
    const list = document.getElementById("appConversationList");
    const mobileDetails = document.getElementById("appMobileConversations");
    const mobileList = document.getElementById("appMobileConversationList");
    const items = Array.isArray(rows) ? rows : [];
    if (section) section.hidden = items.length === 0;
    if (mobileDetails) mobileDetails.hidden = items.length === 0;
    if (list) list.replaceChildren();
    if (mobileList) mobileList.replaceChildren();
    for (const item of items) {
      const id = Number(item.id);
      if (!Number.isFinite(id) || id <= 0) continue;
      const anchor = document.createElement("a");
      anchor.className = "app-nav-conversation";
      anchor.href = "/ui?conversation=" + encodeURIComponent(String(id));
      anchor.setAttribute("role", "listitem");
      anchor.textContent = String(item.title || "新对话");
      if (list) list.appendChild(anchor);
      if (mobileList) mobileList.appendChild(anchor.cloneNode(true));
    }
  }

  async function loadConversations() {
    if (!likelySignedIn()) return;
    try {
      const response = await fetch("/api/chat/conversations", { cache: "no-store" });
      if (!response.ok) return;
      renderConversations(await response.json());
    } catch (_error) {
      // 侧栏对话记录只是辅助入口，失败时保持现有导航可用。
    }
  }

  function prefetchNavigation() {
    if (!likelySignedIn()) return;
    for (const [href] of [...TOP_NAV, ...FOOT_NAV]) {
      if (MODE_REQUIRED[href] && MODE_REQUIRED[href] !== currentMode) continue;
      if (href === path || document.querySelector(`link[rel="prefetch"][href="${href}"]`)) continue;
      const link = document.createElement("link");
      link.rel = "prefetch";
      link.href = href;
      document.head.appendChild(link);
    }
  }

  function applyModeAccess(direction) {
    currentMode = direction || "healthy";
    for (const item of document.querySelectorAll("[data-mode-required]")) {
      item.hidden = item.dataset.modeRequired !== currentMode;
    }
  }

  async function loadModeAccess() {
    if (!likelySignedIn()) {
      applyModeAccess("healthy");
      return;
    }
    try {
      const response = await fetch("/api/profile/direction", { cache: "no-store" });
      if (!response.ok) return;
      const data = await response.json();
      applyModeAccess(data.direction || "healthy");
      prefetchNavigation();
    } catch (_error) {
      // 方向读取失败时保留安全默认：病例入口保持隐藏。
    }
  }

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
      anchor.innerHTML = iconMarkup(href);
      const label = document.createElement("span");
      label.textContent = text;
      anchor.appendChild(label);
      const required = MODE_REQUIRED[href];
      if (required) {
        anchor.dataset.modeRequired = required;
        anchor.hidden = required !== currentMode;
      }
      if (isCurrent(href)) anchor.setAttribute("aria-current", "page");
      nav.appendChild(anchor);
    }
    headerInner.appendChild(nav);
    const details = document.createElement("details");
    details.id = "appMobileConversations";
    details.className = "app-mobile-conversations";
    details.hidden = true;
    const summary = document.createElement("summary");
    summary.textContent = "对话记录";
    const mobileList = document.createElement("div");
    mobileList.id = "appMobileConversationList";
    mobileList.className = "app-mobile-conversation-list";
    mobileList.setAttribute("role", "list");
    mobileList.setAttribute("aria-label", "对话记录");
    details.append(summary, mobileList);
    headerInner.appendChild(details);
  }

  if (!document.getElementById("sharedAppNav")) {
    const link = (href, label) => {
      const required = MODE_REQUIRED[href];
      const modeAttrs = required
        ? ` data-mode-required="${required}"${required !== currentMode ? " hidden" : ""}`
        : "";
      return `<a class="app-nav-link" href="${href}"${modeAttrs}>${iconMarkup(href)}<span>${label}</span></a>`;
    };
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
      '<div id="appConversations" class="app-nav-conversations" hidden>',
      '  <p class="app-nav-section-label">对话记录</p>',
      '  <div id="appConversationList" class="app-nav-conversation-list" role="list" aria-label="对话记录"></div>',
      '</div>',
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
    void loadConversations();
  }
  buildMobileToolsNav();
  void loadModeAccess();
  prefetchNavigation();
})();
