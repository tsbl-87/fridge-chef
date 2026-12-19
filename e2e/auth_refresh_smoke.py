# -*- coding: utf-8 -*-
"""T-120 E2E：HttpOnly Cookie 会话、CSRF、过期自动刷新、旧 refresh 复用与登出清 Cookie。"""

import json
import time
import urllib.error
import urllib.request

from playwright.sync_api import sync_playwright

from _support import BASE


def _api(method, path, body=None):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        BASE + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read().decode("utf-8")
            return response.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = {"detail": raw}
        return exc.code, payload


def _cookie_map(context):
    return {cookie["name"]: cookie for cookie in context.cookies(BASE)}


def main():
    username = "cookie" + str(int(time.time() * 1000))[-8:]
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        page.goto(BASE + "/ui", wait_until="networkidle")
        page.fill("#username", username)
        page.fill("#password", "secret123")
        page.click("#registerTab")
        page.click("#authSubmit")
        page.wait_for_selector("#chatPanel:not([hidden])", timeout=15000)

        cookies = _cookie_map(context)
        assert cookies["fridgechef_access"]["httpOnly"] is True
        assert cookies["fridgechef_refresh"]["httpOnly"] is True
        assert cookies["fridgechef_csrf"]["httpOnly"] is False
        assert page.evaluate("localStorage.getItem('fridgechef_token')") is None
        assert page.evaluate("localStorage.getItem('fridgechef_refresh_token')") is None
        original_refresh = cookies["fridgechef_refresh"]["value"]
        print("PASS: register sets HttpOnly cookies and stores no token in localStorage")

        # 1) 换掉 access Cookie 为坏值 → 401 → auth-session.js 用 CSRF 头刷新 → 重试成功。
        context.add_cookies(
            [{"name": "fridgechef_access", "value": "expired-access", "url": BASE}]
        )
        page.reload(wait_until="networkidle")
        page.wait_for_selector("#chatPanel:not([hidden])", timeout=15000)
        after = _cookie_map(context)
        assert after["fridgechef_access"]["value"] != "expired-access"
        assert after["fridgechef_refresh"]["value"] != original_refresh
        print("PASS: expired access cookie auto-refreshed with CSRF and request retried")

        # 2) Cookie 鉴权的写请求：没带 X-CSRF-Token → 403；带上可读 CSRF Cookie 的值 → 201。
        csrf = after["fridgechef_csrf"]["value"]
        without = context.request.post(BASE + "/api/pantry/items", data={"name": "鸡蛋"})
        assert without.status == 403, without.status
        accepted = context.request.post(
            BASE + "/api/pantry/items",
            data={"name": "鸡蛋"},
            headers={"X-CSRF-Token": csrf},
        )
        assert accepted.status == 201, accepted.status
        print("PASS: cookie POST requires X-CSRF-Token (403 without, 201 with)")

        # 3) 旧的已轮换 refresh 再用 → 复用检测 401，并让该用户现有 access 全部失效。
        status, body = _api("POST", "/api/auth/refresh", {"refresh_token": original_refresh})
        assert status == 401, (status, body)
        page.reload(wait_until="networkidle")
        page.wait_for_selector("#authPanel:not([hidden])", timeout=15000)
        print("PASS: reused refresh rejected; browser session invalidated on next load")

        # 4) 重新登录 → 登出 → 三枚 Cookie 全被服务端清掉。
        page.fill("#username", username)
        page.fill("#password", "secret123")
        page.click("#authSubmit")
        page.wait_for_selector("#chatPanel:not([hidden])", timeout=15000)
        assert _cookie_map(context).get("fridgechef_access")
        # showAuth() 是同步的；必须等 /logout 响应（Set-Cookie 清三枚 Cookie）回来再查。
        with page.expect_response(
            lambda r: r.url.endswith("/api/auth/logout") and r.request.method == "POST"
        ) as logout_response:
            page.click("#logoutBtn")
        assert logout_response.value.status == 200
        page.wait_for_selector("#authPanel:not([hidden])", timeout=10000)
        remaining = _cookie_map(context)
        for name in ("fridgechef_access", "fridgechef_refresh", "fridgechef_csrf"):
            assert name not in remaining, (name, remaining.get(name))
        print("PASS: logout cleared access / refresh / csrf cookies")

        browser.close()


if __name__ == "__main__":
    main()
