# -*- coding: utf-8 -*-
"""设置中心：通用 / 个人主页 / 外观 / 隐私与数据，分类切换、改名、外观持久化与移动端。"""

import time

from playwright.sync_api import sync_playwright

from _support import BASE
from _support import SHOTS
from _support import wait_for_function


def main():
    username = "settings" + str(int(time.time() * 1000))[-8:]
    renamed = username + "x"
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        page.goto(BASE + "/ui", wait_until="networkidle")
        page.wait_for_selector("#authPanel:not([hidden])")
        page.click("#registerTab")
        page.fill("#username", username)
        page.fill("#password", "secret123")
        page.click("#authSubmit")
        page.wait_for_selector("#chatPanel:not([hidden])")

        page.goto(BASE + "/ui/settings", wait_until="networkidle")
        page.wait_for_selector("#sharedAppNav")
        wait_for_function(page, "document.getElementById('settingsUsername').textContent !== '正在读取…'")
        assert page.locator(".settings-category").all_inner_texts() == ["通用", "个人主页", "外观", "隐私与数据"]
        body_text = page.locator("body").inner_text()
        assert "套餐与积分" not in body_text and "快捷键" not in body_text
        assert page.locator("#settingsPanel-general").is_visible()
        assert page.locator("#settingsPanel-profile").is_hidden()
        assert page.locator("#settingsUsername").inner_text() == username
        for removed in ("#currentMode", "#modeHeading", "#runtimeHeading", "#settingsProfileMode"):
            assert page.locator(removed).count() == 0, removed
        assert "当前模式" not in body_text and "运行模式" not in body_text
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        page.screenshot(path=str(SHOTS / "settings-center-general.png"), full_page=True)
        print("PASS: settings has 通用/个人主页/外观/隐私与数据, no 套餐与积分/快捷键; general is default")

        page.click("#settingsTab-profile")
        wait_for_function(page, "location.hash === '#profile'")
        assert page.locator("#settingsPanel-profile").is_visible()
        assert page.locator("#settingsPanel-general").is_hidden()
        assert page.locator("#settingsTab-profile").get_attribute("aria-selected") == "true"
        page.fill("#settingsUsernameInput", renamed)
        page.click("#saveUsernameBtn")
        wait_for_function(page, "document.getElementById('profileAccountStatus').textContent.includes('用户名已更新')")
        assert page.locator("#settingsUsername").inner_text() == renamed
        assert page.locator("#settingsAvatar").inner_text() == renamed[:1].upper()
        assert page.evaluate("fetch('/api/auth/me').then((response) => response.json()).then((data) => data.username)") == renamed
        page.screenshot(path=str(SHOTS / "settings-center-profile.png"), full_page=True)
        print("PASS: 个人主页 shows account/profile summary and saves renaming via PATCH /api/auth/me")

        page.click("#settingsTab-appearance")
        wait_for_function(page, "location.hash === '#appearance'")
        page.check("#fontScaleLarge")
        page.check("#reduceMotionToggle")
        wait_for_function(
            page,
            "document.documentElement.dataset.fontScale === 'large' && document.documentElement.dataset.reduceMotion === '1'",
        )
        assert page.evaluate("getComputedStyle(document.body).fontSize") == "18px"
        assert page.locator("#appearanceStatus").inner_text() == "已减少动效。"
        page.reload(wait_until="networkidle")
        page.wait_for_selector("#settingsPanel-appearance:not([hidden])")
        assert page.locator("#fontScaleLarge").is_checked()
        assert page.locator("#reduceMotionToggle").is_checked()
        assert page.evaluate("document.documentElement.dataset.fontScale === 'large'")
        page.screenshot(path=str(SHOTS / "settings-center-appearance.png"), full_page=True)

        page.goto(BASE + "/ui", wait_until="networkidle")
        page.wait_for_selector("#chatPanel:not([hidden])")
        assert page.evaluate("document.documentElement.dataset.fontScale") == "large"
        assert page.evaluate("document.documentElement.dataset.reduceMotion") == "1"
        print("PASS: 外观 font scale + reduce motion persist and apply on another page")

        page.goto(BASE + "/ui/settings#appearance", wait_until="networkidle")
        page.wait_for_selector("#settingsPanel-appearance:not([hidden])")
        page.check("#fontScaleStandard")
        page.uncheck("#reduceMotionToggle")
        wait_for_function(
            page,
            "document.documentElement.dataset.fontScale === 'standard' && document.documentElement.dataset.reduceMotion === '0'",
        )

        page.click("#settingsTab-privacy")
        wait_for_function(page, "location.hash === '#privacy'")
        assert page.locator("#settingsPanel-privacy").is_visible()
        for selector in ("#exportDataBtn", "#deleteAccountBtn", "#sensitiveConsentToggle", "#memoryEnabledToggle"):
            assert page.locator(selector).is_visible(), selector
        page.screenshot(path=str(SHOTS / "settings-center-privacy.png"), full_page=True)
        print("PASS: 隐私与数据 keeps export/delete/consent/memory controls")

        page.set_viewport_size({"width": 375, "height": 850})
        page.goto(BASE + "/ui/settings", wait_until="networkidle")
        page.wait_for_selector("#settingsPanel-general:not([hidden])")
        page.wait_for_timeout(250)
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        assert page.locator(".settings-category:visible").count() == 4
        box = page.locator(".settings-category-nav").bounding_box()
        assert box and box["width"] <= 375
        page.screenshot(path=str(SHOTS / "settings-center-mobile.png"), full_page=True)
        print("PASS: mobile settings stacks all four category tabs with no horizontal overflow")

        assert errors == [], errors
        browser.close()
    print("ALL SETTINGS CENTER CHECKS PASSED")


if __name__ == "__main__":
    main()
