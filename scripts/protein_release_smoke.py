"""FridgeChef 优质蛋白版本的部署前/上线后冒烟。

用同一份脚本验证隔离预发（无分享码）或线上（带分享码的会话 Cookie）。
凭据只从环境变量或命令行参数读取，不写入结果文件，也不打印响应里的 token。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import requests


def _read_share_url(args: argparse.Namespace) -> str:
    if args.share_url:
        return args.share_url
    if args.share_url_file:
        text = Path(args.share_url_file).read_text(encoding="utf-8")
        match = re.search(r"https://[^\s`')\"<>]+/\?sharecode=[A-Za-z0-9]+", text)
        if not match:
            raise SystemExit("share URL not found in share-url-file")
        return match.group(0)
    return os.environ.get("FRIDGECHEF_SHARE_URL", "")


def _main() -> int:
    parser = argparse.ArgumentParser(description="FridgeChef protein-priority release smoke")
    parser.add_argument("--base-url", default="")
    parser.add_argument("--share-url", default="")
    parser.add_argument("--share-url-file", default="")
    parser.add_argument("--username", default=os.environ.get("FRIDGECHEF_USERNAME", ""))
    parser.add_argument("--password", default=os.environ.get("FRIDGECHEF_PASSWORD", ""))
    parser.add_argument("--register", action="store_true", help="用于隔离预发：自动注册一次临时账号")
    parser.add_argument("--expected-recipes", type=int, default=52)
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    share_url = _read_share_url(args)
    parsed = urlparse(share_url) if share_url else None
    base_url = (args.base_url or (f"{parsed.scheme}://{parsed.netloc}" if parsed else "")).rstrip("/")
    share_code = (parse_qs(parsed.query).get("sharecode") or [""])[0] if parsed else ""
    if not base_url:
        raise SystemExit("--base-url or --share-url / --share-url-file is required")
    params = {"sharecode": share_code} if share_code else {}

    checks: dict[str, bool] = {}
    details: dict[str, object] = {}

    def check(name: str, passed: bool, detail: object = None) -> None:
        checks[name] = bool(passed)
        if detail is not None:
            details[name] = detail

    session = requests.Session()
    if share_url:
        entry = session.get(
            share_url,
            timeout=args.timeout,
            allow_redirects=True,
            headers={"Accept": "text/html,application/xhtml+xml"},
        )
        check("share_entry_200", entry.status_code == 200, entry.status_code)
        check("share_entry_title", "FridgeChef" in entry.text)

    health = session.get(f"{base_url}/api/health", params=params, timeout=args.timeout)
    try:
        health_body = health.json()
    except ValueError:
        health_body = None
    check("health_200", health.status_code == 200, health.status_code)
    check("health_ok", isinstance(health_body, dict) and health_body.get("status") == "ok", health_body)

    ui = session.get(f"{base_url}/ui", params=params, timeout=args.timeout)
    check("ui_200", ui.status_code == 200, ui.status_code)
    check("ui_title", "FridgeChef" in ui.text)

    debug = session.get(f"{base_url}/api/debug/session", params=params, timeout=args.timeout)
    check("debug_session_404", debug.status_code == 404, debug.status_code)

    css = session.get(f"{base_url}/static/chat.css", params=params, timeout=args.timeout)
    js = session.get(f"{base_url}/static/chat.js", params=params, timeout=args.timeout)
    create = session.get(f"{base_url}/ui/recipes/new", params=params, timeout=args.timeout)
    check(
        "legacy_css",
        css.status_code == 200 and "@supports not (height: 100dvh)" in css.text,
    )
    check("legacy_js", js.status_code == 200 and "legacyPageScroll" in js.text)
    check(
        "servings_hidden",
        create.status_code == 200 and create.text.count('type="hidden" value="2"') >= 2,
    )

    if not args.username or not args.password:
        raise SystemExit("username/password missing (use args or FRIDGECHEF_USERNAME/PASSWORD)")
    auth_path = "register" if args.register else "login"
    auth = session.post(
        f"{base_url}/api/auth/{auth_path}",
        params=params,
        json={"username": args.username, "password": args.password},
        timeout=args.timeout,
    )
    try:
        auth_body = auth.json()
    except ValueError:
        auth_body = {}
    token = auth_body.get("access_token") if isinstance(auth_body, dict) else None
    check(f"auth_{auth_path}_200", auth.status_code in (200, 201), auth.status_code)
    if not token:
        check("auth_token_present", False)
    else:
        check("auth_token_present", True)
        headers = {"Authorization": f"Bearer {token}"}
        csrf = session.cookies.get("fridgechef_csrf")
        if csrf:
            headers["X-CSRF-Token"] = csrf

        recipes = session.get(
            f"{base_url}/api/recipes",
            params={**params, "limit": 100},
            headers=headers,
            timeout=args.timeout,
        )
        try:
            recipe_rows = recipes.json() if recipes.status_code == 200 else []
        except ValueError:
            recipe_rows = []
        check(
            "recipes_count",
            len(recipe_rows) == args.expected_recipes,
            {"status": recipes.status_code, "count": len(recipe_rows)},
        )

        def recommend(
            name: str,
            payload: dict,
            *,
            expect_top1: str,
            expected_positive: int = 0,
            min_top1_fit: float | None = None,
        ):
            response = session.post(
                f"{base_url}/api/recipes/recommend",
                params=params,
                headers=headers,
                json=payload,
                timeout=args.timeout,
            )
            data = response.json() if response.status_code == 200 else {}
            rows = data.get("recommendations") or []
            titles = [row.get("recipe", {}).get("title") for row in rows]
            fits = [row.get("protein_fit") for row in rows]
            reasons = [row.get("reason") or "" for row in rows]
            check(f"{name}_status", response.status_code == 200, response.status_code)
            check(f"{name}_count", len(rows) == payload.get("limit", 3), len(rows))
            check(f"{name}_top1", bool(titles) and titles[0] == expect_top1, titles[:3])
            check(
                f"{name}_protein_badge",
                bool(rows)
                and (
                    rows[0].get("protein_badge") == "优质蛋白优先"
                    if expected_positive
                    else not rows[0].get("protein_badge")
                ),
                [row.get("protein_badge") for row in rows[:1]],
            )
            if expected_positive:
                check(
                    f"{name}_topn_protein",
                    sum(1 for value in fits[:expected_positive] if (value or 0) > 0) == expected_positive,
                    fits,
                )
                check(
                    f"{name}_reason",
                    bool(reasons) and "优质蛋白主料" in reasons[0],
                    reasons[:1],
                )
                if min_top1_fit is not None:
                    check(
                        f"{name}_top1_fit",
                        bool(fits) and (fits[0] or 0) >= min_top1_fit,
                        fits[:1],
                    )
            details[name] = {"titles": titles, "protein_fit": fits, "reasons": reasons}

        recommend(
            "no_ingredients",
            {"limit": 3, "goal": "maintain"},
            expect_top1="虾仁滑蛋",
            expected_positive=3,
            min_top1_fit=0.9,
        )
        recommend(
            "fifteen_minute_limit",
            {
                "limit": 3,
                "max_time_minutes": 15,
                "goal": "lose_fat",
                "extra_ingredients": ["鸡蛋", "番茄", "葱"],
            },
            expect_top1="番茄炒蛋",
            expected_positive=3,
        )
        wish = session.post(
            f"{base_url}/api/recipes/recommend",
            params=params,
            headers=headers,
            json={"limit": 3, "goal": "lose_fat", "extra_ingredients": ["面条", "葱"]},
            timeout=args.timeout,
        )
        wish_rows = wish.json().get("recommendations", []) if wish.status_code == 200 else []
        wish_titles = [row.get("recipe", {}).get("title") for row in wish_rows]
        check("explicit_wish_top1", bool(wish_titles) and wish_titles[0] == "葱油拌面", wish_titles[:3])
        details["explicit_wish"] = {
            "titles": wish_titles,
            "protein_fit": [row.get("protein_fit") for row in wish_rows],
        }

        # 关闭偏好后：不加蛋白分、不显示徽标；并在 finally 中恢复账号原值。
        pref_before = session.get(
            f"{base_url}/api/me/preferences", params=params, headers=headers, timeout=args.timeout
        )
        check("preferences_get", pref_before.status_code == 200, pref_before.status_code)
        original_pref = (
            pref_before.json().get("prefer_high_quality_protein", True)
            if pref_before.status_code == 200
            else True
        )
        try:
            disabled = session.patch(
                f"{base_url}/api/me/preferences",
                params=params,
                headers=headers,
                json={"prefer_high_quality_protein": False},
                timeout=args.timeout,
            )
            check("preferences_disable", disabled.status_code == 200, disabled.status_code)
            off_resp = session.post(
                f"{base_url}/api/recipes/recommend",
                params=params,
                headers=headers,
                json={"limit": 3, "goal": "maintain"},
                timeout=args.timeout,
            )
            off_rows = off_resp.json().get("recommendations", []) if off_resp.status_code == 200 else []
            off_titles = [row.get("recipe", {}).get("title") for row in off_rows]
            check("preference_off_top1", bool(off_titles) and off_titles[0] == "蒸红薯", off_titles[:3])
            check(
                "preference_off_no_badge",
                bool(off_rows) and off_rows[0].get("protein_badge") == "",
                [row.get("protein_badge") for row in off_rows[:1]],
            )
            details["preference_off"] = {
                "titles": off_titles,
                "protein_fit": [row.get("protein_fit") for row in off_rows],
                "protein_badge": [row.get("protein_badge") for row in off_rows],
            }
        finally:
            if not original_pref:
                # 原值就是关闭时保留原状；本脚本仅确保自己的临时关闭被撤销。
                pass
            restored = session.patch(
                f"{base_url}/api/me/preferences",
                params=params,
                headers=headers,
                json={"prefer_high_quality_protein": original_pref},
                timeout=args.timeout,
            )
            check("preferences_restore", restored.status_code == 200, restored.status_code)

    failed = [name for name, ok in checks.items() if not ok]
    result = {
        "checked_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "base_url": base_url,
        "username": args.username,
        "checks": checks,
        "details": details,
        "failed": failed,
    }
    output = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(output + "\n", encoding="utf-8")
    print(output)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(_main())
