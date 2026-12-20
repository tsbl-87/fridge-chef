"""FridgeChef 本地启动器：只监听本机回环地址并自动打开浏览器；联网与 AI 能力按 .env 配置。"""

from __future__ import annotations

import argparse
import threading
import time
import urllib.error
import urllib.request
import webbrowser


def _health_url(port: int) -> str:
    return f"http://127.0.0.1:{port}/api/health"


def _is_running(port: int) -> bool:
    try:
        with urllib.request.urlopen(_health_url(port), timeout=1) as response:
            return response.status == 200
    except (OSError, urllib.error.URLError):
        return False


def _open_when_ready(port: int, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _is_running(port):
            webbrowser.open(f"http://127.0.0.1:{port}/ui")
            return
        time.sleep(0.25)
    print(f"服务还没有就绪，请稍后手动打开 http://127.0.0.1:{port}/ui")


def main() -> None:
    parser = argparse.ArgumentParser(description="启动 FridgeChef（仅本机离线）")
    parser.add_argument("--port", type=int, default=8000, help="本机端口，默认 8000")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    args = parser.parse_args()
    if args.port < 1 or args.port > 65535:
        parser.error("端口必须在 1 到 65535 之间")

    url = f"http://127.0.0.1:{args.port}/ui"
    if _is_running(args.port):
        print(f"FridgeChef 已经在本机运行：{url}")
        if not args.no_browser:
            webbrowser.open(url)
        return

    if not args.no_browser:
        threading.Thread(
            target=_open_when_ready, args=(args.port,), daemon=True
        ).start()

    import uvicorn

    print(f"FridgeChef 本地服务：http://127.0.0.1:{args.port}/ui")
    print("仅监听本机回环地址 127.0.0.1；页面需要联网，且按 .env 配置可能调用外部大模型/联网搜索/第三方视觉模型。")
    print("照片、视频、健康档案与医嘱等数据的外发范围以隐私告知和实际配置为准；未配置模型 Key 时不会自动外发。")
    # 默认 Uvicorn access log 会记录完整 query（含 ?token=），改用应用自己的脱敏访问日志。
    uvicorn.run("app.main:app", host="127.0.0.1", port=args.port, reload=False, access_log=False)


if __name__ == "__main__":
    main()
