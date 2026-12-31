"""Dated SZSE open-end NAV sheets. Independent of the current two-day NAV feed and share revisions."""

from __future__ import annotations

import gzip
import json
import re
import sqlite3
import time
from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from .. import base
from ..network import fetch
from .calendar import parse_day, shift, trading_days
from .sources import InvalidReport, digest, stamp
from .store import connection
from .workbooks import read_xlsx

PAGE = "https://www.szse.cn/disclosure/fund/open/index.html"
NAME = "深交所开放式基金净值"
TYPE = "深交所单位净值（类型须另核）"
COLUMNS = ("净值日期", "基金代码", "基金简称", "单位基金净值(元)")
FIELDS = ("nav_date", "fund_code", "security_short_name", "nav_per_share")


def url(start, end, *, xlsx=False):
    path = "https://www.szse.cn/api/report/ShowReport"
    return (
        path
        + ("?SHOWTYPE=xlsx" if xlsx else "/data?SHOWTYPE=JSON")
        + f"&CATALOGID=1833&TABKEY=tab1&txtKsrq={start}&txtZzrq={end}"
        + ("" if xlsx else "&PAGENO=1")
    )


def _check(valid):
    if not valid:
        raise InvalidReport("深交所净值表头、日期、数量或单位未通过校验。已保留原版。")


def read(db, day):
    try:
        row = db.execute("SELECT * FROM sz_nav WHERE day=? ORDER BY id DESC LIMIT 1", (day,)).fetchone()
    except sqlite3.OperationalError as e:
        if str(e) != "no such table: sz_nav":
            raise
        return {}, None
    if not row:
        return {}, None
    info = {k: row[k] for k in ("day", "source", "hash", "metadata_hash", "received", "fetched", "id")}
    info.update(name=NAME, market="SZ", unit="元/份")
    entries = json.loads(row["entries"])
    return entries, info


def _membership(db, start, end):
    samples = defaultdict(dict)
    for r in db.execute(
        "SELECT day,code,name FROM current_data WHERE market='SZ' AND day BETWEEN ? AND ?", (start, end)
    ):
        samples[r["day"]][r["code"]] = r["name"]
    return dict(samples)


def _parse(meta, body, roster, days, *, start=None, end=None):
    (table,) = json.loads(meta)
    m = table["metadata"]
    _check(
        m["catalogid"] == "1833"
        and m["name"] == "开放式基金净值"
        and m["tabkey"] == "tab1"
        and m["excel"] == "xlsx"
        and m["pageno"] == 1
    )
    _check(tuple(re.sub(r"<[^>]*>|\s+", "", m["cols"][k]) for k in FIELDS) == COLUMNS)
    conditions = {c["name"]: c["defaultValue"] for c in m["conditions"]}
    _check(
        len(conditions) == len(m["conditions"])
        and conditions.get("txtKsrq") == (start or days[0])
        and conditions.get("txtZzrq") == (end or days[-1])
        and conditions.get("txtDmorjc") == ""
    )
    total = m["recordcount"]
    size = m["pagesize"]
    _check(
        type(total) is int
        and 0 < total <= 10000
        and type(size) is int
        and size > 0
        and m["pagecount"] == (total + size - 1) // size
    )
    first = [tuple(r[k] for k in FIELDS) for r in table["data"]]
    _check(len(first) == min(total, m["pagesize"]) and len(first) > 0)
    rows = read_xlsx(body, COLUMNS, total)
    _check(rows[: len(first)] == first)
    samples = defaultdict(dict)
    seen = set()
    for line, row in enumerate(rows, 2):
        day, code, name, amount = [x.strip() for x in row]
        _check(day in days and (day, code) not in seen and re.fullmatch("[0-9]{6}", code) and name)
        seen.add((day, code))
        if code not in roster.get(day, {}):
            continue
        _check(
            name == roster[day][code]
            and re.fullmatch(r"[0-9]{1,6}\.[0-9]{4}", amount)
            and Decimal(amount) > 0
        )
        samples[day][code] = [name, amount, line]
    _check(max(d for d, _ in seen) == m["subname"] and samples)
    return dict(samples)


