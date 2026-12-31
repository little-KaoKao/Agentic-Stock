"""Official CSI close-only observations and distinct valuation references.

The full price bars remain a separate series. No intraday prices are imputed.
"""

from __future__ import annotations

import json
import math
from datetime import date
from statistics import median

from . import base
from .etf.calendar import is_open

EXPLANATION = (
    "来自中证指数价格行情的 peg 字段，官网通用图例标作滚动市盈率。三条红利指数详情页未默认展示该曲线，"
    "具体计算细节待核。与近期 XLS 中的 P/E 1、P/E 2 分开看，不能按盈利增长率解释。"
    "样本分位为截至该日不高于末值的有效观察数除以各自正值样本数，含当日和并列。"
    "仅覆盖已存历史，换样和盈利口径会改变分布，分位低不能证明便宜。"
)
SOURCE = "https://www.csindex.com.cn/csindex-home/perf/index-perf"
WEIGHTS_DIGEST = "147a70bd10948f4773e4d1b4fccb32fd1449b59b3314cb3efbf64e67abeec049"


def weight_evidence(code, day, *, exact=True):
    """Verified, optional research attachment. Never infer an event from the calendar."""
    try:
        content = (base.ROOT / "evidence" / "valuation-proof" / "event.json").read_bytes()
    except OSError:
        return None
    if base.digest(content) != WEIGHTS_DIGEST:
        return None
    item = json.loads(content).get(code)
    if (
        item
        and (item["date"] == day if exact else item["date"] <= day)
        and item["before_date"] < day
        and item["announcement_date"] <= day
    ):
        return item
    return None


def _key(code):
    return "csi-history:" + code


def _number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("中证历史数值类型或精度改变，保留前一版本。")
    return value


def parse(meta, raw, through):
    if meta["source"] != "csi" or meta["kind"] != "INDEX" or base.digest(raw) != meta["raw_hash"]:
        raise ValueError("中证原件校验未通过。")
    code = meta["code"]
    rows = {}
    for x in json.loads(raw)["data"]:
        if x["indexCode"] != code:
            raise ValueError("中证价格指数代码不一致。")
        d = date.fromisoformat(x["tradeDate"])
        day = d.isoformat()
        if not meta["launched"] <= day <= through or not is_open(d):
            continue
        if day in rows:
            raise ValueError("中证历史点位存在重复日期。")
        close = _number(x["close"])
        if close <= 0:
            raise ValueError("中证收盘点位必须为正数。")
        value = x.get("peg")
        if value is not None:
            value = _number(value)
        rows[day] = {
            "date": day,
            "close": close,
            "value": value if value and value > 0 else None,
            "close_only": any(x.get(k) is None for k in ("open", "high", "low")),
        }
    if not rows or max(rows) != through:
        raise ValueError("缺少与价格行情匹配的收盘价，保留前一版本。")
    return {
        "code": code,
        "rows": [rows[d] for d in sorted(rows)],
        "hash": meta["raw_hash"],
        "source": SOURCE,
    }


def commit(conn, meta, bars, history, revision):
    """Validate against both the current candles and the last good file in one transaction."""
    code = meta["code"]
    if (
        history["code"] != code
        or meta["id"] != "CSI.INDEX." + code
        or history["hash"] != meta["raw_hash"]
    ):
        raise ValueError("历史估值参考与行情来源不匹配。")
    current = {x["date"]: x for x in history["rows"]}
    if any(current.get(b["date"], {}).get("close") != b["close"] for b in bars):
        raise ValueError("原件未能复核已有收盘点位，保留前一版本。")
    old = conn.execute("SELECT value FROM extras WHERE key=?", (_key(code),)).fetchone()
    if old:
        saved = base.unpack(old["value"])
        for x in saved["rows"]:
            day = x["date"]
            if day not in current or x["value"] is not None and current[day]["value"] is None:
                raise ValueError("中证历史点位或有效估值数据缺失，保留前一版本。")
    base.store_extra(conn, _key(code), {**history, "price_revision": revision})


def read_all(codes, through, versions=None):
    codes = list(codes)
    if versions is not None and (
        not isinstance(versions, (list, tuple))
        or len(versions) != len(codes)
        or not all(type(v) is int and v >= 0 for v in versions)
    ):
        raise ValueError("请按价格指数顺序提供四个中证历史快照版本。")
    out = {}
    for i, code in enumerate(codes):
        saved = base.extra(_key(code), versions[i] if versions is not None else None)
        if saved:
            saved["rows"] = [
                r
                for r in saved["rows"]
                if max(r["date"], r.get("available_date") or r["date"]) <= through
            ]
        out[code] = saved
    return out


def reference(code, name, saved):
    """Empirical CDF includes the last observation; stale/missing terminal values remain missing."""
    data = saved["rows"] if saved else []
    rows = [{"date": r["date"], "value": r["value"]} for r in data]
    valid = [r["value"] for r in rows if r["value"] is not None]
    last = rows[-1]["value"] if rows else None
    le = sum(value <= last for value in valid) if last is not None else None
    since = None
    if rows and last is not None and (event := weight_evidence(code, rows[-1]["date"], exact=False)):
        window = [r["value"] for r in rows if r["date"] >= event["date"] and r["value"] is not None]
        below = sum(value <= last for value in window)
        since = {
            "date": event["date"],
            "count": len(window),
            "le": below,
            "percentile": 100 * below / len(window),
            "source": event["source_after"],
        }
    return {
        "code": code,
        "name": name,
        "raw_field": "peg",
        "count": len(valid),
        "missing": len(rows) - len(valid),
        "first": rows[0]["date"] if rows else None,
        "last": rows[-1]["date"] if rows else None,
        "current": last,
        "median": median(valid) if valid else None,
        "percentile": 100 * le / len(valid) if le is not None else None,
        "le": le,
        "source": saved["source"] if saved and data else None,
        "hash": saved["hash"] if saved and data else None,
        "rows": rows,
        "since_change": since,
    }


def supplement(prices, history, revision, begin):
    if not history or history["price_revision"] != revision:
        return 0
    # Strictly the incomplete-OHLC rows present in the same signed-off provider file.
    extra = {
        x["date"]: x["close"]
        for x in history["rows"]
        if x["close_only"] and x["date"] >= begin and x["date"] not in prices
    }
    prices.update(extra)
    return len(extra)
