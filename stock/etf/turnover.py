"""Optional exchange trade statistics. Do not mix turnover with outstanding shares."""

from __future__ import annotations

import gzip
import json
import re
from datetime import date, datetime
from decimal import Decimal

from .. import base
from ..network import fetch
from .calendar import is_open, parse_day
from .sources import InvalidReport, digest, stamp
from .store import connection
from .workbooks import read_xlsx

SH_REPORT = "COMMON_SSE_CP_GPJCTPZ_GPLB_CJGK_MRGK_C"
SH_PAGE = "https://www.sse.com.cn/assortment/fund/list/etfinfo/basic/index.shtml?FUNDID="
SZ_PAGE = "https://www.szse.cn/market/trend/index.html"
SZ_COLS = (
    "交易日期",
    "证券代码",
    "证券简称",
    "前收",
    "开盘",
    "最高",
    "最低",
    "今收",
    "涨跌幅（%）",
    "成交量（万份）",
    "成交金额(万元)",
)
SZ_KEYS = ("jyrq", "zqdm", "zqjc", "qss", "ks", "zg", "zd", "ss", "sdf", "cjgs", "cjje")
SH_LOCATOR = "上交所 ETF 基本信息 · 成交概况（日） result[0].TRADE_VOL / TRADE_AMT"
NOTE = "成交量记录买卖双方撮合的份额，成交金额是交易额。两者都不能替代 ETF 份额的净变化。原表按万份、万元显示，换算为份和元保留原披露精度。"


def sh_url(code, day):
    return (
        f"https://query.sse.com.cn/commonQuery.do?sqlId={SH_REPORT}&SEC_CODE={code}"
        f"&TX_DATE_MON=&TX_DATE_YEAR=&TX_DATE={day}"
    )


def sz_url(code, start, end, *, xlsx=False):
    base_url = "https://www.szse.cn/api/report/ShowReport"
    mode = "?SHOWTYPE=xlsx" if xlsx else "/data?SHOWTYPE=JSON"
    return (
        f"{base_url}{mode}&CATALOGID=1815_stock_snapshot&TABKEY=tab2&txtDMorJC={code}"
        f"&txtBeginDate={start}&txtEndDate={end}" + ("" if xlsx else "&PAGENO=1")
    )


def _require(condition):
    if not condition:
        raise InvalidReport("成交报表的产品、日期、字段、单位或完整性校验未通过。")


def _integer(value):
    _require(
        isinstance(value, str)
        and re.fullmatch(r"(?:0|[1-9]\d{0,2}(?:,\d{3})*|[1-9]\d*)(?:\.\d{1,2})?", value, re.ASCII)
        and len(value) < 24
    )
    return int(Decimal(value.replace(",", "")) * 10000)


def _quote(key, name, vol, amt, close, locator):
    _integer(vol)
    _integer(amt)
    if close in ("", None, "-", "--", "0", "0.000"):
        close = None
    else:
        _require(isinstance(close, str) and re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,6})?", close))
    return {
        "code": key[1],
        "day": key[0],
        "name": name,
        "raw_volume": vol,
        "raw_amount": amt,
        "raw_close": close,
        "locator": locator,
    }


def _parse_sh(body, code, day):
    data = json.loads(body)
    _require(
        data["sqlId"] == SH_REPORT
        and not data["actionErrors"]
        and not data["fieldErrors"]
        and len(data["result"]) == 1
    )
    row = data["result"][0]
    when = day.replace("-", "")
    _require((row["DATE_TYPE"], row["SEC_CODE"], row["TX_DATE"]) == ("D", code, when))
    for kind in ("VOL", "AMT"):
        for name in ("LOW_", "HIGH_"):
            _require(row[name + kind + "_DATE"] == when and row[name + kind] == row["TRADE_" + kind])
    return [
        _quote(
            (day, code),
            row["SEC_NAME"].strip(),
            row["TRADE_VOL"],
            row["TRADE_AMT"],
            row["CLOSE_PRICE"],
            SH_LOCATOR,
        )
    ]