def ingest(db, start, end, meta, body, fetched):
    days = trading_days(start, end)
    _check(days and (parse_day(end) - parse_day(start)).days <= 4 and end <= base.today())
    roster = _membership(db, start, end)
    if not roster:
        raise InvalidReport("请先补采相应深市 ETF 的份额。")
    try:
        captured = datetime.fromisoformat(fetched)
        _check(
            captured.tzinfo
            and captured.astimezone(base.CST).date() >= parse_day(end)
            and captured <= datetime.now(base.CST)
        )
        samples = _parse(meta, body, roster, days, start=start, end=end)
    except InvalidReport:
        raise
    except (ValueError, TypeError, AttributeError, IndexError, KeyError, RecursionError) as exc:
        raise InvalidReport("未能核对深市单位净值原件。保留已有数据。") from exc
    sha, ms = digest(body), digest(meta)
    response = {
        "start": start,
        "end": end,
        "source": url(start, end, xlsx=True),
        "hash": sha,
        "metadata_hash": ms,
        "fetched": fetched,
        "updated": [],
        "unchanged": [],
        "missing": [],
    }
    with db:
        db.execute("BEGIN IMMEDIATE")
        if roster != _membership(db, start, end):
            raise InvalidReport("核对期间深市份额发生变化，请重试。")
        for h, data in [(sha, body), (ms, meta)]:
            db.execute("INSERT OR IGNORE INTO responses VALUES (?,?)", (h, gzip.compress(data, mtime=0)))
        for day, values in samples.items():
            prior, p = read(db, day)
            overlap = prior.keys() & values.keys()
            if (
                len(overlap) >= 20
                and sum(Decimal(prior[k][1]) != Decimal(values[k][1]) for k in overlap)
                > len(overlap) * 0.2
            ):
                raise InvalidReport("深市同日单位净值发生大面积修订，请核对后重试。保留原版。")
            if (
                len(values) < len(roster[day]) * 0.65
                or (prior.keys() & roster[day].keys()) - values.keys()
            ):
                raise InvalidReport("深市净值与份额交集不足，或新版本存在缺项。")
            if prior and {k: item[:2] for k, item in prior.items()} == {
                k: item[:2] for k, item in values.items()
            }:
                response["unchanged"].append(day)
                continue
            if p and captured < datetime.fromisoformat(p["fetched"]):
                raise InvalidReport("本地存在较新的单位净值，请核查原件。")
            db.execute(
                "INSERT INTO sz_nav(day,fetched,source,hash,metadata_hash,received,entries) VALUES(?,?,?,?,?,?,?)",
                (day, fetched, response["source"], sha, ms, len(values), base.dumps(values)),
            )
            response["updated"].append(day)
    response["missing"] = sorted(set(days) - samples.keys())
    return response


def status(start=None, end=None, *, refresh=False):
    if type(refresh) is not bool:
        raise ValueError("更新参数须为布尔值。")
    with connection() as db:
        end = end or db.execute("SELECT MAX(day) FROM current_data WHERE market='SZ'").fetchone()[0]
        if not end:
            raise ValueError("请先补齐深市份额。")
        parse_day(end)
        start = start or shift(end, -20) or end
        days = trading_days(start, end)
        if not days or len(days) > 25 or end > base.today():
            raise ValueError("净值单次可核对 1 至 25 个已发生的交易日。")
        roster = _membership(db, start, end)
        if not roster:
            raise ValueError("该区间没有深市份额可供核对。")
        downloads = []
        if refresh:
            windows = []
            for day in sorted(roster):
                if not windows or (parse_day(day) - parse_day(windows[-1][0])).days > 4:
                    windows.append([day, day])
                else:
                    windows[-1][1] = day
            for i, (begin, stop) in enumerate(windows):
                if i:
                    time.sleep(3.1)
                try:
                    meta = fetch(url(begin, stop), referer=PAGE, limit=1000000)
                    time.sleep(1)
                    body = fetch(url(begin, stop, xlsx=True), referer=PAGE, limit=3000000)
                    downloads.append(ingest(db, begin, stop, meta, body, stamp()))
                except ValueError as exc:
                    downloads.append({"start": begin, "end": stop, "error": str(exc)[:260]})
                    break
        detail = []
        for day in days:
            entries, evidence = read(db, day)
            available = roster.get(day, {})
            checked = {code for code, raw in entries.items() if available.get(code) == raw[0]}
            detail.append(
                {
                    "day": day,
                    "etfs": len(available),
                    "matched": len(checked),
                    "missing": sorted(set(available) - checked),
                    "snapshot": evidence,
                }
            )
        return {
            "ok": not any(x.get("error") for x in downloads),
            "source": PAGE,
            "name": NAME,
            "market": "SZ",
            "start": start,
            "end": end,
            "downloads": downloads,
            "days": detail,
            "matched": sum(x["matched"] for x in detail),
            "etfs": sum(x["etfs"] for x in detail),
            "note": "按净值日、代码和简称匹配深市份额。交易所的单位净值不代表所有产品都能估算申赎。已披露的基金也可能晚于同日份额。",
        }
