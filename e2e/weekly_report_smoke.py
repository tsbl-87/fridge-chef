# -*- coding: utf-8 -*-
"""T-156 周报页 E2E：有数据时显示 7 天汇总/表格/建议，空数据提示记录不足。"""

from __future__ import annotations

import json
import time
import urllib.request
from datetime import datetime, timedelta

from playwright.sync_api import sync_playwright

from _support import BASE


def api(method, path, body=None, token=None):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


def register(prefix: str):
    username = prefix + str(int(time.time() * 1000))[-8:]
    return api("POST", "/api/auth/register", {"username": username, "password": "secret123"})["access_token"]


def main() -> None:
    token = register("rpt")
    now = datetime.now().astimezone()
    for offset in range(4):
        eaten_at = (now - timedelta(days=offset)).isoformat()
        api(
            "POST",
            "/api/fitness/meals",
            {
                "dish_name": "周报测试菜",
                "meal_type": "lunch",
                "servings": 1,
                "eaten_at": eaten_at,
                "calories_kcal": 500,
                "protein_g": 25,
            },
            token,
        )

    for days, weight in ((3, 70.0), (0, 69.4)):
        api(
            "POST",
            "/api/fitness/weight",
            {"weight_kg": weight, "recorded_at": (now - timedelta(days=days)).isoformat()},
            token,
        )

    empty_token = register("rpt0")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 1000})
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.add_init_script("localStorage.setItem('fridgechef_token', %r);" % token)
        page.goto(BASE + "/ui/report", wait_until="networkidle")
        page.wait_for_selector("#reportPage:not([hidden])")
        assert "周报" in page.title()
        assert "4 / 7 天" in page.locator("#reportDays").inner_text()
        assert "500" in page.locator("#reportCalories").inner_text()
        assert "25" in page.locator("#reportProtein").inner_text()
        assert "周报测试菜" in page.locator("#reportTopDish").inner_text()
        assert page.locator("#reportDailyRows tr").count() == 7
        assert page.locator("#reportSuggestions li").count() >= 1
        assert page.locator("#reportInsufficient").is_hidden()
        assert "↓ 0.6 kg" in page.locator("#reportWeightChange").inner_text()
        assert page.locator("#reportWeightChartWrap").is_visible()
        assert page.locator("#reportWeightLine").get_attribute("points").strip() != ""
        assert page.locator("#reportWeightPoints circle").count() == 2
        desc = page.locator("#reportWeightChartDesc").text_content() or ""
        assert "70.0" in desc and "69.4" in desc, desc
        assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
        assert not errors, errors
        print("PASS weekly report data page")

        context2 = browser.new_context(viewport={"width": 375, "height": 812})
        page2 = context2.new_page()
        page2.add_init_script("localStorage.setItem('fridgechef_token', %r);" % empty_token)
        page2.goto(BASE + "/ui/report", wait_until="networkidle")
        page2.wait_for_selector("#reportPage:not([hidden])")
        assert page2.locator("#reportInsufficient").is_visible()
        assert "记录还不够" in page2.locator("#reportInsufficient").inner_text()
        assert "0 / 7 天" in page2.locator("#reportDays").inner_text()
        assert not page2.evaluate("document.documentElement.scrollWidth > window.innerWidth")
        print("PASS weekly report low-data notice and 375px")
        browser.close()


if __name__ == "__main__":
    main()
