"""聊天图片选择支持多选：两张图片各自显示缩略图与识别回答。"""

from __future__ import annotations

import json
import time
import urllib.request
from pathlib import Path

from _support import BASE, wait_for_function
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
IMAGE_ONE = ROOT / "evaluation" / "fixtures" / "tomato-scrambled-eggs.jpg"
IMAGE_TWO = ROOT / "docs" / "screenshots" / "health-home-redesigned.png"


def delete_account(token: str, password: str) -> int:
    request = urllib.request.Request(
        BASE + "/api/me",
        data=json.dumps({"password": password}).encode("utf-8"),
        method="DELETE",
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + token},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.status


def main() -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 1000})
        page = context.new_page()
        page.set_default_timeout(30000)
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(BASE + "/ui", wait_until="domcontentloaded", timeout=40000)
        stamp = str(int(time.time() * 1000))[-8:]
        username = "imgmulti" + stamp
        password = "ImgMulti" + stamp + "!aA"
        reg = page.evaluate(
            """async ([username, password]) => {
                const r = await fetch('/api/auth/register', {
                    method: 'POST', headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({username, password})
                });
                const data = await r.json();
                return {status: r.status, token: data.access_token || ''};
            }""",
            [username, password],
        )
        assert reg["status"] in (200, 201), reg
        token = reg["token"]
        requests: list[dict] = []

        def handle_stream(route):
            index = len(requests) + 1
            body = json.loads(route.request.post_data or "{}")
            requests.append({
                "index": index,
                "mime": route.request.headers.get("content-type", ""),
                "image_chars": len(str(body.get("image_base64") or "")),
            })
            route.fulfill(
                status=200,
                content_type="text/event-stream",
                body=(
                    "data: " + json.dumps(
                        {"type": "delta", "text": f"第{index}张图片\n食材：番茄、鸡蛋"},
                        ensure_ascii=False,
                    ) + "\n\n"
                    + "data: " + json.dumps(
                        {
                            "type": "final",
                            "data": {
                                "recognized": True,
                                "dish_name": f"图片{index}",
                                "message": f"第{index}张图片\n食材：番茄、鸡蛋",
                                "recommendations": [],
                                "main_ingredients": ["番茄", "鸡蛋"],
                            },
                        },
                        ensure_ascii=False,
                    ) + "\n\n"
                ),
            )

        page.route("**/api/recipes/recognize/stream", handle_stream)
        try:
            page.goto(BASE + "/ui", wait_until="networkidle", timeout=40000)
            page.wait_for_selector("#chatPanel:not([hidden])", timeout=15000)
            assert page.locator("#imageInput").get_attribute("multiple") is not None
            assert page.locator("#imagePickBtn").get_attribute("title") == "图片选择（可多选）"
            rows_before = page.evaluate("document.querySelectorAll('.message-row.is-assistant').length")
            page.set_input_files("#imageInput", [str(IMAGE_ONE), str(IMAGE_TWO)])
            wait_for_function(
                page,
                "document.querySelectorAll('.message-row.is-user .message-image').length === 2",
                timeout=15000,
            )
            wait_for_function(
                page,
                f"document.querySelectorAll('.message-row.is-assistant').length >= {rows_before + 2} && "
                "document.getElementById('sendBtn').disabled === false",
                timeout=30000,
            )
            answers = page.locator(".message-row.is-assistant p").all_inner_texts()
            assert any("第1张图片" in text for text in answers), answers
            assert any("第2张图片" in text for text in answers), answers
            assert page.locator(".message-row.is-user p", has_text="选择了一张图片").count() == 2
            assert len(requests) == 2, requests
            assert all(item["image_chars"] > 100 for item in requests), requests
            assert all(item["mime"].startswith("application/json") for item in requests), requests
            assert not errors, errors
            print("PASS: chat image picker selects and processes two images")
        finally:
            print("delete_status", delete_account(token, password))
            browser.close()


if __name__ == "__main__":
    main()
