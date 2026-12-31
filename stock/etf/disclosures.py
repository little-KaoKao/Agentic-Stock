"""沪深基金公告标题和沪市 ETF 申赎清单。显式刷新，离线按披露日期复核。"""

from __future__ import annotations

import json
import re
import time
from datetime import date, datetime, timedelta
from urllib.parse import urlencode
from uuid import uuid4

from .. import base, network
from .calendar import MAX_DATE, MIN_DATE, is_open, shift

ANNOUNCEMENTS = "https://www.sse.com.cn/disclosure/fund/announcement/"
SZ_ANNOUNCEMENTS = "https://www.szse.cn/disclosure/fund/notice/index.html"
PCF_PAGE = "https://www.sse.com.cn/disclosure/fund/etflist/detail.shtml?fundid="
_QUERY = "https://query.sse.com.cn/commonQuery.do?"
_SZ_QUERY = "https://www.szse.cn/api/disc/announcement/annList"
_SZ_FILE = "https://disc.static.szse.cn"
_ANN = "COMMON_PL_JJXX_JJGG_NEW_L"
_PCF = "COMMON_SSE_CP_JJLB_ETFJJGK_GGSGSHQD_JBXX_C"
_SAMPLE = base.ROOT / "evidence" / "disclosures" / "snapshots"
_SIZE, _MAX_PAGES = 25, 20
_KEYWORDS = (
    "折算",
    "拆分",
    "分拆",
    "拆细",
    "合并",
    "份额转换",
    "申购",
    "赎回",
    "申赎",
    "分红",
    "收益分配",
    "停牌",
    "复牌",
    "合同终止",
    "终止上市",
    "清算",
)


def _announcement_url(code, start, end, page):
    return _QUERY + urlencode(
        {
            "isPagination": "true",
            "pageHelp.pageSize": _SIZE,
            "pageHelp.pageNo": page,
            "pageHelp.beginPage": page,
            "pageHelp.cacheSize": 1,
            "pageHelp.endPage": page,
            "type": "inParams",
            "sqlId": _ANN,
            "TITLE": "",
            "SECURITY_CODE": code,
            "BULLETIN_TYPE": "fund01,fund02,fund03,fund04,fund05,fund06",
            "START_DATE": start,
            "END_DATE": end,
            "DATE_DESC": 1,
            "DATE_ASC": "",
            "CODE_DESC": "",
            "CODE_ASC": "",
            "OTHER_TYPE": "",
        }
    )


def _pcf_url(code):
    return _QUERY + urlencode({"isPagination": "false", "FUNDID2": code, "sqlId": _PCF})


def _sz_query(code, start, end, page):
    return {
        "channelCode": ["fundinfoNotice_disc"],
        "stock": [code],
        "seDate": [start, end],
        "pageSize": _SIZE,
        "pageNum": page,
    }


def _download(url, referer, params=None):
    if params is None:
        body = network.fetch(url, referer=referer, limit=512_000)
    else:
        body = network.fetch(url, referer=referer, limit=512_000, json_body=base.dumps(params).encode())
    return {
        "url": url,
        **({"query": params} if params is not None else {}),
        "observed": base.now(),
        "sha256": base.digest(body),
        "body": body.decode("utf-8"),
    }


def _payload(entry, url):
    """Check the same original bytes both online and after restarting offline."""
    if entry["url"] != url or base.digest(entry["body"].encode("utf-8")) != entry["sha256"]:
        raise ValueError("来源或原件摘要不匹配。")
    if datetime.fromisoformat(entry["observed"]).utcoffset() != timedelta(hours=8):
        raise ValueError("缺少上海时区的抓取时间。")
    return json.loads(entry["body"])


def _sh_payload(entry, url, report):
    data = _payload(entry, url)
    if (
        data["sqlId"] != report
        or data["actionErrors"]
        or data["fieldErrors"]
        or data.get("actionMessages")
        or not isinstance(data["result"], list)
    ):
        raise ValueError("上交所返回错误或栏目不匹配。")
    return data


