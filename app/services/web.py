"""实时联网：搜索结果 + 公开网页正文（T-81 / FR-16，标准库解析，不依赖第三方解析库）。"""

from __future__ import annotations

import html
import ipaddress
import re
import socket
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlparse

import httpcore
import httpx

from app.config import settings

SEARCH_URL = "https://cn.bing.com/search"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"

_shared_web_client: httpx.Client | None = None


_pin_context = threading.local()


class _PinnedNetworkBackend(httpcore.SyncBackend):
    """用线程内 host → 已校验 IP 的映射建 TCP 连接，堵住 DNS rebinding 的第二次解析窗口。

    httpcore 的连接池和 TLS 仍用原 host 作为 key/SNI/证书校验对象（Host 头也保持原值），
    只有最终 socket 连接地址使用 _validate_url_with_pin() 当时解析并校验过的 IP。
    """

    def connect_tcp(
        self,
        host: Any,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> Any:
        host_text = host.decode("ascii") if isinstance(host, bytes) else str(host)
        pinned = _current_pin(host_text)
        if pinned is not None:
            host = pinned
        return super().connect_tcp(
            host,
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )


def _current_pin(host: str) -> str | None:
    pins = getattr(_pin_context, "pins", None)
    if not pins:
        return None
    return pins.get(host)


@contextmanager
def _pinned_ip(host: str, ip: str) -> Iterator[None]:
    """当前线程中把 host 的连接固定到 ip；退出恢复（只影响本线程的这一次请求）。"""
    pins = getattr(_pin_context, "pins", None)
    if pins is None:
        pins = {}
        _pin_context.pins = pins
    previous = pins.get(host)
    pins[host] = ip
    try:
        yield
    finally:
        if previous is None:
            pins.pop(host, None)
        else:
            pins[host] = previous


def create_shared_web_client() -> httpx.Client:
    """进程级共享同步 client：Bing 搜索 / 网页抓取复用 keep-alive 连接。

    传输层换成带 _PinnedNetworkBackend 的连接池：fetch_webpage 每次校验 URL 后把
    选定的公网 IP 放进线程本地映射，连接时直接用该 IP，不再二次 DNS 解析。
    """
    transport = httpx.HTTPTransport(
        limits=httpx.Limits(
            max_connections=max(1, settings.http_pool_max_connections),
            max_keepalive_connections=max(0, settings.http_pool_max_keepalive),
        ),
    )
    transport._pool._network_backend = _PinnedNetworkBackend()
    return httpx.Client(
        timeout=httpx.Timeout(settings.web_timeout_seconds, connect=5.0),
        follow_redirects=False,
        transport=transport,
        headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.5"},
    )


def set_shared_web_client(client: httpx.Client | None) -> None:
    global _shared_web_client
    _shared_web_client = client


def get_shared_web_client() -> httpx.Client | None:
    return _shared_web_client


class WebError(Exception):
    """联网失败 / 不安全的地址 / 无法解析。"""


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(text or "")).strip()


def _resolve_public_ip(host: str, port: int) -> str:
    """解析 host 并校验所有返回地址都是公网 IP，返回选定的一个（连接时钉死这个 IP）。"""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise WebError("域名解析失败") from exc
    chosen: str | None = None
    for info in infos:
        address = info[4][0]
        if not isinstance(address, str):
            continue
        ip_text = address.split("%")[0]
        try:
            ip = ipaddress.ip_address(ip_text)
        except ValueError:
            continue
        if not ip.is_global:
            raise WebError("不能访问内网或本机地址")
        if chosen is None:
            chosen = ip_text
    if chosen is None:
        raise WebError("域名解析失败")
    return chosen


def _validate_url_with_pin(url: str) -> tuple[str, str, str]:
    """只允许公网 http/https，阻止 localhost / 内网 / 云元数据地址；返回 (原 URL, host, 校验过的 IP)。

    fetch_webpage 会把这个 IP 交给 _pinned_ip(host, ip) —— 连接层按该 IP 建 TCP，
    不再第二次解析域名，从而堵住 DNS rebinding（先解析为公网、连接时变成内网）。
    """
    raw = (url or "").strip()
    if not raw:
        raise WebError("URL 不能为空")
    if len(raw) > 2000:
        raise WebError("URL 太长了")
    parsed = urlparse(raw)
    if parsed.scheme.lower() not in {"http", "https"}:
        raise WebError("只支持 http / https 链接")
    if parsed.username or parsed.password:
        raise WebError("URL 不能带账号密码")
    host = parsed.hostname
    if not host:
        raise WebError("URL 缺少主机名")
    low = host.lower().rstrip(".")
    if (
        low == "localhost"
        or low == "metadata.google.internal"
        or low.endswith(".local")
        or low.endswith(".localhost")
        or low.endswith(".internal")
    ):
        raise WebError("不能访问本机或内网地址")
    try:
        port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    except ValueError as exc:
        raise WebError("URL 端口不对") from exc
    ip = _resolve_public_ip(host, port)
    return raw, host, ip


def _validate_url(url: str) -> str:
    return _validate_url_with_pin(url)[0]


def _strip_tags(text: str) -> str:
    return _clean(re.sub(r"<[^>]+>", " ", text or ""))