def _parse_sz(meta, book, code, start, end, universe):
    (tab,) = json.loads(meta)
    m = tab["metadata"]
    _require(
        m["catalogid"] == "1815_stock_snapshot" and m["tabkey"] == "tab2" and m["name"] == "基金行情"
    )
    _require(
        m["subname"] == f"{start}至{end}" and m["pageno"] == 1 and "所有交易方式汇总值" in m["footer"]
    )
    _require(tuple(re.sub(r"<[^>]*>|\s+", "", m["cols"][k]) for k in SZ_KEYS) == SZ_COLS)
    count = m["recordcount"]
    _require(isinstance(count, int) and 0 < count <= 10000)
    first = [tuple(r[k] for k in SZ_KEYS) for r in tab["data"]]
    _require(len(first) == min(count, m["pagesize"]) and len(first) > 0)
    if book is None:
        _require(count == len(first))
        rows = first
    else:
        _require(m["excel"] == "xlsx")
        rows = read_xlsx(book, SZ_COLS, count)
        _require(rows[: len(first)] == first)
    seen = set()
    records = []
    for i, r in enumerate(rows):
        day, symbol, name = (item.strip() for item in r[:3])
        key = (day, symbol)
        _require(
            start <= day <= end
            and is_open(parse_day(day))
            and re.fullmatch("[0-9]{6}", symbol)
            and name
            and key not in seen
        )
        _require(not code or symbol == code)
        seen.add(key)
        if key in universe:
            location = (
                f"基金行情!J{i + 2}:K{i + 2}" if book is not None else f"基金行情 data[{i}].cjgs / cjje"
            )
            records.append(_quote(key, name, r[9], r[10], r[7], location))
    return records


def _identity(db, market, start, end, code):
    clause = " AND code=?" if code else ""
    params = (market, start, end, code) if code else (market, start, end)
    return {
        (r["day"], r["code"]): r["name"]
        for r in db.execute(
            "SELECT day,code,name FROM current_data WHERE market=? AND day BETWEEN ? AND ?" + clause,
            params,
        )
    }


def _check(market, code, start, end):
    if market not in ("SH", "SZ") or (
        (market == "SH" or code != "") and not re.fullmatch("[0-9]{6}", code or "")
    ):
        raise ValueError("成交核对需要正确市场和六位基金代码。")
    first, last = parse_day(start), parse_day(end)
    n = (last - first).days
    if (
        end > base.today()
        or not (0 <= n <= 4)
        or (market == "SH" and n != 0)
        or not is_open(first)
        or not is_open(last)
    ):
        raise ValueError("请使用已发生的交易日。沪市逐只逐日，深市按至多五个自然日查询。")


def ingest(db, market, code, start, end, body, fetched, *, meta=None):
    """Revalidate the original exchange response independently of any derived table."""
    _check(market, code, start, end)
    universe = _identity(db, market, start, end, code)
    if not universe:
        raise InvalidReport("先补齐同日同市场份额，再核对成交。")
    try:
        captured = datetime.fromisoformat(fetched)
        _require(captured.tzinfo is not None and captured.date() >= date.fromisoformat(end))
        if market == "SH":
            _require(meta is None)
            rows = _parse_sh(body, code, end)
            url = sh_url(code, end)
        else:
            rows = _parse_sz(
                meta if meta is not None else body,
                body if meta is not None else None,
                code,
                start,
                end,
                universe,
            )
            url = sz_url(code, start, end, xlsx=meta is not None)
        _require(rows and all(universe[(r["day"], r["code"])] == r["name"] for r in rows))
        if code and start == end:
            _require(len(rows) == 1)
    except InvalidReport:
        raise
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError):
        raise InvalidReport("成交原始响应不完整，保留已有数据。") from None
    sha = digest(body)
    metadata_hash = digest(meta) if meta is not None else None
    inputs = [(sha, body)]
    if meta is not None:
        inputs.append((metadata_hash, meta))
    inserted = 0
    revised = 0
    with db:
        db.execute("BEGIN IMMEDIATE")
        if _identity(db, market, start, end, code) != universe:
            raise InvalidReport("比对期间份额名录发生变化，请重新核对。")
        for hash_, raw in inputs:
            db.execute(
                "INSERT OR IGNORE INTO responses VALUES(?,?)", (hash_, gzip.compress(raw, mtime=0))
            )
        for r in rows:
            k = (market, r["code"], r["day"])
            prev = db.execute(
                "SELECT * FROM turnover WHERE market=? AND code=? AND day=? ORDER BY rev DESC LIMIT 1", k
            ).fetchone()
            if prev:
                if all(r[key] == prev[key] for key in ("name", "raw_volume", "raw_amount", "raw_close")):
                    continue
                if captured < datetime.fromisoformat(prev["fetched"]):
                    raise InvalidReport("补充资料早于已有成交记录，已保留较新版本。")
                revised += 1
            else:
                inserted += 1
            rev = 1 if not prev else prev["rev"] + 1
            db.execute(
                "INSERT INTO turnover VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    *k,
                    rev,
                    r["name"],
                    fetched,
                    url,
                    r["locator"],
                    sha,
                    metadata_hash,
                    r["raw_volume"],
                    r["raw_amount"],
                    r["raw_close"],
                ),
            )
    return {
        "market": market,
        "start": start,
        "end": end,
        "validated": len(rows),
        "inserted": inserted,
        "revised": revised,
        "unchanged": len(rows) - inserted - revised,
        "source": url,
        "sha256": sha,
        "metadata_hash": metadata_hash,
        "fetched": fetched,
    }


