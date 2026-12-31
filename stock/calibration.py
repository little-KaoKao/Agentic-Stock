"""Opt-in probability tracking from immutable notes. Never look up a later quote."""

from __future__ import annotations

from collections import defaultdict

from . import base, quotes

VERSION = "up-close-v1"
RULE = (
    "复查日或之后首个可见的完整收盘或单位净值，严格高于当时最后可见值记为上涨。持平与下跌均记为未上涨。"
)
LIMITS = "只计已主动保存的首次复查。可能有选择偏差、重叠区间和不同期限。历史练习可能已知后续。分数不能说明交易收益或预测能力。"


def score(probability, initial, close):
    above = close > initial
    return {
        "up_probability": probability,
        "above": above,
        "brier": (probability - 100 * int(above)) ** 2 / 10000,
        "score_rule": VERSION,
    }


def _stats(values):
    """Mean squared probability error. Use exact integer points until division."""
    n = len(values)
    count = sum(up for _, up in values)
    return {
        "reviewed": n,
        "above": count,
        "predicted_pct": round(sum(p for p, _ in values) / n, 2) if n else None,
        "observed_pct": round(100 * count / n, 2) if n else None,
        "brier": round(sum((p - 100 * int(up)) ** 2 for p, up in values) / (10000 * n), 6)
        if n
        else None,
    }


def _summarize(title, rows, today):
    buckets = defaultdict(list)
    completed = []
    due = 0
    for p, saved, planned in rows:
        if saved is not None:
            item = base.unpack(saved)
            up = item["close"] > item["initial"]
            completed.append((p, up))
            buckets[p].append((p, up))
        elif planned <= today:
            due += 1
    return {
        "label": title,
        "registered": len(rows),
        "pending": len(rows) - len(completed),
        "due": due,
        **_stats(completed),
        "bins": [{"probability": p, **_stats(buckets[p])} for p in sorted(buckets)],
    }


def summarize(symbol=None):
    if symbol is not None:
        symbol = quotes.resolve(base.clean(symbol, "标的"))
    at = base.today()
    groups = {"prior": [], "practice": []}
    seen = set()
    duplicates = unscored = 0
    # An indexed side table avoids unpacking thousands of full chart snapshots.
    # SQLite insertion order, rather than a wall clock, breaks ties and clock changes.
    with base.db() as conn:
        for row in conn.execute(
            """
            SELECT n.symbol,n.stamp,n.due,f.observed,f.period,f.probability,
                   (SELECT c.payload FROM notes c WHERE c.parent=n.id AND c.kind='review'
                       ORDER BY c.rowid LIMIT 1) AS saved
            FROM notes n LEFT JOIN forecasts f ON f.decision=n.id
            WHERE n.kind='decision' AND (? IS NULL OR n.symbol=?) ORDER BY n.rowid
        """,
            (symbol, symbol),
        ):
            if row["probability"] is None:
                unscored += 1
                continue
            key = tuple(row[k] for k in ("symbol", "period", "observed", "due"))
            if key in seen:
                duplicates += 1
                continue
            seen.add(key)
            group = "prior" if row["stamp"][:10] < row["due"] else "practice"
            groups[group].append((row["probability"], row["saved"], row["due"]))
    return {
        "version": VERSION,
        "symbol": symbol,
        "today": at,
        "rule": RULE,
        "limits": LIMITS,
        "registered": len(seen),
        "unscored": unscored,
        "duplicates": duplicates,
        "reviewed": sum(row[1] is not None for rows in groups.values() for row in rows),
        "group_rule": "按上海日期分组。复查日前保存和复查日当天或之后补练分开统计。相同标的、周期、末根日期和复查日只取首次填写的概率。",
        "metric": "布里尔分数为概率与实际结果（涨为1，未涨为0）之差的平方再取均值。越小越好，每次填50%得0.25。",
        "prior": _summarize("复查日前记录", groups["prior"], at),
        "practice": _summarize("历史练习", groups["practice"], at),
    }
