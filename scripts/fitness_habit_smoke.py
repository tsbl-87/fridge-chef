"""今天练什么：预发/线上健身习惯闭环冒烟（真实 HTTP）。

用法：
  python scripts/fitness_habit_smoke.py --base-url http://127.0.0.1:8142 \
      --username fitrelease... --password ... --register --out result.json
线上需加 --share-url-file。验收完默认调用官方删号接口清理临时账号（--keep 可保留）。
结果不写 token/密码/分享码。
"""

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


def _share(args: argparse.Namespace) -> str:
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
    parser.add_argument("--username", default="")
    parser.add_argument("--password", default="")
    parser.add_argument("--register", action="store_true")
    parser.add_argument("--keep", action="store_true")
    parser.add_argument("--out", default="")
    args = parser.parse_args()
    share_url = _share(args)
    parsed = urlparse(share_url) if share_url else None
    base = (args.base_url or (f"{parsed.scheme}://{parsed.netloc}" if parsed else "")).rstrip("/")
    if not base or not args.username or not args.password:
        raise SystemExit("base-url, username and password are required")
    params = {"sharecode": (parse_qs(parsed.query).get("sharecode") or [""])[0]} if parsed else {}
    s = requests.Session()
    if share_url:
        entry = s.get(share_url, headers={"Accept": "text/html"}, timeout=30)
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
        raise SystemExit(f"auth failed: {auth.status_code}")
    headers = {"Authorization": "Bearer " + auth.json()["access_token"], "Content-Type": "application/json"}
    csrf = s.cookies.get("fridgechef_csrf")
    if csrf:
        headers["X-CSRF-Token"] = csrf
    checks: dict[str, bool] = {}
    details: dict[str, object] = {}

    def get(path: str, query: dict | None = None):
        return s.get(f"{base}{path}", params={**params, **(query or {})}, headers=headers, timeout=30)

    def post(path: str, payload: dict):
        return s.post(f"{base}{path}", params=params, headers=headers, json=payload, timeout=30)

    def patch(path: str, payload: dict):
        return s.patch(f"{base}{path}", params=params, headers=headers, json=payload, timeout=30)

    library = get("/api/fitness/coach/exercises")
    lib = library.json() if library.status_code == 200 else {}
    checks["exercises_20"] = library.status_code == 200 and lib.get("count") == 20
    checks["exercise_guides"] = any(
        all(item.get(k) for k in ("steps", "breathing", "mistakes", "easier", "harder", "safety"))
        for item in lib.get("exercises", [])
    )

    today_resp = get("/api/fitness/coach/today")
    today = today_resp.json() if today_resp.status_code == 200 else {}
    workout = today.get("workout") or {}
    checks["today_200"] = today_resp.status_code == 200
    checks["default_daily_30"] = workout.get("id") == "daily_30" and len(workout.get("blocks", [])) == 3
    checks["safety_present"] = bool((today.get("safety") or {}).get("stop_if"))
    tired = get("/api/fitness/coach/today", {"energy": "tired", "minutes": 30}).json()
    checks["tired_recovery_10"] = (tired.get("workout") or {}).get("id") == "recovery_10" and tired.get("adapted") is True
    pain = get("/api/fitness/coach/today", {"pain": "true"}).json()
    checks["pain_rest_protection"] = pain.get("kind") == "rest" and pain.get("workout") is None

    prefs = get("/api/fitness/coach/preferences").json().get("preferences", {})
    checks["default_weekly_goal"] = prefs.get("weekly_goal") == 3 and prefs.get("reminder_enabled") is False
    today_iso = date.today().isoweekday()
    reminder_payload = {
        "reminder_enabled": True,
        "reminder_time": "00:00",
        "reminder_days": [today_iso],
        "weekly_goal": 4,
    }
    fresh_summary = get("/api/fitness/coach/summary").json()
    checks["disabled_by_default_no_banner"] = (
        fresh_summary.get("reminder", {}).get("enabled") is False
        and fresh_summary.get("reminder", {}).get("banner") is False
        and fresh_summary.get("reminder", {}).get("suppressed_reason") == "disabled"
    )
    outside = patch("/api/fitness/coach/preferences", reminder_payload)
    checks["enable_blocked_outside_fitness"] = outside.status_code == 400 and "不在健身模式" in outside.text
    entered = post("/api/profile/direction", {"direction": "fitness"})
    checks["enter_fitness_direction"] = entered.status_code == 200 and entered.json().get("direction") == "fitness"
    in_fitness_off = get("/api/fitness/coach/summary").json()
    checks["fitness_without_optin_no_banner"] = (
        in_fitness_off.get("lifecycle", {}).get("in_fitness") is True
        and in_fitness_off.get("reminder", {}).get("enabled") is False
        and in_fitness_off.get("reminder", {}).get("banner") is False
    )
    saved = patch("/api/fitness/coach/preferences", reminder_payload)
    checks["preferences_saved"] = saved.status_code == 200 and saved.json()["preferences"]["weekly_goal"] == 4
    due_summary = get("/api/fitness/coach/summary").json()
    checks["reminder_due_before_checkin"] = (
        due_summary.get("reminder", {}).get("due") is True and due_summary.get("reminder", {}).get("banner") is True
    )
    details["before"] = {"reminder": due_summary.get("reminder")}

    checkin = post(
        "/api/fitness/coach/checkins",
        {
            "kind": "workout",
            "workout_id": "daily_30",
            "minutes": workout.get("total_minutes", 29),
            "energy_before": "good",
            "soreness_before": "none",
        },
    )
    body = checkin.json() if checkin.status_code == 201 else {}
    stats = (body.get("summary") or {}).get("stats", {})
    checks["workout_checkin_201"] = checkin.status_code == 201 and body.get("checkin", {}).get("kind") == "workout"
    checks["streak_week_after_checkin"] = (
        stats.get("current_streak") == 1
        and stats.get("weekly_workouts") == 1
        and stats.get("weekly_goal") == 4
        and stats.get("total_workouts") == 1
        and stats.get("total_minutes") == workout.get("total_minutes", 29)
    )
    calendar = (body.get("summary") or {}).get("calendar", [])
    checks["calendar_today_workout"] = bool(calendar) and calendar[-1].get("status") == "workout" and calendar[-1].get("is_today") is True
    checks["reminder_hidden_after_checkin"] = (body.get("summary") or {}).get("reminder", {}).get("banner") is False
    checks["first_badge_earned"] = {x["id"]: x["earned"] for x in (body.get("summary") or {}).get("badges", [])}.get("first_step") is True
    details["after_checkin"] = {"stats": stats, "today": body.get("summary", {}).get("today_checkin")}

    left = post("/api/profile/direction", {"direction": "healthy"})
    left_summary = get("/api/fitness/coach/summary").json()
    checks["reminder_suppressed_outside_fitness"] = (
        left.status_code == 200
        and left_summary.get("reminder", {}).get("preference_enabled") is True
        and left_summary.get("reminder", {}).get("enabled") is False
        and left_summary.get("reminder", {}).get("banner") is False
        and left_summary.get("reminder", {}).get("suppressed_reason") == "outside_fitness"
        and left_summary.get("lifecycle", {}).get("in_fitness") is False
    )
    back = post("/api/profile/direction", {"direction": "fitness"})
    back_summary = get("/api/fitness/coach/summary").json()
    checks["reminder_resumes_in_fitness_if_still_enabled"] = (
        back.status_code == 200 and back_summary.get("reminder", {}).get("enabled") is True
    )

    archived = post("/api/fitness/coach/archive", {})
    archived_summary = archived.json().get("summary", {}) if archived.status_code == 200 else {}
    checks["archive_stops_reminder_and_keeps_history"] = (
        archived.status_code == 200
        and archived_summary.get("lifecycle", {}).get("archived") is True
        and archived_summary.get("reminder", {}).get("enabled") is False
        and archived_summary.get("reminder", {}).get("preference_enabled") is False
        and archived_summary.get("reminder", {}).get("banner") is False
        and archived_summary.get("reminder", {}).get("suppressed_reason") == "archived"
        and archived_summary.get("stats") == stats
        and archived_summary.get("today_checkin", {}).get("workout_id") == "daily_30"
    )
    cannot_enable = patch("/api/fitness/coach/preferences", reminder_payload)
    checks["archived_cannot_enable_reminder"] = cannot_enable.status_code == 400 and "已归档" in cannot_enable.text
    restored = post("/api/fitness/coach/restore", {})
    restored_summary = restored.json().get("summary", {}) if restored.status_code == 200 else {}
    checks["restore_requires_explicit_reenable"] = (
        restored.status_code == 200
        and restored_summary.get("lifecycle", {}).get("archived") is False
        and restored_summary.get("lifecycle", {}).get("in_fitness") is True
        and restored_summary.get("preferences", {}).get("reminder_enabled") is False
        and restored_summary.get("reminder", {}).get("enabled") is False
        and restored_summary.get("reminder", {}).get("banner") is False
        and restored_summary.get("stats") == stats
    )
    details["lifecycle"] = {
        "after_archive": archived_summary.get("lifecycle"),
        "after_restore": restored_summary.get("lifecycle"),
    }

    rest = post("/api/fitness/coach/checkins", {"kind": "rest", "minutes": 0, "energy_before": "ok"})
    rest_summary = rest.json().get("summary", {}) if rest.status_code == 201 else {}
    rest_stats = rest_summary.get("stats", {})
    checks["same_day_rest_upsert"] = (
        rest.status_code == 201
        and rest_summary.get("today_checkin", {}).get("kind") == "rest"
        and rest_stats.get("weekly_workouts") == 0
        and rest_stats.get("weekly_rest_days") == 1
        and rest_stats.get("current_streak") == 1
    )
    again = post(
        "/api/fitness/coach/checkins",
        {"kind": "workout", "workout_id": "daily_30", "minutes": workout.get("total_minutes", 29), "energy_before": "good"},
    )
    checks["same_day_workout_update"] = again.status_code == 201 and again.json()["summary"]["stats"]["weekly_workouts"] == 1
    exported = get("/api/me/export").json()
    checks["export_contains_workout_data"] = len(exported.get("workout_checkins", [])) == 1 and len(exported.get("workout_preferences", [])) == 1

    if not args.keep:
        deleted = s.delete(
            f"{base}/api/me", params=params, headers=headers, json={"password": args.password}, timeout=30
        )
        checks["temp_account_deleted"] = deleted.status_code == 204
        relogin = s.post(
            f"{base}/api/auth/login",
            params=params,
            json={"username": args.username, "password": args.password},
            timeout=30,
        )
        checks["deleted_account_cannot_login"] = relogin.status_code == 401
    failed = [key for key, ok in checks.items() if not ok]
    result = {
        "checked_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "base_url": base,
        "username": args.username,
        "checks": checks,
        "details": details,
        "failed": failed,
    }
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(json.dumps({"passed": sum(checks.values()), "total": len(checks), "failed": failed}, ensure_ascii=False))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
