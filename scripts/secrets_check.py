r"""T-155 仓库秘密扫描：只报位置和脱敏片段，不打印真实密钥。

用法：.\.venv\Scripts\python.exe scripts\secrets_check.py [--root .]
输出：evaluation/results/secrets-scan.json；发现疑似密钥时 exit 1。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "evaluation" / "results" / "secrets-scan.json"

RULES: list[tuple[str, re.Pattern[str]]] = [
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("openai_like", re.compile(r"\bsk-[A-Za-z0-9_-]{24,}\b")),
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{20,}\b")),
    (
        "generic_secret_assignment",
        re.compile(r"(?i)(?:api[_-]?key|secret|access[_-]?token|password)\s*[:=]\s*[\"']([A-Za-z0-9_\-./+=]{24,})[\"']"),
    ),
]
ALLOW_MARKERS = (
    "example", "placeholder", "dummy", "fake", "test-", "changeme",
    "not-for-production", "<your", "replace-me", "your-",
)
SKIP_DIRS = {
    ".git", ".venv", "node_modules", "__pycache__", ".mypy_cache",
    ".pytest_cache", ".ruff_cache", "e2e-artifacts", "data", "docs",
    "evaluation", ".idea", ".vscode",
}


def _masked(value: str) -> str:
    if len(value) <= 8:
        return "*" * len(value)
    return value[:4] + "…" + value[-4:]


def scan_text(text: str) -> list[tuple[int, str, str]]:
    """返回 [(行号, 规则名, 脱敏片段)]。允许明显的占位示例。"""
    findings: list[tuple[int, str, str]] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        lower = line.lower()
        if any(marker in lower for marker in ALLOW_MARKERS):
            continue
        for name, pattern in RULES:
            match = pattern.search(line)
            if match:
                value = match.group(1) if match.groups() else match.group(0)
                findings.append((line_no, name, _masked(value)))
                break
    return findings


def _is_excluded(path: Path, root: Path) -> bool:
    rel = path.relative_to(root)
    if any(part in SKIP_DIRS for part in rel.parts):
        return True
    if path.name.startswith(".env") and path.name != ".env.example":
        return True
    try:
        rel.as_posix().encode("ascii")
    except UnicodeEncodeError:
        return True
    return path.suffix.lower() in {
        ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".db", ".sqlite",
        ".pyc", ".zip", ".gz", ".woff", ".woff2", ".ttf", ".pdf",
    }


def scan_repository(root: Path = ROOT) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []
    scanned = 0
    for path in root.rglob("*"):
        if not path.is_file() or _is_excluded(path, root):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        scanned += 1
        for line_no, rule, masked in scan_text(text):
            findings.append(
                {
                    "path": path.relative_to(root).as_posix(),
                    "line": line_no,
                    "rule": rule,
                    "masked": masked,
                }
            )
    return {
        "root": str(root),
        "scanned_files": scanned,
        "findings": findings,
        "passed": not findings,
        "note": "只做文本模式匹配；不替代专业密钥扫描/git 历史审计/第三方安全审计",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="FridgeChef 仓库秘密扫描")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--out", default=str(OUT))
    args = parser.parse_args(argv)
    report = scan_repository(Path(args.root).resolve())
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"secrets scan: {report['scanned_files']} files, "
        f"{len(report['findings'])} finding(s)"
    )
    for finding in report["findings"][:20]:
        print(f"  {finding['path']}:{finding['line']} [{finding['rule']}] {finding['masked']}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
