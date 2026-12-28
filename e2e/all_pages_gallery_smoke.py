# -*- coding: utf-8 -*-
"""T-194：给全部 11 个登录后页面 + 登录页拍当前 1280×900 截图，并生成宫格总览。"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, UTC
from pathlib import Path

from _support import BASE
from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "screenshots" / "pages"
PAGES = [
    ("02-chat", "/ui", "聊天首页"),
    ("03-recipe", "/ui/recipe/1", "菜谱工作台"),
    ("04-profile", "/ui/fitness?tab=profile", "健身档案"),
    ("05-progress", "/ui/health?tab=today", "健康总览"),
    ("06-report", "/ui/health?tab=week", "周报"),
    ("08-shopping", "/ui/health?tab=shopping", "购物清单"),
    ("09-create-recipe", "/ui/recipes?tab=create", "制定菜谱"),
    ("10-my-recipes", "/ui/recipes?tab=mine", "我的菜谱"),
    ("11-favorites", "/ui/recipes?tab=favorites", "我的收藏"),
    ("12-settings", "/ui/settings", "设置"),
]


def api(method: str, path: str, body=None, token=None):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            text = response.read().decode("utf-8")
            return json.loads(text) if text else None
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:400]
        raise RuntimeError(f"{method} {path} -> {exc.code}: {detail}") from exc


def seed_account() -> str:
    username = "gallery" + str(int(time.time() * 1000))[-8:]
    token = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})["access_token"]
    api("POST", "/api/profile/direction", {"direction": "fitness"}, token)
    api("PUT", "/api/profile", {
        "sex": "female", "age": 28, "height_cm": 165, "weight_kg": 60,
        "activity_level": "light", "goal": "lose_fat", "fitness_goals": ["lose_fat"],
        "target_weight_kg": 56, "taste_prefs": ["清淡", "家常"],
        "allergens": ["花生"], "dietary_restrictions": ["不吃辣"],
    }, token)
    now = datetime.now(UTC)
    for name, qty, unit, days in [
        ("番茄", 2, "个", 1), ("鸡蛋", 6, "个", 5), ("菠菜", 1, "把", 2), ("鸡胸肉", 300, "g", 4),
    ]:
        api("POST", "/api/pantry/items", {
            "name": name, "quantity": qty, "unit": unit,
            "expires_at": (now.date() + timedelta(days=days)).isoformat(),
        }, token)
    api("POST", "/api/reminders", {
        "text": "今晚把番茄用掉", "remind_at": (now - timedelta(minutes=10)).isoformat(),
    }, token)
    for name, qty, unit in [("鸡胸肉", "500", "g"), ("西兰花", "1", "颗"), ("燕麦", "500", "g")]:
        api("POST", "/api/shopping/items", {"name": name, "quantity": qty, "unit": unit}, token)
    for offset, kcal, protein in [(0, 520, 28), (1, 610, 32), (2, 480, 24), (3, 550, 30)]:
        api("POST", "/api/fitness/meals", {
            "dish_name": "家常均衡餐", "meal_type": "lunch", "servings": 1,
            "eaten_at": (now - timedelta(days=offset)).isoformat(),
            "calories_kcal": kcal, "protein_g": protein,
        }, token)
    for days, weight in [(5, 60.4), (2, 59.9), (0, 59.6)]:
        api("POST", "/api/fitness/weight", {
            "weight_kg": weight, "recorded_at": (now - timedelta(days=days)).isoformat(),
        }, token)
    api("POST", "/api/recipes/1/favorite", {"favorite": True, "note": "周末做一次"}, token)
    api("POST", "/api/recipes/2/favorite", {"favorite": True}, token)
    api("POST", "/api/recipes/1/rate", {"rating": 5}, token)
    api("POST", "/api/cook-history", {"recipe_id": 1}, token)
    api("POST", "/api/recipes/custom", {
        "title": "我的番茄鸡蛋杯", "description": "早餐杯里的快手搭配",
        "ingredients": [{"name": "番茄", "amount": "1 个"}, {"name": "鸡蛋", "amount": "2 个"}],
        "steps": ["番茄切小块", "鸡蛋打散", "倒入杯中蒸熟"],
        "step_images": [], "time_minutes": 15, "difficulty": "easy", "servings": 1,
        "calories_kcal": 260, "protein_g": 16,
    }, token)
    return token


def contact_sheet(paths: list[tuple[Path, str]], target: Path) -> None:
    cols, thumb_w, thumb_h, cap, margin, gap = 3, 400, 281, 36, 18, 14
    width = margin * 2 + cols * thumb_w + (cols - 1) * gap
    rows = (len(paths) + cols - 1) // cols
    height = margin * 2 + rows * (thumb_h + cap + gap) - gap
    sheet = Image.new("RGB", (width, height), "#f3f5f1")
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 20)
    except OSError:
        font = ImageFont.load_default()
    for index, (path, title) in enumerate(paths):
        row, column = divmod(index, cols)
        x = margin + column * (thumb_w + gap)
        y = margin + row * (thumb_h + cap + gap)
        with Image.open(path) as image:
            image = image.convert("RGB")
            image.thumbnail((thumb_w, thumb_h), Image.Resampling.LANCZOS)
            sheet.paste(image, (x, y))
        draw.text((x + 4, y + thumb_h + 4), title, fill="#1e3a2f", font=font)
    sheet.save(target, format="PNG", optimize=True)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    token = seed_account()
    captured: list[tuple[Path, str]] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        anon = browser.new_context(viewport={"width": 1280, "height": 900})
        login_page = anon.new_page()
        login_page.goto(BASE + "/ui", wait_until="networkidle")
        login_page.wait_for_selector("#authPanel:not([hidden])")
        login_path = OUT / "01-login.png"
        login_page.screenshot(path=str(login_path))
        captured.append((login_path, "登录页"))
        anon.close()

        context = browser.new_context(viewport={"width": 1280, "height": 900})
        context.add_init_script(f"localStorage.setItem('fridgechef_token', {token!r});")
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        for slug, route, title in PAGES:
            page.goto(BASE + route, wait_until="networkidle")
            page.wait_for_timeout(800)
            path = OUT / f"{slug}.png"
            page.screenshot(path=str(path))
            captured.append((path, title))
            print(f"captured {title} {route}")
        context.close()
        browser.close()
    assert len(captured) == 12 and all(path.stat().st_size > 10_000 for path, _ in captured)
    assert not errors, errors
    contact_sheet(captured, OUT / "00-all-pages-overview.png")
    print("PASS: 12 page screenshots + overview -> docs/screenshots/pages/")


if __name__ == "__main__":
    main()
