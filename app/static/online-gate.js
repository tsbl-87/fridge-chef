(() => {
  "use strict";

  // 打开网页即可使用：这里只标记连通性，不再弹出门禁、不再锁定任何区域。
  // 断网或本地服务不可达时页面照常可操作；需要外网的 AI / 联网搜索由各自请求自行报错。
  const CHECK_INTERVAL_MS = 15000;
  let checking = false;

  function mark(online) {
    document.documentElement.dataset.connectivity = online ? "online" : "offline";
  }

  async function checkConnectivity() {
    if (checking) return;
    checking = true;
    try {
      if (navigator.onLine === false) {
        mark(false);
        return;
      }
      const response = await fetch("/api/connectivity", { cache: "no-store" });
      if (!response.ok) throw new Error("connectivity check failed");
      const data = await response.json();
      mark(Boolean(data.online));
    } catch (_error) {
      // 本地服务不可达也不锁定页面，避免把「服务没启动」误报成「断网」。
      mark(false);
    } finally {
      checking = false;
    }
  }

  window.addEventListener("offline", () => mark(false));
  window.addEventListener("online", checkConnectivity);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) checkConnectivity();
  });
  window.setInterval(() => {
    if (!document.hidden) checkConnectivity();
  }, CHECK_INTERVAL_MS);
  checkConnectivity();
})();
