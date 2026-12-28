"""Other fast responses: home suggestions API and local recipe generation stay under 1 second in the browser."""

from __future__ import annotations

import time

from _support import BASE
from playwright.sync_api import sync_playwright

PROMPT = "鸡胸肉、西兰花、番茄"


def main() -> None:
    username = "otherfast" + str(int(time.time() * 1000))[-8:]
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

        suggestion = page.evaluate(
            """async () => {
              const started = performance.now();
              const response = await fetch('/api/chat/suggestions', {cache: 'no-store'});
              const data = await response.json();
              return {
                ms: performance.now() - started,
                status: response.status,
                count: (data.suggestions || []).length,
                ai: Boolean(data.ai_generated),
              };
            }"""
        )
        print(f"HOME SUGGESTIONS {suggestion['ms']:.1f}ms status={suggestion['status']} ai={suggestion['ai']}")
        assert suggestion["status"] == 200, suggestion
        assert suggestion["count"] >= 3, suggestion
        assert suggestion["ms"] < 1000, suggestion

        page.goto(BASE + "/ui/recipes?tab=create", wait_until="networkidle")
        page.wait_for_selector("#createWorkspace:not([hidden])")
        page.fill("#extraIngredients", PROMPT)
        generated = page.evaluate(
            """() => new Promise((resolve) => {
              const started = performance.now();
              let settled = false;
              const observer = new MutationObserver(() => {
                const editor = document.getElementById('recipeEditor');
                if (!editor || editor.hidden) return;
                settled = true;
                observer.disconnect();
                resolve({
                  ms: performance.now() - started,
                  title: (document.getElementById('draftTitle') || {}).value || '',
                  localNote: (document.getElementById('draftResearchNote') || {}).textContent || '',
                  nutrition: (document.getElementById('draftNutritionNotes') || {}).textContent || '',
                });
              });
              observer.observe(document.body, {
                childList: true, subtree: true, attributes: true, attributeFilter: ['hidden'],
              });
              document.getElementById('generateBtn').click();
              setTimeout(() => {
                if (settled) return;
                observer.disconnect();
                resolve({ms: performance.now() - started, title: '', localNote: '', nutrition: '', timeout: true});
              }, 5000);
            })"""
        )
        print(f"RECIPE GENERATE {generated['ms']:.1f}ms title={generated['title']!r}")
        assert generated["title"], generated
        assert generated["ms"] < 1000, generated
        assert "鸡胸肉" in generated["title"], generated
        assert "本地" in generated["localNote"], generated
        assert "本地营养库" in generated["nutrition"] or "未估算" in generated["nutrition"], generated
        assert errors == [], errors
        browser.close()
    print("OTHER FAST RESPONSE SMOKE PASSED")


if __name__ == "__main__":
    main()