def _parse_bing_html(text: str, max_results: int) -> list[dict[str, str]]:
    """从 Bing 网页结果里提取标题 / 链接 / 摘要（比 RSS 结果更贴合中文菜谱查询）。"""
    starts = [
        m.start()
        for m in re.finditer(r'<li[^>]*class="[^"]*\bb_algo\b', text, flags=re.I)
    ]
    results: list[dict[str, str]] = []
    seen: set[str] = set()
    for idx, start in enumerate(starts):
        if len(results) >= max_results:
            break
        end = starts[idx + 1] if idx + 1 < len(starts) else len(text)
        block = text[start:end]
        match = re.search(
            r'<h2[^>]*>\s*<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
            block,
            flags=re.S | re.I,
        )
        if not match:
            continue
        link = html.unescape(match.group(1)).strip()
        if link.startswith("/"):
            link = urljoin(SEARCH_URL, link)
        title = _strip_tags(match.group(2))
        if not title or not link.startswith(("http://", "https://")) or link in seen:
            continue
        seen.add(link)
        pm = re.search(r"<p[^>]*>(.*?)</p>", block, flags=re.S | re.I)
        snippet = _strip_tags(pm.group(1)) if pm else ""
        snippet = snippet.split("阅读更多")[0].strip()
        results.append({"title": title[:160], "url": link, "snippet": snippet[:360]})
    return results


def search_web(
    query: str,
    max_results: int = 5,
    *,
    client: httpx.Client | None = None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """通过 Bing 网页结果做实时搜索：返回标题 / 链接 / 摘要 + 抓取时间。"""
    q = (query or "").strip()
    if not q:
        raise WebError("搜索词不能为空")
    if len(q) > 200:
        raise WebError("搜索词太长（最多 200 字）")
    n = max(1, min(int(max_results or 5), 10))
    cli = client if client is not None else get_shared_web_client()
    close_client = False
    if cli is None:
        cli = httpx.Client(
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.5"},
        )
        close_client = True
    try:
        response = cli.get(
            SEARCH_URL,
            params={"q": q, "setlang": "zh-cn"},
            timeout=timeout,
            follow_redirects=True,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise WebError(f"联网搜索失败：{exc}") from exc
    finally:
        if close_client:
            cli.close()
    results = _parse_bing_html(response.text, n)
    return {
        "query": q,
        "engine": "bing_web",
        "fetched_at": _now_iso(),
        "count": len(results),
        "results": results,
    }


class _TextExtractor(HTMLParser):
    """把 HTML 正文变成可读文本；跳过脚本、样式、导航、表单等。"""

    SKIP = {
        "script", "style", "noscript", "svg", "iframe", "nav", "footer",
        "header", "form", "aside", "button", "select", "option", "template",
    }
    BLOCK = {
        "p", "div", "section", "article", "main", "li", "ul", "ol",
        "h1", "h2", "h3", "h4", "h5", "h6", "br", "tr", "table",
        "blockquote", "pre", "figure", "figcaption",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.in_title = False
        self.title_parts: list[str] = []
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in self.SKIP:
            self.skip_depth += 1
        elif tag == "title":
            self.in_title = True
        elif tag in self.BLOCK:
            self.parts.append("\n")
        elif tag == "img" and not self.skip_depth:
            alt = dict(attrs).get("alt")
            if alt:
                self.parts.append(str(alt))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in self.SKIP and self.skip_depth:
            self.skip_depth -= 1
        elif tag == "title":
            self.in_title = False
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title_parts.append(data)
        if not self.skip_depth:
            self.parts.append(data)


def _html_to_text(raw_html: str) -> tuple[str, str]:
    extractor = _TextExtractor()
    try:
        extractor.feed(raw_html)
        extractor.close()
    except Exception:
        # 容错：解析失败就粗略去掉标签和脚本
        text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", raw_html, flags=re.S | re.I)
        text = _strip_tags(text)
        return "", text
    title = _clean("".join(extractor.title_parts))
    text = "".join(extractor.parts)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return title, _clean_block(text)


def _clean_block(text: str) -> str:
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def fetch_webpage(
    url: str,
    *,
    client: httpx.Client | None = None,
    timeout: float = 15.0,
    max_chars: int = 6000,
) -> dict[str, Any]:
    """读取公开网页正文（限制 2.5MB、最多 4 次重定向、默认截断到 6000 字）。"""
    cli = client if client is not None else get_shared_web_client()
    close_client = False
    if cli is None:
        cli = httpx.Client(
            timeout=timeout,
            follow_redirects=False,
            headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.5"},
        )
        close_client = True
    current = (url or "").strip()
    try:
        response: httpx.Response | None = None
        for _ in range(4):
            current, host, pin_ip = _validate_url_with_pin(current)
            try:
                with _pinned_ip(host, pin_ip):
                    response = cli.get(current, timeout=timeout, follow_redirects=False)
            except httpx.HTTPError as exc:
                raise WebError(f"网页抓取失败：{exc}") from exc
            location = response.headers.get("location")
            if response.status_code in {301, 302, 303, 307, 308} and location:
                current = urljoin(current, location)
                continue
            break
        else:
            raise WebError("网页重定向次数太多")
        assert response is not None
        if response.status_code >= 400:
            raise WebError(f"网页返回 HTTP {response.status_code}")
        ctype = (response.headers.get("content-type") or "").lower()
        if not (
            ctype.startswith("text/html")
            or ctype.startswith("application/xhtml+xml")
            or ctype.startswith("text/plain")
        ):
            raise WebError(f"暂不支持这种网页内容：{ctype or '未知类型'}")

        raw = response.content[:2_500_000]
        decoded = raw.decode(response.encoding or "utf-8", errors="replace")
        if "html" in ctype or ctype == "":
            title, content = _html_to_text(decoded)
        else:
            title, content = "", _clean_block(decoded)
        if not content:
            raise WebError("网页里没有提取到可读正文")
        limit = max(200, int(max_chars or 6000))
        return {
            "url": str(response.url),
            "title": title,
            "content": content[:limit],
            "truncated": len(content) > limit,
            "fetched_at": _now_iso(),
        }
    finally:
        if close_client:
            cli.close()
