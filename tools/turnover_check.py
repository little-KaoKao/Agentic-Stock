"""Replay the two exchange trade sources. No connection to the Internet, no share imports."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["STOCK_OFFLINE"] = "1"
from stock import base, etf
from stock.etf import turnover as t
from stock.etf.store import connection

OUT = ROOT / "evidence"
START, END = "2026-11-27", "2026-12-25"
PRIOR = "2026-12-24"


def read(root, key):
    return gzip.decompress((root / "sources" / (key + ".gz")).read_bytes())


def restore_trades(db):
    batches = []
    sh = OUT / "volume-sh"
    for path in sorted(sh.glob("sources/d-*.json.gz")):
        name = path.name[:-3]
        code, day = name[2:8], name[9:19]
        data = read(sh, name)
        info = json.loads((path.parent / (name + ".json")).read_bytes())
        assert info["url"] == t.sh_url(code, day) and hashlib.sha256(data).hexdigest() == info["sha256"]
        batches.append(t.ingest(db, "SH", code, day, day, data, info["fetched"]))
    sz = OUT / "volume-sz"
    meta = json.loads((sz / "manifest.json").read_bytes())
    for idx in range(48, 53):
        a, b = f"daily-{idx}.xlsx", f"week-{idx}"
        xlsx, headers = read(sz, a), read(sz, b)
        args = parse_qs(urlsplit(meta[a]["source"]).query)
        start, end = args["txtBeginDate"][0], args["txtEndDate"][0]
        assert meta[a]["source"] == t.sz_url("", start, end, xlsx=True)
        assert meta[b]["source"] == t.sz_url("", start, end)
        for file, raw in ((a, xlsx), (b, headers)):
            assert hashlib.sha256(raw).hexdigest() == meta[file]["sha256"]
        batches.append(t.ingest(db, "SZ", "", start, end, xlsx, meta[a]["fetched"], meta=headers))
    return batches


def check_market(db, market, expected):
    folder = OUT / ("volume-" + market.lower())
    archive = json.loads((folder / "candidates.json").read_bytes())
    ref = {(r["code"], r["day"]): r for r in archive}
    assert len(ref) == len(archive) == expected
    fields = [
        "market",
        "code",
        "day",
        "volume",
        "amount",
        "raw_volume",
        "raw_amount",
        "source",
        "sha256",
        "fetched",
        "locator",
    ]
    count, zero, digests = Counter(), Counter(), set()
    for code in sorted({x[0] for x in ref}):
        for day, row in t.records(db, market, code, START, END).items():
            got = ref.pop((code, day))
            for k in fields:
                assert row[k] == got[k], (k, got[k], row[k])
            assert (
                row["raw_volume_unit"] == got["volume_unit"] == "万份"
                and row["raw_amount_unit"] == "万元"
            )
            assert row["volume_unit"] == "份" and row["amount_unit"] == "元"
            count[day] += 1
            if row["volume"] == 0:
                zero[day] += 1
            digests.update(x for x in (row["sha256"], row["metadata_hash"]) if x)
    for h in digests:
        data = db.execute("SELECT payload FROM responses WHERE hash=?", (h,)).fetchone()[0]
        assert hashlib.sha256(gzip.decompress(data)).hexdigest() == h
    assert not ref
    return {
        "records": expected,
        "fields": len(fields) * expected,
        "source_hashes": len(digests),
        "count_by_day": dict(sorted(count.items())),
        "explicit_zero": sum(zero.values()),
    }


def check_scale(db):
    q = db.execute("SELECT day,code,shares FROM current_data WHERE day IN (?,?)", (PRIOR, END))
    shares = {(day, code): Decimal(n) / 10000 for day, code, n in q}
    nav = {
        d: json.loads(
            db.execute(
                "SELECT entries FROM nav_batches WHERE day=? ORDER BY id DESC LIMIT 1", (d,)
            ).fetchone()[0]
        )
        for d in (PRIOR, END)
    }
    daily = etf.analyze(end=END)
    counter = Counter()
    acc = Decimal(0)
    for product in daily["products"]:
        code = product["code"]
        if product["estimated_amount"] is None:
            continue
        s0, s1 = shares[PRIOR, code], shares[END, code]
        n0, n1 = [Decimal(nav[d][code][2]) for d in (PRIOR, END)]
        flow = (s1 - s0) * n1
        reprice = (n1 - n0) * s0
        delta = s1 * n1 - s0 * n0
        assert flow + reprice == delta and flow == Decimal(str(product["estimated_amount"]))
        if delta * flow < 0:
            counter["opposite_sign"] += 1
        counter["checked"] += 1
        acc += flow
    assert (
        acc == Decimal(str(daily["estimate"]["amount"]))
        and counter["checked"] == daily["estimate"]["covered"]
    )
    cases = {}
    for code in ("159770", "510300", "588060", "159758"):
        rows = etf.detail(code, start=PRIOR, end=END)["history"]
        row = rows[-1]
        s0, s1 = shares[PRIOR, code], shares[END, code]
        n0, n1 = [Decimal(nav[d][code][2]) for d in (PRIOR, END)]
        bridge = row["asset_bridge"]
        for k, num in {
            "scale_start": s0 * n0,
            "scale_end": s1 * n1,
            "scale_change": s1 * n1 - s0 * n0,
            "nav_effect": (n1 - n0) * s0,
            "share_effect": (s1 - s0) * n1,
            "residual": 0,
        }.items():
            assert Decimal(str(bridge[k])) == num
        prior = rows[0]["asset_bridge"]
        assert prior["start"] == "2026-12-23" and prior["end"] == PRIOR
        assert Decimal(str(prior["day_nav"])) == n0 and prior["scale_end"] == bridge["scale_start"]
        assert rows[0]["nav_raw"]["source"]["market"] == ("SZ" if code.startswith("1") else "SH")
        assert rows[0]["nav_raw"]["locator"]
        assert row["turnover"] == t.lookup(code, end=END)["turnover"]
        cases[code] = {"asset_bridge": bridge, "turnover": row["turnover"]}
    return {**counter, "examples": cases, "share_effect": str(acc)}


def main():
    assert sys.argv[1:] in ([], ["--seed-trades"])
    with connection() as db:
        assert not os.getenv("STOCK_DATA_DIR")
        before = db.execute("SELECT COUNT(*) FROM current_data").fetchone()[0]
        if sys.argv[1:]:
            assert not (ROOT / "data/service.json").exists()
            bs = restore_trades(db)
            print({k: sum(b[k] for b in bs) for k in ("inserted", "revised", "unchanged")}, flush=True)
        out = {
            "time": base.now(),
            "offline": True,
            "SH": check_market(db, "SH", 126),
            "SZ": check_market(db, "SZ", 16424),
            "asset_bridge": check_scale(db),
        }
        assert before == db.execute("SELECT COUNT(*) FROM current_data").fetchone()[0]
        print(
            "OK",
            out["SH"]["records"],
            out["SZ"]["records"],
            out["asset_bridge"]["checked"],
            out["asset_bridge"]["opposite_sign"],
        )
        if sys.argv[1:]:
            (OUT / "delivery" / "turnover.json").write_text(
                json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
            )


if __name__ == "__main__":
    main()
