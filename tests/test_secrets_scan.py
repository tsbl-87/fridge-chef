"""T-155 秘密扫描：能识别常见密钥模式、占位示例放行、仓库扫描当前无 finding。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# 不能 `from scripts import secrets_check`：Python314 的 site-packages 里有个同名 scripts 包会遮蔽仓库目录。
_spec = importlib.util.spec_from_file_location(
    "fridgechef_secrets_check", ROOT / "scripts" / "secrets_check.py"
)
assert _spec and _spec.loader
secrets_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(secrets_check)


def test_scan_text_detects_common_secret_shapes_and_masks() -> None:
    # 拼接构造，避免测试源码本身被扫描器当成真密钥。
    text = (
        "OPENAI_API_KEY=sk-" + "1" * 36 + "\n"
        "token ghp_" + "2" * 36 + "\n"
        "AKIA" + "3" * 16 + "\n"
    )
    findings = secrets_check.scan_text(text)
    rules = {rule for _, rule, _ in findings}
    assert {"openai_like", "github_token", "aws_access_key"} <= rules
    masked = " ".join(value for _, _, value in findings)
    assert "1234567890abcdef" not in masked
    assert "…" in masked


def test_scan_text_allows_obvious_placeholders_and_clean_text() -> None:
    assert secrets_check.scan_text("OPENAI_API_KEY=replace-me-with-your-key-1234567890") == []
    assert secrets_check.scan_text("这是普通说明文字，没有任何密钥。") == []


def test_scan_repository_current_tree_has_no_findings(tmp_path) -> None:
    root = Path(__file__).resolve().parents[1]
    # 2026-12-21：扫描范围扩到数据、文档与评测目录（此前这三类被 SKIP_DIRS 整块跳过）。
    for folder in ("data", "docs", "evaluation"):
        assert folder not in secrets_check.SKIP_DIRS
    report = secrets_check.scan_repository(root)
    assert report["scanned_files"] > 50
    assert report["findings"] == []
    assert report["passed"] is True

    # 用临时仓库验证“发现即失败”的路径和 redaction 落盘
    (tmp_path / "leak.py").write_text(
        'key = "sk-' + "4" * 36 + '"\n', encoding="utf-8"
    )
    bad = secrets_check.scan_repository(tmp_path)
    assert bad["passed"] is False and bad["findings"][0]["path"] == "leak.py"
    assert "1234567890abcdef" not in json.dumps(bad, ensure_ascii=False)
