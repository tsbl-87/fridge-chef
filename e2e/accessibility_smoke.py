# -*- coding: utf-8 -*-
"""T-152 无障碍/375px 自动审计：全量页面标题/lang/地标/控件名称/图片 alt/横向溢出。"""

from __future__ import annotations

import json
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright

from _support import BASE

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "evaluation" / "results" / "accessibility-audit.json"
ROUTES = [
    "/ui", "/ui/recipe/1",
    "/ui/health?tab=today", "/ui/health?tab=week", "/ui/health?tab=shopping",
    "/ui/fitness?tab=today", "/ui/fitness?tab=profile",
    "/ui/recipes?tab=create", "/ui/recipes?tab=mine", "/ui/recipes?tab=favorites",
    "/ui/settings", "/ui/tools", "/ui/health-rules",
]

AUDIT_JS = r"""
() => {
  const issues = [];
  const visible = (el) => {
    const s = getComputedStyle(el);
    if (s.display === 'none' || s.visibility === 'hidden') return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const describe = (el) => (el.outerHTML || el.tagName).replace(/\s+/g, ' ').slice(0, 180);
  if (!document.documentElement.lang) issues.push('html lang 缺失');
  if (!document.title.trim()) issues.push('title 为空');
  const mains = Array.from(document.querySelectorAll('main')).filter(visible);
  if (mains.length !== 1) issues.push('可见 main 数量=' + mains.length);
  const h1 = Array.from(document.querySelectorAll('h1')).filter(visible);
  if (h1.length === 0) issues.push('无可见 h1');
  if (h1.length > 1) issues.push('可见 h1 多于 1 个');

  const controls = Array.from(document.querySelectorAll(
    'button, a[href], [role="button"], input:not([type="hidden"]), select, textarea'
  ));
  for (const el of controls) {
    if (!visible(el) || el.disabled) continue;
    const tag = el.tagName.toLowerCase();
    if (tag === 'input' || tag === 'select' || tag === 'textarea') {
      const name = (el.getAttribute('aria-label') || '').trim()
        || (el.getAttribute('aria-labelledby') && document.getElementById(el.getAttribute('aria-labelledby')))
        || (el.labels && el.labels.length);
      if (!name) issues.push('表单控件缺标签: ' + describe(el));
    } else {
      const name = (el.getAttribute('aria-label') || '').trim()
        || (el.textContent || '').replace(/\s+/g, ' ').trim()
        || (el.getAttribute('title') || '').trim();
      if (!name) issues.push('控件无可访问名: ' + describe(el));
    }
  }
  for (const img of Array.from(document.querySelectorAll('img')).filter(visible)) {
    if (!img.hasAttribute('alt')) issues.push('img 缺 alt: ' + (img.getAttribute('src') || '').slice(0, 80));
  }
  return {title: document.title, issues: Array.from(new Set(issues)).slice(0, 40)};
}
"""

