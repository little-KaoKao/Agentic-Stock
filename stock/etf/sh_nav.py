"""Per-instrument unit NAV history, used only with dated SSE membership and corroborating daily values."""

from __future__ import annotations

import gzip
import re
import sqlite3
from datetime import datetime
from decimal import Decimal

from .. import base, quotes
from ..network import fetch
from .calendar import parse_day
from .sources import InvalidReport, digest, stamp
from .store import connection

NAME = "天天基金单只历史单位净值"
TYPE = "沪市单只单位净值（交叉核对）"
EVENT = "单只历史存在分红或折算标记"


def url(code):
    return f"https://fund.eastmoney.com/pingzhongdata/{code}.js"


def read(db, day, code=None):
    try:
        snapshots = db.execute(
            """SELECT f.* FROM sh_fund_nav f JOIN
            (SELECT MAX(id) AS id FROM sh_fund_nav WHERE day=? AND (? IS NULL OR code=?) GROUP BY code) x
            ON f.id=x.id""",
            (day, code, code),
        ).fetchall()
    except sqlite3.OperationalError as exc:
        if str(exc) != "no such table: sh_fund_nav":
            raise
        return {}, []
    entries = {}
    sources = []
    for r in snapshots:
        k = r["code"]
        entries[k] = [r["name"], EVENT if r["event"] else TYPE, r["nav"]]
        sources.append(
            {
                "day": day,
                "name": NAME,
                "code": k,
                "market": "SH",
                "source": url(k),
                "received": 1,
                **{f: r[f] for f in ("hash", "fetched", "locator", "verified", "id")},
            }
        )
    return entries, sources


def _universe(db, code, start, end):
    if not re.fullmatch("5[0-9]{5}", code):
        raise ValueError("请填写沪市 ETF 六位代码。")
    if parse_day(end) < parse_day(start) or end > base.today():
        raise ValueError("净值区间须按日期排序，不能晚于今天。")
    dates = [
        r[0]
        for r in db.execute(
            "SELECT day FROM current_data WHERE market='SH' AND code=? AND day BETWEEN ? AND ? ORDER BY day",
            (code, start, end),
        )
    ]
    if not dates:
        raise ValueError("请先补齐对应日期的沪市 ETF 份额。")
    return dates


def _parse(raw, code, dates):
    try:
        text = raw.decode("utf-8-sig")
        name = quotes._js_value(text, "fS_name")
        if (
            quotes._js_value(text, "fS_code") != code
            or not isinstance(name, str)
            or not name
            or "ETF" not in name
            or len(name) > 90
        ):
            raise InvalidReport("产品身份无法确认。")
        target = set(dates)
        entries = {}
        trend = quotes._js_value(text, "Data_netWorthTrend")
        for i, item in enumerate(trend):
            d = datetime.fromtimestamp(item["x"] / 1000, base.CST).date().isoformat()
            if d not in target or item["y"] is None:
                continue
            value = str(item["y"])
            if (
                d in entries
                or not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,8})?", value)
                or Decimal(value) <= 0
            ):
                raise InvalidReport("有重复日期或无效的单位净值。")
            entries[d] = (value, int(bool(item["unitMoney"])), f"Data_netWorthTrend[{i}].y")
        return name, entries
    except (
        UnicodeError,
        OSError,
        OverflowError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        RecursionError,
    ) as exc:
        raise InvalidReport("单只单位净值核对未通过，未使用累计净值或场内收盘代替。") from exc


