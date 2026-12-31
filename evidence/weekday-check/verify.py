"""Compare the independent results with actual CLI output in a private replica."""

from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import subprocess
import tempfile
import zlib
from contextlib import closing
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from statistics import median

from recompute import CASES, CST, HERE, KEYS, ROOT, read_source, recompute, save


def copy_prices(work):
    """Pin three immutable public series; no personal records or WAL writes."""
    real = ROOT / "data/research.sqlite3"
    url = real.as_uri() + "?mode=ro&immutable=1"
    with (
        closing(sqlite3.connect(url, uri=True)) as source,
        closing(sqlite3.connect(work / "research.sqlite3")) as target,
    ):
        source.execute("PRAGMA query_only = 1")
        for name in ("instruments", "series"):
            ddl = source.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (name,)
            ).fetchone()[0]
            target.execute(ddl)
        for case in CASES:
            meta = source.execute("SELECT * FROM instruments WHERE id=?", (case.symbol,)).fetchone()
            series = source.execute(
                "SELECT * FROM series WHERE id=? AND symbol=?", (case.revision, case.symbol)
            ).fetchone()
            if series is None:
                raise ValueError("缺指定的历史版本，请停止正式工作台并确认原项目数据存在。")
            assert hashlib.sha256(zlib.decompress(series[-1])).hexdigest() == case.series_sha256
            target.execute(
                "INSERT INTO instruments VALUES(?,?,?,?,?,?,?,?)", (*meta[:6], series[-2], case.revision)
            )
            target.execute("INSERT INTO series VALUES(?,?,?,?,?,?,?,?,?)", series)
        target.commit()


def cli(work, case, brief=False):
    command = [
        str(ROOT / "stock.cmd"),
        "weekdays",
        case.symbol,
        "--start",
        case.start,
        "--end",
        case.end,
        "--fee",
        str(case.rate_bp / 100),
        "--budget",
        str(case.grant / 100),
        "--weeks",
        str(case.weeks),
        "--revision",
        str(case.revision),
    ]
    if brief:
        command.append("--brief")
    output = subprocess.run(
        command,
        env=dict(
            os.environ,
            STOCK_DATA_DIR=str(work),
            STOCK_OFFLINE="1",
            UV_OFFLINE="1",
            TMP=str(work),
            TEMP=str(work),
            TMPDIR=str(work),
            PYTHONDONTWRITEBYTECODE="1",
        ),
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
        timeout=60,
        encoding="utf-8",
    )
    if output.returncode:
        raise RuntimeError(
            f"{case.symbol} {output.returncode} {output.stdout[-180:]} {output.stderr[-500:]}"
        )
    return json.loads(output.stdout)


def money(value):
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def gap(values, i):
    prices = [Decimal(str(x)) for x in values]
    return money(prices[i] - sum(prices) / len(prices))


def rank(values, i):
    return 1 + sum(x > values[i] for x in values)


