/* 会话刷新：access token 过期（401）时用 refresh token 换一对新令牌并重试原请求。
 * 登录 / 注册响应里的 refresh_token 由 chat.js 存入 localStorage；
 * 其它页面无需改 fetch 调用：这里统一把 Authorization 换成最新 access token。 */
(function () {
  "use strict";

  const ACCESS_KEY = "fridgechef_token";
  const REFRESH_KEY = "fridgechef_refresh_token";
  const originalFetch = window.fetch.bind(window);
  let refreshPromise = null;

  function getAccess() {
    try { return localStorage.getItem(ACCESS_KEY) || ""; } catch (_error) { return ""; }
  }
  function getRefresh() {
    try { return localStorage.getItem(REFRESH_KEY) || ""; } catch (_error) { return ""; }
  }
  function saveTokens(data) {
    if (!data || !data.access_token) return false;
    try {
      localStorage.setItem(ACCESS_KEY, data.access_token);
      if (data.refresh_token) localStorage.setItem(REFRESH_KEY, data.refresh_token);
    } catch (_error) { /* 存储不可用时只影响刷新令牌的持久化 */ }
    return true;
  }
  function clearTokens() {
    try {
      localStorage.removeItem(ACCESS_KEY);
      localStorage.removeItem(REFRESH_KEY);
    } catch (_error) { /* ignore */ }
  }

  async function doRefresh() {
    const refreshToken = getRefresh();
    if (!refreshToken) return "";
    try {
      const response = await originalFetch("/api/auth/refresh", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: refreshToken }),
      });
      if (!response.ok) {
        clearTokens();
        return "";
      }
      const data = await response.json().catch(() => null);
      if (!data || !data.access_token) {
        clearTokens();
        return "";
      }
      saveTokens(data);
      return data.access_token;
    } catch (_error) {
      return "";
    }
  }

  function refreshAccessToken() {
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
    const options = init ? Object.assign({}, init) : {};
    if (options.headers) {
      const headers = new Headers(options.headers);
      if (headers.has("Authorization")) {
        const latest = getAccess();
        if (latest) headers.set("Authorization", "Bearer " + latest);
      }
      options.headers = headers;
    }
    const firstResponse = await originalFetch(input, options);
    if (firstResponse.status !== 401 || skipsRefresh(url)) return firstResponse;
    const headers = options.headers instanceof Headers
      ? options.headers
      : new Headers(options.headers || {});
    if (!headers.has("Authorization")) return firstResponse;
    const newAccess = await refreshAccessToken();
    if (!newAccess) return firstResponse;
    headers.set("Authorization", "Bearer " + newAccess);
    return originalFetch(input, Object.assign({}, options, { headers: headers }));
  };

  window.fridgechefAuth = {
    save: saveTokens,
    clear: clearTokens,
    refresh: refreshAccessToken,
    getAccess: getAccess,
    getRefresh: getRefresh,
  };
})();
