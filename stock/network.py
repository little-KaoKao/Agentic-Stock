"""只通过已有本机 HTTP CONNECT 代理访问白名单内的公开 HTTPS 资源。"""

from __future__ import annotations

import http.client
import ipaddress
import json
import os
import ssl
from urllib.parse import urlsplit

ALLOWED = frozenset(
    {
        "web.ifzq.gtimg.cn",
        "fund.eastmoney.com",
        "fundf10.eastmoney.com",
        "api.fund.eastmoney.com",
        "www.csindex.com.cn",
        "oss-ch.csindex.com.cn",
        "www.huatai-pb.com",
        "www.chinaamc.com",
        "www.sse.com.cn",
        "query.sse.com.cn",
        "www.szse.cn",
        "disc.static.szse.cn",
    }
)


class OfflineError(ValueError):
    """失败时保留历史数据。"""


def is_offline() -> bool:
    return os.getenv("STOCK_OFFLINE", "").strip().casefold() in {"1", "true", "yes", "on"}


def proxy_address() -> tuple[str, int]:
    if is_offline():
        raise OfflineError("已启用离线模式，仅使用本地快照。")
    raw = next((os.environ[k] for k in ("STOCK_PROXY", "HTTPS_PROXY", "HTTP_PROXY") if os.getenv(k)), "")
    if not raw and os.name == "nt":
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
            ) as key:
                if winreg.QueryValueEx(key, "ProxyEnable")[0]:
                    raw = winreg.QueryValueEx(key, "ProxyServer")[0]
                    if "=" in raw:
                        mapping = dict(s.split("=", 1) for s in raw.split(";") if "=" in s)
                        raw = mapping.get("https") or mapping.get("http") or ""
        except OSError:
            pass
    try:
        uri = urlsplit(raw if "://" in raw else "http://" + raw)
        host = "127.0.0.1" if uri.hostname == "localhost" else uri.hostname
        if (
            uri.scheme == "http"
            and host
            and ipaddress.ip_address(host).is_loopback
            and uri.port
            and not uri.username
            and not uri.password
            and not uri.query
            and not uri.fragment
            and uri.path in ("", "/")
        ):
            return host, uri.port
    except (TypeError, ValueError):
        pass
    raise OfflineError("没有可用的本机 HTTP 代理设置，已停用下载。不会尝试直连。")


def fetch(
    url: str,
    *,
    referer: str = "",
    timeout: float = 16,
    limit: int = 15_000_000,
    allowed=ALLOWED,
    json_body: bytes | None = None,
) -> bytes:
    dest = urlsplit(url)
    if (
        dest.scheme != "https"
        or dest.hostname not in allowed
        or dest.port not in (None, 443)
        or dest.username
        or dest.password
        or dest.fragment
    ):
        raise ValueError("仅接受已登记的公开 HTTPS 数据源。")
    if json_body is not None:
        if (
            url != "https://www.szse.cn/api/disc/announcement/annList"
            or not isinstance(json_body, bytes)
            or not 1 <= len(json_body) <= 1024
        ):
            raise ValueError("仅允许深交所公告检索端点使用小型查询。")
        try:
            params = json.loads(json_body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            raise ValueError("公告检索参数须为 JSON 对象。") from None
        if not isinstance(params, dict) or not params:
            raise ValueError("公告检索参数须为 JSON 对象。")
    host, port = proxy_address()
    # Socket target is the numeric local address. The proxy resolves only the CONNECT destination.
    conn = http.client.HTTPSConnection(host, port, timeout=timeout, context=ssl.create_default_context())
    try:
        conn.set_tunnel(dest.hostname, 443)
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/132.0.0.0 Safari/537.36",
            "Accept": "*/*",
            "Accept-Encoding": "identity",
            "Connection": "close",
        }
        if referer:
            headers["Referer"] = referer
        path = (dest.path or "/") + ("?" + dest.query if dest.query else "")
        if json_body is None:
            conn.request("GET", path, headers=headers)
        else:
            headers["Content-Type"] = "application/json"
            conn.request("POST", path, body=json_body, headers=headers)
        response = conn.getresponse()
        if response.status != 200:
            raise OfflineError(f"{dest.hostname} 返回 HTTP {response.status}，保留上次快照。")
        data = response.read(limit + 1)
        if not data or len(data) > limit:
            raise OfflineError("上游响应为空或超出大小限制，已隔离。")
        return data
    except (OSError, http.client.HTTPException) as exc:
        raise OfflineError(f"代理或 {dest.hostname} 不可达（{type(exc).__name__}），未直连。") from None
    finally:
        conn.close()