def _notice(day, title, category, url):
    title = base.clean(title, "标题", 600)
    return {
        "date": day,
        "title": title,
        "category": base.clean(category, "类别"),
        "keywords": [word for word in _KEYWORDS if word in title],
        "url": url,
    }


def _sh_page(entry, code, start, end, page):
    data = _sh_payload(entry, _announcement_url(code, start, end, page), _ANN)
    meta, rows = data["pageHelp"], data["result"]
    total = meta["total"]
    if (
        data["isPagination"] != "true"
        or type(total) is not int
        or not 0 <= total <= _SIZE * _MAX_PAGES
        or any(type(meta[key]) is not int for key in ("pageCount", "pageNo", "pageSize"))
        or meta["pageCount"] != (total + _SIZE - 1) // _SIZE
        or meta["pageNo"] != page
        or meta["pageSize"] != _SIZE
        or meta["data"] != rows
        or len(rows) != min(_SIZE, total - (page - 1) * _SIZE)
    ):
        raise ValueError("上交所基金公告分页缺失或总数异常。")
    items = []
    for i, row in enumerate(rows, start=(page - 1) * _SIZE + 1):
        day = base.iso(row["SSEDATE"])
        path = row["URL"]
        prefix = f"/disclosure/fund/announcement/c/new/{day}/{code}_{day.replace('-', '')}_"
        if (
            row["SECURITY_CODE"] != code
            or not start <= day <= end
            or str(row["NUM"]) != str(i)
            or not re.fullmatch(re.escape(prefix) + r"[A-Za-z0-9_-]+\.pdf", path)
        ):
            raise ValueError("公告代码、日期、序号或原文链接异常。")
        items.append(
            _notice(day, row["TITLE"], row["BULLETIN_TYPE_DESC"], "https://www.sse.com.cn" + path)
        )
    return total, items


def _sz_page(entry, code, start, end, page):
    """The SZSE history endpoint returns a count and rows, with no echoed page number."""
    data = _payload(entry, _SZ_QUERY)
    total, rows = data["announceCount"], data["data"]
    if (
        entry["query"] != _sz_query(code, start, end, page)
        or set(data) != {"announceCount", "data"}
        or type(total) is not int
        or not 0 <= total <= _SIZE * _MAX_PAGES
        or not isinstance(rows, list)
        or len(rows) != min(_SIZE, total - (page - 1) * _SIZE)
    ):
        raise ValueError("深交所基金公告分页缺失或总数异常。")
    items = []
    for row in rows:
        stamp = datetime.fromisoformat(row["publishTime"])
        day, codes, path = stamp.date().isoformat(), row["secCode"], row["attachPath"]
        if (
            stamp.strftime("%Y-%m-%d %H:%M:%S") != row["publishTime"]
            or not start <= day <= end
            or not isinstance(codes, list)
            or code not in codes
            or row.get("content") not in (None, "")
            or row["attachFormat"].upper() != "PDF"
            or not re.fullmatch(
                rf"/disc/disk[0-9]{{2}}/finalpage/{day}/[a-f0-9]{{8}}(?:-[a-f0-9]{{4}}){{3}}-[a-f0-9]{{12}}\.pdf",
                path,
                re.IGNORECASE,
            )
        ):
            raise ValueError("深交所公告代码、日期或附件异常。")
        items.append(_notice(day, row["title"], "基金公告", _SZ_FILE + path))
    return total, items


def _announcements(snapshot, code, refresh=False):
    start, end = base.iso(snapshot["start"]), base.iso(snapshot["end"])
    pages = snapshot["pages"]
    if snapshot["code"] != code or snapshot["market"] not in ("SH", "SZ") or not isinstance(pages, list):
        raise ValueError("公告快照身份不符。")
    sz = snapshot["market"] == "SZ"
    parse_page = _sz_page if sz else _sh_page
    items, total = [], None
    for page in range(1, _MAX_PAGES + 1):
        if refresh:
            if page > 1:
                time.sleep(0.65)
            if sz:
                pages.append(_download(_SZ_QUERY, SZ_ANNOUNCEMENTS, _sz_query(code, start, end, page)))
            else:
                pages.append(_download(_announcement_url(code, start, end, page), ANNOUNCEMENTS))
        count, rows = parse_page(pages[page - 1], code, start, end, page)
        if total is not None and count != total:
            raise ValueError("分页查询过程中公告总数发生变化。")
        total = count
        items.extend(rows)
        if len(items) == total:
            if len(pages) != page or len({i["url"] for i in items}) != total:
                raise ValueError("重复公告或额外分页。")
            return sorted(items, key=lambda i: i["date"], reverse=True)
    raise ValueError("公告页数超出单次查询上限，请缩短区间。")