def ingest(db, code, start, end, raw, fetched):
    from .nav import load_nav

    dates = _universe(db, code, start, end)
    name, entries = _parse(raw, code, dates)
    try:
        captured = datetime.fromisoformat(fetched)
    except (TypeError, ValueError) as exc:
        raise InvalidReport("无法确认单只曲线采集时间。") from exc
    if (
        not entries
        or not captured.tzinfo
        or captured > datetime.now(base.CST)
        or max(entries) > captured.astimezone(base.CST).date().isoformat()
    ):
        raise InvalidReport("未找到可核实区间的单位净值。")
    sha = digest(raw)
    overlap = []
    changes = []
    with db:
        db.execute("BEGIN IMMEDIATE")
        old = {
            r["day"]: r
            for r in db.execute(
                "SELECT * FROM sh_fund_nav WHERE code=? AND day BETWEEN ? AND ? ORDER BY id",
                (code, start, end),
            )
        }
        if old.keys() - entries.keys():
            raise InvalidReport("单只源此次数据不完整，已保留原版。")
        if len(old) >= 10 and sum(
            Decimal(old[d]["nav"]) != Decimal(entries[d][0]) for d in old
        ) > 0.2 * len(old):
            raise InvalidReport("历史净值曲线出现大面积修订，已保留原版。")
        if dates != _universe(db, code, start, end):
            raise InvalidReport("份额记录已更新，请重新核对。")
        for day in dates:
            if day not in entries:
                continue
            value, event, locator = entries[day]
            regular, _ = load_nav(db, day)
            if code in regular:
                owner, kind, nav = regular[code]
                if (
                    not owner
                    or not name.startswith(owner)
                    or kind != "指数型-股票"
                    or Decimal(nav) != Decimal(value)
                ):
                    raise InvalidReport("同日场内净值与单只来源的产品或单位净值不一致。已隔离。")
                overlap.append(day)
            prior = old.get(day)
            if prior:
                if (prior["name"], Decimal(prior["nav"]), prior["event"]) == (
                    name,
                    Decimal(value),
                    event,
                ):
                    continue
                if captured < datetime.fromisoformat(prior["fetched"]):
                    raise InvalidReport("历史抓取不能覆盖较新版本。")
            changes.append((day, code, name, value, event, fetched, sha, locator))
        if len(overlap) < 2:
            raise InvalidReport("需要至少两个相同日期的已核单位净值。请在区间内包括最近两天净值快照。")
        db.execute("INSERT OR IGNORE INTO responses VALUES(?,?)", (sha, gzip.compress(raw, mtime=0)))
        checks = ",".join(overlap)
        db.executemany(
            "INSERT INTO sh_fund_nav(day,code,name,nav,event,fetched,hash,locator,verified) VALUES(?,?,?,?,?,?,?,?,?)",
            [(*r, checks) for r in changes],
        )
    return {
        "market": "SH",
        "code": code,
        "name": name,
        "source": url(code),
        "start": start,
        "end": end,
        "hash": sha,
        "fetched": fetched,
        "checked": overlap,
        "available": len(entries),
        "updates": len(changes),
    }


def status(code, start=None, end=None, *, refresh=False):
    code = str(code).strip()
    with connection() as db:
        first, last = db.execute(
            "SELECT MIN(day),MAX(day) FROM current_data WHERE market='SH' AND code=?", (code,)
        ).fetchone()
        start, end = start or first, end or last
        if not start or not end or type(refresh) is not bool:
            raise ValueError("请先核实沪市 ETF 的代码和份额。")
        dates = _universe(db, code, start, end)
        proof = None
        if refresh:
            raw = fetch(url(code), referer="https://fund.eastmoney.com/", limit=5000000)
            proof = ingest(db, code, start, end, raw, stamp())
        rows = []
        for d in dates:
            data, info = read(db, d, code)
            item = data.get(code)
            rows.append(
                {
                    "day": d,
                    "source": info[0] if info else None,
                    "unit_nav": item[2] if item else None,
                    "distribution_event": item[1] == EVENT if item else None,
                }
            )
        return {
            "market": "SH",
            "code": code,
            "start": start,
            "end": end,
            "days": rows,
            "refresh": proof,
            "note": "单只补充，仅限本地交集。校验日期是事后交叉核对，不能证明指定交易日当时已可知。",
        }
