"""数据溯源脚本可调用性：三份脚本有 CLI --help，不硬编码本机用户目录，不要求网络/Key。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ("fdc_index.py", "fdc_match.py", "apply_fdc_sources.py")


def test_fdc_scripts_expose_cli_without_hardcoded_user_paths() -> None:
    for name in SCRIPTS:
        path = ROOT / "scripts" / "data" / name
        assert path.exists()
        text = path.read_text(encoding="utf-8")
        assert "C:\\Users\\" not in text and "/c/Users/" not in text
        proc = subprocess.run([sys.executable, str(path), "--help"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        assert proc.returncode == 0, proc.stderr
        assert "usage" in proc.stdout.lower()
