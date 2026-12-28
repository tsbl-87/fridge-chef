# -*- coding: utf-8 -*-
"""Theme consistency check after unifying all non-home pages on the white/green palette."""

import json
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

from _support import BASE
from _support import SHOTS


def api(method, path, body=None, token=None):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def main():
    username = "theme" + str(int(time.time() * 1000))[-8:]
    token = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})["access_token"]
    api("POST", "/api/profile/direction", {"direction": "fitness"}, token)
    # Set a profile so the overview and profile pages have data worth looking at.
    api("PUT", "/api/profile", {
        "sex": "male", "age": 25, "height_cm": 175, "weight_kg": 70,
        "activity_level": "moderate", "goal": "gain_muscle", "fitness_goals": ["gain_muscle"],
    }, token)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 1000})
        page.add_init_script("localStorage.setItem('fridgechef_token', %r);" % token)
        for path in ("/ui/recipe/1", "/ui/progress", "/ui/profile", "/ui/favorites", "/ui/my-recipes", "/ui/recipes/new", "/ui/settings"):
            response = page.goto(BASE + path, wait_until="networkidle")
            assert response and response.status == 200, path
            page.wait_for_timeout(250)
            values = page.evaluate("""() => {
              const cs = getComputedStyle(document.documentElement);
              const body = getComputedStyle(document.body);
              const header = document.querySelector('.site-header');
              const primary = Array.from(document.querySelectorAll('.primary-button')).find(el => el.offsetParent !== null);
              return {
                paper: cs.getPropertyValue('--paper').trim(),
                green: cs.getPropertyValue('--green').trim(),
                bodyBg: body.backgroundColor,
                headerBg: header ? getComputedStyle(header).backgroundColor : null,
                primaryBg: primary ? getComputedStyle(primary).backgroundColor : null,
              };
            }""")
            assert values["paper"] == "#ffffff", (path, values)
            assert values["green"] == "#1d6b43", (path, values)
            assert values["bodyBg"] == "rgb(255, 255, 255)", (path, values)
            if values["headerBg"]:
                assert values["headerBg"] == "rgb(255, 255, 255)", (path, values)
            if values["primaryBg"]:
                assert values["primaryBg"] == "rgb(29, 107, 67)", (path, values)
            print("PASS", path, values)
        # 375px check on the main affected pages.
        page.set_viewport_size({"width": 375, "height": 850})
        for path in ("/ui/recipe/1", "/ui/progress", "/ui/profile", "/ui/favorites", "/ui/my-recipes", "/ui/recipes/new", "/ui/settings"):
            page.goto(BASE + path, wait_until="networkidle")
            page.wait_for_timeout(200)
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), path
        print("PASS: 375px no horizontal overflow on all seven themed pages")
        page.set_viewport_size({"width": 1280, "height": 1000})
        page.goto(BASE + "/ui/recipe/1", wait_until="networkidle")
        page.wait_for_selector("#recipeContent:not([hidden])")
        page.screenshot(path=str(SHOTS / "theme-recipe-page.png"), full_page=True)
        print("saved", SHOTS / "theme-recipe-page.png")
        browser.close()


if __name__ == "__main__":
    main()
