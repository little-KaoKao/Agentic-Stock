"""Offline reconciliation between archived exchange unit NAV sheets, the ETFS database and the user-facing estimates."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import sys
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["STOCK_OFFLINE"] = "1"

from stock import base, etf
from stock.etf import sz_nav
from stock.etf.nav import load_nav
from stock.etf.store import connection

SOURCE = ROOT / "evidence/old-nav-sz"
START = "2026-11-27"
END = "2026-12-24"


def replay(db):
    manifest = json.loads((SOURCE / "manifest.json").read_bytes())
    batches = []
    for key, info in manifest.items():
        if not key.startswith("sz-open-") or not key.endswith(".xlsx"):
            continue
        query = parse_qs(urlsplit(info["source"]).query)
        start, end = query["txtKsrq"][0], query["txtZzrq"][0]
        x, y = key, key[:-5]
        assert (
            sz_nav.url(start, end, xlsx=True) == info["source"]
            and sz_nav.url(start, end) == manifest[y]["source"]
        )
        data, meta = [gzip.decompress((SOURCE / "sources" / (k + ".gz")).read_bytes()) for k in (x, y)]
        assert hashlib.sha256(data).hexdigest() == info["sha256"]
        assert hashlib.sha256(meta).hexdigest() == manifest[y]["sha256"]
        batches.append(sz_nav.ingest(db, start, end, meta, data, info["fetched"]))
    assert len(batches) == 6 and sum(len(b["updated"]) + len(b["unchanged"]) for b in batches) == 20
    return sum(len(b["updated"]) for b in batches)


def verify(db):
    raw = json.loads((SOURCE / "candidates.json").read_bytes())
    records = {(x["day"], x["code"]): x for x in raw}
    assert len(raw) == len(records) == 15623
    status = sz_nav.status(START, END)
    assert status["matched"] == len(raw) and status["etfs"] == 15644
    values = {}
    claims = {}
    refs = set()
    for day in status["days"]:
        d = day["day"]
        data, info = sz_nav.read(db, d)
        assert info == day["snapshot"]
        for code, (name, value, line) in data.items():
            x = records.pop((d, code))
            assert (x["name"], x["nav"], x["unit"], x["locator"]) == (
                name,
                value,
                "元/份",
                f"开放式基金净值!D{line}",
            )
            assert (info["source"], info["hash"], info["fetched"]) == (
                x["source"],
                x["sha256"],
                x["fetched"],
            )
            values[d, code] = Decimal(value)
        for h in (info["hash"], info["metadata_hash"]):
            if h not in refs:
                payload = db.execute("SELECT payload FROM responses WHERE hash=?", (h,)).fetchone()[0]
                assert hashlib.sha256(gzip.decompress(payload)).hexdigest() == h
                refs.add(h)
    assert not records and len(refs) == 12
    east, _ = load_nav(db, END)
    common = {k for k in east if (END, k) in values}
    assert len(common) == 762 and all(values[END, k] == Decimal(east[k][2]) for k in common)
    shares = {
        (day, code): Decimal(shares) / 10000
        for day, code, shares in db.execute(
            "SELECT day,code,shares FROM current_data WHERE day BETWEEN ? AND ? AND market='SZ'",
            (START, END),
        )
    }
    covered = 0
    for d in status["days"][1:]:
        end = d["day"]
        result = etf.analyze(end=end, market="SZ")
        start = result["start"]
        subtotal = Decimal(0)
        count = 0
        for p in result["products"]:
            if p["estimated_amount"] is None:
                continue
            k = p["code"]
            today = shares[end, k]
            previous = shares[start, k]
            n = values[end, k]
            assert p["a"] and p["comparable"] and p["index_code"] and p["mapping_source"]
            assert (
                Decimal(str(p["nav"])) == n
                and Decimal(str(p["estimated_amount"])) == (today - previous) * n
            )
            assert (start, k) in values
            subtotal += (today - previous) * n
            count += 1
        assert result["estimate"]["covered"] == count
        if count:
            assert Decimal(str(result["estimate"]["amount"])) == subtotal
        claims[end] = {
            "eligible": result["estimate"]["eligible"],
            "covered": count,
            "amount_wan_cny": str(subtotal) if count else None,
        }
        covered += count
    for code in ["159770", "159758", "159915"]:
        detail = etf.detail(code, end=END)
        for item in detail["history"]:
            t = item["date"]
            assert values[t, code] == Decimal(item["official_nav"]["unit_nav"])
            if item["asset_bridge"]:
                before = item["previous_date"]
                delta = shares[t, code] * values[t, code] - shares[before, code] * values[before, code]
                assert delta == Decimal(str(item["asset_bridge"]["scale_change"]))
    return {
        "checked": base.now(),
        "source": sz_nav.PAGE,
        "scope": "深市，按当期可核映射与单位净值覆盖估算，不外推缺项。",
        "raw_responses": len(refs),
        "matches": status["matched"],
        "share_rows": status["etfs"],
        "common_with_daily_feed": len(common),
        "estimates_checked": covered,
        "daily": claims,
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
        (ROOT / "evidence/delivery/nav-history.json").write_text(
            base.dumps(result, True), encoding="utf8"
        )
    print("PASS", result["matches"], result["estimates_checked"], result["daily"][END])


if __name__ == "__main__":
    main()
