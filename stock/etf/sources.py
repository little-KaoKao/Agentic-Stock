"""Exchange-only ETF share downloads. No ambient direct HTTP or system DNS for remote hosts."""

from __future__ import annotations

import hashlib
import http.client
import json
import re
import ssl
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import urlencode, urlsplit

from ..network import OfflineError, is_offline, proxy_address

CN = timezone(timedelta(hours=8))
SH_REPORT = "COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L"
SZ_REPORT = "scsj_fund_jjgm"
PAGES = {
    "SH": "https://www.sse.com.cn/assortment/fund/list/etfinfo/scale/",
    "SZ": "https://www.szse.cn/market/fund/volume/etf/index.html",
}
ENDPOINTS = {
    "SH": "https://query.sse.com.cn/commonQuery.do",
    "SZ": "https://www.szse.cn/api/report/ShowReport/data",
}
NAMES = {"SH": "上交所基金规模", "SZ": "深交所 ETF 规模"}
SOURCES = [
    {
        "market": market,
        "name": NAMES[market],
        "url": PAGES[market],
        "endpoint": ENDPOINTS[market],
        "field": field,
        "report": report,
        "unit": "万份",
        "multiplier": 10000,
    }
    for market, field, report in [("SH", "TOT_VOL", SH_REPORT), ("SZ", "current_size", SZ_REPORT)]
]


SOURCES[1]["history"] = {
    "endpoint": "https://www.szse.cn/api/report/ShowReport",
    "mode": "xlsx+json",
    "unit": "份",
    "field": "基金规模(份)",
    "conversion": "原始份数按百份截断，与网页万份精度一致。以元数据总数和首页逐只核验。",
}


class Unavailable(RuntimeError):
    """No safe connection to source, network failure, or deliberate pause."""


class InvalidReport(ValueError):
    """Unpublished, incomplete or changed response layout. Never promote partial data."""


class Pending(InvalidReport):
    """Expected report absent or empty."""


def now() -> datetime:
    return datetime.now(CN)


def stamp() -> str:
    return now().isoformat(timespec="seconds")


def offline() -> bool:
    return is_offline()


def proxy() -> tuple[str, int]:
    """Share the app's fail-closed selection of loopback HTTP proxy."""
    try:
        return proxy_address()
    except OfflineError as exc:
        raise Unavailable(str(exc)) from None


def page_url(market: str, day: str, page: int) -> str:
    if market == "SH":
        params = {
            "isPagination": "true",
            "sqlId": SH_REPORT,
            "STAT_DATE": day,
            "pageHelp.pageSize": 2000,
            "pageHelp.pageNo": page,
            "pageHelp.beginPage": page,
            "pageHelp.endPage": page,
            "pageHelp.cacheSize": 1,
        }
    else:
        params = {
            "SHOWTYPE": "JSON",
            "CATALOGID": SZ_REPORT,
            "jjlb": "ETF",
            "txtStart": day,
            "txtEnd": day,
            "PAGENO": page,
        }
    return ENDPOINTS[market] + "?" + urlencode(params)


SZ_EXPORT = "https://www.szse.cn/api/report/ShowReport?"
SH_CATALOG = "https://query.sse.com.cn/commonSoaQuery.do?"
SZ_CATALOG = "https://fund.szse.cn/api/report/ShowReport"
SH_CATALOG_REF = "https://www.sse.com.cn/assortment/fund/list/"
SZ_CATALOG_REF = "https://fund.szse.cn/marketdata/etf/"


def export_url(day: str) -> str:
    return SZ_EXPORT + urlencode(
        {
            "SHOWTYPE": "xlsx",
            "CATALOGID": SZ_REPORT,
            "jjlb": "ETF",
            "txtStart": day,
            "txtEnd": day,
            "TABKEY": "tab1",
        }
    )


class Transport:
    """Rate-limited HTTPS over a local tunnel. Never follow redirects or honour NO_PROXY."""

    def __init__(self, interval: float = 0.55):
        self._next = 0.0
        self._interval = interval
        self._context = ssl.create_default_context()

    def __call__(self, market: str, url: str) -> bytes:
        referer = PAGES[market]
        if market == "SH" and url.startswith(SH_CATALOG):
            referer = SH_CATALOG_REF
        elif market == "SZ" and url.startswith((SZ_CATALOG + "?", SZ_CATALOG + "/data?")):
            referer = SZ_CATALOG_REF
        elif not (
            url.startswith(ENDPOINTS[market] + "?") or (market == "SZ" and url.startswith(SZ_EXPORT))
        ):
            raise Unavailable("仅支持交易所报表地址。")
        parsed = urlsplit(url)
        headers = {
            "Accept": "application/json,*/*",
            "Referer": referer,
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
            ),
        }
        for attempt in range(3):
            host, port = proxy()
            delay = self._next - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self._next = time.monotonic() + self._interval
            conn = http.client.HTTPSConnection(host, port, timeout=12, context=self._context)
            conn.set_tunnel(parsed.hostname, 443)
            try:
                conn.request("GET", parsed.path + "?" + parsed.query, headers=headers)
                resp = conn.getresponse()
                if resp.status == 200:
                    data = resp.read(4_000_001)
                    if len(data) > 4_000_000:
                        raise InvalidReport("报表响应过大。")
                    return data
                if resp.status not in (502, 503, 504):
                    raise Unavailable(f"{NAMES[market]} HTTP {resp.status}，本次未更新。")
                reason = f"HTTP {resp.status}"
            except (OSError, http.client.HTTPException) as exc:
                reason = type(exc).__name__
                if isinstance(exc, (ConnectionRefusedError, ssl.SSLCertVerificationError)):
                    break
            finally:
                conn.close()
            if attempt < 2:
                time.sleep(1.5 * (2**attempt))
        raise Unavailable(f"{NAMES[market]} 经本机代理请求失败（{reason}），未尝试直连。")


