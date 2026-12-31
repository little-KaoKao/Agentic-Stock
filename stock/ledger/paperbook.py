"""Immutable paper-book observations, postings, and week-by-week reports."""

from __future__ import annotations

import json
import re
import zlib
from collections import defaultdict
from datetime import date
from hashlib import sha256

from .common import ZERO, D, amount, percent
from .storage import store, timestamp

SCHEMA = """
CREATE TABLE IF NOT EXISTS controls (
    ident TEXT PRIMARY KEY,
    paused INTEGER NOT NULL DEFAULT 0,
    hold INTEGER NOT NULL DEFAULT 0,
    reason TEXT NOT NULL DEFAULT '',
    attempted TEXT
);
CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY, ident TEXT NOT NULL, asof TEXT NOT NULL,
    last_date TEXT NOT NULL, saved TEXT NOT NULL, payload BLOB NOT NULL,
    UNIQUE(ident, last_date)
);
CREATE TABLE IF NOT EXISTS postings (
    ident TEXT NOT NULL, event_id TEXT NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY (ident, event_id)
);
CREATE TABLE IF NOT EXISTS intents (
    ident TEXT NOT NULL, order_id TEXT NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY (ident, order_id)
);
"""


def key(code, book, scenario):
    if book not in ("history", "clock"):
        raise ValueError("模拟账本可选择 history 或 clock")
    if not isinstance(code, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}", code):
        raise ValueError("请传入有效的标的代码")
    if not isinstance(scenario, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", scenario):
        raise ValueError("情景编号应为 1 至 32 个字母、数字、下划线或横线")
    return f"{code.upper()}@{scenario}"


def open_book(base, book, *, write=False):
    return store(base, f"paper-{book}.sqlite3", SCHEMA, write=write)


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def fingerprint(rows):
    data = [
        [
            r.date,
            r.available,
            r.known,
            format(r.price.normalize(), "f"),
            format(r.close.normalize(), "f"),
            r.can_buy,
            *([] if r.signal_allowed else [False]),
        ]
        for r in rows
    ]
    return sha256(canonical(data).encode()).hexdigest()


def lookup(conn, ident, asof=None):
    control = {"paused": 0, "hold": 0, "reason": "", "attempted": None}
    if conn is None:
        return control, None
    if asof is None:
        config = conn.execute("SELECT * FROM controls WHERE ident=?", (ident,)).fetchone()
        if config:
            control = dict(config)
    row = conn.execute(
        "SELECT payload FROM snapshots WHERE ident=? AND asof<=? ORDER BY id DESC LIMIT 1",
        (ident, asof or "9999-12-31"),
    ).fetchone()
    return control, json.loads(zlib.decompress(row["payload"])) if row else None


def set_control(conn, ident, *, paused, hold, reason, attempted=None):
    conn.execute(
        "INSERT INTO controls(ident,paused,hold,reason,attempted) VALUES(?,?,?,?,?) "
        "ON CONFLICT(ident) DO UPDATE SET paused=excluded.paused,hold=excluded.hold,"
        "reason=excluded.reason,attempted=excluded.attempted",
        (ident, bool(paused), bool(hold), reason, attempted),
    )


def publish(conn, ident, snap):
    """Persist only immutable rows. A pending order moves to the postings table once."""
    posted = {r["id"]: canonical(r) for r in snap["ledger"] if r["status"] != "待成交"}
    intent_fields = ("id", "kind", "action", "observation_date", "planned", "signal_date", "signal_time")
    intents = {r["id"]: canonical({k: r[k] for k in intent_fields}) for r in snap["orders"]}
    if len(intents) != len(snap["orders"]) or len(posted) + len(snap["pending"]) != len(snap["ledger"]):
        raise ValueError("同一日出现重复交易编号")
    for table, field, proposed in [("postings", "event_id", posted), ("intents", "order_id", intents)]:
        for row in conn.execute(f"SELECT {field},payload FROM {table} WHERE ident=?", (ident,)):
            if proposed.pop(row[field], None) != row["payload"]:
                raise ValueError("既有交易或委托与重算结果冲突，已停止记账")
    conn.executemany("INSERT INTO postings VALUES(?,?,?)", ((ident, k, v) for k, v in posted.items()))
    conn.executemany("INSERT INTO intents VALUES(?,?,?)", ((ident, k, v) for k, v in intents.items()))
    conn.execute(
        "INSERT INTO snapshots(ident,asof,last_date,saved,payload) VALUES(?,?,?,?,?)",
        (ident, snap["asof"], snap["last_date"], timestamp(), zlib.compress(canonical(snap).encode())),
    )
    return len(posted), len(intents)


def weekly(result):
    groups = defaultdict(list)
    for bar in result["curve"]:
        year, week, _ = date.fromisoformat(bar["date"]).isocalendar()
        groups[f"{year}-W{week:02d}"].append(bar)
    by_day = defaultdict(list)
    for order in result["timing"]["ledger"]:
        if order["status"] == "已成交":
            by_day[order["execution_date"]].append(order)
    opening, nav = ZERO, D(1)
    rows = []
    for week, points in groups.items():
        inflow = sum((D(str(p["deposit"])) for p in points), ZERO)
        fills = [order for p in points for order in by_day[p["date"]]]
        last = points[-1]
        assets = D(str(last["timing"]))
        cash = D(str(last["timing_cash"]))
        end_nav = D(str(last["timing_nav"]))
        rows.append(
            {
                "week": week,
                "start": points[0]["date"],
                "end": last["date"],
                "sessions": len(points),
                "opening": amount(opening),
                "deposit": amount(inflow),
                "assets": amount(assets),
                "invested": last["invested"],
                "pnl": amount(assets - opening - inflow),
                "return_pct": percent(end_nav / nav - 1) if nav else None,
                "trades": len(fills),
                "fees": amount(sum((D(str(r["fee"])) for r in fills), ZERO)),
                "cash": amount(cash),
                "market": amount(assets - cash),
            }
        )
        opening, nav = assets, end_nav
    return rows


def report(snap):
    clock = "上海实时时钟模拟" if snap["book"] == "clock" else "历史时钟模拟"
    head = [
        f"# {snap['code']} · 模拟盘周报",
        "",
        f"{clock} · 情景 {snap['scenario']} · 截至 {snap['asof']} · 末条行情 {snap['last_date']}",
        "",
        "仅用于检验模拟规则，未连接证券账户。金额以人民币元计，价格或净值为元每份。",
        "",
        snap["summary"],
        "",
        (
            f"累计模拟入金 {snap['invested']:,.2f} 元，期末资产 {snap['assets']:,.2f} 元，"
            f"其中现金 {snap['cash']:,.2f} 元，持仓市值 {snap['market']:,.2f} 元，"
            f"成交 {snap['trades']} 笔，买入费用 {snap['fees']:,.2f} 元。"
        ),
    ]
    if snap.get("source"):
        src = snap["source"]
        head.extend(
            [
                "",
                (
                    f"行情来源为 {src['provider']}，标的 {src['symbol']}，口径为{src['basis']}。"
                    f"模拟起始日 {snap['start']}。"
                ),
            ]
        )
    if snap["weekly"]:
        w = snap["weekly"][-1]
        head.extend(
            [
                "",
                "## 最近一个样本周",
                "",
                (
                    f"{w['start']} 至 {w['end']} 共 {w['sessions']} 条记录，"
                    f"剔除新增入金 {w['deposit']:,.2f} 元后，周内盈亏 {w['pnl']:+,.2f} 元。"
                    f"周内成交 {w['trades']} 笔，费用 {w['fees']:,.2f} 元。"
                    "首尾可能是部分周。下周复查未成交委托和缺价，别把外部入金计作收益。"
                ),
                "",
                "| 周次 | 截至 | 期初 | 入金 | 期末 | 盈亏 | 组合净值变化 | 成交 | 费用 |",
                "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for w in reversed(snap["weekly"]):
            rate = f"{w['return_pct']:+.2f}%" if w["return_pct"] is not None else "不可算"
            head.append(
                f"| {w['week']} | {w['end']} | {w['opening']:,.2f} | {w['deposit']:,.2f} | "
                f"{w['assets']:,.2f} | {w['pnl']:+,.2f} | {rate} | {w['trades']} | {w['fees']:,.2f} |"
            )
    if snap["orders"]:
        head.extend(
            [
                "",
                "## 最近十笔委托",
                "",
                "| 信号日 | 类型 | 含费预算 | 执行日 | 价格 | 状态 |",
                "| --- | --- | ---: | --- | ---: | --- |",
            ]
        )
        for order in reversed(snap["orders"][-10:]):
            head.append(
                f"| {order['signal_date']} | {order['action']} | {order['planned']:,.2f} | "
                f"{order['execution_date'] or '—'} | {order['price'] or '—'} | {order['status']} |"
            )
    head.extend(
        [
            "",
            "## 规则和局限",
            "",
            *[f"- {line}" for line in snap["rules"] + snap["warnings"]],
            "",
            f"账本版本 `{snap['version']}`，行情计算字段指纹 `{snap['fingerprint']}`。",
        ]
    )
    return "\n".join(head) + "\n"
