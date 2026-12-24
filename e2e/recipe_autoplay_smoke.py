# -*- coding: utf-8 -*-
"""Recipe page: visible steps, autoplay by default, settings gate, no My Favorites shortcut."""

import time
from pathlib import Path

from playwright.sync_api import sync_playwright

from _support import BASE
from _support import wait_for_function
from _support import SHOTS

# Replace only the speech output side in headless Chromium, so we can assert exactly what the page speaks.
SPEECH_STUB = """
(() => {
  if (!window.speechSynthesis) return;
  window.__spoken = [];
  window.speechSynthesis.cancel = () => {};
  window.speechSynthesis.pause = () => {};
  window.speechSynthesis.resume = () => {};
  window.speechSynthesis.getVoices = () => [];
  window.speechSynthesis.speak = (utterance) => {
    window.__spoken.push(utterance.text);
    setTimeout(() => {
      try { if (utterance.onstart) utterance.onstart(); } catch (_error) {}
      setTimeout(() => {
        try { if (utterance.onend) utterance.onend(); } catch (_error) {}
      }, 25);
    }, 20);
  };
})();
"""


def main():
    username = "autoplay" + str(int(time.time() * 1000))[-8:]
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 1000})
        context.add_init_script(SPEECH_STUB)
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(BASE + "/ui", wait_until="networkidle")
        page.click("#registerTab")
        page.fill("#username", username)
        page.fill("#password", "secret123")
        page.click("#authSubmit")
        page.wait_for_selector("#chatPanel:not([hidden])")

        page.goto(BASE + "/ui/recipe/1", wait_until="networkidle")
        page.wait_for_selector("#recipeContent:not([hidden])")
        page.wait_for_selector("#stepsList .step-item")
        wait_for_function(page, "window.__spoken.length >= 3", timeout=5000)
        step_texts = page.locator("#stepsList .step-item").all_inner_texts()
        spoken = page.evaluate("window.__spoken")
        assert len(step_texts) == 3
        assert len(spoken) == len(step_texts)
        for index, text in enumerate(step_texts):
            assert spoken[index].startswith("第 " + str(index + 1) + " 步：")
        wait_for_function(page, "document.getElementById('ttsStatus').textContent === '做完了'", timeout=3000)
        assert page.locator("#startBtn").inner_text() == "重新朗读"
        # 新导航壳：所有登录后页面（含菜谱页）共用同一套左侧栏。
        assert page.locator("#sharedAppNav a[href='/ui/favorites']").count() == 1
        assert page.locator("#favoriteBtn").is_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        page.wait_for_selector("#kitchenCue:not([hidden])")
        assert "第 3 / 3 步" in page.locator("#kitchenCueLabel").inner_text()
        steps_box = page.locator("#stepsList").bounding_box()
        cue_box = page.locator("#kitchenCue").bounding_box()
        assert steps_box and cue_box
        assert cue_box["x"] > steps_box["x"] + steps_box["width"], "桌面端应显示左右两栏厨房工作台"
        print("PASS: entering the recipe page shows steps and auto-plays all steps by default")
        print("PASS: shared left navigation is present and favorite toggle kept")
        print("PASS: desktop shows the wide kitchen workbench with the current step synced to step 3")

        page.screenshot(path=str(SHOTS / "recipe-autoplay.png"), full_page=True)
        # 菜谱页桌面端固定为一屏工作台：页面本身不滚，长内容在 main 内用滚轮查看。
        viewport = page.evaluate(
            """() => {
              const main = document.querySelector('.recipe-page');
              const footer = document.querySelector('.site-footer');
              return {
                innerHeight, docScroll: document.documentElement.scrollHeight,
                bodyScroll: document.body.scrollHeight, overflowY: getComputedStyle(main).overflowY,
                mainClient: main.clientHeight, mainScroll: main.scrollHeight,
                footerBottom: footer.getBoundingClientRect().bottom
              };
            }"""
        )
        assert viewport["docScroll"] <= viewport["innerHeight"] + 1, viewport
        assert viewport["bodyScroll"] <= viewport["innerHeight"] + 1, viewport
        assert viewport["overflowY"] == "auto" and viewport["mainScroll"] > viewport["mainClient"], viewport
        assert viewport["footerBottom"] <= viewport["innerHeight"] + 1, viewport
        page.mouse.move(700, 420)
        page.mouse.wheel(0, 620)
        wait_for_function(page, "document.querySelector('.recipe-page').scrollTop > 0")
        assert page.evaluate("window.scrollY") == 0
        print("PASS: recipe desktop is one viewport; overflow scrolls inside main with the wheel")

        page.click("#favoriteBtn")
        wait_for_function(page, "document.getElementById('favoriteBtn').textContent === '已收藏'")
        page.goto(BASE + "/ui/favorites", wait_until="networkidle")
        page.wait_for_selector("a[href='/ui/recipe/1']:visible")
        page.locator("a[href='/ui/recipe/1']:visible").first.click()
        page.wait_for_selector("#recipeContent:not([hidden])")
        page.wait_for_selector("#stepsList .step-item")
        wait_for_function(page, "window.__spoken.length >= 3", timeout=5000)
        assert page.locator("#stepsList .step-item").count() == 3
        print("PASS: clicking a favorite recipe opens its steps directly and auto-plays again")

        page.evaluate("localStorage.setItem('fridgechef_auto_speak', '0')")
        page.reload(wait_until="networkidle")
        page.wait_for_selector("#recipeContent:not([hidden])")
        page.wait_for_timeout(300)
        assert page.evaluate("window.__spoken.length") == 0
        assert page.locator("#startBtn").is_disabled()
        assert "语音播报已在设置里关闭" in page.locator("#ttsStatus").inner_text()
        print("PASS: when auto-read is off, entering a recipe does not speak or enable manual read")

        settings = context.new_page()
        settings.goto(BASE + "/ui/settings", wait_until="networkidle")
        toggle = settings.locator("#autoSpeakToggle")
        assert not toggle.is_checked()
        settings.locator("label.switch-row:has(#autoSpeakToggle)").click()
        assert toggle.is_checked()
        wait_for_function(page, "window.__spoken.length >= 3", timeout=5000)
        wait_for_function(page, "document.getElementById('ttsStatus').textContent === '做完了'", timeout=3000)
        print("PASS: turning auto-read on in settings makes an already-open recipe page start right away")

        page.click("#startBtn")
        wait_for_function(page, "window.__spoken.length >= 6", timeout=5000)
        print("PASS: the page's manual replay button still works")

        page.set_viewport_size({"width": 375, "height": 850})
        page.reload(wait_until="networkidle")
        page.wait_for_selector("#recipeContent:not([hidden])")
        page.wait_for_selector("#stepsList .step-item")
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        page.wait_for_selector("#kitchenCue:not([hidden])")
        steps_box = page.locator("#stepsList").bounding_box()
        cue_box = page.locator("#kitchenCue").bounding_box()
        assert steps_box and cue_box and cue_box["y"] > steps_box["y"]
        print("PASS: 375px recipe steps page has no horizontal overflow")

        assert errors == [], errors
        browser.close()
    print("ALL RECIPE AUTOPLAY CHECKS PASSED")


if __name__ == "__main__":
    main()
