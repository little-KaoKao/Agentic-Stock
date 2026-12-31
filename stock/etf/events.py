"""Offline, single-ETF event windows. A share reporting date is never a publication timestamp."""

from __future__ import annotations

import math
import re
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import datetime
from decimal import Decimal
from itertools import pairwise
from statistics import median

from .. import base, quotes
from .analysis import NORMAL, _catalog_changes, _flag
from .calendar import MIN_DATE, is_open, parse_day, shift, trading_days
from .catalog import mappings
from .sources import CN, SOURCES

METHOD = (
    "事后关联按份额所属日收盘到第 H 个后续交易日收盘计算。"
    "首次可跟踪时间取相邻两日当前份额版本均完整入库的较晚时点，"
    "从该时点次一交易日收盘开始另算 H 日。"
    "两种口径分别按起点由早到晚筛选，增减方向共享同一次筛选。"
    "完整区间若与已选区间共享日涨跌则只列明细。首尾相接可以保留。"
    "中位数和上涨占比只用完整无重叠样本。"
)
PRICE_NOTE = (
    "使用未复权 ETF 交易收盘价，未计现金分红、份额折算、费用和滑点。"
    "价格变化不等于持有总回报，除息等事件会影响结果。"
)
INFERENCE_NOTE = (
    "这是单只产品的短样本观察，未控制市场走势、波动和同时发生的其他事件。"
    "份额增减不能辨认买方或真实现金流。事后关联不证明因果，不作买卖依据或未来胜率。"
)
PRICE_ERROR = "没有该 ETF 的真实未复权日线，请先在行情页更新同市场、同代码的 ETF。"


def _positive_int(value, label, maximum):
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(f"{label}需为 1–{maximum} 的整数。")


def _threshold(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ValueError("变化阈值请输入百分比数值。")  # noqa: TRY004 - 参数错误统一返回 HTTP 400
    pct = Decimal(str(value))
    if not pct.is_finite() or not Decimal("0.000001") <= pct <= 1000000:
        raise ValueError("变化阈值须为 0.000001–1000000 的有限百分比，0.5 表示 0.5%。")
    return pct


def _load_price(code, market, revision):
    if not (base.data_path() / "research.sqlite3").is_file():
        raise ValueError(PRICE_ERROR)
    try:
        options = {
            item["id"]: item["market"]
            for item in quotes.symbols(code)
            if item["code"] == code
            and item["market"] in ("SH", "SZ")
            and (not market or item["market"] == market)
            and item["id"] == f"{item['market']}.ETF.{code}"
            and item["kind"] == "ETF"
            and item["adjustment"] == "raw"
            and item["source"] == "tencent"
        }
        if not options:
            raise ValueError(PRICE_ERROR)
        if len(options) != 1:
            raise ValueError("存在多个同代码产品，请指定沪市 SH 或深市 SZ。")
        symbol, m = next(iter(options.items()))
        meta, bars, rev = quotes.load(symbol, revision)
    except sqlite3.Error as exc:
        raise ValueError("当前无法读取本地行情库。") from exc
    if (
        meta.get("source") != "tencent"
        or meta.get("kind") != "ETF"
        or meta.get("code") != code
        or meta.get("id") != symbol
        or meta.get("market") != m
        or meta.get("adjustment") != "raw"
        or revision is not None
        and rev != revision
    ):
        raise ValueError(PRICE_ERROR)
    return meta, bars, rev


def _closes(bars, lower, cutoff):
    """Mask both observation day and any explicit availability day before computing statistics."""
    data = {}
    for bar in bars:
        day = bar["date"]
        if day < lower or day > cutoff or (bar.get("available_date") or day) > cutoff:
            continue
        close = bar.get("close")
        if type(close) not in (int, float) or not math.isfinite(close) or close <= 0:
            continue
        if day in data:
            raise ValueError("同一交易日有多条价格，请核对行情版本。")
        data[day] = close
    return data


def _load_shares(code, market, lower, end):
    source = base.data_path() / "etf" / "shares.sqlite3"
    if not source.is_file():
        raise ValueError("本地尚无交易所份额库，请先补采该 ETF 所属市场。")
    key = market, code
    try:
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=8)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            rows = {
                r["day"]: dict(r)
                for r in db.execute(
                    "SELECT a.day,a.shares,a.rev,a.batch,a.page,a.first_seen,a.observed,a.published,"
                    " b.finished FROM current_data a JOIN batches b ON a.batch=b.id"
                    " WHERE a.market=? AND a.code=? AND a.day BETWEEN ? AND ? AND b.state='ok'",
                    (market, code, lower, end),
                )
            }
            groups = mappings(db, end)[0]
            switches = _catalog_changes(db, lower, end, [market], last=groups)
            changes = {d: entries[key] for d, entries in switches.items() if key in entries}
            return rows, groups.get(key, {}), changes
    except sqlite3.Error as exc:
        raise ValueError("无法读取已校验的交易所份额版本，请先检查份额库。") from exc