def _pcf(entry, code):
    payload = _sh_payload(entry, _pcf_url(code), _PCF)
    if len(payload["result"]) != 1 or payload["isPagination"] != "false":
        raise ValueError("缺少唯一的申购赎回清单。")
    row = payload["result"][0]
    current = date.fromisoformat(row["TRADING_DAY"])
    day = current.isoformat()
    prior = date.fromisoformat(row["PRE_TRADING_DAY"]).isoformat()
    unit, nav = row["CREATION_REDEMPTION_UNIT"], row["NAV"]
    if (
        row["TRADE_CODE"] != code
        or prior >= day
        or row["TRADING_DAY"] != day.replace("-", "")
        or row["PRE_TRADING_DAY"] != prior.replace("-", "")
        or (MIN_DATE <= current <= MAX_DATE and (not is_open(current) or shift(day, -1) != prior))
        or not re.fullmatch(r"[1-9][0-9]{0,11}", unit)
        or not re.fullmatch(r"[￥¥][0-9]{1,6}\.[0-9]{1,8}", nav)
        or float(nav[1:]) <= 0
    ):
        raise ValueError("申赎清单产品、净值日期或单位异常。")
    # SSE renders NAV in the PRE_TRADING_DAY section and the unit in TRADING_DAY.
    return {
        "day": day,
        "nav_day": prior,
        "nav": float(nav[1:]),
        "unit": int(unit),
        "permission": base.clean(row["CREATION_REDEMPTION"], "申赎状态"),
        "url": PCF_PAGE + code,
        "observed": entry["observed"],
        "sha256": entry["sha256"],
    }


def _save(folder, snapshot):
    """Only publish complete batches. Earlier queries and revisions stay available."""
    folder.mkdir(parents=True, exist_ok=True)
    body = base.dumps(snapshot).encode("utf-8")
    path = folder / f"{snapshot['market']}-{snapshot['code']}-{base.digest(body)}.json"
    tmp = path.with_suffix(f".{uuid4().hex}.tmp")
    try:
        tmp.write_bytes(body)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


_BAD = (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError, RecursionError)


def _cached(folder, market, code, start, end, warnings):
    latest = pcf = None
    invalid = False
    for directory in (folder, _SAMPLE):
        for path in directory.glob(f"{market}-{code}-*.json"):
            try:
                body = path.read_bytes()
                if path.name != f"{market}-{code}-{base.digest(body)}.json":
                    raise ValueError("缓存摘要不符。")
                snap = json.loads(body)
                if snap["code"] != code or snap["market"] != market:
                    raise ValueError("缓存身份不符。")
                if snap["start"] <= start and snap["end"] >= end:
                    rows = _announcements(snap, code)
                    observed = snap["pages"][-1]["observed"]
                    if not latest or observed > latest[0]:
                        latest = observed, rows, snap["pages"]
                if market == "SH" and snap.get("pcf"):
                    item = _pcf(snap["pcf"], code)
                    if start <= item["day"] <= end and (
                        not pcf or (item["day"], item["observed"]) > (pcf["day"], pcf["observed"])
                    ):
                        pcf = item
            except _BAD:
                invalid = True
    if invalid:
        warnings.append("部分公告原件未通过校验，已跳过损坏版本。")
    return latest, pcf


