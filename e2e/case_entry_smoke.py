# -*- coding: utf-8 -*-
"""Case-entry page: renamed 病例录入, saves chronic conditions + medical notes, persists on reload."""

from __future__ import annotations

import time

from playwright.sync_api import sync_playwright

from _support import BASE
from _support import SHOTS
from _support import wait_for_function


def main() -> None:
    username = "caseui" + str(int(time.time() * 1000))[-8:]
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 920})
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(BASE + "/ui", wait_until="networkidle")
        page.wait_for_selector("#authPanel:not([hidden])")
        page.click("#registerTab")
        page.fill("#username", username)
        page.fill("#password", "secret123")
        page.click("#authSubmit")
        page.wait_for_selector("#chatPanel:not([hidden])")
        page.wait_for_selector(
            "#appSidebar a.side-item[href='/ui/health-rules']", state="attached"
        )
        link = page.locator("#appSidebar a.side-item[href='/ui/health-rules']")
        assert link.inner_text().strip() == "病例录入", link.inner_text()
        assert page.locator("#appSidebar a.side-item", has_text="慢病规则").count() == 0
        assert link.is_hidden(), "普通模式下病例录入入口应隐藏"
        print("PASS: sidebar label is 病例录入 (no old 慢病规则 label)")

        page.click(".mode-tab[data-direction='medical']")
        wait_for_function(page, "document.querySelector(\".mode-tab[data-direction='medical']\").getAttribute('aria-pressed') === 'true'")
        page.wait_for_selector("#appSidebar a.side-item[href='/ui/health-rules']", state="visible", timeout=10000)
        page.click("#appSidebar a.side-item[href='/ui/health-rules']")
        page.wait_for_selector("#rulesPage:not([hidden])")
        assert page.locator(".sdd-intro .section-kicker").inner_text().strip() == "病例录入"
        assert "病例" in page.locator("h1").inner_text()
        assert page.locator("#casePhoto").is_visible()
        assert page.locator("#caseManualFields").is_hidden()
        page.locator("#showManualCaseBtn").click()
        assert page.locator("#caseNotes").is_visible()
        assert page.locator("#chronicOptions input[type=checkbox]").count() == 4
        print("PASS: case-entry page and explanation field render")

        page.locator("#chronicOptions input[value='hypertension']").check()
        page.fill("#caseNotes", "医嘱：少盐，按时复诊")
        page.click("#saveTagsBtn")
        wait_for_function(page, "document.getElementById('tagsStatus').innerText.includes('病例已保存')")
        wait_for_function(page, "document.getElementById('limitsList').innerText.includes('2000')")
        assert page.locator("#caseNotes").input_value() == "医嘱：少盐，按时复诊"
        assert page.locator("#chronicOptions input[value='hypertension']").is_checked()
        print("PASS: case notes + chronic condition saved and alerts refreshed")

        page.screenshot(path=str(SHOTS / "case-entry.png"))
        page.reload(wait_until="networkidle")
        page.wait_for_selector("#rulesPage:not([hidden])")
        assert page.locator("#caseNotes").input_value() == "医嘱：少盐，按时复诊"
        assert page.locator("#chronicOptions input[value='hypertension']").is_checked()
        assert "2000" in page.locator("#limitsList").inner_text()
        print("PASS: case entry persists after reload")

        # The shared desktop sidebar on other pages uses the same label and link.
        page.goto(BASE + "/ui/progress", wait_until="networkidle")
        shared = page.locator("#sharedAppNav a.app-nav-link[href='/ui/health-rules']")
        assert shared.inner_text().strip() == "病例录入"
        assert page.locator("#sharedAppNav a.app-nav-link", has_text="慢病规则").count() == 0
        assert page.locator("#appMobileNav a[href='/ui/health-rules']").inner_text().strip() == "病例录入"
        print("PASS: shared desktop and mobile nav use the new label")

        assert errors == [], errors
        browser.close()
    print("ALL CASE ENTRY CHECKS PASSED")


if __name__ == "__main__":
    main()