CONTRAST_JS = r'''
() => {
  const parse = (s) => {
    const m = s.match(/rgba?\(([^)]+)\)/);
    if (!m) return null;
    const v = m[1].split(/[ ,\/]+/).filter(Boolean).map(Number);
    return {r: v[0], g: v[1], b: v[2], a: v.length > 3 ? v[3] : 1};
  };
  const lin = (v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
  const lum = (c) => 0.2126 * lin(c.r) + 0.7152 * lin(c.g) + 0.0722 * lin(c.b);
  const contrast = (a, b) => (Math.max(lum(a), lum(b)) + 0.05) / (Math.min(lum(a), lum(b)) + 0.05);
  const visible = (el) => {
    if (!el.getClientRects().length) return false;
    const s = getComputedStyle(el);
    if (s.display === "none" || s.visibility === "hidden" || s.visibility === "collapse") return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const background = (el) => {
    let e = el;
    while (e) {
      const c = parse(getComputedStyle(e).backgroundColor);
      if (c && c.a > 0) {
        if (c.a >= 0.999) return c;
        const blend = (v) => Math.round(v * c.a + 255 * (1 - c.a));
        return {r: blend(c.r), g: blend(c.g), b: blend(c.b), a: 1};
      }
      e = e.parentElement;
    }
    return {r: 255, g: 255, b: 255, a: 1};
  };
  const out = [];
  const seen = new Set();
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let node;
  while ((node = walker.nextNode())) {
    if (!node.textContent.trim()) continue;
    const el = node.parentElement;
    if (!el || !visible(el)) continue;
    if (["SCRIPT", "STYLE", "NOSCRIPT", "TITLE", "OPTION"].includes(el.tagName)) continue;
    const s = getComputedStyle(el);
    const fg = parse(s.color);
    if (!fg) continue;
    const bg = background(el);
    const ratio = contrast(fg, bg);
    const fs = parseFloat(s.fontSize) || 16;
    const fw = parseInt(s.fontWeight, 10) || 400;
    const large = fs >= 24 || (fs >= 18.66 && fw >= 700);
    const need = large ? 3 : 4.5;
    if (ratio + 0.02 >= need) continue;
    const key = el.tagName + "|" + String(el.className || "") + "|" + node.textContent.trim().slice(0, 20);
    if (seen.has(key)) continue;
    seen.add(key);
    out.push({
      tag: el.tagName,
      cls: String(el.className || "").slice(0, 80),
      text: node.textContent.trim().replace(/\s+/g, " ").slice(0, 45),
      ratio: Math.round(ratio * 100) / 100,
      need,
      fg: s.color,
      bg: `rgb(${bg.r}, ${bg.g}, ${bg.b})`,
      fs: Math.round(fs * 10) / 10,
      fw,
    });
  }
  return out;
}
'''

KEYBOARD_COLLECT_JS = r'''
() => {
  document.querySelectorAll("details").forEach((detail) => { detail.open = true; });
  const candidates = Array.from(document.querySelectorAll(
    'a[href], button, input:not([type="hidden"]), select, textarea, summary, [tabindex]'
  )).filter((el) => {
    if (el.disabled || el.tabIndex < 0) return false;
    const s = getComputedStyle(el);
    if (s.display === "none" || s.visibility === "hidden" || s.visibility === "collapse") return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  });
  // 同名单选组按浏览器规则只保留一个 Tab 停靠点（选中项，否则第一项），
  // 组内其余选项用方向键切换；否则审计会误报“Tab 未到达”。
  const radioTabStop = new Map();
  for (const el of candidates) {
    if (el.tagName !== "INPUT" || el.type !== "radio" || !el.name) continue;
    if (!radioTabStop.has(el.name) || el.checked) radioTabStop.set(el.name, el);
  }
  const els = candidates.filter((el) => {
    if (el.tagName !== "INPUT" || el.type !== "radio" || !el.name) return true;
    return radioTabStop.get(el.name) === el;
  });
  els.forEach((el, i) => { el.dataset.kbdProbe = String(i); });
  return els.length;
}
'''

KEYBOARD_ACTIVE_JS = r'''
() => {
  const a = document.activeElement;
  if (!a || a === document.body) return null;
  const s = getComputedStyle(a);
  const ow = parseFloat(s.outlineWidth) || 0;
  let ring = (s.outlineStyle !== "none" && ow >= 2) || s.boxShadow !== "none";
  if (!ring && a.id === "messageInput") {
    const composer = a.closest(".composer");
    ring = Boolean(composer && getComputedStyle(composer).boxShadow !== "none");
  }
  return {
    i: a.dataset.kbdProbe !== undefined ? a.dataset.kbdProbe : null,
    tag: a.tagName,
    id: a.id || "",
    label: (a.getAttribute("aria-label") || a.innerText || "").replace(/\s+/g, " ").trim().slice(0, 30),
    ring: ring,
  };
}
'''

