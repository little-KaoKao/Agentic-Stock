"""Independently cross-check the first delivery's nine event samples against both local databases.

This script is deliberately offline. Re-running it refreshes evidence in its own directory only.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import sqlite3
import sys
import zlib
from collections import Counter
from contextlib import closing
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BASE = "2026-11-27"
END = "2026-12-25"
SHORT = "2026-12-22"
# Pinned delivery revisions, so a later price refresh does not change the test input.
SAMPLES = {
    "SH.ETF.510300": 3,
    "SH.ETF.510500": 10,
    "SH.ETF.510880": 8,
    "SH.ETF.515180": 7,
    "SH.ETF.561630": 6,
    "SH.ETF.588000": 11,
    "SZ.ETF.159758": 5,
    "SZ.ETF.159770": 2,
    "SZ.ETF.159915": 9,
}


def require(check, message):
    if not check:
        raise RuntimeError(message)


def write_json(name, data):
    (HERE / name).write_text(
        json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf8"
    )


def independently_check(symbol, revision, data, price_db, share_db):
    market, _, code = symbol.split(".")
    record = price_db.execute(
        "SELECT info,bars,hash FROM series WHERE symbol=? AND id=?", (symbol, revision)
    ).fetchone()
    meta = json.loads(record["info"])
    require(meta["source"] == "tencent" and meta["adjustment"] == "raw", f"{symbol} 行情口径错误")
    prices = {
        r["date"]: r["close"]
        for r in json.loads(zlib.decompress(record["bars"]))
        if BASE <= r["date"] <= END and (r.get("available_date") or r["date"]) <= END
    }
    shares = {
        r["day"]: dict(r)
        for r in share_db.execute(
            "SELECT a.day,a.shares,a.batch,a.rev,b.finished,p.hash FROM current_data a"
            " JOIN batches b ON a.batch=b.id JOIN pages p ON p.batch=a.batch AND p.page=a.page"
            " WHERE a.market=? AND a.code=? AND a.day BETWEEN ? AND ? AND b.state='ok'",
            (market, code, BASE, END),
        )
    }
    dates = sorted(prices)
    require(len(dates) == 21 and dates == sorted(shares), f"{symbol} 行情和份额交易日未对齐")
    require(data["revision"] == revision and data["symbol"] == symbol, "行情版本不一致")
    by_day = {e["day"]: e for e in data["events"]}
    prior_end = -1
    accepted = []
    candidates = 0
    checked = []
    for position, day in enumerate(dates[1:], 1):
        prev = dates[position - 1]
        baseline = shares[prev]["shares"]
        diff = shares[day]["shares"] - baseline
        # 0.5% is exactly 1/200. Do not compare a rounded displayed percentage.
        if abs(diff) * 200 < baseline:
            require(day not in by_day, f"{symbol} {day} 误入阈值")
            continue
        candidates += 1
        e = by_day[day]
        require(
            abs(e["pct"] - diff * 100 / baseline) <= 0.00000051 and e["delta"] == diff / 10000,
            f"{symbol} {day} 日差错误",
        )
        require(
            e["close"] == prices[day]
            and e["known_at"] == max(shares[day]["finished"], shares[prev]["finished"]),
            f"{symbol} {day} 观测时点或基准价不符",
        )
        require(
            e["known_at"][:10] > END and e["track_return_pct"] is None and not e["track_included"],
            f"{symbol} {day} 首见后数据不应存在",
        )
        if position + 3 >= len(dates):
            require(
                e["state"] == "pending" and e["target_close"] is None and e["return_pct"] is None,
                f"{symbol} {day} 截止日泄漏",
            )
            continue
        target = dates[position + 3]
        raw = (prices[target] - prices[day]) * 100 / prices[day]
        require(
            e["target_day"] == target
            and e["target_close"] == prices[target]
            and abs(e["return_pct"] - raw) < 0.00000001,
            f"{symbol} {day} 末日或变化率错误",
        )
        usable = position >= prior_end
        require(
            e["included"] == usable and e["state"] == ("complete" if usable else "overlap"),
            f"{symbol} {day} 交叠规则错误",
        )
        checked.append(day)
        if usable:
            accepted.append(("increase" if diff > 0 else "decrease", raw))
            prior_end = position + 3
    require(len(by_day) == candidates, "候选数或信号日不符")
    for side, s in data["summary"].items():
        subset = [v for direction, v in accepted if side in ("all", direction)]
        require(len(subset) == s["included"] and sum(v > 0 for v in subset) == s["up"], "分方向数量错误")
        require(
            (not subset and s["median_pct"] is None and s["up_pct"] is None)
            or subset
            and abs(median(subset) - s["median_pct"]) < 0.00000051,
            "分方向中位数错误",
        )
    return {
        "symbol": symbol,
        "revision": revision,
        "paired_dates": len(prices),
        "candidates": candidates,
        "complete": len(checked),
        "included": len(accepted),
        "price_series_hash": record["hash"],
        "share_inputs_hash": hashlib.sha256(json.dumps(shares, sort_keys=True).encode()).hexdigest(),
    }


def main():
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT))
    os.environ["STOCK_OFFLINE"] = "1"
    os.environ["STOCK_DATA_DIR"] = str(ROOT / "data")
    calls = []

    def audit(event, _args):
        if event.startswith("socket.") and event != "socket.__new__":
            calls.append(event)
            raise RuntimeError("复核仅限离线，拒绝外部访问。")

    sys.addaudithook(audit)
    from stock import base
    from stock.etf.events import study

    def readonly(file):
        db = sqlite3.connect((ROOT / "data" / file).as_uri() + "?mode=ro", uri=True)
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        return db

    totals = Counter()
    items = []
    checks = []
    with (
        closing(readonly("research.sqlite3")) as prices,
        closing(readonly("etf/shares.sqlite3")) as shares,
    ):
        for symbol, revision in SAMPLES.items():
            market, _, code = symbol.split(".")
            data = study(code, market, end=END, revision=revision)
            checks.append(independently_check(symbol, revision, data, prices, shares))
            all_events = data["summary"]["all"]
            totals.update(
                {
                    k: all_events[k]
                    for k in ("count", "complete", "included", "pending", "missing", "overlap")
                }
            )
            totals["tracked"] += data["trackable"]["all"]["included"]
            items.append(
                [
                    market,
                    code,
                    data["name"],
                    revision,
                    all_events["count"],
                    all_events["complete"],
                    all_events["overlap"],
                    all_events["included"],
                    all_events["pending"],
                    all_events["missing"],
                    all_events["median_pct"],
                    all_events["up"],
                    all_events["up_pct"],
                    data["summary"]["increase"]["included"],
                    data["summary"]["decrease"]["included"],
                    data["trackable"]["all"]["included"],
                ]
            )
            write_json(code + ".json", data)
    masked = study("159770", "SZ", end=SHORT, days=17, revision=SAMPLES["SZ.ETF.159770"])
    withheld = [e for e in masked["events"] if e["target_day"] > SHORT]
    require(
        withheld
        and all(
            e["state"] == "pending" and e["return_pct"] is None and e["target_close"] is None
            for e in withheld
        ),
        "早期截止日泄露未来价格",
    )
    write_json("159770-asof-2026-12-22.json", masked)
    require(not calls, "出现网络事件")
    with (HERE / "九只ETF事件核验.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            (
                "市场",
                "代码",
                "产品",
                "价格版本",
                "候选",
                "完整",
                "重叠",
                "纳入",
                "待揭晓",
                "缺价",
                "价格变化中位数(%)",
                "上涨样本",
                "上涨占比(%)",
                "增加后纳入",
                "减少后纳入",
                "首见后纳入",
            )
        )
        writer.writerows(items)
    report = {
        "status": "pass",
        "generated": base.now(),
        "socket_events": calls,
        "end": END,
        "threshold_pct": 0.5,
        "horizon": 3,
        "signal_days": 20,
        "totals": dict(totals),
        "checked": checks,
        "withheld_as_of": SHORT,
        "withheld_days": [e["day"] for e in withheld],
        "note": "只对单只产品内部去重叠。多只 ETF 可能同日且相互关联，汇总数量不可视为独立样本。",
    }
    write_json("checks.json", report)
    print("pass", dict(totals), "withheld", len(withheld), "socket events", len(calls))


if __name__ == "__main__":
    main()
