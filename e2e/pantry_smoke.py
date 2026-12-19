# -*- coding: utf-8 -*-
"""T-161 我的冰箱页 E2E：空态 → 手动加食材 → 改数量/到期日 → 删除。"""

from __future__ import annotations

import json
import time
import urllib.request
from datetime import date, timedelta

from playwright.sync_api import sync_playwright

from _support import BASE
from _support import wait_for_function


def api(method, path, body=None, token=None):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    with urllib.request.urlopen(request, timeout=20) as response:
        text = response.read().decode("utf-8")
        return json.loads(text) if text else None


def main() -> None:
    username = "pantry" + str(int(time.time() * 1000))[-8:]
    token = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})["access_token"]
    expires = (date.today() + timedelta(days=30)).isoformat()
    changed = (date.today() + timedelta(days=3)).isoformat()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 1000})
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.add_init_script("localStorage.setItem('fridgechef_token', %r);" % token)
        page.goto(BASE + "/ui/pantry", wait_until="networkidle")
        page.wait_for_selector("#pantryPage:not([hidden])")
        assert page.locator("#pantryEmpty").is_visible()
        assert "共 0 件" in page.locator("#pantryCount").inner_text()
        assert page.locator("#pantryName").get_attribute("required") is not None

        page.fill("#pantryName", "番茄")
        page.fill("#pantryQuantity", "2")
        page.fill("#pantryUnit", "个")
        page.fill("#pantryExpires", expires)
        with page.expect_response(lambda r: r.url.endswith("/api/pantry/items") and r.request.method == "POST") as info:
            page.click("#pantrySubmit")
        assert info.value.status == 201, info.value.text()
        page.wait_for_selector("#pantryList li.pantry-item")
        assert "番茄" in page.locator("#pantryList").inner_text()
        assert "共 1 件" in page.locator("#pantryCount").inner_text()
        item = api("GET", "/api/pantry/items", token=token)[0]
        assert item["name"] == "番茄" and item["quantity"] == 2 and item["unit"] == "个"
        assert item["expires_at"] == expires
        row = page.locator(f'#pantryList li[data-id="{item["id"]}"]')
        assert "到期" in row.inner_text()

        page.fill(f"#pantry-qty-{item['id']}", "3.5")
        page.fill(f"#pantry-unit-{item['id']}", "盒")
        page.fill(f"#pantry-expires-{item['id']}", changed)
        with page.expect_response(
            lambda r: r.url.endswith(f'/api/pantry/items/{item["id"]}') and r.request.method == "PATCH"
        ) as info2:
            row.locator('[data-action="save"]').click()
        assert info2.value.status == 200, info2.value.text()
        wait_for_function(page, "document.getElementById('pantryStatus').textContent.includes('已保存')")
        changed_item = api("GET", "/api/pantry/items", token=token)[0]
        assert changed_item["quantity"] == 3.5 and changed_item["unit"] == "盒"
        assert changed_item["expires_at"] == changed

        page.once("dialog", lambda dialog: dialog.accept())
        with page.expect_response(
            lambda r: r.url.endswith(f'/api/pantry/items/{item["id"]}') and r.request.method == "DELETE"
        ) as info3:
            page.locator(f'#pantryList li[data-id="{item["id"]}"] [data-action="delete"]').click()
        assert info3.value.status == 204
        page.wait_for_selector("#pantryEmpty:not([hidden])")
        assert api("GET", "/api/pantry/items", token=token) == []
        assert "共 0 件" in page.locator("#pantryCount").inner_text()
        assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
        assert not errors, errors
        print("PASS pantry add -> edit quantity/unit/expiry -> delete")
        browser.close()


if __name__ == "__main__":
    main()