STRUCTURE_JS = r'''
() => {
  const shown = (el) => {
    if (!el.getClientRects().length) return false;
    const s = getComputedStyle(el);
    if (s.display === "none" || s.visibility === "hidden") return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const headings = Array.from(document.querySelectorAll("h1,h2,h3,h4,h5,h6")).filter(shown)
    .map((e) => ({level: Number(e.tagName[1]), text: (e.innerText || "").replace(/\s+/g, " ").trim().slice(0, 40)}));
  const skips = [];
  for (let i = 1; i < headings.length; i += 1) {
    if (headings[i].level > headings[i - 1].level + 1) {
      skips.push(headings[i - 1].level + "→" + headings[i].level + ": " + headings[i].text);
    }
  }
  const ids = Array.from(document.querySelectorAll("[id]")).map((e) => e.id);
  const seen = new Set();
  const duplicates = new Set();
  for (const id of ids) { if (seen.has(id)) duplicates.add(id); seen.add(id); }
  const badAriaRefs = [];
  for (const el of document.querySelectorAll("[aria-labelledby], [aria-describedby]")) {
    for (const attr of ["aria-labelledby", "aria-describedby"]) {
      const value = el.getAttribute(attr);
      if (!value) continue;
      for (const id of value.split(/\s+/)) {
        if (!document.getElementById(id)) badAriaRefs.push(attr + "=" + id);
      }
    }
  }
  return {skips, duplicates: Array.from(duplicates), badAriaRefs};
}
'''


def audit_keyboard(page) -> tuple[dict, list[str]]:
    """Tab 一遍本页可见控件（details 先展开）：确认全部可达且焦点有可见描边。"""
    count = page.evaluate(KEYBOARD_COLLECT_JS)
    page.evaluate("document.activeElement && document.activeElement.blur()")
    seen: set[str] = set()
    no_ring: dict[str, str] = {}
    for _ in range(count + 15):
        page.keyboard.press("Tab")
        active = page.evaluate(KEYBOARD_ACTIVE_JS)
        if not active or active["i"] is None:
            continue
        seen.add(active["i"])
        if not active["ring"]:
            no_ring[active["i"]] = f"{active['tag']}#{active['id']} {active['label']}".strip()
    issues: list[str] = []
    if len(seen) < count:
        issues.append(f"Tab 未到达全部可见控件: {len(seen)}/{count}")
    for label in no_ring.values():
        issues.append("Tab 焦点无可见描边: " + label)
    return {"focusable": count, "reached": len(seen), "missing_focus_ring": list(no_ring.values())}, issues


