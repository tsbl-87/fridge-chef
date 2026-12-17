"""运行时联网检测：页面可离线打开，但功能需要网络。"""

from __future__ import annotations

import socket

_CHECK_HOSTS = (
    ("api.deepseek.com", 443),
    ("www.baidu.com", 443),
)


def is_online(timeout: float = 1.5) -> bool:
    """能连上任一公网 HTTPS 主机就算在线；不发业务数据、不做 DNS 以外的事。"""
    for host, port in _CHECK_HOSTS:
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False