def records(db, market, code, start, end):
    """Match the active ETF identity for the same day. Never carry forward older turnover."""
    rows = db.execute(
        """SELECT t.* FROM turnover t JOIN current_data r
                     ON r.market=t.market AND r.code=t.code AND r.day=t.day
                     WHERE t.market=? AND t.code=? AND t.day BETWEEN ? AND ?
                     AND t.name=r.name AND t.rev=(SELECT MAX(v.rev) FROM turnover v
                            WHERE v.market=t.market AND v.code=t.code AND v.day=t.day)""",
        (market, code, start, end),
    )
    return {
        r["day"]: {
            **{
                key: r[key]
                for key in (
                    "market",
                    "code",
                    "day",
                    "name",
                    "fetched",
                    "source",
                    "locator",
                    "raw_volume",
                    "raw_amount",
                    "raw_close",
                    "metadata_hash",
                )
            },
            "version": r["rev"],
            "sha256": r["hash"],
            "raw_volume_unit": "万份",
            "raw_amount_unit": "万元",
            "volume": _integer(r["raw_volume"]),
            "volume_unit": "份",
            "amount": _integer(r["raw_amount"]),
            "amount_unit": "元",
            "close": float(r["raw_close"]) if r["raw_close"] else None,
            "close_unit": "元",
            "page": SH_PAGE + code if market == "SH" else SZ_PAGE,
            "note": NOTE + ("深交所注明为所有交易方式汇总值。" if market == "SZ" else ""),
        }
        for r in rows
    }


def lookup(code, market=None, end=None, *, refresh=False):
    code = str(code).strip()
    if (
        not re.fullmatch("[0-9]{6}", code)
        or (market is not None and market not in ("SH", "SZ"))
        or type(refresh) is not bool
    ):
        raise ValueError("成交核对需要六位代码和可选市场 SH 或 SZ。")
    pinned = end is not None
    if end is not None:
        parse_day(end)
    else:
        end = base.today()
    with connection() as db:
        found = db.execute(
            "SELECT market,max(day) as day FROM current_data WHERE code=? AND day<=? AND (? IS NULL OR market=?) GROUP BY market",
            (code, end, market, market),
        ).fetchall()
        if len(found) != 1:
            raise ValueError("没有唯一匹配的份额记录，请明确市场或补采份额。")
        market, latest = found[0]
        if latest != end and pinned:
            raise ValueError("该日没有对应份额记录，不使用其他日期的成交。")
        end = latest
        _check(market, code, end, end)
        update = None
        if refresh:
            url = sh_url(code, end) if market == "SH" else sz_url(code, end, end)
            response = fetch(url, referer=SH_PAGE + code if market == "SH" else SZ_PAGE, limit=500000)
            update = ingest(db, market, code, end, end, response, stamp())
        item = records(db, market, code, end, end).get(end)
        return {
            "market": market,
            "code": code,
            "day": end,
            "turnover": item,
            "refresh": update,
            "note": item["note"] if item else "该日暂无经核实的成交。可单独联网查询，不填零。",
        }