def _confirmed(old, new):
    # On a restatement first_seen can predate the values used now. Wait for both batch commits.
    marks = []
    for row in (old, new):
        for k in ("first_seen", "observed", "finished", "published"):
            stamp = row.get(k)
            if not stamp:
                if k == "published":
                    continue
                return None
            try:
                at = datetime.fromisoformat(stamp)
                if at.tzinfo is None:
                    return None
                marks.append(at.astimezone(CN))
            except (TypeError, ValueError):
                return None
    return max(marks)


def _window(start, horizon, end, prices):
    target = shift(start, horizon) if start else None
    res = {
        "close": prices.get(start) if start and start <= end else None,
        "target_day": target,
        "target_close": None,
        "return_pct": None,
        "state": "pending",
        "reason": "",
        "missing_dates": [],
        "included": False,
        "overlap_with": None,
    }
    if not start or not target:
        res["reason"] = "缺少可信归档时间或超出已核验交易日历。"
        return res
    if start > end:
        res["reason"] = "截至研究日，首见后的观察尚未开始。"
        return res
    required = trading_days(start, min(target, end))
    gaps = [d for d in required if d not in prices]
    if gaps:
        res.update(
            state="missing", reason="观察区间缺少未复权收盘价，不顺延或填补。", missing_dates=gaps
        )
        return res
    if target > end:
        res["reason"] = "观察末日尚未到达，保留待揭晓。"
        return res
    value = (Decimal(str(prices[target])) / Decimal(str(prices[start])) - 1) * 100
    res.update(state="complete", target_close=prices[target], return_pct=round(float(value), 8))
    return res


def _select(events, prefix):
    """Include complete windows in chronological order, without looking at their outcome sign."""
    limit = selected = None
    for row in sorted(events, key=lambda r: (r[prefix + "day"] or "9999-12-31", r["day"])):
        if row[prefix + "state"] != "complete":
            continue
        start = row[prefix + "day"]
        if limit and start < limit:
            row[prefix + "state"] = "overlap"
            row[prefix + "overlap_with"] = selected
            row[prefix + "reason"] = "与较早已纳入样本共享价格变化，只展示，不重复统计。"
        else:
            limit, selected = row[prefix + "target_day"], row["day"]
            row[prefix + "included"] = True


def _stats(rows, prefix):
    states = Counter(r[prefix + "state"] for r in rows)
    changes = [r[prefix + "return_pct"] for r in rows if r[prefix + "included"]]
    n = len(changes)
    up = sum(v > 0 for v in changes)
    return {
        "count": len(rows),
        "complete": states["complete"] + states["overlap"],
        "included": n,
        "pending": states["pending"],
        "missing": states["missing"],
        "overlap": states["overlap"],
        "median_pct": round(median(changes), 6) if n else None,
        "up": up,
        "flat": sum(v == 0 for v in changes),
        "down": sum(v < 0 for v in changes),
        "up_pct": round(up * 100 / n, 4) if n else None,
    }


def _summaries(events, prefix=""):
    _select(events, prefix)
    return {
        key: _stats([r for r in events if key == "all" or r["direction"] == key], prefix)
        for key in ("all", "increase", "decrease")
    }


def _seen_start(observed, day):
    if observed is None:
        return None
    anchor = observed.date().isoformat()
    if anchor < day:
        return None
    try:
        return shift(anchor, 1)
    except ValueError:
        return None


