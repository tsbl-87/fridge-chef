// T-153: Node 内置测试（node --test tests/js/auth-session.test.mjs）
// 用 vm + 最小 window/document/localStorage 桩，验证 Cookie CSRF 头、Bearer 迁移与 401 单飞刷新。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const SCRIPT = fs.readFileSync(path.join(ROOT, "app/static/auth-session.js"), "utf8");

function harness({ cookie = "", storage = {}, respond }) {
  const calls = [];
  const store = new Map(Object.entries(storage));
  const localStorage = {
    getItem: (key) => (store.has(key) ? store.get(key) : null),
    setItem: (key, value) => store.set(key, String(value)),
    removeItem: (key) => store.delete(key),
  };
  const document = { cookie };
  const context = {
    window: {},
    document,
    localStorage,
    Headers,
    URL,
    console,
    setTimeout,
    clearTimeout,
  };
  context.window.fetch = async (input, init = {}) => {
    const url = typeof input === "string" ? input : input.url;
    calls.push({ url, init, headers: new Headers(init.headers || {}) });
    return respond(url, init, calls.length);
  };
  vm.runInContext(SCRIPT, vm.createContext(context), { filename: path.join(ROOT, "app/static/auth-session.js") });
  return { window: context.window, document, store, calls };
}

test("prepare adds CSRF from readable cookie and legacy Bearer; credentials same-origin", async () => {
  const h = harness({
    cookie: "fridgechef_csrf=csrf123; other=1",
    storage: { fridgechef_token: "legacy-access" },
    respond: () => ({ status: 200, ok: true }),
  });
  const response = await h.window.fetch("/api/pantry/items", {
    headers: { "X-CSRF-Token": "wrong" },
  });
  assert.equal(response.status, 200);
  assert.equal(h.calls.length, 1);
  assert.equal(h.calls[0].init.credentials, "same-origin");
  assert.equal(h.calls[0].headers.get("X-CSRF-Token"), "csrf123");
  assert.equal(h.calls[0].headers.get("Authorization"), "Bearer legacy-access");
  assert.equal(h.window.fridgechefAuth.readCookie("fridgechef_csrf"), "csrf123");
});

test("401 on normal API refreshes once, retries once and clears legacy keys", async () => {
  const h = harness({
    cookie: "fridgechef_csrf=csrf123",
    storage: {
      fridgechef_token: "legacy-access",
      fridgechef_refresh_token: "legacy-refresh",
    },
    respond: (url, init, count) => {
      if (url === "/api/auth/refresh") {
        return {
          status: 200,
          ok: true,
          json: async () => ({ access_token: "fresh-sandbox-access" }),
        };
      }
      return { status: count === 1 ? 401 : 200, ok: count !== 1 };
    },
  });
  const response = await h.window.fetch("/api/recipes");
  assert.equal(response.status, 200);
  assert.deepEqual(
    h.calls.map((call) => call.url),
    ["/api/recipes", "/api/auth/refresh", "/api/recipes"]
  );
  const refresh = h.calls[1];
  assert.equal(refresh.init.method, "POST");
  assert.equal(refresh.headers.get("Content-Type"), "application/json");
  assert.deepEqual(JSON.parse(refresh.init.body), { refresh_token: "legacy-refresh" });
  assert.equal(refresh.init.credentials, "same-origin");
  // 刷新成功后 legacy token 被清掉，重试不再带 Authorization
  assert.equal(h.store.has("fridgechef_token"), false);
  assert.equal(h.store.has("fridgechef_refresh_token"), false);
  assert.equal(h.calls[2].headers.get("Authorization"), null);
  assert.equal(h.calls[2].headers.get("X-CSRF-Token"), "csrf123");
  assert.equal(h.store.get("fridgechef_sandbox_access"), "fresh-sandbox-access");
  assert.equal(h.calls[2].headers.get("X-Access-Token"), "fresh-sandbox-access");
});

test("401 from auth endpoints never triggers refresh", async () => {
  const h = harness({
    cookie: "fridgechef_csrf=csrf123",
    respond: () => ({ status: 401, ok: false }),
  });
  const response = await h.window.fetch("/api/auth/login", { method: "POST" });
  assert.equal(response.status, 401);
  assert.deepEqual(h.calls.map((call) => call.url), ["/api/auth/login"]);
});

test("failed refresh returns the first 401 without retry", async () => {
  const h = harness({
    cookie: "",
    storage: { fridgechef_refresh_token: "legacy-refresh" },
    respond: (url, _init, count) =>
      url === "/api/auth/refresh"
        ? { status: 401, ok: false }
        : { status: count === 1 ? 401 : 200, ok: false },
  });
  const response = await h.window.fetch("/api/profile");
  assert.equal(response.status, 401);
  assert.deepEqual(
    h.calls.map((call) => call.url),
    ["/api/profile", "/api/auth/refresh"]
  );
  assert.equal(h.store.has("fridgechef_refresh_token"), false);
});

test("readCookie decodes URI components", () => {
  const h = harness({ cookie: "fridgechef_csrf=a%20b", respond: () => ({ status: 200, ok: true }) });
  assert.equal(h.window.fridgechefAuth.readCookie("fridgechef_csrf"), "a b");
  assert.equal(h.window.fridgechefAuth.readCookie("not_there"), "");
});

test("refresh network error returns the first 401 without retry", async () => {
  let profileCalls = 0;
  const h = harness({
    cookie: "",
    storage: { fridgechef_refresh_token: "legacy-refresh" },
    respond: (url) => {
      if (url === "/api/auth/refresh") throw new Error("offline");
      profileCalls += 1;
      return { status: 401, ok: false };
    },
  });
  const response = await h.window.fetch("/api/profile");
  assert.equal(response.status, 401);
  assert.equal(profileCalls, 1);
  assert.deepEqual(h.calls.map((call) => call.url), ["/api/profile", "/api/auth/refresh"]);
});
