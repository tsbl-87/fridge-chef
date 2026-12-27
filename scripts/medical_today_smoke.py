"""医疗每日小行动：预发/线上真实 HTTP 冒烟（自动清理临时账号，不输出 token/分享码）。"""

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


def _share_url(args: argparse.Namespace) -> str:
    if args.share_url:
        return args.share_url
    if args.share_url_file:
        match = re.search(
            r"https://[^\s`')\"<>]+/\?sharecode=[A-Za-z0-9]+",
            Path(args.share_url_file).read_text(encoding="utf-8"),
        )
        if not match:
            raise SystemExit("share URL not found")
        return match.group(0)
    return os.environ.get("FRIDGECHEF_SHARE_URL", "")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="")
    parser.add_argument("--share-url", default="")
    parser.add_argument("--share-url-file", default="")
    parser.add_argument("--username", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--register", action="store_true")
    parser.add_argument("--keep", action="store_true")
    parser.add_argument("--out", default="")
    args = parser.parse_args()
    share = _share_url(args)
    parsed = urlparse(share) if share else None
    base = (args.base_url or (f"{parsed.scheme}://{parsed.netloc}" if parsed else "")).rstrip("/")
    if not base:
        raise SystemExit("base-url is required")
    params = {"sharecode": parse_qs(parsed.query).get("sharecode", [""])[0]} if parsed else {}
    s = requests.Session()
    if share:
        entry = s.get(share, headers={"Accept": "text/html"}, timeout=30)
        if entry.status_code != 200 or "FridgeChef" not in entry.text:
            raise SystemExit(f"share entry failed: {entry.status_code}")
    auth_path = "register" if args.register else "login"
    auth = s.post(
        f"{base}/api/auth/{auth_path}",
        params=params,
        json={"username": args.username, "password": args.password},
        timeout=30,
    )
    if auth.status_code not in (200, 201):
        raise SystemExit(f"auth failed: {auth.status_code} {auth.text[:160]}")
    headers = {"Authorization": "Bearer " + auth.json()["access_token"], "Content-Type": "application/json"}
    csrf = s.cookies.get("fridgechef_csrf")
    if csrf:
        headers["X-CSRF-Token"] = csrf

    def get(path: str):
        return s.get(base + path, params=params, headers=headers, timeout=30)

    def post(path: str, payload: dict | None = None):
        return s.post(base + path, params=params, headers=headers, json=payload or {}, timeout=30)

    checks: dict[str, bool] = {}
    first = get("/api/medical/today")
    body = first.json() if first.status_code == 200 else {}
    checks["today_default_inactive"] = (
        first.status_code == 200 and body.get("active") is False and body.get("status") == "inactive" and body.get("actions") == []
    )
    outside = post("/api/medical/today/checkins", {"completed_action_ids": ["hypertension.salt"]})
    checks["checkin_blocked_outside_medical"] = outside.status_code == 400
    entered = post("/api/profile/direction", {"direction": "medical"})
    checks["enter_medical"] = entered.status_code == 200 and entered.json().get("direction") == "medical"
    no_tags = get("/api/medical/today").json()
    checks["no_tags_no_actions"] = no_tags.get("active") is True and no_tags.get("status") == "no_tags" and no_tags.get("actions") == []
    tags = post("/api/medical/chronic-tags", {"tags": ["hypertension", "type2_diabetes"], "medical_notes": "smoke 医疗行动"})
    plan = get("/api/medical/today").json()
    actions = plan.get("actions", [])
    action_ids = [a.get("id") for a in actions]
    checks["plan_generated_from_tags"] = (
        tags.status_code == 200
        and plan.get("active") is True
        and plan.get("tags") == ["type2_diabetes", "hypertension"]
        and len(actions) == 4
        and len(set(action_ids)) == 4
        and plan.get("status") == "no_logs"
        and plan.get("progress") == {"completed": 0, "total": 4}
        and plan.get("today", {}).get("limits", {}).get("sodium_mg") == 2000.0
    )
    saved = post("/api/medical/today/checkins", {"completed_action_ids": action_ids[:2]})
    saved_body = saved.json() if saved.status_code == 201 else {}
    checks["action_checkin_saved"] = (
        saved.status_code == 201
        and saved_body.get("checkin", {}).get("action_ids") == action_ids[:2]
        and saved_body.get("progress") == {"completed": 2, "total": 4}
        and saved_body.get("week", {}).get("completed_days") == 1
    )
    second = post("/api/medical/today/checkins", {"completed_action_ids": [action_ids[0]]})
    second_body = second.json() if second.status_code == 201 else {}
    checks["same_day_checkin_updates"] = (
        second.status_code == 201
        and second_body.get("checkin", {}).get("action_ids") == [action_ids[0]]
        and second_body.get("progress") == {"completed": 1, "total": 4}
    )
    unknown = post("/api/medical/today/checkins", {"completed_action_ids": ["gout.high_purine"]})
    checks["reject_action_not_in_plan"] = unknown.status_code == 400
    exported = get("/api/me/export").json()
    checks["export_contains_action_checkin"] = (
        len(exported.get("medical_action_checkins", [])) == 1
        and exported["medical_action_checkins"][0].get("action_ids") == [action_ids[0]]
    )
    left = post("/api/profile/direction", {"direction": "healthy"})
    left_body = get("/api/medical/today").json()
    checks["inactive_outside_medical"] = (
        left.status_code == 200 and left_body.get("active") is False and left_body.get("actions") == []
    )
    back = post("/api/profile/direction", {"direction": "medical"})
    check = get("/api/medical/today").json()
    checks["back_restores_saved_progress"] = (
        back.status_code == 200 and check.get("progress", {}).get("completed") == 1 and check.get("tags") == ["type2_diabetes", "hypertension"]
    )
    if not args.keep:
        deleted = s.delete(
            base + "/api/me", params=params, headers=headers, json={"password": args.password}, timeout=30
        )
        checks["temp_account_deleted"] = deleted.status_code == 204
        again = s.post(
            base + "/api/auth/login",
            params=params,
            json={"username": args.username, "password": args.password},
            timeout=30,
        )
        checks["deleted_account_cannot_login"] = again.status_code == 401
    failed = [name for name, ok in checks.items() if not ok]
    result = {
        "checked_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "base_url": base,
        "username": args.username,
        "checks": checks,
        "failed": failed,
    }
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(json.dumps({"passed": sum(checks.values()), "total": len(checks), "failed": failed}, ensure_ascii=False))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
