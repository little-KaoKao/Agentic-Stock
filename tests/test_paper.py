"""Offline paper-task acceptance, including real quote ingestion under an isolated root."""

import copy
import json
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from stock import base, paper, quotes
from stock.etf.calendar import trading_days
from stock.ledger.storage import SHANGHAI

BASE = Path(__file__).resolve().parents[1] / ".cache" / "accounts"
CODE = "SZ.ETF.159770"
DATES = trading_days("2025-01-02", "2025-01-17")


def source(prices=(1, 1, 0.90, 0.85, 0.95, 1, 0.8, 0.82, 0.84, 0.85)):
    return [{"date": d, "open": p, "close": p, "volume": 200} for d, p in zip(DATES, prices)]


class PaperTests(unittest.TestCase):
    def setUp(self):
        BASE.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=BASE)
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "模拟 目录"
        self.bars = source()

    def run_to(self, idx, **opts):
        return paper.run(self.bars, CODE, DATES[idx], base=self.path, **opts)

    def state(self, **opts):
        return paper.status(CODE, base=self.path, **opts)

    def clock(self, idx, *, success=True, rows=None, clock_at=None, **opts):
        now = datetime.fromisoformat(clock_at or DATES[idx] + "T17:30").replace(tzinfo=SHANGHAI)
        with patch("stock.paper._now", return_value=now):
            return paper.run(
                self.bars if rows is None else rows,
                CODE,
                now.date().isoformat(),
                book="clock",
                source_ok=success,
                base=self.path,
                mode="raw",
                **opts,
            )

    def test_pending_fill_and_idempotent_retry(self):
        signal = self.run_to(2, fee=0, window=2, threshold=10)
        self.assertEqual(signal["state"], "running")
        self.assertEqual(signal["added"], 2)
        self.assertEqual(signal["added_orders"], 2)
        (order,) = signal["pending"]
        self.assertEqual(order["planned"], 300)
        self.assertEqual(order["signal_date"], DATES[2])
        self.assertIsNone(order["execution_date"])
        filled = self.run_to(3)
        self.assertEqual(filled["pending"], [])
        self.assertEqual(filled["added"], 1)
        self.assertEqual(filled["added_orders"], 0)
        self.assertEqual(filled["orders"][-1]["id"], order["id"])
        self.assertEqual(filled["orders"][-1]["execution_date"], DATES[3])
        self.assertEqual(filled["orders"][-1]["price"], 0.85)
        retry = self.run_to(3)
        self.assertTrue(retry["duplicate"])
        self.assertEqual((retry["added"], retry["added_orders"]), (0, 0))
        self.assertEqual(self.state()["ledger"], filled["ledger"])
        self.assertEqual(self.state(asof=DATES[2])["ledger"], signal["ledger"])
        self.assertEqual(self.state(asof=DATES[1])["ledger"], [])
        self.assertIn("周报", retry["report"])
        self.assertIn(DATES[3], retry["report"])

    def test_freeze_preserves_pending_on_bad_or_partial_sources(self):
        previous = self.run_to(2, window=2, fee=0)
        for fixture in ("empty", "failed", "stale", "price", "gap", "revision", "date"):
            rows = copy.deepcopy(self.bars)
            opts = {}
            if fixture == "empty":
                rows = []
            elif fixture == "failed":
                opts["source_ok"] = False
            elif fixture == "stale":
                rows = rows[:3]
            elif fixture == "price":
                rows[3]["open"] = None
            elif fixture == "gap":
                del rows[3]
            elif fixture == "revision":
                rows[0]["close"] = 10
            elif fixture == "date":
                opts["expected_date"] = DATES[2]
            with self.subTest(kind=fixture):
                r = paper.run(rows, CODE, DATES[4], base=self.path, **opts)
                self.assertEqual(r["state"], "frozen")
                self.assertEqual(r["attempted_asof"], DATES[4])
                self.assertTrue(r["orders_frozen"])
                self.assertEqual(r["last_date"], DATES[2])
                self.assertEqual(r["pending"], previous["pending"])
                self.assertEqual(r["ledger"], previous["ledger"])
                self.assertEqual(r["added"], 0)
                self.assertEqual(self.state()["state"], "frozen")
        fresh = self.run_to(4)
        self.assertEqual(fresh["state"], "running")
        self.assertEqual(fresh["cash"], 0)
        self.assertEqual(fresh["added"], 1)

    def test_pause_resume_revisions_and_independent_scenarios(self):
        self.assertEqual(self.state()["state"], "ready")
        before = self.run_to(2, threshold=10, fee=0, window=2)
        self.assertEqual(paper.stop(CODE, base=self.path)["state"], "paused")
        self.assertEqual(self.run_to(3)["state"], "paused")
        self.assertEqual(self.state()["last_date"], DATES[2])
        self.assertEqual(paper.resume(CODE, base=self.path)["state"], "running")
        self.assertEqual(self.run_to(3, threshold=20)["state"], "frozen")
        self.assertEqual(self.run_to(3, start=DATES[1])["state"], "frozen")
        self.assertEqual(self.state()["ledger"], before["ledger"])
        alt = self.run_to(3, threshold=20, window=2, scenario="alt")
        self.assertNotEqual(alt["params"], before["params"])
        self.assertEqual(alt["state"], "running")
        self.assertEqual(self.state()["last_date"], DATES[2])
        self.assertEqual(self.run_to(3)["state"], "running")
        with self.assertRaises(ValueError):
            self.run_to(1)

    def test_same_date_revision_never_overwrites_old_price(self):
        one = self.run_to(2)
        self.bars[1]["close"] = 0.99
        frozen = self.run_to(2)
        self.assertEqual(frozen["state"], "frozen")
        self.assertEqual(frozen["fingerprint"], one["fingerprint"])
        self.assertEqual(frozen["weekly"], one["weekly"])

    def test_concurrent_retries_post_once(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.run_to(4, window=2), range(8)))
        self.assertEqual(sum(1 for r in results if not r["duplicate"]), 1)
        self.assertEqual(sum(r["added"] for r in results), 3)
        database = sqlite3.connect(self.path / "paper-history.sqlite3")
        try:
            self.assertEqual(database.execute("SELECT COUNT(*) FROM postings").fetchone()[0], 3)
            self.assertEqual(database.execute("SELECT COUNT(*) FROM intents").fetchone()[0], 2)
            self.assertEqual(database.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0], 1)
        finally:
            database.close()

    def test_weekly_totals_tie_out_and_weekend_uses_previous_session(self):
        r = self.run_to(7, window=2)
        self.assertGreater(len(r["weekly"]), 1)
        self.assertAlmostEqual(sum(w["pnl"] for w in r["weekly"]), r["assets"] - r["invested"])
        self.assertAlmostEqual(sum(w["fees"] for w in r["weekly"]), r["fees"])
        self.assertEqual(sum(w["trades"] for w in r["weekly"]), r["trades"])
        saturday = paper.run(self.bars, CODE, "2025-01-11", base=self.path, scenario="sat")
        self.assertEqual(saturday["last_date"], "2025-01-10")
        self.assertEqual(saturday["asof"], "2025-01-11")
        self.assertEqual(saturday["state"], "running")

    def test_invalid_identity_and_bad_params_do_not_open_books(self):
        for opts in (
            {"scenario": "../x"},
            {"book": "real"},
            {"book": "paper/clock"},
            {"asof": "2025-02-29"},
            {"foo": 1},
        ):
            with self.assertRaises(ValueError):
                paper.run(self.bars, CODE, base=self.path, **{"asof": DATES[0], **opts})
        with self.assertRaises(ValueError):
            paper.status("..//", base=self.path)
        self.assertFalse(self.path.exists())

    def test_no_future_price_leak_in_fingerprint_or_report(self):
        r = self.run_to(2, window=2)
        self.bars[3].update(open=25, close=None)
        again = self.run_to(2, window=2)
        self.assertEqual(again["state"], "running")
        self.assertEqual(r["fingerprint"], again["fingerprint"])
        self.assertEqual(r["report"], again["report"])

    def test_clock_requires_valid_update_and_starts_next_day(self):
        historical = self.run_to(2)
        self.assertEqual(self.clock(0, success=False)["state"], "frozen")
        scheduled = self.clock(0)
        self.assertTrue(scheduled["scheduled"])
        self.assertEqual(scheduled["start"], DATES[1])
        self.assertFalse(scheduled["ledger"])
        self.assertFalse(scheduled["orders"])
        first = self.clock(1)
        self.assertEqual(first["state"], "running")
        self.assertEqual(first["ledger"][0]["date"], DATES[1])
        self.assertEqual(first["trades"], 1)
        self.assertEqual(self.state()["ledger"], historical["ledger"])
        self.assertTrue((self.path / "paper-clock.sqlite3").is_file())
        self.assertTrue((self.path / "paper-history.sqlite3").is_file())
        with self.assertRaises(ValueError):
            paper.run(self.bars, CODE, "2022-01-02", base=self.path, book="clock")

    def test_clock_never_retroactively_fills_paused_day(self):
        self.clock(0, fee=0)
        paper.stop(CODE, book="clock", base=self.path)
        self.assertEqual(self.clock(1)["state"], "paused")
        paper.resume(CODE, book="clock", base=self.path)
        ready = self.clock(2)
        self.assertEqual(ready["trades"], 0)
        self.assertEqual(ready["cash"], 1000)
        self.assertTrue(ready["pending"])
        next_day = self.clock(3)
        self.assertEqual(next_day["trades"], 1)
        self.assertEqual(next_day["orders"][0]["execution_date"], DATES[3])
        self.assertEqual(next_day["orders"][0]["price"], 0.85)

    def test_clock_drops_stale_price_and_resumes_only_with_new_session(self):
        self.clock(0, window=1, threshold=8)
        self.clock(1)
        signal = self.clock(2)
        self.assertTrue(signal["pending"])
        stale = self.clock(3, rows=self.bars[:3])
        self.assertEqual(stale["state"], "frozen")
        self.assertEqual(stale["pending"], signal["pending"])
        verified = self.clock(4)
        self.assertTrue(verified["pending"])
        filled = self.clock(5)
        self.assertFalse(filled["pending"])
        self.assertEqual(filled["orders"][-1]["execution_date"], DATES[5])
        self.assertEqual(filled["orders"][-1]["price"], 1)

    def test_missed_clock_dip_is_not_a_new_signal_after_recovery(self):
        self.clock(0, window=1, threshold=8)
        first = self.clock(1)
        self.assertEqual(first["trades"], 1)
        # The dip on sessions 2 and 3 was not observed. The next run is only
        # made after the price has rebounded to the initial 1.00 on session 5.
        recovered = self.clock(5)
        self.assertFalse(recovered["signals"])
        self.assertFalse(recovered["pending"])
        self.assertEqual(recovered["trades"], 1)
        # A genuinely fresh observed dip can trigger from the restored window.
        live = self.clock(6)
        self.assertEqual(live["signals"][0]["date"], DATES[6])
        self.assertEqual(live["pending"][0]["signal_date"], DATES[6])
        self.assertEqual(live["trades"], 1)
        self.assertEqual(self.clock(7)["trades"], 2)

    def test_first_boot_must_not_use_old_signal_for_retroactive_trade(self):
        # Starting on an already fallen market must not manufacture an old
        # buy from the historical window on the first real-time call.
        started = self.clock(2, window=1, threshold=8)
        self.assertTrue(started["scheduled"])
        self.assertFalse(started["signals"])
        self.assertFalse(started["orders"])
        self.assertEqual(started["cash"], 0)
        early = self.clock(3, rows=self.bars[:3], clock_at=DATES[3] + "T10:00")
        self.assertTrue(early["duplicate"])
        self.assertEqual(early["trades"], 0)
        newly_observed = self.clock(3)
        self.assertEqual(newly_observed["trades"], 1)
        self.assertFalse(newly_observed["signals"])
        self.assertEqual(newly_observed["orders"][0]["kind"], "monthly")

    def test_task_integrates_real_sample_and_sanitizes_failed_source(self):
        if not quotes.LOCAL_SERIES.is_file():
            self.skipTest("独立迁移目录未包含原始行情")
        with patch.dict(os.environ, STOCK_DATA_DIR=str(self.path)):
            base.initialize()
            quotes.seed()
            signal = paper.task(asof="2024-01-30")
            self.assertEqual(signal["pending"][0]["planned"], 300)
            fill = paper.task(asof="2024-01-31")
            self.assertEqual(fill["orders"][-1]["price"], 0.624)
            end = paper.task()
            self.assertEqual(end["assets"], 29716.67)
            self.assertEqual(end["weekly"][-1]["pnl"], -971.83)
            remote = "DO_NOT_EXPOSE_SOURCE_EXCEPTION"
            with patch.object(quotes, "refresh", side_effect=ValueError(remote)) as refresh:
                fail = paper.task(refresh=True)
                self.assertEqual(fail["state"], "frozen")
                self.assertNotIn(remote, json.dumps(fail))
                self.assertEqual(fail["assets"], end["assets"])
                self.assertEqual(refresh.call_count, 1)
                paper.stop(base.SAMPLE)
                self.assertEqual(paper.task(refresh=True)["state"], "paused")
                self.assertEqual(refresh.call_count, 1)


if __name__ == "__main__":
    unittest.main()