def api(method: str, path: str, body=None, token: str | None = None):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def main() -> None:
    username = "a11y" + str(int(time.time() * 1000))[-8:]
    registered = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})
    token = registered["access_token"]
    api("POST", "/api/profile/direction", {"direction": "fitness"}, token)
    api(
        "PUT",
        "/api/profile",
        {
            "sex": "male", "age": 25, "height_cm": 175, "weight_kg": 70,
            "activity_level": "moderate", "goal": "maintain",
        },
        token,
    )
    api("POST", "/api/pantry/items", {"name": "鸡蛋", "quantity": 3, "unit": "个"}, token)
    api("POST", "/api/profile/direction", {"direction": "medical"}, token)
    api("POST", "/api/medical/chronic-tags", {"tags": ["type2_diabetes", "hypertension"]}, token)
    api(
        "POST",
        "/api/fitness/meals",
        {
            "dish_name": "无障碍测试餐",
            "meal_type": "lunch",
            "calories_kcal": 520,
            "protein_g": 24,
            "carbs_g": 58,
            "fat_g": 20,
            "added_sugar_g": 12,
            "sodium_mg": 850,
        },
        token,
    )

    results = []
    issues_total: list[str] = []
    current_mode = "medical"
    route_modes = {
        "/ui/fitness?tab=profile": "fitness",
        "/ui/health-rules": "medical",
    }
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 1000})
        page = context.new_page()
        page.add_init_script("localStorage.setItem('fridgechef_token', %r);" % token)
        page_errors: list[str] = []
        page.on("pageerror", lambda exc: page_errors.append(str(exc)))
        for route in ROUTES:
            required_mode = route_modes.get(route, "healthy")
            if required_mode != current_mode:
                api(
                    "POST",
                    "/api/profile/direction",
                    {"direction": required_mode},
                    token,
                )
                current_mode = required_mode
            page.goto(BASE + route, wait_until="networkidle")
            page.wait_for_timeout(200)
            report = page.evaluate(AUDIT_JS)
            contrast_issues = page.evaluate(CONTRAST_JS)
            structure = page.evaluate(STRUCTURE_JS)
            page.set_viewport_size({"width": 375, "height": 812})
            page.wait_for_timeout(150)
            overflow = page.evaluate(
                "document.documentElement.scrollWidth > window.innerWidth + 1"
            )
            page.set_viewport_size({"width": 1280, "height": 1000})
            page.evaluate("document.documentElement.style.fontSize = '200%'")
            page.wait_for_timeout(150)
            text_200_overflow = page.evaluate(
                "document.documentElement.scrollWidth > window.innerWidth + 1"
            )
            page.evaluate("document.documentElement.style.fontSize = ''")
            page.set_viewport_size({"width": 320, "height": 700})
            page.wait_for_timeout(150)
            overflow_320 = page.evaluate(
                "document.documentElement.scrollWidth > window.innerWidth + 1"
            )
            page.set_viewport_size({"width": 1280, "height": 1000})
            keyboard_audit, keyboard_issues = audit_keyboard(page)
            route_issues = list(report["issues"])
            route_issues.extend(keyboard_issues)
            route_issues.extend("标题层级跳跃: " + item for item in structure["skips"])
            route_issues.extend("重复 id: " + item for item in structure["duplicates"])
            route_issues.extend("aria 引用不存在: " + item for item in structure["badAriaRefs"])
            route_issues.extend(
                f"对比度 {item['ratio']} < {item['need']}: {item['text']} ({item['fg']} on {item['bg']}, {item['fs']}px/{item['fw']})"
                for item in contrast_issues
            )
            if overflow:
                route_issues.append("375px 横向溢出 scrollWidth>innerWidth")
            if text_200_overflow:
                route_issues.append("200% 文字缩放横向溢出")
            if overflow_320:
                route_issues.append("320px 横向溢出")
            results.append(
                {
                    "route": route,
                    "title": report["title"],
                    "issues": route_issues,
                    "mobile_overflow": overflow,
                    "text_200_overflow": text_200_overflow,
                    "mobile_320_overflow": overflow_320,
                    "contrast_issues": contrast_issues,
                    "keyboard": keyboard_audit,
                    "structure": structure,
                }
            )
            issues_total.extend(f"{route}: {issue}" for issue in route_issues)

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "routes_checked": len(ROUTES),
        "checks": [
            "html[lang]", "title", "main 唯一", "h1 唯一", "可见控件可访问名", "表单控件有 label/aria", "img alt",
            "375px 不横向溢出", "320px 重排不横向溢出", "200% 文字缩放不横向溢出",
            "可见文本对比度 WCAG AA（纯色背景自动）",
            "Tab 可达全部可见控件（details 展开后）",
            "Tab 焦点有可见描边（outline/box-shadow）",
            "标题层级不跳级", "id 唯一", "aria-labelledby/describedby 引用存在",
        ],
        "issues": issues_total,
        "page_errors": page_errors,
        "results": results,
        "passed": not issues_total and not page_errors,
        "not_checked": [
            "屏幕阅读器实测", "完整键盘业务流程（回车/空格提交等）", "真实移动键盘遮挡",
            "动态提示/伪元素与渐变背景上的对比度（脚本仅扫可见文本节点+纯色背景）",
        ],
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False)[:1500])
    if issues_total or page_errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
