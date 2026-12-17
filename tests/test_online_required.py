"""在线使用模式：页面可本地打开；断网时全局门禁锁定；联网检测用于恢复。"""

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
    assert "需要联网" in offline.json()["message"]


def test_offline_gate_present_on_all_pages() -> None:
    for url in ("/ui", "/ui/profile", "/ui/recipe/1", "/ui/settings"):
        html = client.get(url).text
        assert 'id="offlineGate"' in html
        assert 'aria-modal="true"' in html
        assert 'id="offlineTitle"' in html
        assert 'id="offlineRetryBtn"' in html
        assert 'id="offlineRetryStatus"' in html
        assert '/static/online-gate.js' in html
    assert client.get("/static/online-gate.js").status_code == 200


def test_gate_script_checks_connectivity_and_blocks_content() -> None:
    js = client.get("/static/online-gate.js").text
    for token in (
        "navigator.onLine",
        'fetch("/api/connectivity"',
        "setOffline",
        "inert = offline",
        "addEventListener(\"offline\"",
        "addEventListener(\"online\"",
        "gate.hidden = !offline",
    ):
        assert token in js
    assert "FridgeChef 需要联网才能使用" in client.get("/ui").text
    settings = client.get("/ui/settings").text
    assert "需要联网" in settings
    assert "页面可以离线打开" in settings


def test_static_pages_do_not_load_remote_assets() -> None:
    static = Path(__file__).resolve().parents[1] / "app" / "static"
    for page in ("chat.html", "profile.html", "recipe.html", "settings.html"):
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


def test_no_server_offline_shell_opens_but_is_locked() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "offline.html").read_text(encoding="utf-8")
    assert '<div id="offlineGate"' in html
    assert 'class="offline-gate"' in html
    assert "hidden" not in html.split('<div id="offlineGate"', 1)[1].split(">", 1)[0]
    assert "当前没有可用服务器" in html
    assert '<main class="page-shell" inert>' in html
    assert 'disabled></textarea>' in html
    assert 'type="submit" disabled' in html
    assert "<script" not in html
    assert 'href="app/static/chat.css"' in html

    setup = (root / "open_offline.bat").read_bytes()
    assert setup.count(b"\r\n") == setup.count(b"\n")
    assert all(byte < 128 for byte in setup)
    assert b"offline.html" in setup
