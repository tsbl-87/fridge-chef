/* 同一页内的标签工作区：URL 的 tab 参数是可分享、可前进后退的唯一状态。 */
(() => {
  "use strict";

  const tabs = Array.from(document.querySelectorAll("[data-workspace-tab]"));
  const panels = Array.from(document.querySelectorAll("[data-workspace-panel]"));
  if (!tabs.length || !panels.length) return;

  let validTabs = tabs.map((tab) => tab.dataset.workspaceTab);
  let fallback = validTabs[0];
  const loadedScripts = new Set();
  const scriptGroupLoads = new Map();

  function loadScriptSource(src) {
    if (loadedScripts.has(src)) return Promise.resolve();
    return new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = src;
      script.async = false;
      script.addEventListener("load", () => {
        loadedScripts.add(src);
        resolve();
      });
      script.addEventListener("error", () => reject(new Error("脚本加载失败：" + src)));
      document.body.appendChild(script);
    });
  }

  function ensureWorkspaceScripts(tab) {
    if (scriptGroupLoads.has(tab)) return scriptGroupLoads.get(tab);
    const template = document.querySelector(`template[data-workspace-script-group="${tab}"]`);
    if (!template) {
      const done = Promise.resolve();
      scriptGroupLoads.set(tab, done);
      return done;
    }
    const sources = Array.from(template.content.querySelectorAll("script[src]"))
      .map((script) => script.getAttribute("src"))
      .filter(Boolean);
    const loading = sources
      .reduce((chain, src) => chain.then(() => loadScriptSource(src)), Promise.resolve())
      .catch((error) => {
        scriptGroupLoads.delete(tab);
        console.warn(error);
      });
    scriptGroupLoads.set(tab, loading);
    return loading;
  }

  async function applyModeAccess() {
    const restricted = tabs.filter((tab) => tab.dataset.workspaceRequires);
    if (!restricted.length) return;
    let direction = "";
    try {
      const response = await fetch("/api/profile/direction", { cache: "no-store" });
      if (response.ok) {
        const data = await response.json();
        direction = String(data.direction || "");
      }
    } catch (_error) {
      // 方向读取失败时保留原状；后端仍会拒绝未授权模式的接口数据。
    }
    if (!direction) return;
    for (const tab of tabs) {
      const required = tab.dataset.workspaceRequires;
      const allowed = !required || required === direction;
      tab.hidden = !allowed;
      if (!allowed) {
        const panel = document.getElementById(tab.getAttribute("aria-controls"));
        if (panel) panel.hidden = true;
      }
    }
    validTabs = tabs.filter((tab) => !tab.hidden).map((tab) => tab.dataset.workspaceTab);
    fallback = validTabs[0] || tabs[0].dataset.workspaceTab;
    const notice = document.getElementById("modeAccessNotice");
    if (notice) {
      notice.hidden = !restricted.some((tab) => tab.dataset.workspaceRequires !== direction);
    }
  }

  function tabFromUrl() {
    const requested = new URLSearchParams(window.location.search).get("tab");
    return validTabs.includes(requested) ? requested : fallback;
  }

  function select(tab, { updateUrl = true } = {}) {
    const selected = validTabs.includes(tab) ? tab : fallback;
    const current = new URL(window.location.href);
    for (const link of tabs) {
      const active = link.dataset.workspaceTab === selected;
      link.setAttribute("aria-selected", active ? "true" : "false");
      link.tabIndex = active ? 0 : -1;
      const href = new URL(current.href);
      href.searchParams.set("tab", link.dataset.workspaceTab);
      href.hash = "";
      link.href = href.pathname + href.search;
    }
    for (const panel of panels) {
      panel.hidden = panel.dataset.workspacePanel !== selected;
    }
    void ensureWorkspaceScripts(selected);
    if (updateUrl) {
      const url = new URL(window.location.href);
      if (url.searchParams.get("tab") !== selected) {
        url.searchParams.set("tab", selected);
        url.hash = "";
        window.history.pushState({ tab: selected }, "", url);
      }
      const bar = document.querySelector(".workspace-tabs");
      if (bar) bar.scrollIntoView({ block: "start" });
    }
    window.dispatchEvent(new CustomEvent("workspace-tab-change", { detail: selected }));
  }

  function bindTabs() {
    for (const link of tabs) {
      link.addEventListener("click", (event) => {
        if (link.hidden) return;
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        select(link.dataset.workspaceTab);
      });
      link.addEventListener("keydown", (event) => {
        if (link.hidden) return;
        const index = validTabs.indexOf(link.dataset.workspaceTab);
        let next = null;
        if (event.key === "ArrowRight") next = validTabs[(index + 1) % validTabs.length];
        if (event.key === "ArrowLeft") next = validTabs[(index - 1 + validTabs.length) % validTabs.length];
        if (event.key === "Home") next = validTabs[0];
        if (event.key === "End") next = validTabs[validTabs.length - 1];
        if (!next) return;
        event.preventDefault();
        select(next);
        const target = tabs.find((tab) => tab.dataset.workspaceTab === next);
        if (target) target.focus();
      });
    }
    window.addEventListener("popstate", () => select(tabFromUrl(), { updateUrl: false }));
  }

  async function start() {
    await applyModeAccess();
    bindTabs();
    const requested = new URLSearchParams(window.location.search).get("tab");
    const blocked = tabs.some(
      (tab) => tab.dataset.workspaceTab === requested && tab.hidden
    );
    select(tabFromUrl(), { updateUrl: blocked });
  }

  void start();
})();
