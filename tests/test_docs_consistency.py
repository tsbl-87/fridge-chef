"""T-190：当前基线数字与任务计数必须有单一事实源，文档之间不能各说各话。"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from app.services.prompt_registry import PROMPT_ID, prompt_metadata

ROOT = Path(__file__).resolve().parents[1]


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def test_task_counts_match_task_list_and_readme() -> None:
    rows = [line for line in _read("docs/03-任务清单.md").splitlines() if line.startswith("| T-")]
    counts = Counter(row.split("|")[-2].strip()[0] for row in rows)
    assert len(rows) == counts["☑"] + counts["◐"] + counts["⊘"] + counts["☐"]
    state = next(line for line in _read("docs/03-任务清单.md").splitlines() if line.startswith("| 状态 |"))
    done, total = map(int, re.search(r"已完成 (\d+) / (\d+) 条", state).groups())
    assert done == counts["☑"] and total == len(rows)
    closure = next(line for line in _read("README.md").splitlines() if "最终验证" in line)
    missing = re.search(r"任务清单 (\d+)/(\d+) 完成、(\d+) ◐、(\d+) ☐", closure)
    assert missing
    assert tuple(map(int, missing.groups())) == (done, total, counts["◐"], counts["☐"])


def test_latest_verification_numbers_match_readme_and_docs() -> None:
    closure = next(line for line in _read("README.md").splitlines() if "最终验证" in line)
    latest = next(line for line in _read("docs/19-差距收口清单-2026-12-19.md").splitlines() if "**最新验证" in line)
    readme = re.search(
        r"最终验证 (\d+) passed / 语句 ([\d.]+)% / 分支 ([\d.]+)% / 综合 ([\d.]+)% / E2E (\d+)/(\d+)",
        closure,
    )
    current = re.search(
        r"\*\*(\d+) passed\*\*；语句 ([\d.]+)% / 分支 ([\d.]+)% / 综合 ([\d.]+)%；\*\*E2E (\d+)/(\d+)\*\*",
        latest,
    )
    assert readme and current and readme.groups() == current.groups()
    passed, statement, branch, combined, e2e, e2e_total = readme.groups()
    assert f"{passed} passed" in _read("docs/21-交付包与答辩.md")
    assert f"语句 {statement}%、分支 {branch}%、E2E {e2e}/{e2e_total}" in _read("docs/21-交付包与答辩.md")
    assert f"**{passed} passed**" in _read("docs/验收记录.md")
    assert f"E2E **{e2e}/{e2e_total}**" in _read("docs/验收记录.md")


def test_evaluation_readme_points_at_registered_prompt() -> None:
    meta = prompt_metadata()
    text = _read("evaluation/README.md")
    assert PROMPT_ID in text and meta["file"] in text
    assert meta["sha256"] in _read("evaluation/results/latest.json")
