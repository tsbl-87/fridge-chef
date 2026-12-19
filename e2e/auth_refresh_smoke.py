# -*- coding: utf-8 -*-
"""P1-2 E2E：access 过期时浏览器自动刷新并重试；旧 refresh 复用被拒绝；登出撤销刷新链。"""

import json
import time
import urllib.error
import urllib.request

from playwright.sync_api import sync_playwright

from _support import BASE


def _api(method, path, body=None, token=None):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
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


def main():
    username = "refresh" + str(int(time.time() * 1000))[-8:]
    status, registered = _api(
        "POST", "/api/auth/register", {"username": username, "password": "secret123"}
    )
    assert status == 201, registered
    original_refresh = registered["refresh_token"]
    assert original_refresh

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)

        # 1) 失效 access + 有效 refresh：页面加载 → 401 → 自动刷新 → 重试成功。
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.add_init_script(
            "localStorage.setItem('fridgechef_token', 'expired-access-token');"
            "localStorage.setItem('fridgechef_refresh_token', %r);" % original_refresh
        )
        page.goto(BASE + "/ui/progress", wait_until="networkidle")
        page.wait_for_selector("#progressPage:not([hidden])", timeout=15000)
        tokens = page.evaluate(
            "() => ({access: localStorage.getItem('fridgechef_token'),"
            " refresh: localStorage.getItem('fridgechef_refresh_token')})"
        )
        assert tokens["access"] and tokens["access"] != "expired-access-token"
        assert tokens["refresh"] and tokens["refresh"] != original_refresh
        rotated_refresh = tokens["refresh"]
        print("PASS: expired access auto-refreshed and progress page loaded")

        # 2) 旧 refresh 再次出现（已被轮换）：复用检测 → 401 → 清空本地 token，页面提示登录过期。
        page.goto(BASE + "/ui/progress", wait_until="networkidle")
        page.wait_for_selector("#progressError:not([hidden])", timeout=15000)
        error_text = page.locator("#progressErrorText").inner_text()
        assert "登录已过期" in error_text, error_text
        assert page.evaluate("localStorage.getItem('fridgechef_token')") is None
        assert page.evaluate("localStorage.getItem('fridgechef_refresh_token')") is None
        stale = _api("POST", "/api/auth/refresh", {"refresh_token": rotated_refresh})
        assert stale[0] == 401, stale
        print("PASS: reused refresh token rejected, rotated family revoked and local tokens cleared")
        page.close()

        # 3) 聊天页登录保存 refresh；过期后 reload 自动刷新；登出撤销刷新链。
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(BASE + "/ui", wait_until="networkidle")
        page.fill("#username", username)
        page.fill("#password", "secret123")
        page.click("#authSubmit")
        page.wait_for_selector("#chatPanel:not([hidden])", timeout=15000)
        saved_refresh = page.evaluate("localStorage.getItem('fridgechef_refresh_token')")
        assert saved_refresh, "login did not persist refresh token"
        print("PASS: login response refresh token saved")

        page.evaluate("localStorage.setItem('fridgechef_token', 'expired-access-token')")
        page.reload(wait_until="networkidle")
        page.wait_for_selector("#chatPanel:not([hidden])", timeout=15000)
        after_reload = page.evaluate(
            "() => ({access: localStorage.getItem('fridgechef_token'),"
            " refresh: localStorage.getItem('fridgechef_refresh_token')})"
        )
        assert after_reload["access"] and after_reload["access"] != "expired-access-token"
        assert after_reload["refresh"] and after_reload["refresh"] != saved_refresh
        print("PASS: chat page auto-refreshed on reload")

        page.click("#logoutBtn")
        page.wait_for_selector("#authPanel:not([hidden])", timeout=10000)
        assert page.evaluate("localStorage.getItem('fridgechef_token')") is None
        assert page.evaluate("localStorage.getItem('fridgechef_refresh_token')") is None
        revoked = _api("POST", "/api/auth/refresh", {"refresh_token": after_reload["refresh"]})
        assert revoked[0] == 401, revoked
        print("PASS: logout cleared tokens and revoked the refresh family")

        browser.close()


if __name__ == "__main__":
    main()