class Check:
    def __init__(self):
        self.n = 0
        self.err = []

    def verify(self, label, actual, expected):
        self.n += 1
        if actual != expected:
            self.err.append(dict(field=label, actual=actual, expected=expected))

    def window(self, source, actual, expect):
        context = f"{source} {expect['start']}"
        for key in ("start", "end", "assets", "invested"):
            self.verify(f"{context} {key}", actual[key], expect[key])
        amounts = expect["assets"]
        self.verify(f"{context} highest", actual["highest"], expect["leaders"])
        self.verify(f"{context} valued", actual["valued"], expect["valuation_date"])
        self.verify(f"{context} weeks", actual["weeks"], expect["deposits"])
        self.verify(f"{context} thu_rank", actual["thu_rank"], rank(amounts, 3))
        self.verify(f"{context} thu_gap", actual["thu_gap"], gap(amounts, 3))
        self.verify(f"{context} spread", actual["spread"], round(max(amounts) - min(amounts), 2))

    def account(self, i, actual, reference, full, grant):
        key = KEYS[i]
        for field in (
            "name",
            "assets",
            "market",
            "cash",
            "fees",
            "trades",
            "max_drawdown_pct",
            "avg_exposure_pct",
            "twr_pct",
            "return_pct",
            "xirr_pct",
        ):
            self.verify(f"{key} {field}", actual[field], reference[field])
        self.verify(f"{key} key", actual["key"], key)
        self.verify(f"{key} units", round(actual["units"], 8), round(reference["units"], 8))
        self.verify(f"{key} delayed", actual["delayed"], reference["delayed_fills"])
        self.verify(f"{key} missed", actual["missed"], reference["failed"])
        self.verify(f"{key} unscheduled", actual["unscheduled"], reference["not_due"])
        self.verify(f"{key} pending", len(actual["pending"]), reference["pending"])
        self.verify(f"{key} rank", actual["rank"], rank(full["assets"], i))
        self.verify(f"{key} gap", actual["gap"], gap(full["assets"], i))
        ledger = actual["ledger"]
        credits = [row for row in ledger if row["kind"] == "deposit"]
        debits = [row for row in ledger if row["kind"] == "weekly"]
        self.verify(f"{key} credits", len(credits), full["deposits"])
        self.verify(f"{key} debits", len(debits), len(reference["orders"]))
        self.verify(f"{key} ledger", len(ledger), len(credits) + len(debits))
        first = date.fromisoformat(full["start"])
        for n, row in enumerate(credits):
            self.verify(f"{key} deposit {n} date", row["date"], str(first + timedelta(weeks=n)))
            self.verify(f"{key} deposit {n} grant", row["amount"], grant / 100)
        for j, (entry, want) in enumerate(zip(debits, reference["orders"])):
            prefix = f"{key} order {j}"
            for name, field in (
                ("signal_date", "scheduled"),
                ("date", "attempted"),
                ("planned", "budget"),
                ("price", "price"),
                ("fee", "fee"),
                ("amount", "net"),
            ):
                self.verify(f"{prefix} {name}", entry[name], want[field])
            self.verify(f"{prefix} status", entry["status"], "已成交" if want["filled"] else "未成交")
            self.verify(
                f"{prefix} execution_date",
                entry["execution_date"],
                want["attempted"] if want["filled"] else None,
            )
            self.verify(
                f"{prefix} units",
                math.isclose(entry["quantity"], want["units"], abs_tol=1e-10, rel_tol=1e-13),
                True,
            )
        # Carry every rounded posted cash amount forward, independently of
        # valuation. This catches overlapping commitments and fees charged twice.
        balance = 0
        for j, entry in enumerate(ledger):
            if entry["kind"] == "deposit":
                balance += grant
            elif entry["status"] == "已成交":
                balance -= round(100 * entry["amount"]) + round(100 * entry["fee"])
            self.verify(f"{key} ledger {j} cash", entry["cash"], balance / 100)

    def inspect(self, case, actual, expected):
        check = self.verify
        full = expected["full"]
        check("pinned revision", actual["revision"], case.revision)
        check("symbol", actual["instrument"]["id"], case.symbol)
        check("mode", actual["params"]["mode"], case.mode)
        check("weekly deposit", actual["params"]["budget"], case.grant / 100)
        check("fee", actual["params"]["fee"], case.rate_bp / 100)
        check("sample_start", actual["sample_start"], case.start)
        check("last_available", actual["last_available"], case.end)
        self.window("full", actual, full)
        check("accounts", len(actual["accounts"]), 5)
        for i, (acct, ref) in enumerate(zip(actual["accounts"], full["accounts"])):
            self.account(i, acct, ref, full, case.grant)
        raw = read_source(case)
        check("input count", len(actual["inputs"]), len(raw))
        for price, row in zip(raw, actual["inputs"]):
            check("input date", row["date"], str(price.day))
            check("input close", row["close"], float(price.close / 100))
            if case.mode != "nav":
                check("input open", row["open"], float(price.buy / 100))
            check("input timing", (row.get("available_date") or row["date"]) <= case.end, True)
        full_start = date.fromisoformat(full["start"])
        raw = [r for r in raw if r.day >= full_start]
        check("valuation days", actual["days"], len(raw))
        check("curve length", len(actual["curve"]), len(raw))
        for j, (point, price) in enumerate(zip(actual["curve"], raw)):
            invested = (1 + (price.day - full_start).days // 7) * case.grant / 100
            check(f"curve {j} date", point["date"], str(price.day))
            check(f"curve {j} price", point["close"], float(price.close / 100))
            check(f"curve {j} invested", point["invested"], invested)
            eq = [a["series"][j]["assets"] for a in full["accounts"]]
            for i, k in enumerate(KEYS):
                check(f"curve {j} {k}", point[k], eq[i])
                check(f"curve {j} {k}_gap", point[k + "_gap"], gap(eq, i))
        rolling = actual["rolling"]
        check("rolling width", rolling["weeks"], case.weeks)
        check("stride", rolling["stride"], 4)
        check("omitted", [r["end"] for r in rolling["skipped"]], expected["omitted_fridays"])
        check("count", rolling["count"], len(expected["rolling"]))
        check("sole top", rolling["sole_top"], expected["single_leads"][3])
        check("shared top", rolling["shared_top"], expected["shared_leads"][3])
        gaps = [Decimal(str(gap(r["assets"], 3))) for r in expected["rolling"]]
        check("median gap", rolling["median_gap"], money(median(gaps)) if gaps else None)
        check("positive", rolling["positive"], sum(n > 0 for n in gaps))
        check("negative", rolling["negative"], sum(n < 0 for n in gaps))
        for label, sequence in (("annual", actual["annual"]), ("rolling", rolling["rows"])):
            check(f"{label} length", len(sequence), len(expected[label]))
            for row, ref in zip(sequence, expected[label]):
                self.window(label, row, ref)


def exercise(work, case):
    want = recompute(case)
    result = cli(work, case)
    test = Check()
    test.inspect(case, result, want)
    boundary = {}
    if case.grant in (46_502, 46_503):
        one = result["accounts"][2]["ledger"][1]
        enough = case.grant == 46_503
        boundary = {k: one[k] for k in ("date", "status", "price", "quantity", "amount", "fee", "cash")}
        test.verify(
            "2025-10-15 integer-lot boundary",
            boundary,
            {
                "date": "2025-10-15",
                "price": 4.648,
                "status": "已成交" if enough else "未成交",
                "quantity": 100 if enough else 0,
                "amount": 464.8 if enough else 0,
                "fee": 0.23 if enough else 0,
                "cash": 0 if enough else 465.02,
            },
        )
    full = want["full"]
    rolling = result["rolling"]
    status = {
        "ok": not test.err,
        "checks": test.n,
        "mismatches": len(test.err),
        "first_mismatches": test.err[:8],
        "symbol": case.symbol,
        "version": result["version"],
        "revision": result["revision"],
        "requested_start": case.start,
        "requested_end": case.end,
        "params": result["params"],
        "input_rows": case.rows,
        "sessions_invested": result["days"],
        "invested_per_plan": full["invested"],
        "deposits_per_plan": full["deposits"],
        "orders_checked": sum(len(a["orders"]) for a in full["accounts"]),
        "delayed_fills": sum(a["delayed_fills"] for a in full["accounts"]),
        "failed_small_orders": sum(a["failed"] for a in full["accounts"]),
        "not_due": sum(a["not_due"] for a in full["accounts"]),
        "year_windows": len(want["annual"]),
        "rolling_windows": rolling["count"],
        "omitted_fridays": want["omitted_fridays"],
        "thursday_top": rolling["sole_top"],
        "thursday_shared": rolling["shared_top"],
        "thursday_median_gap": rolling["median_gap"],
        "assets_mon_to_fri": full["assets"],
        **({"lot_boundary": boundary} if boundary else {}),
    }
    print(case.symbol, case.grant / 100, case.weeks, status["ok"], test.n, test.err[:2], flush=True)
    return status


def main():
    if not __debug__:
        raise SystemExit("请勿关闭 Python 断言。")
    extra = [
        replace(CASES[1], weeks=7),
        replace(CASES[2], grant=18_000, weeks=4),
        replace(CASES[2], end="2026-12-23", rows=296, weeks=52),
        replace(CASES[2], grant=46_503),
        replace(CASES[2], grant=46_502),
    ]
    with tempfile.TemporaryDirectory(dir=HERE, prefix="本地复验 ") as temp:
        work = Path(temp).resolve()
        copy_prices(work)
        checks = [exercise(work, case) for case in (*CASES, *extra)]
    result = {
        "ok": all(t["ok"] for t in checks),
        "at": datetime.now(CST).isoformat(timespec="seconds"),
        "scope": "三份原件独立计算，正式库只读。隔离目录执行 stock.cmd weekdays，STOCK_OFFLINE=1。",
        "checks": sum(t["checks"] for t in checks),
        "cases": checks,
    }
    save("verified.json", result)
    print("PASS" if result["ok"] else "FAIL", result["checks"])
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