def lookup(code, market=None, start=None, end=None, *, refresh=False):
    """Search a covered date range, inclusive. The SSE PCF endpoint is latest-only."""
    code = str(code).strip()
    if not re.fullmatch(r"[0-9]{6}", code):
        raise ValueError("基金代码须为六位数字。")
    if market is None:
        market = "SZ" if code.startswith("15") else "SH"
    else:
        market = str(market).strip().upper()
    if market not in ("SH", "SZ"):
        raise ValueError("基金公告支持沪市 SH、深市 SZ。")
    if (market == "SH" and code.startswith("15")) or (market == "SZ" and code.startswith("5")):
        raise ValueError("基金代码与所选市场不符，请核对市场和代码。")
    exchange = "上交所" if market == "SH" else "深交所"
    if type(refresh) is not bool:
        raise ValueError("刷新参数须为布尔值。")
    today = base.today()
    end = today if end is None else base.iso(end)
    if not "1990-12-01" <= end <= today:
        raise ValueError("公告截止日须在 1990-12-01 至今天之间。")
    start = (
        (date.fromisoformat(end) - timedelta(days=29)).isoformat() if start is None else base.iso(start)
    )
    if start > end or (date.fromisoformat(end) - date.fromisoformat(start)).days > 365:
        raise ValueError("公告区间须按先后顺序，单次最多 366 个自然日。")
    warnings = []
    folder = base.data_path() / "disclosures"
    latest, pcf = _cached(folder, market, code, start, end, warnings)
    cached = latest is not None
    if refresh:
        snap = {"market": market, "code": code, "start": start, "end": end, "pages": []}
        try:
            rows = _announcements(snap, code, refresh=True)
        except _BAD as exc:
            reason = (
                str(exc)
                if isinstance(exc, network.OfflineError)
                else f"{exchange}公告校验失败或分页不全。"
            )
            warnings.append(reason + (" 已保留并使用归档。" if latest else " 尚无覆盖该区间的归档。"))
        else:
            latest = snap["pages"][-1]["observed"], rows, snap["pages"]
            cached = False
            if market == "SH":
                try:
                    time.sleep(0.65)
                    entry = _download(_pcf_url(code), PCF_PAGE + code)
                    current = _pcf(entry, code)
                    if start <= current["day"] <= end:
                        snap["pcf"] = entry
                        if not pcf or current["day"] >= pcf["day"]:
                            pcf = current
                except _BAD:
                    warnings.append("上交所最新申赎清单未能核实，仅保留可核实的历史清单。")
            try:
                _save(folder, snap)
            except OSError:
                warnings.append("已取得公告，但本次快照保存失败。")
    if not latest:
        warnings.append("本地没有完整覆盖该时段的公告记录。请显式刷新，当前条数未知。")
    if market == "SZ":
        warnings.append("深市仅查询基金公告标题，未接入申赎清单。事项是否发生及生效日期请核对原文。")
    elif not pcf:
        warnings.append("所选时段内没有已核验的申赎清单。上交所该接口仅提供最新一份。")
    elif pcf["day"] != end:
        warnings.append(f"申赎清单只对应 {pcf['day']}，请勿沿用到其他日期。")
    if latest:
        warnings.append("按公告所列披露日筛选，抓取时间仅供追溯。事后补查不能证明盘中已知。")
    warnings.append(
        f"仅检索{exchange}公告标题。未命中不代表没有相关事项，不能据此认定份额变化原因、现金流或买方。"
    )
    items = [i for i in latest[1] if start <= i["date"] <= end] if latest else []
    sources = [
        {
            "name": f"{exchange}基金公告",
            "url": ANNOUNCEMENTS if market == "SH" else SZ_ANNOUNCEMENTS,
            "sha256": [p["sha256"] for p in latest[2]] if latest else [],
        }
    ]
    if pcf:
        sources.append({"name": "上交所 ETF 申购赎回清单", "url": pcf["url"], "sha256": [pcf["sha256"]]})
    return {
        "ok": bool(latest),
        "status": "unavailable" if not latest else "fallback" if refresh and cached else "ok",
        "market": market,
        "code": code,
        "start": start,
        "end": end,
        "count": len(items) if latest else None,
        "items": items,
        "pcf": pcf,
        "observed": latest[0] if latest else None,
        "cached": cached,
        "sources": sources,
        "warnings": warnings,
    }