@dataclass(frozen=True)
class Page:
    number: int
    pages: int
    size: int
    total: int
    rows: list[dict]


def _quantity(raw: str) -> int:
    # A displayed 0.01 万份 equals 100 shares. No float round trips, no second conversion.
    raw = str(raw).strip()
    if not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]{1,4})?", raw):
        raise InvalidReport("份额不是有效的非负数。")
    value = Decimal(raw.replace(",", ""))
    if value > 10**10:
        raise InvalidReport("份额量级异常，请核对原始单位。")
    return int(value * 10000)


def _page_count(value) -> int:
    if not re.fullmatch(r"[0-9]{1,7}", str(value)):
        raise InvalidReport("分页元数据格式异常。")
    return int(value)


def decode(market: str, day: str, number: int, body: bytes) -> Page:
    """Validate each page and normalize both sources to integer shares, retaining raw fields."""
    try:
        payload = json.loads(body, parse_float=Decimal)
        if market == "SH":
            if (
                payload.get("sqlId") != SH_REPORT
                or payload.get("actionErrors")
                or payload.get("fieldErrors")
            ):
                raise InvalidReport("上交所报表编号或返回状态异常。")
            meta = payload["pageHelp"]
            pno, pages, size, total = (
                _page_count(meta[k]) for k in ("pageNo", "pageCount", "pageSize", "total")
            )
            data = payload["result"]
            keys = ("SEC_CODE", "SEC_NAME", "STAT_DATE", "TOT_VOL")
            if any(k in payload and payload[k] not in ("万份", None, "") for k in ("unit", "UNIT")):
                raise InvalidReport("上交所份额单位已变化。")
        else:
            if not isinstance(payload, list) or len(payload) != 1:
                raise InvalidReport("深交所返回表格数量异常。")
            meta, data = payload[0]["metadata"], payload[0]["data"]
            pno, pages, size, total = (
                _page_count(meta[k]) for k in ("pageno", "pagecount", "pagesize", "recordcount")
            )
            label = re.sub(r"<[^>]*>|\s+", "", meta["cols"]["current_size"])
            label = label.replace("（", "(").replace("）", ")")
            if meta["catalogid"] != SZ_REPORT or label not in {"基金规模(万份)", "万份"}:
                raise InvalidReport("深交所报表编号或份额单位异常。")
            for item in meta.get("conditions", []):
                if item.get("name") == "jjlb" and item.get("defaultValue") != "ETF":
                    raise InvalidReport("深交所返回的基金类别非 ETF。")
            keys = ("fund_code", "security_short_name", "size_date", "current_size")
        if number == 1 and total == 0 and not data:
            raise Pending(f"{day} {NAMES[market]} 为空，可能尚未披露。")
        if not (
            total
            and data
            and 0 < size <= 10000
            and 0 < pages <= 500
            and pages == (total + size - 1) // size
            and pno == number
            and 0 < number <= pages
            and isinstance(data, list)
            and len(data) == min(size, total - size * (number - 1))
        ):
            raise InvalidReport(f"第 {number} 页记录数、页号或总数异常。")
        rows = []
        for item in data:
            code, name, stat, q = (str(item[key]).strip() for key in keys)
            if stat != day:
                raise InvalidReport(f"第 {number} 页所属日与请求日期不符。")
            if not re.fullmatch(r"[0-9]{6}", code) or not name or name == "None" or len(name) > 100:
                raise InvalidReport(f"第 {number} 页产品身份异常。")
            if any(item.get(k) not in (None, "", "万份") for k in ("unit", "UNIT", "TOT_VOL_UNIT")):
                raise InvalidReport("原始单位不再是万份。")
            rows.append(
                {
                    "code": code,
                    "name": name,
                    "shares": _quantity(q),
                    "category": item.get("ETF_TYPE"),
                    "page": number,
                    "raw": json.dumps(item, ensure_ascii=False, separators=(",", ":"), default=str),
                }
            )
        return Page(pno, pages, size, total, rows)
    except InvalidReport:
        raise
    except (KeyError, IndexError, AttributeError, TypeError, ValueError, RecursionError) as exc:
        raise InvalidReport(f"{NAMES[market]} 第 {number} 页结构变化或格式错误。") from exc


def digest(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()
