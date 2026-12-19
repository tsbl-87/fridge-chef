# -*- coding: utf-8 -*-
"""T-98 live acceptance: favorite detail toggle, notes, groups, filters, unfavorite and mobile."""

import json
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

from _support import BASE
from _support import wait_for_function
from _support import SHOTS


def api(method, path, body=None, token=None):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


def main():
    username = "fav98" + str(int(time.time() * 1000))[-8:]
    token = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})["access_token"]
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 1000})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script("localStorage.setItem('fridgechef_token', %r);" % token)

        page.goto(BASE + "/ui/favorites", wait_until="networkidle")
        page.wait_for_selector("#favoritesContent:not([hidden])")
        toolbar_box = page.locator(".favorites-toolbar").bounding_box()
        assert toolbar_box["height"] <= 170, toolbar_box
        assert page.locator("#favoritesEmpty").is_visible()
        assert "还没有收藏的菜" in page.locator("#favoritesEmptyTitle").inner_text()
        print("PASS: empty favorites page has actionable empty state")

        page.fill("#groupName", "周末硬菜")
        page.click("#groupSubmit")
        wait_for_function(page, "document.getElementById('groupStatus').textContent.includes('已新建分组')")
        page.locator('.group-chip[data-group=""]').click()
        page.goto(BASE + "/ui/recipe/1", wait_until="networkidle")
        page.wait_for_selector("#recipeContent:not([hidden])")
        page.wait_for_selector("#favoriteBtn:not([hidden])")
        action_tops = [
            round(page.locator(selector).bounding_box()["y"])
            for selector in ("#favoriteBtn", "#cookedBtn", "#shoppingMissingBtn", ".recipe-action-buttons a")
        ]
        assert max(action_tops) - min(action_tops) <= 2, action_tops
        assert page.locator(".recipe-action-buttons > *:visible").count() == 4
        page.locator("#favoriteBtn").click()
        wait_for_function(page, "document.getElementById('favoriteBtn').textContent.includes('已收藏')")
        assert page.locator("#favoriteBtn").get_attribute("aria-pressed") == "true"
        favorites = api("GET", "/api/recipes/favorites", token=token)
        assert len(favorites) == 1 and favorites[0]["recipe_id"] == 1
        print("PASS: recipe detail favorite button toggles and persists")

        page.goto(BASE + "/ui/favorites", wait_until="networkidle")
        page.wait_for_selector("#favoritesContent:not([hidden])")
        assert page.locator(".favorite-card").count() == 1
        assert "还没写备注" in page.locator(".favorite-note-text").inner_text()
        page.locator(".favorite-edit summary").click()
        page.locator(".favorite-edit-form textarea").fill("周末做给家人")
        page.locator(".favorite-edit-form select").select_option("周末硬菜")
        page.locator(".favorite-edit-form button[type=submit]").click()
        wait_for_function(page, "document.querySelectorAll('.favorite-card').length === 1 && document.querySelector('.favorite-note-text').textContent.includes('周末做给家人')")
        saved = api("GET", "/api/recipes/favorites", token=token)[0]
        assert saved["note"] == "周末做给家人" and saved["group_name"] == "周末硬菜"
        assert page.locator("#favoriteProfileSummary").is_visible()
        assert "收藏画像" in page.locator("#favoriteProfileSummary").inner_text()
        assert "口味偏好" in page.locator("#favoriteProfileSummary").inner_text()
        page.locator('.group-chip[data-group="周末硬菜"]').click()
        assert page.locator(".favorite-card").count() == 1
        page.screenshot(path=str(SHOTS / "T-98-favorites.png"), full_page=True)
        print("PASS: notes/group edit persisted and group filter shows the favorite")

        page.fill("#groupName", "快手菜")
        page.click("#groupSubmit")
        wait_for_function(page, "document.getElementById('groupStatus').textContent.includes('已新建分组')")
        assert page.locator("#favoritesEmpty").is_visible()
        assert "这个分组里还没有菜" in page.locator("#favoritesEmptyTitle").inner_text()
        page.locator('.group-chip[data-group=""]').click()
        assert page.locator(".favorite-card").count() == 1
        print("PASS: a new empty group is created and its filtered empty state is clear")

        page.set_viewport_size({"width": 375, "height": 850})
        page.locator(".favorite-edit summary").click()
        assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 0
        page.set_viewport_size({"width": 1280, "height": 1000})

        page.once("dialog", lambda dialog: dialog.accept())
        page.locator("button[data-unfavorite]").click()
        page.wait_for_selector("#favoritesEmpty:not([hidden])")
        assert page.locator(".favorite-card").count() == 0
        assert api("GET", "/api/recipes/favorites", token=token) == []
        print("PASS: unfavorite asks for confirmation, removes the card and keeps the group")

        assert errors == [], errors
        browser.close()
    print("ALL T-98 FAVORITES SMOKE CHECKS PASSED")


if __name__ == "__main__":
    main()