def study(code, market=None, end=None, days=20, horizon=3, threshold=0.5, revision=None):
    """Compare raw price changes around share moves with a separate local-observation clock."""
    code = str(code).strip()
    if not re.fullmatch(r"[0-9]{6}", code):
        raise ValueError("ETF 代码须为六位数字。")
    if market is not None:
        market = str(market).strip().upper()
        if market not in {"SH", "SZ"}:
            raise ValueError("市场可选 SH（沪）或 SZ（深）。")
    _positive_int(days, "观察天数", 250)
    _positive_int(horizon, "后续交易日数", 60)
    if revision is not None:
        _positive_int(revision, "行情版本", 2**63 - 1)
    limit = _threshold(threshold)
    today = base.today()
    if end is not None and (not is_open(parse_day(end)) or end > today):
        raise ValueError("研究截止日须为不晚于今天的沪深交易日。")
    meta, bars, rev = _load_price(code, market, revision)
    market = meta["market"]
    if end is None:
        visible = _closes(bars, MIN_DATE.isoformat(), today)
        end = max(visible, default=None)
        if not end:
            raise ValueError(PRICE_ERROR)
        if not is_open(parse_day(end)):
            raise ValueError("行情末日超出已核验交易日范围。")
    baseline = shift(end, -days)
    if baseline is None:
        raise ValueError("所选观察区间缺少已核验的前一交易日，请缩短天数。")
    dates = trading_days(baseline, end)
    start = dates[1]
    prices = _closes(bars, start, end)
    if not prices:
        raise ValueError(PRICE_ERROR)
    rows, info, changes = _load_shares(code, market, baseline, end)
    if not any(day in rows for day in dates[1:]):
        raise ValueError("指定区间无该 ETF 的交易所份额，请先补采。")
    if not any(d in rows and d in prices for d in dates[1:]):
        raise ValueError("所选区间的交易所份额与真实收盘价没有日期交集。")
    key = market, code
    omitted = Counter()
    gaps = []
    events = []
    comparable = matched = 0
    for previous, day in pairwise(dates):
        old, new = rows.get(previous), rows.get(day)
        if not old or not new:
            omitted["shares_missing"] += 1
            gaps.append(
                {
                    "day": day,
                    "reason": "份额缺报，不能跨日计算。",
                    "missing_dates": [d for d in (previous, day) if d not in rows],
                }
            )
            continue
        reason = _flag(key, old, new, {}, {key: info}, previous, day, changes.get(day))
        if reason != NORMAL:
            omitted["noncomparable"] += 1
            gaps.append({"day": day, "reason": reason})
            continue
        comparable += 1
        matched += day in prices
        before, after = old["shares"], new["shares"]
        delta = after - before
        if abs(delta) * 100 < limit * before:
            omitted["below_threshold"] += 1
            continue
        known = _confirmed(old, new)
        track_day = _seen_start(known, day)
        hist = _window(day, horizon, end, prices)
        live = _window(track_day, horizon, end, prices)
        events.append(
            {
                "day": day,
                "previous_day": previous,
                "previous": before / 10000,
                "current": after / 10000,
                "delta": delta / 10000,
                "pct": round(delta * 100 / before, 6),
                "direction": "increase" if delta > 0 else "decrease",
                "first_seen": new["first_seen"],
                "previous_first_seen": old["first_seen"],
                "known_at": known.isoformat(timespec="seconds") if known else None,
                "published": new["published"],
                "version": new["rev"],
                "previous_version": old["rev"],
                "batch": new["batch"],
                "previous_batch": old["batch"],
                "track_day": track_day,
                **hist,
                **{"track_" + k: v for k, v in live.items()},
            }
        )
    summary = _summaries(events)
    track = _summaries(events, "track_")
    for direction, stats in track.items():
        selected = [e for e in events if direction == "all" or e["direction"] == direction]
        stats["known_by_end"] = sum(
            bool(e["known_at"] and e["known_at"][:10] <= end and e["track_day"]) for e in selected
        )
        stats["started"] = sum(bool(e["track_day"] and e["track_day"] <= end) for e in selected)
    price_gaps = [d for d in dates[1:] if d not in prices]
    warnings = [
        "交易所份额所属日不代表实际披露时间。首次看见和完整入库时间仅作本地证据，事后回补不得当作当日信号。",
        PRICE_NOTE,
        INFERENCE_NOTE,
    ]
    if comparable < days:
        warnings.append(f"仅 {comparable}/{days} 个信号日能核验相邻份额。有缺失或不可比项，未按零处理。")
    if not events:
        warnings.append("所选区间没有达到阈值的可比事件。")
    if summary["all"]["included"] < 5:
        warnings.append("完整无重叠样本不足 5 个，逐条核对比概括涨跌更有意义。")
    if price_gaps:
        warnings.append(f"{len(price_gaps)} 个交易日缺少可核实的价格，观察区间不得跨越缺口。")
    if summary["all"]["missing"]:
        warnings.append("部分事后观察缺少收盘价，明细列出缺失日期。")
    if not track["all"]["included"]:
        warnings.append("暂无首见后完整可跟踪样本，事后结果不能当作当时可实现的表现。")
    if any(not r["known_at"] or not r["track_day"] for r in events):
        warnings.append("部分归档时间或后续日历不足，无法给出首见后的日期。")
    exchange = next(s for s in SOURCES if s["market"] == market)
    return {
        "ok": bool(comparable),
        "code": code,
        "market": market,
        "name": meta["name"],
        "symbol": meta["id"],
        "revision": rev,
        "start": start,
        "end": end,
        "baseline": baseline,
        "days": days,
        "horizon": horizon,
        "threshold": float(limit),
        "unit": "万份",
        "price_unit": "元",
        "pct_unit": "%",
        "basis": "不复权",
        "available_days": comparable,
        "matched_days": matched,
        "price_end": max(prices),
        "share_end": max(rows),
        "summary": summary,
        "trackable": track,
        "events": list(reversed(events)),
        "omissions": dict(omitted),
        "gaps": gaps,
        "price_gaps": price_gaps,
        "warnings": warnings,
        "method": METHOD,
        "sources": [
            {
                "name": exchange["name"],
                "market": market,
                "url": exchange["url"],
                "unit": "万份",
                "data_version": base.digest(
                    [[day, r["shares"], r["rev"]] for day, r in sorted(rows.items())]
                ),
            },
            {
                "name": meta["provider"],
                "market": market,
                "url": meta.get("url", "").split("?")[0],
                "symbol": meta["id"],
                "revision": rev,
                "data_version": base.digest(prices),
                "basis": "不复权",
                "unit": "元",
            },
        ],
        "parameters": {
            "code": code,
            "market": market,
            "end": end,
            "days": days,
            "horizon": horizon,
            "threshold": float(limit),
            "revision": rev,
        },
        "as_of_note": "只使用不晚于研究截止日的份额所属日和可见价格。"
        "本机归档时间仅作审计，历史更正后应复核版本摘要。",
        "rules_version": "etf-events-1.0",
    }
