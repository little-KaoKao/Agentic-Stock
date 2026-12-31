"""Archive and independently reconcile turnover for the largest end-of-week share change."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import sys
import time
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from stock import base, etf
from stock.etf import turnover as t
from stock.etf.sources import stamp
from stock.etf.store import connection
from stock.network import fetch

DAY = "2026-12-25"
FIRST = "2026-11-27"
OUT = ROOT / "evidence/volume-driver"
CODE = "588060"


def collect(dates):
    OUT.mkdir(exist_ok=True)
    manifest = OUT / "manifest.json"
    receipts = json.loads(manifest.read_bytes()) if manifest.is_file() else {}
    for day in reversed(dates):
        if day in receipts:
            continue
        url = t.sh_url(CODE, day)
        raw = fetch(url, referer=t.SH_PAGE + CODE, limit=500000)
        record = json.loads(raw)["result"]
        assert len(record) == 1
        assert record[0]["TX_DATE"] == day.replace("-", "") and record[0]["SEC_CODE"] == CODE
        receipts[day] = {"url": url, "fetched": stamp(), "sha256": hashlib.sha256(raw).hexdigest()}
        (OUT / (day + ".json.gz")).write_bytes(gzip.compress(raw, mtime=0))
        manifest.write_text(base.dumps(receipts, True), encoding="utf8")
        print(day, record[0]["TRADE_VOL"], record[0]["TRADE_AMT"], flush=True)
        if day != dates[0]:
            time.sleep(2.2)


def main():
    assert sys.argv[1:] in ([], ["--store"], ["--fetch"]) and not os.getenv("STOCK_DATA_DIR")
    if sys.argv[1:] != ["--fetch"]:
        os.environ["STOCK_OFFLINE"] = "1"
    summary = etf.analyze(end=DAY)
    assert summary["total"]["drivers"][0]["code"] == CODE
    with connection() as db:
        dates = [
            x[0]
            for x in db.execute(
                "SELECT day FROM current_data WHERE code=? AND market='SH' AND day BETWEEN ? AND ? ORDER BY day",
                (CODE, FIRST, DAY),
            )
        ]
        assert len(dates) == 21
        if sys.argv[1:] == ["--fetch"]:
            collect(dates)
            return
        manifest = json.loads((OUT / "manifest.json").read_bytes())
        assert sorted(manifest) == dates
        samples = {}
        for day, ref in manifest.items():
            raw = gzip.decompress((OUT / (day + ".json.gz")).read_bytes())
            assert hashlib.sha256(raw).hexdigest() == ref["sha256"] and ref["url"] == t.sh_url(CODE, day)
            (row,) = json.loads(raw)["result"]
            assert (
                row["SEC_CODE"] == CODE
                and row["TX_DATE"] == day.replace("-", "")
                and row["DATE_TYPE"] == "D"
            )
            assert row["TRADE_VOL"] == row["LOW_VOL"] == row["HIGH_VOL"]
            assert row["TRADE_AMT"] == row["LOW_AMT"] == row["HIGH_AMT"]
            if sys.argv[1:]:
                assert not (ROOT / "data/service.json").exists()
                for i in range(2):
                    status = t.ingest(db, "SH", CODE, day, day, raw, ref["fetched"])
                    if i:
                        assert (
                            status["unchanged"] == 1 and not status["inserted"] and not status["revised"]
                        )
            saved = t.records(db, "SH", CODE, day, day)[day]
            assert saved["sha256"] == ref["sha256"] and saved["fetched"] == ref["fetched"]
            assert saved["volume"] == Decimal(row["TRADE_VOL"].replace(",", "")) * 10000
            assert saved["amount"] == Decimal(row["TRADE_AMT"].replace(",", "")) * 10000
            assert Decimal(str(saved["close"])) == Decimal(row["CLOSE_PRICE"])
            samples[day] = {
                k: row[k]
                for k in ("SEC_NAME", "SEC_CODE", "TX_DATE", "TRADE_VOL", "TRADE_AMT", "CLOSE_PRICE")
            }
    detail = etf.detail(CODE, market="SH", start=FIRST, end=DAY)
    row = detail["history"][-1]
    assert row["delta"] == 1020000 and row["nav"] == 0.7838 and row["estimated_amount"] == 799476
    assert detail["coverage"]["turnover"] == 21 and etf.analyze(end=DAY) == summary
    proof = {
        "method": "交易所成交概况日表。成交量万份，成交额万元。与份额日表独立，未将成交计入申赎。",
        "source": t.SH_PAGE + CODE,
        "sha256": base.digest(manifest),
        "count": len(samples),
        "samples": samples,
        "last": row["turnover"],
        "coverage": detail["coverage"],
        "share_delta": row["delta"],
        "asset_bridge": row["asset_bridge"],
        "day_report_unchanged": True,
    }
    if sys.argv[1:]:
        (OUT / "result.json").write_text(base.dumps(proof, True), encoding="utf8")
    else:
        assert json.loads((OUT / "result.json").read_bytes()) == proof
    print("PASS", proof["count"], samples[DAY], proof["coverage"])


if __name__ == "__main__":
    main()
