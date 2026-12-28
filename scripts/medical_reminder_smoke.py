"""医疗提醒范围与归档：预发/线上真实 HTTP 冒烟（自动删临时账号，不输出 token/分享码）。"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import requests


def _share_url(args: argparse.Namespace) -> str:
    if args.share_url:
        return args.share_url
    if args.share_url_file:
        text = Path(args.share_url_file).read_text(encoding="utf-8")
        m = re.search(r"https://[^\s`')\"<>]+/\?sharecode=[A-Za-z0-9]+", text)
        if not m:
            raise SystemExit("share URL not found")
        return m.group(0)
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
    auth = s.post(f"{base}/api/auth/{auth_path}", params=params, json={"username": args.username, "password": args.password}, timeout=30)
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

    def patch(path: str, payload: dict):
        return s.patch(base + path, params=params, headers=headers, json=payload, timeout=30)

    checks: dict[str, bool] = {}
    today = date.today()
    payload = {
        "reminder_enabled": True,
        "reminder_time": "00:00",
        "reminder_weekday": today.isoweekday(),
    }

    initial = get("/api/medical/reminder")
    first = initial.json() if initial.status_code == 200 else {}
    checks["default_disabled_outside_medical"] = (
        initial.status_code == 200
        and first.get("preferences", {}).get("reminder_enabled") is False
        and first.get("reminder", {}).get("enabled") is False
        and first.get("reminder", {}).get("banner") is False
        and first.get("lifecycle", {}).get("in_medical") is False
    )
    outside = patch("/api/medical/reminder/preferences", payload)
    checks["enable_blocked_outside_medical"] = outside.status_code == 400 and "不在医疗方向" in outside.text
    entered = post("/api/profile/direction", {"direction": "medical"})
    in_medical = get("/api/medical/reminder").json()
    checks["enter_medical_without_optin_no_banner"] = (
        entered.status_code == 200
        and in_medical.get("lifecycle", {}).get("in_medical") is True
        and in_medical.get("reminder", {}).get("enabled") is False
        and in_medical.get("reminder", {}).get("banner") is False
    )
    saved = patch("/api/medical/reminder/preferences", payload)
    saved_body = saved.json() if saved.status_code == 200 else {}
    checks["enabled_due_banner_in_medical"] = (
        saved.status_code == 200
        and saved_body.get("reminder", {}).get("enabled") is True
        and saved_body.get("reminder", {}).get("due") is True
        and saved_body.get("reminder", {}).get("banner") is True
        and "本周医疗提醒" in saved_body.get("reminder", {}).get("message", "")
    )
    tags = post("/api/medical/chronic-tags", {"tags": ["hypertension"], "medical_notes": "smoke note"})
    enriched = get("/api/medical/reminder").json()
    checks["medical_tags_reminder_ready"] = (
        tags.status_code == 200
        and tags.json().get("tags") == ["hypertension"]
        and enriched.get("reminder", {}).get("banner") is True
        and "还没有选择病例" not in enriched.get("reminder", {}).get("message", "")
    )
    ack = post("/api/medical/reminder/acknowledge")
    acked = ack.json() if ack.status_code == 200 else {}
    checks["ack_hides_until_next_week"] = (
        ack.status_code == 200
        and acked.get("preferences", {}).get("last_acknowledged_on") == today.isoformat()
        and acked.get("reminder", {}).get("due") is False
        and acked.get("reminder", {}).get("banner") is False
        and acked.get("reminder", {}).get("next_at") is not None
    )
    left = post("/api/profile/direction", {"direction": "healthy"})
    left_summary = get("/api/medical/reminder").json()
    checks["suppressed_outside_medical"] = (
        left.status_code == 200
        and left_summary.get("reminder", {}).get("preference_enabled") is True
        and left_summary.get("reminder", {}).get("enabled") is False
        and left_summary.get("reminder", {}).get("banner") is False
        and left_summary.get("reminder", {}).get("next_at") is None
        and left_summary.get("reminder", {}).get("suppressed_reason") == "outside_medical"
    )
    back = post("/api/profile/direction", {"direction": "medical"})
    back_summary = get("/api/medical/reminder").json()
    checks["back_in_medical_still_acknowledged"] = (
        back.status_code == 200
        and back_summary.get("reminder", {}).get("enabled") is True
        and back_summary.get("reminder", {}).get("banner") is False
        and back_summary.get("reminder", {}).get("suppressed_reason") == "acknowledged"
    )

    archived = post("/api/medical/archive")
    archived_body = archived.json() if archived.status_code == 200 else {}
    rules_after_archive = get("/api/medical/rules").json()
    checks["archive_stops_reminder_keeps_case"] = (
        archived.status_code == 200
        and archived_body.get("lifecycle", {}).get("archived") is True
        and archived_body.get("lifecycle", {}).get("in_medical") is False
        and archived_body.get("preferences", {}).get("reminder_enabled") is False
        and archived_body.get("preferences", {}).get("last_acknowledged_on") is None
        and archived_body.get("reminder", {}).get("enabled") is False
        and archived_body.get("reminder", {}).get("banner") is False
        and archived_body.get("reminder", {}).get("suppressed_reason") == "archived"
        and rules_after_archive.get("tags") == ["hypertension"]
        and rules_after_archive.get("medical_notes") == "smoke note"
    )
    cannot_enable = patch("/api/medical/reminder/preferences", payload)
    checks["archived_cannot_enable"] = cannot_enable.status_code == 400 and "已归档" in cannot_enable.text
    exported = get("/api/me/export").json()
    checks["export_contains_medical_preference"] = (
        len(exported.get("medical_preferences", [])) == 1
        and exported["medical_preferences"][0].get("archived_at") is not None
    )
    restored = post("/api/medical/restore")
    restored_body = restored.json() if restored.status_code == 200 else {}
    rules_after_restore = get("/api/medical/rules").json()
    checks["restore_requires_explicit_reenable"] = (
        restored.status_code == 200
        and restored_body.get("lifecycle", {}).get("archived") is False
        and restored_body.get("lifecycle", {}).get("in_medical") is True
        and restored_body.get("preferences", {}).get("reminder_enabled") is False
        and restored_body.get("preferences", {}).get("last_acknowledged_on") is None
        and restored_body.get("reminder", {}).get("enabled") is False
        and restored_body.get("reminder", {}).get("banner") is False
        and restored_body.get("reminder", {}).get("suppressed_reason") == "disabled"
        and rules_after_restore.get("tags") == ["hypertension"]
        and rules_after_restore.get("medical_notes") == "smoke note"
    )
    reenabled = patch("/api/medical/reminder/preferences", payload)
    re_body = reenabled.json() if reenabled.status_code == 200 else {}
    checks["re_enable_after_restore_due_again"] = (
        reenabled.status_code == 200
        and re_body.get("reminder", {}).get("enabled") is True
        and re_body.get("reminder", {}).get("due") is True
        and re_body.get("reminder", {}).get("banner") is True
    )

    if not args.keep:
        deleted = s.delete(base + "/api/me", params=params, headers=headers, json={"password": args.password}, timeout=30)
        checks["temp_account_deleted"] = deleted.status_code == 204
        again = s.post(base + "/api/auth/login", params=params, json={"username": args.username, "password": args.password}, timeout=30)
        checks["deleted_account_cannot_login"] = again.status_code == 401
    failed = [name for name, ok in checks.items() if not ok]
    result = {
        "checked_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "base_url": base,
        "username": args.username,
        "checks": checks,
        "details": {"enabled_message": saved_body.get("reminder", {}).get("message"), "archived_lifecycle": archived_body.get("lifecycle")},
        "failed": failed,
    }
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(json.dumps({"passed": sum(checks.values()), "total": len(checks), "failed": failed}, ensure_ascii=False))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
