"""Local fast chat: common diet questions show a complete answer within 1 second in the UI."""

from __future__ import annotations

import time

from _support import BASE, wait_for_function
from playwright.sync_api import sync_playwright

PROFILE = {
    "sex": "male", "age": 25, "height_cm": 175, "weight_kg": 70,
    "activity_level": "moderate", "goal": "gain_muscle",
    "fitness_goals": ["gain_muscle"], "allergens": ["花生"],
    "dietary_restrictions": ["不吃牛肉"],
}

PROMPTS = (
    ("你好", "FridgeChef"),
    ("推荐几道高蛋白的家常菜", "菜谱"),
    ("帮我规划明天三餐", "餐单"),
    ("帮我规划下周的三餐", "天餐单"),
    ("今天还能吃多少", "今天已摄入"),
)


def _send_and_time(page, text: str) -> dict:
    page.wait_for_function("!document.getElementById('sendBtn').disabled")
    page.fill("#messageInput", text)
    return page.evaluate(
        """() => new Promise((resolve) => {
          const rowsBefore = document.querySelectorAll('.message-row.is-assistant').length;
          const start = performance.now();
          let settled = false;
          const observer = new MutationObserver(() => {
            const rows = document.querySelectorAll('.message-row.is-assistant');
            if (rows.length <= rowsBefore) return;
            const last = rows[rows.length - 1];
            const paragraph = last.querySelector('p');
            const answer = paragraph ? paragraph.textContent.trim() : '';
            if (!answer) return;
            settled = true;
            observer.disconnect();
            resolve({ms: performance.now() - start, text: answer});
          });
          observer.observe(document.getElementById('messages'), {
            childList: true, subtree: true, characterData: true,
          });
          document.getElementById('sendBtn').click();
          setTimeout(() => {
            if (settled) return;
            observer.disconnect();
            resolve({ms: performance.now() - start, text: '', timeout: true});
          }, 5000);
        })"""
    )


def main() -> None:
    username = "fastui" + str(int(time.time() * 1000))[-8:]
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
        page.click(".mode-tab[data-direction='fitness']")
        wait_for_function(
            page,
            "document.querySelector(\".mode-tab[data-direction='fitness']\").getAttribute('aria-pressed') === 'true'",
        )
        saved = page.evaluate(
            """async (profile) => {
              const response = await fetch('/api/profile', {
                method: 'PUT',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify(profile),
              });
              return {status: response.status, body: await response.text()};
            }""",
            PROFILE,
        )
        assert saved["status"] == 200, saved
        print("PASS: fitness profile saved through the real browser session")

        recipe_action_href = ""
        for text, expected in PROMPTS:
            result = _send_and_time(page, text)
            print(f"LOCAL CHAT {result['ms']:.1f}ms  {text}  ->  {result['text'][:70]!r}")
            assert result["text"], (text, result)
            assert "AI 服务暂时不可用" not in result["text"], (text, result)
            assert expected in result["text"], (text, expected, result["text"][:200])
            assert result["ms"] < 1000, (text, round(result["ms"], 1))
            page.wait_for_function("!document.getElementById('sendBtn').disabled")
            if text == "推荐几道高蛋白的家常菜":
                action = page.locator(".message-recipe-actions .message-recipe-action").first
                action.wait_for(state="visible", timeout=5000)
                assert action.inner_text().startswith("看做法"), action.inner_text()
                recipe_action_href = action.get_attribute("href") or ""
                assert recipe_action_href.startswith("/ui/recipe/"), recipe_action_href
                print(f"PASS: recommendation shows a 看做法 button -> {recipe_action_href}")

        page.locator(".message-recipe-action").first.click()
        page.wait_for_selector("#recipeContent:not([hidden])", timeout=10000)
        assert "/ui/recipe/" in page.url, page.url
        assert page.locator("#recipeContent").is_visible()
        assert errors == [], errors
        browser.close()
    print("LOCAL CHAT SPEED UI SMOKE PASSED")


if __name__ == "__main__":
    main()
