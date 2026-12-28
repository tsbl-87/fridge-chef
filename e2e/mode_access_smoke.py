# -*- coding: utf-8 -*-
"""模式访问 UI 冒烟：普通不能看健身档案/医疗病例，只能在对应对话中查看。"""

from __future__ import annotations

import time

from playwright.sync_api import sync_playwright

from _support import BASE
from _support import wait_for_function


def _switch(page, direction: str) -> None:
    page.click(f".mode-tab[data-direction='{direction}']")
    wait_for_function(
        page,
        f"document.querySelector(\".mode-tab[data-direction='{direction}']\").getAttribute('aria-pressed') === 'true'",
    )


def main() -> None:
    username = "modeui" + str(int(time.time() * 1000))[-8:]
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(BASE + "/ui", wait_until="networkidle")
        page.wait_for_selector("#authPanel:not([hidden])")
        page.click("#registerTab")
        page.fill("#username", username)
        page.fill("#password", "secret123")
        page.click("#authSubmit")
        page.wait_for_selector("#chatPanel:not([hidden])")
        page.wait_for_selector("#appSidebar a.side-item[href='/ui/fitness']")

        medical_link = "#appSidebar a.side-item[href='/ui/health-rules']"
        assert page.locator(medical_link).is_hidden()
        print("PASS: 普通模式不显示病例录入入口")

        page.goto(BASE + "/ui/fitness?tab=profile", wait_until="networkidle")
        assert "/ui/fitness" in page.url and "tab=today" in page.url
        assert page.locator("#tab-profile").is_hidden()
        assert page.locator("#panel-profile").is_hidden()
        assert page.locator("#modeAccessNotice").is_visible()
        print("PASS: 普通模式直接访问健身档案会回到今天练什么，并显示限制提示")

        blocked = page.goto(BASE + "/ui/health-rules", wait_until="domcontentloaded")
        assert blocked is not None and blocked.status == 403
        assert "当前对话不能查看医疗病例" in page.locator("body").inner_text()
        print("PASS: 普通模式直接访问医疗病例页返回 403")

        page.goto(BASE + "/ui", wait_until="networkidle")
        _switch(page, "fitness")
        page.goto(BASE + "/ui/fitness?tab=profile", wait_until="networkidle")
        page.wait_for_selector("#profilePage:not([hidden])")
        assert page.locator("#tab-profile").is_visible()
        assert page.locator("#profileForm").is_visible()
        assert page.locator("#defaultProfileNote").count() == 0
        print("PASS: 健身对话中可以查看健身档案")

        page.goto(BASE + "/ui", wait_until="networkidle")
        assert page.locator(medical_link).is_hidden()
        _switch(page, "medical")
        page.wait_for_selector(medical_link, state="visible")
        page.click(medical_link)
        page.wait_for_selector("#rulesPage:not([hidden])")
        assert page.locator(".sdd-intro .section-kicker").inner_text().strip() == "病例录入"
        blocked_profile = page.goto(BASE + "/ui/fitness?tab=profile", wait_until="networkidle")
        assert blocked_profile is not None
        assert "/ui/fitness" in page.url and "tab=today" in page.url
        assert page.locator("#tab-profile").is_hidden()
        print("PASS: 医疗健康对话中可以查看医疗病例，健身档案入口仍被限制")

        page.goto(BASE + "/ui", wait_until="networkidle")
        _switch(page, "healthy")
        page.wait_for_selector(medical_link, state="hidden")
        assert page.locator(medical_link).is_hidden()
        assert errors == [], errors
        browser.close()
    print("MODE ACCESS UI SMOKE PASSED")


if __name__ == "__main__":
    main()
