"""Reconcile selected historical fund curves, daily snapshots and single-day amount estimates offline."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import sys
from decimal import Decimal
from itertools import pairwise
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["STOCK_OFFLINE"] = "1"

from stock import base, etf
from stock.etf import sh_nav
from stock.etf.nav import load_nav
from stock.etf.store import connection

SOURCE = ROOT / "evidence/old-nav-focus"
START, PREVIOUS, END = "2026-11-27", "2026-12-24", "2026-12-25"


def replay(db):
    manifest = json.loads((SOURCE / "attempts.json").read_bytes())
    count = 0
    for k, entry in manifest.items():
        raw = gzip.decompress((SOURCE / "public" / (k + ".js.gz")).read_bytes())
        assert hashlib.sha256(raw).hexdigest() == entry["sha256"]
        assert entry["url"] == sh_nav.url(k)
        info = sh_nav.ingest(db, k, START, END, raw, entry["fetched"])
        assert [PREVIOUS, END] == info["checked"] and info["available"] == 21
        count += info["updates"]
    return count


def verify(db):
    raw = json.loads((SOURCE / "candidates.json").read_bytes())
    records = {(x["day"], x["code"]): x for x in raw}
    codes = sorted({k for d, k in records})
    dates = sorted({d for d, k in records})
    assert len(raw) == len(records) == 147 and len(codes) == 7 and len(dates) == 21
    common = 0
    verified = set()
    values = {}
    shares = {
        (d, k): Decimal(s) / 10000
        for d, k, s in db.execute(
            "SELECT day,code,shares FROM current_data WHERE day BETWEEN ? AND ? AND market='SH'",
            (START, END),
        )
    }
    for d in dates:
        data, info = sh_nav.read(db, d)
        daily, _ = load_nav(db, d)
        evidence = {item["code"]: item for item in info}
        for k in codes:
            name, kind, num = data[k]
            x = records.pop((d, k))
            entry = evidence[k]
            assert (x["name"], x["unit_nav"], x["distribution_event"]) == (
                name,
                num,
                kind == sh_nav.EVENT,
            )
            assert (entry["source"], entry["hash"], entry["fetched"], entry["locator"]) == (
                x["source"],
                x["sha256"],
                x["fetched"],
                x["locator"],
            )
            assert entry["verified"] == f"{PREVIOUS},{END}"
            h = entry["hash"]
            if h not in verified:
                payload = db.execute("SELECT payload FROM responses WHERE hash=?", (h,)).fetchone()[0]
                assert hashlib.sha256(gzip.decompress(payload)).hexdigest() == h
                verified.add(h)
            values[d, k] = Decimal(num)
            if k in daily:
                assert daily[k][1] == "指数型-股票" and Decimal(daily[k][2]) == values[d, k]
                common += 1
    assert not records and len(verified) == 7 and common == 14
    estimates = 0
    coverage = {}
    for start, end in pairwise(dates[:-1]):
        report = etf.analyze(end=end, market="SH")
        assert report["start"] == start and report["estimate"]["historical"]
        subtotal = Decimal(0)
        included = []
        for p in report["products"]:
            if p["estimated_amount"] is None:
                continue
            k = p["code"]
            assert p["a"] and p["comparable"] and p["mapping_source"] and p["index_code"]
            nav = values[end, k]
            amount = (shares[end, k] - shares[start, k]) * nav
            assert Decimal(str(p["nav"])) == nav and Decimal(str(p["estimated_amount"])) == amount
            subtotal += amount
            included.append(k)
        summary = report["estimate"]
        assert sorted(included) == sorted(set(included)) and len(included) == summary["covered"]
        assert Decimal(str(summary["amount"])) == subtotal
        coverage[end] = {
            "codes": sorted(included),
            "eligible": summary["eligible"],
            "amount_wan_cny": str(subtotal),
        }
        estimates += len(included)
    bridges = 0
    for code in codes:
        for row in etf.detail(code, end=PREVIOUS)["history"]:
            day = row["date"]
            assert values[day, code] == Decimal(row["focus_nav"]["unit_nav"])
            b = row["asset_bridge"]
            if b:
                before = row["previous_date"]
                assert code in coverage[day]["codes"]
                assert shares[day, code] * values[day, code] - shares[before, code] * values[
                    before, code
                ] == Decimal(str(b["scale_change"]))
                bridges += 1
    assert set(codes) == set(coverage[PREVIOUS]["codes"]) and estimates == bridges == 133
    aliases = json.loads((SOURCE.parent / "sh-aliases/candidates.json").read_bytes())
    for alias in aliases:
        row = etf.detail(alias["code"], end=PREVIOUS)["history"][-1]
        assert all(alias[k] == v for k, v in row["nav_identity"].items())
        assert row["nav_identity"]["nav_name"] == row["focus_nav"]["name"]
    latest = etf.analyze(end=END)["estimate"]
    assert latest["covered"] == 1314 and not latest.get("historical")
    return {
        "checked": base.now(),
        "scope": "天天基金公开曲线，沪市 7 只补样。只作事后研究，未经交易所全量核验。同名、跟踪关系等条件仍限制实际使用。",
        "source_count": len(verified),
        "rows": len(raw),
        "common_with_daily_feed": common,
        "estimates_checked": estimates,
        "asset_changes_checked": bridges,
        "daily": coverage,
        "latest_daily_table_coverage_unchanged": latest["covered"],
    }


def main():
    assert sys.argv[1:] in ([], ["--store"]) and not os.getenv("STOCK_DATA_DIR")
    with connection() as db:
        if sys.argv[1:]:
            assert not (ROOT / "data/service.json").exists()
            print("first", replay(db), flush=True)
            assert replay(db) == 0
        result = verify(db)
    if sys.argv[1:]:
        (ROOT / "evidence/delivery/nav-focus.json").write_text(base.dumps(result, True), encoding="utf8")
    print("PASS", result["rows"], result["estimates_checked"], result["daily"][PREVIOUS])


if __name__ == "__main__":
    main()
