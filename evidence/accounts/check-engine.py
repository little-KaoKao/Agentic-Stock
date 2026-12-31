"""Recreate all monetary checks without reading a personal account or using network."""

import hashlib
import io
import json
import os
import platform
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
CACHE = ROOT / ".cache" / "accounts"
CACHE.mkdir(parents=True, exist_ok=True)


def save(filename, data):
    (HERE / filename).write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), "utf-8")


def verify():
    with tempfile.TemporaryDirectory(dir=CACHE) as folder:
        os.environ.update(STOCK_DATA_DIR=str(Path(folder) / "data"), STOCK_OFFLINE="1",
                          TMP=folder, TEMP=folder, TMPDIR=folder)
        tempfile.tempdir = folder
        stamp = datetime.now().astimezone().isoformat(timespec="seconds")
        tests = unittest.TestSuite()
        for area in ("strategy", "portfolio", "paper"):
            tests.addTests(unittest.defaultTestLoader.discover(str(ROOT / "tests"), pattern=f"test_{area}*.py"))
        output = io.StringIO()
        result = unittest.TextTestRunner(stream=output, verbosity=2).run(tests)
        (HERE / "engine-tests.txt").write_text(
            f"{stamp}\nPython {platform.python_version()} · offline\n"
            "Command: .venv\\Scripts\\python.exe evidence\\accounts\\check-engine.py\n\n" + output.getvalue(), "utf-8")
        if not result.wasSuccessful():
            print(output.getvalue())
            raise SystemExit(1)
        print(f"Passed {result.testsRun} offline tests ({len(result.skipped)} skipped).")

        from stock import api, base, paper, portfolio, quotes, strategy
        from stock.ledger.common import xirr
        base.initialize()
        quotes.seed()
        info, bars, _ = quotes.load(base.SAMPLE)
        a = strategy.compare(bars)
        check = strategy.budget_check()
        expected = 0
        first_open = {}
        for bar in bars:
            first_open.setdefault(bar["date"][:7], bar["open"])
        expected = round(sum(999.5 / op for op in first_open.values()) * bars[-1]["close"], 2)
        assert expected == a["fixed"]["assets"]
        save("strategy.json", {
            "generated": stamp, "python": platform.python_version(),
            "source_name": quotes.LOCAL_SERIES.name,
            "source_sha256": hashlib.sha256(quotes.LOCAL_SERIES.read_bytes()).hexdigest(),
            "source_url": json.loads(quotes.LOCAL_SERIES.read_text("utf-8-sig"))["url"],
            "version": a["version"], "period": [a["start"], a["end"]], "days": a["days"],
            "params": a["params"], "invested": a["invested"], "delta": a["delta"],
            "worst_gap": a["worst_gap"], "summary": a["summary"], "rules": a["rules"],
            "warnings": a["warnings"], "first_signal": a["signals"][0],
            "first_drop_fill": next(x for x in a["timing"]["ledger"] if x["kind"] == "drop"),
            "totals": {k: {j:v for j,v in a[k].items() if j != "ledger"} for k in ("fixed", "timing")},
            "independent_budget_check": {k:{j:v for j,v in check[k].items()
                                         if j in ("market", "cash", "assets", "twr_pct", "return_pct")}
                                         for k in ("fixed", "target")},
            "independent_fixed_recalculation": expected,
        })
        d1 = a["signals"][0]["date"]
        d2 = next(b["date"] for b in bars if b["date"] > d1)
        one = api.simulate("run", asof=d1)
        paused = api.simulate("stop")
        assert paused["state"] == "paused"
        assert api.simulate("run", asof=d2)["ledger"] == one["ledger"]
        api.simulate("resume")
        missing = paper.run([r for r in bars if r["date"] != d2], base.SAMPLE, d2)
        assert missing["state"] == "frozen" and missing["pending"] == one["pending"]
        two = api.simulate("run", asof=d2)
        same = api.simulate("run", asof=d2)
        assert same["duplicate"] and same["added"] == 0
        end = api.simulate("run")
        assert end["assets"] == a["timing"]["assets"] == api.simulate("status")["assets"]
        assert round(sum(w["pnl"] for w in end["weekly"]), 2) == end["profit"]
        save("paper-verification.json", {
            "generated": stamp, "clock": "history", "source": end["source"], "symbol": info["id"],
            "version": end["version"], "initial_pending": one["pending"],
            "paused": paused["state"], "missing_date": missing["reason"], "frozen_preserved": True,
            "recovered_fill": two["orders"][-1], "duplicate": same["duplicate"],
            "duplicate_added": same["added"], "duplicate_added_orders": same["added_orders"],
            "final_date": end["last_date"], "final_assets":end["assets"], "latest_week":end["weekly"][-1],
            "weekly_rows":len(end["weekly"]), "snapshot_reopened": True,
        })
        (HERE / "paper-weekly.md").write_text(end["report"], "utf-8")
        demo = portfolio.status(sample=True)
        assert not portfolio.status()["ledger"]
        assert round(demo["realized"] + demo["unrealized"], 2) == demo["profit"]
        save("portfolio-virtual.json", {
            "generated":stamp, "illustrative_only":True, "personal_ledger_used":False, "demo":demo,
            "microsoft_xirr_check": xirr([("2008-01-01", -10000), ("2008-03-01", 2750),
                                         ("2008-10-30", 4250), ("2009-02-15", 3250),
                                         ("2009-04-01", 2750)])[0],
        })
        print(f"Budget {a['invested']:.2f}, fixed {expected:.2f}, timing {end['assets']:.2f}.")
        print(f"Pending {d1}, execution {d2}, verified {len(end['weekly'])} weekly rows.")


if __name__ == "__main__":
    verify()

