"""浏览器请求的同源判断：HTTP 与 WebSocket 共用同一口径。"""

from __future__ import annotations

from urllib.parse import urlsplit


def origin_matches_host(origin: str | None, host: str | None) -> bool:
    """Origin 必须是 http/https 且主机（含端口）与当前请求 Host 完全一致。

    不信任网关自动回显的 CORS 头；即使平台把任意 Origin 写进
    Access-Control-Allow-Origin，本应用仍拒绝携带该 Origin 的实际请求。
    非浏览器客户端通常不带 Origin，仍按原有 Cookie/Bearer/CSRF 规则处理。
    """
    if not origin or not host:
        return False
    try:
        parsed = urlsplit(origin)
        parsed_hostname = parsed.hostname
    except ValueError:
        return False
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or not parsed_hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        return False
    return parsed.netloc.strip().lower() == str(host).strip().lower()


def http_origin_allowed(
    origin: str | None, host: str | None, sec_fetch_site: str | None = None
) -> bool:
    """HTTP 请求是否可继续。

    同源 Host 直接放行；反向代理改写 Host 时，浏览器仍会发送不可由页面脚本
    伪造的 Sec-Fetch-Site: same-origin，可作为同源兜底。跨站/同站子域分别是
    cross-site/same-site，都不放行；没有 Origin 的 CLI/API 客户端按原鉴权规则处理。
    """
    if not origin:
        return True
    if origin_matches_host(origin, host):
        return True
    return (sec_fetch_site or "").strip().lower() == "same-origin"
