(() => {
  "use strict";

  const gate = document.getElementById("offlineGate");
  if (!gate) return;
  const retry = document.getElementById("offlineRetryBtn");
  const retryStatus = document.getElementById("offlineRetryStatus");
  const NON_CONTENT = new Set(["SCRIPT", "STYLE", "LINK", "META", "NOSCRIPT", "TEMPLATE"]);
  let lastOffline = null;
  let checking = false;
  let previousFocus = null;

  function label(key) {
    return window.FridgeChefI18n ? window.FridgeChefI18n.t(key) : key;
  }

  function setBackgroundInert(offline) {
    const elements = new Set(document.querySelectorAll(
      "main, .site-header, .site-footer, aside, .app-shell, .skip-link, .app-mobile-nav"
    ));
    for (const child of document.body.children) {
      if (child === gate || NON_CONTENT.has(child.tagName)) continue;
      elements.add(child);
    }
    for (const element of elements) {
      if (!element || element === gate || gate.contains(element)) continue;
      element.inert = offline;
    }
  }

  function focusableInGate() {
    return Array.from(gate.querySelectorAll(
      'button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
    )).filter((element) => {
      if (element.hidden) return false;
      const style = window.getComputedStyle(element);
      if (style.display === "none" || style.visibility === "hidden") return false;
      const rect = element.getBoundingClientRect();
      return rect.width > 0 && rect.height > 0;
    });
  }

  function trapTab(event) {
    if (event.key !== "Tab" || lastOffline !== true) return;
    const items = focusableInGate();
    if (!items.length) {
      event.preventDefault();
      gate.focus();
      return;
    }
    const first = items[0];
    const last = items[items.length - 1];
    const active = document.activeElement;
    if (event.shiftKey) {
      if (!gate.contains(active) || active === first) {
        event.preventDefault();
        last.focus();
      }
    } else if (!gate.contains(active) || active === last) {
      event.preventDefault();
      first.focus();
    }
  }

  function setOffline(offline) {
    const changed = lastOffline !== offline;
    if (changed && offline) {
      const active = document.activeElement;
      previousFocus = active && active !== document.body && !gate.contains(active) ? active : null;
    }
    lastOffline = offline;
    gate.hidden = !offline;
    document.documentElement.dataset.connectivity = offline ? "offline" : "online";
    setBackgroundInert(offline);
    gate.inert = false;
    if (offline) {
      if (changed) {
        if (retryStatus) retryStatus.textContent = "";
        try {
          if (window.speechSynthesis) window.speechSynthesis.cancel();
        } catch (_error) {
          // 浏览器不能取消时忽略。
        }
        if (retry) retry.focus();
        else gate.focus();
      }
    } else if (changed) {
      const restore = previousFocus && document.contains(previousFocus) && !previousFocus.inert
        ? previousFocus
        : null;
      previousFocus = null;
      if (restore && typeof restore.focus === "function") {
        restore.focus();
      } else if (gate.contains(document.activeElement)) {
        const main = document.querySelector("main");
        if (main && typeof main.focus === "function") main.focus();
        else if (document.activeElement && typeof document.activeElement.blur === "function") {
          document.activeElement.blur();
        }
      }
    }
  }

  async function checkConnectivity(manual = false) {
    if (navigator.onLine === false) {
      setOffline(true);
      if (manual && retryStatus) {
        retryStatus.textContent = label("仍然无法连接网络，请检查网络设置后再试。");
      }
      return;
    }
    if (checking) return;
    checking = true;
    if (manual && retryStatus) retryStatus.textContent = label("正在检测网络…");
    try {
      const response = await fetch("/api/connectivity", { cache: "no-store" });
      if (!response.ok) throw new Error("connectivity check failed");
      const data = await response.json();
      const online = Boolean(data.online);
      setOffline(!online);
      if (manual && retryStatus) {
        retryStatus.textContent = online
          ? ""
          : label("仍然无法连接网络，请检查网络设置后再试。");
      }
    } catch (_error) {
      setOffline(true);
      if (manual && retryStatus) {
        retryStatus.textContent = label("仍然无法连接网络，请检查网络设置后再试。");
      }
    } finally {
      checking = false;
    }
  }

  gate.tabIndex = -1;
  document.addEventListener("keydown", trapTab);
  document.addEventListener("focusin", (event) => {
    if (lastOffline !== true || gate.contains(event.target)) return;
    if (retry) retry.focus();
    else gate.focus();
  });
  if (retry) retry.addEventListener("click", () => checkConnectivity(true));
  window.addEventListener("offline", () => setOffline(true));
  window.addEventListener("online", () => checkConnectivity());
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) checkConnectivity();
  });
  window.setInterval(() => {
    if (!document.hidden) checkConnectivity();
  }, 15000);
  checkConnectivity();
})();
