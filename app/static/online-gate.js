(() => {
  "use strict";

  const gate = document.getElementById("offlineGate");
  if (!gate) return;
  const retry = document.getElementById("offlineRetryBtn");
  const retryStatus = document.getElementById("offlineRetryStatus");
  let lastOffline = null;
  let checking = false;

  function label(key) {
    return window.FridgeChefI18n ? window.FridgeChefI18n.t(key) : key;
  }

  function setOffline(offline) {
    const changed = lastOffline !== offline;
    lastOffline = offline;
    gate.hidden = !offline;
    document.documentElement.dataset.connectivity = offline ? "offline" : "online";
    document.querySelectorAll("main, .site-header, .site-footer").forEach((element) => {
      element.inert = offline;
    });
    if (offline) {
      if (changed) {
        if (retryStatus) retryStatus.textContent = "";
        try {
          if (window.speechSynthesis) window.speechSynthesis.cancel();
        } catch (_error) {
          // 浏览器不能取消时忽略。
        }
        if (retry) retry.focus();
      }
    } else if (changed && document.activeElement === retry) {
      retry.blur();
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
