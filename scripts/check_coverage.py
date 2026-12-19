"""按语句/分支分别设置覆盖率门槛，避免综合百分比掩盖分支回退。"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--min-statements", type=float, default=85.0)
    parser.add_argument("--min-branches", type=float, default=75.0)
    parser.add_argument("--include", default="app/*")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "coverage.json"
        completed = subprocess.run(
            [
                sys.executable, "-m", "coverage", "json",
                "--include", args.include, "-o", str(report),
            ],
            check=False,
        )
        if completed.returncode != 0 or not report.exists():
            print("先运行 coverage run --branch --source=app -m pytest ...", file=sys.stderr)
            return 2
        totals = json.loads(report.read_text(encoding="utf-8"))["totals"]

    statements = float(totals["percent_statements_covered"])
    branches = float(totals["percent_branches_covered"])
    combined = float(totals["percent_covered"])
    print(
        f"语句覆盖 {statements:.2f}%（门槛 {args.min_statements:.2f}%）；"
        f"分支覆盖 {branches:.2f}%（门槛 {args.min_branches:.2f}%）；"
        f"综合 {combined:.2f}%"
    )
    failed = False
    if statements < args.min_statements:
        print(f"FAIL: 语句覆盖低于 {args.min_statements:.2f}%", file=sys.stderr)
        failed = True
    if branches < args.min_branches:
        print(f"FAIL: 分支覆盖低于 {args.min_branches:.2f}%", file=sys.stderr)
        failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
