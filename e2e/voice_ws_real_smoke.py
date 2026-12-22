# -*- coding: utf-8 -*-
"""T-192：真实 Windows 本机语音引擎 → /ws/voice → 文本/回复（无 stub）。"""

from __future__ import annotations

import base64
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

from _support import BASE
from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parents[1]
WAV = ROOT / "tests" / "fixtures" / "voice_zh.wav"
sys.path.insert(0, str(ROOT))
from app.services import local_speech  # noqa: E402


def api(method: str, path: str, body=None, token=None):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    with urllib.request.urlopen(request, timeout=20) as response:
        text = response.read().decode("utf-8")
        return json.loads(text) if text else None


def main() -> None:
    if not local_speech.available():
        print("SKIP: 本机没有可用的本地语音识别引擎（System.Speech 仅 Windows），跳过真实语音 E2E")
        raise SystemExit(77)
    username = "voicewsreal" + str(int(time.time() * 1000))[-8:]
    token = api("POST", "/api/auth/register", {"username": username, "password": "secret123"})["access_token"]
    wav = WAV.read_bytes()
    audio_b64 = base64.b64encode(wav).decode("ascii")
    ws_base = BASE.replace("http://", "ws://").replace("https://", "wss://")
    url = ws_base + "/ws/voice?token=" + urllib.parse.quote(token)
    with connect(url, open_timeout=20, close_timeout=5, proxy=None) as websocket:
        websocket.send(json.dumps({"type": "audio", "audio_base64": audio_b64, "mime_type": "audio/wav"}))
        transcript = json.loads(websocket.recv(timeout=60))
        assert transcript["type"] == "transcript", transcript
        assert transcript["text"] == "今天吃什么", transcript
        reply = json.loads(websocket.recv(timeout=30))
        assert reply["type"] == "reply", reply
        assert isinstance(reply.get("answer"), str) and reply["answer"]
        assert "mode" in reply and "sources" in reply
        print("PASS: real local Windows speech -> /ws/voice -> transcript '今天吃什么' -> recipe reply")
        websocket.send(json.dumps({"type": "ping"}))
        assert json.loads(websocket.recv(timeout=10)) == {"type": "pong"}


if __name__ == "__main__":
    main()
