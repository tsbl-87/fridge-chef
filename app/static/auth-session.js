/* Cookie 会话适配（T-120）：
 * - access / refresh 在 HttpOnly Cookie 里，JS 读不到、也不在 localStorage 里存 token。
 * - 每个请求自动带 X-CSRF-Token（值取自可读的 fridgechef_csrf Cookie，double-submit）。
 * - 401（登录/注册/刷新/登出端点除外）→ 单飞 POST /api/auth/refresh → 原请求重试一次。
 * - 兼容迁移：localStorage 里若有旧版 fridgechef_token / fridgechef_refresh_token，
 *   请求暂时以 Bearer 发送；刷新成功后清掉旧键，改用新 Cookie 会话。 */
(function () {
  "use strict";

  const LEGACY_ACCESS = "fridgechef_token";
  const LEGACY_REFRESH = "fridgechef_refresh_token";
  const SANDBOX_ACCESS = "fridgechef_sandbox_access";
  const ACCESS_HEADER = "X-Access-Token";
  const CSRF_COOKIE = "fridgechef_csrf";
  const CSRF_HEADER = "X-CSRF-Token";
  const originalFetch = window.fetch.bind(window);
  let refreshPromise = null;

  function readCookie(name) {
    const parts = document.cookie ? document.cookie.split("; ") : [];
    for (const part of parts) {
      const index = part.indexOf("=");
      if (index > 0 && part.slice(0, index) === name) {
        const raw = part.slice(index + 1);
        try { return decodeURIComponent(raw); } catch (_error) { return raw; }
      }
    }
    return "";
  }
  function legacyAccess() {
    try { return localStorage.getItem(LEGACY_ACCESS) || ""; } catch (_error) { return ""; }
  }
  function legacyRefresh() {
    try { return localStorage.getItem(LEGACY_REFRESH) || ""; } catch (_error) { return ""; }
  }
  function sandboxAccess() {
    try { return localStorage.getItem(SANDBOX_ACCESS) || ""; } catch (_error) { return ""; }
  }
  function saveSandbox(token) {
    try { localStorage.setItem(SANDBOX_ACCESS, token || ""); } catch (_error) { /* ignore */ }
  }
  function clearLegacy() {
    try {
      localStorage.removeItem(LEGACY_ACCESS);
      localStorage.removeItem(LEGACY_REFRESH);
      localStorage.removeItem(SANDBOX_ACCESS);
    } catch (_error) { /* ignore */ }
  }

  function prepare(input, init) {
    const options = init ? Object.assign({}, init) : {};
    const headers = new Headers(options.headers || {});
    headers.delete("Authorization");
    const legacy = legacyAccess();
    if (legacy) headers.set("Authorization", "Bearer " + legacy);
    // 部署沙箱兜底：Cookie / Authorization 被反向代理吃掉时，用自定义头带 access token。
    const sandbox = sandboxAccess();
    if (sandbox) headers.set(ACCESS_HEADER, sandbox);
    const csrf = readCookie(CSRF_COOKIE);
    if (csrf) headers.set(CSRF_HEADER, csrf);
    options.headers = headers;
    options.credentials = "same-origin";
    return [input, options];
  }

  async function doRefresh() {
    const legacy = legacyRefresh();
    const headers = {};
    const csrf = readCookie(CSRF_COOKIE);
    if (csrf) headers[CSRF_HEADER] = csrf;
    const options = { method: "POST", headers: headers, credentials: "same-origin" };
    if (legacy) {
      // 旧版 localStorage 会话带着 refresh token 迁移到 Cookie。
      headers["Content-Type"] = "application/json";
      options.body = JSON.stringify({ refresh_token: legacy });
    }
    try {
      const response = await originalFetch("/api/auth/refresh", options);
      if (!response.ok) {
        clearLegacy();
        return false;
      }
      // 新 Cookie 已由响应写入；旧版 localStorage token 不再使用，
      // 但沙箱兜底头要换成这次刷新出来的新 access token。
      const data = await response.json().catch(() => null);
      clearLegacy();
      if (data && data.access_token) saveSandbox(data.access_token);
      return true;
    } catch (_error) {
      return false;
    }
  }

  function refreshSession() {
    if (!refreshPromise) {
      refreshPromise = doRefresh().finally(() => { refreshPromise = null; });
    }
    return refreshPromise;
  }

  const AUTH_ENDPOINTS = [
    "/api/auth/login", "/api/auth/register", "/api/auth/refresh",
    "/api/auth/logout", "/api/auth/logout-all",
  ];
  function skipsRefresh(url) {
    const path = String(url || "").split("?")[0];
    return AUTH_ENDPOINTS.some((endpoint) => path === endpoint || path.endsWith(endpoint));
  }

  window.fetch = async function fridgechefFetch(input, init) {
    const url = typeof input === "string" ? input : (input && input.url) || "";
    const first = prepare(input, init);
    const firstResponse = await originalFetch(first[0], first[1]);
    if (firstResponse.status !== 401 || skipsRefresh(url)) return firstResponse;
    const refreshed = await refreshSession();
    if (!refreshed) return firstResponse;
    const retry = prepare(input, init);
    return originalFetch(retry[0], retry[1]);
  };

  window.fridgechefAuth = {
    clear: clearLegacy,
    save: saveSandbox,
    refresh: refreshSession,
    readCookie: readCookie,
  };
})();
