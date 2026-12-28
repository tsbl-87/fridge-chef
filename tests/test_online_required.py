"""打开网页即可使用：联网状态只做标记，不再显示门禁、不再锁定任何区域。"""

import re
from pathlib import Path

from fastapi.testclient import TestClient

import app.main as main_module
from app.main import app

client = TestClient(app)


def test_connectivity_endpoint_reports_online_and_offline(monkeypatch) -> None:
    monkeypatch.setattr(main_module, "is_online", lambda: True)
    online = client.get("/api/connectivity")
    assert online.status_code == 200
    assert online.json()["online"] is True

    monkeypatch.setattr(main_module, "is_online", lambda: False)
    offline = client.get("/api/connectivity")
    assert offline.status_code == 200
    assert offline.json()["online"] is False
    assert "离线" in offline.json()["message"]
    assert "页面照常可用" in offline.json()["message"]


def test_gate_markup_is_hidden_by_default_on_all_pages() -> None:
    for url in ("/ui", "/ui/profile", "/ui/recipe/1", "/ui/settings"):
        html = client.get(url).text
        # 结构保留（避免动 12 个页面），但默认隐藏且永远不会被脚本显示。
        assert re.search(r'id="offlineGate"[^>]*\bhidden\b', html), url
        assert '/static/online-gate.js' in html
    assert client.get("/static/online-gate.js").status_code == 200


def test_connectivity_script_only_marks_state() -> None:
    js = client.get("/static/online-gate.js").text
    for token in (
        "navigator.onLine",
        'fetch("/api/connectivity"',
        "dataset.connectivity",
        'addEventListener("offline"',
        'addEventListener("online"',
    ):
        assert token in js
    # 页面不再被锁定：无 inert、无焦点陷阱、无全屏门禁切换。
    for forbidden in ("inert", "trapTab", "gate.hidden", "setBackgroundInert", "offlineRetryBtn"):
        assert forbidden not in js, forbidden


def test_shared_nav_does_not_inert_aside_on_offline() -> None:
    js = client.get("/static/app-nav.js").text
    assert "aside.inert" not in js
    assert "document.body.prepend(aside)" in js


def test_static_pages_do_not_load_remote_assets() -> None:
    static = Path(__file__).resolve().parents[1] / "app" / "static"
    for page in ("chat.html", "health.html", "fitness.html", "recipes.html", "recipe.html", "settings.html"):
        html = (static / page).read_text(encoding="utf-8")
        assert 'src="http' not in html
        assert 'src="//' not in html
        assert 'href="http' not in html
        assert 'href="//' not in html
        assert "cdn.jsdelivr.net" not in html


def test_local_launcher_files_exist_and_loopback_only() -> None:
    root = Path(__file__).resolve().parents[1]
    launcher = (root / "run_local.py").read_text(encoding="utf-8")
    batch_bytes = (root / "start_local.bat").read_bytes()
    batch = batch_bytes.decode("ascii")
    assert 'host="127.0.0.1"' in launcher
    assert "127.0.0.1" in launcher
    assert "run_local.py" in batch
    # cmd.exe 对 LF-only / 无 BOM 的 UTF-8 批处理会解析错（曾导致双击启动失败）
    assert batch_bytes.count(b"\r\n") == batch_bytes.count(b"\n")
    assert all(byte < 128 for byte in batch_bytes)
