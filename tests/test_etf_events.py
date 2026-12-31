"""Deterministic offline event windows. All synthetic observations stay inside test fixtures."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from stock.etf import events
from stock.etf.calendar import trading_days

DATES = trading_days("2026-12-14", "2026-12-25")
D0, D1, D2, D3, D4, D5, D6, D7, D8, D9 = DATES
META = {
    "market": "SZ",
    "code": "159770",
    "kind": "ETF",
    "id": "SZ.ETF.159770",
    "source": "tencent",
    "name": "测试 ETF",
    "provider": "仅测试",
    "adjustment": "raw",
    "url": "https://example.invalid/data?until=2099-01-01",
}


def observation(day, shares):
    at = day + "T18:00:00+08:00"
    return {
        "day": day,
        "shares": shares,
        "rev": 1,
        "batch": 7,
        "page": 1,
        "first_seen": at,
        "observed": at,
        "finished": at,
        "published": None,
    }


class EventTests(unittest.TestCase):
    def setUp(self):
        self.rows = {
            d: observation(d, amount)
            for d, amount in zip(
                DATES,
                [
                    1000000,
                    1010000,
                    999900,
                    1000000,
                    1010000,
                    1010000,
                    1020100,
                    1020100,
                    1020100,
                    1030301,
                ],
                strict=True,
            )
        }
        self.bars = [
            {"date": d, "close": price}
            for d, price in zip(DATES, [95, 100, 90, 108, 110, 107, 103, 99, 103, 107], strict=True)
        ]
        self.info = {}
        self.switches = {}
        for stub in [
            patch.dict(os.environ, {"STOCK_OFFLINE": "1"}),
            patch(
                "socket.create_connection", side_effect=AssertionError("offline tests must not connect")
            ),
            patch.object(events.base, "today", return_value="2026-12-27"),
            patch.object(events, "_load_price", side_effect=lambda *_: (META, self.bars, 4)),
            patch.object(events, "_load_shares", side_effect=self.shares),
        ]:
            stub.start()
            self.addCleanup(stub.stop)

    def shares(self, _code, _market, lower, end):
        return {d: r for d, r in self.rows.items() if lower <= d <= end}, self.info, self.switches

    def query(self, **kwargs):
        return events.study("159770", **{"end": D9, "days": 9, "threshold": 0.5, "horizon": 3, **kwargs})

    def test_endpoints_and_direction_neutral_overlap(self):
        result = self.query()
        self.assertEqual((result["baseline"], result["start"], result["end"]), (D0, D1, D9))
        self.assertEqual(result["available_days"], 9)
        rows = {r["day"]: r for r in result["events"]}
        self.assertEqual(rows[D1]["target_day"], D4)
        self.assertEqual(rows[D1]["return_pct"], 10)
        self.assertEqual(rows[D2]["direction"], "decrease")
        self.assertEqual(rows[D2]["overlap_with"], D1)
        self.assertEqual(rows[D2]["state"], "overlap")
        self.assertFalse(rows[D2]["included"])
        self.assertTrue(rows[D4]["included"])  # endpoint touches, no shared daily returns
        self.assertEqual(rows[D4]["return_pct"], -10)
        self.assertEqual(rows[D6]["state"], "overlap")
        self.assertEqual(rows[D9]["state"], "pending")
        s = result["summary"]["all"]
        self.assertEqual(
            (s["count"], s["complete"], s["included"], s["pending"], s["overlap"]), (5, 4, 2, 1, 2)
        )
        self.assertEqual((s["median_pct"], s["up"], s["up_pct"]), (0, 1, 50))
        self.assertIsNone(result["summary"]["decrease"]["median_pct"])
        self.assertIsNone(result["summary"]["decrease"]["up_pct"])
        self.assertEqual(result["events"][0]["day"], D9)
        json.dumps(result, allow_nan=False)

    def test_cutoff_masks_every_post_date_value_and_delayed_bar(self):
        result = self.query(days=3, end=D3)
        events_before = result["events"]
        self.assertTrue(
            all(r["target_close"] is None and r["return_pct"] is None for r in events_before)
        )
        for b in self.bars:
            if b["date"] > D3:
                b["close"] = 999999
        for d, r in self.rows.items():
            if d > D3:
                r["shares"] = 1
        self.assertEqual(self.query(days=3, end=D3), result)
        self.assertNotIn("2099-01-01", json.dumps(result))
        self.bars[2]["available_date"] = D4
        limited = self.query(days=3, end=D3)
        self.assertIn(D2, limited["price_gaps"])
        self.assertEqual(limited["summary"]["all"]["missing"], 2)

    def test_threshold_is_inclusive_without_rounding_up_just_below(self):
        self.rows[D0]["shares"] = 1000000000
        self.rows[D1]["shares"] = 1004999999
        self.assertEqual(self.query(days=1, end=D1)["events"], [])
        self.rows[D1]["shares"] = 1005000000
        self.assertEqual(self.query(days=1, end=D1)["events"][0]["pct"], 0.5)

    def test_daily_pairs_missing_zero_base_and_mechanical_move(self):
        del self.rows[D2]
        self.rows[D4]["shares"] = 0
        self.rows[D6]["shares"] = self.rows[D5]["shares"] * 2
        self.switches[D9] = "跟踪指数变更"
        r = self.query()
        self.assertEqual(r["omissions"]["shares_missing"], 2)
        self.assertIn("前值为零", [g["reason"] for g in r["gaps"]])
        self.assertTrue(any("折算" in g["reason"] for g in r["gaps"]))
        self.assertFalse({D2, D3, D5, D6, D9} & {v["day"] for v in r["events"]})
        self.assertEqual(sum(r["omissions"].values()) + len(r["events"]), r["days"])

    def test_no_price_bridge_to_next_session(self):
        self.bars = [b for b in self.bars if b["date"] != D3]
        result = self.query()
        event = next(r for r in result["events"] if r["day"] == D1)
        self.assertEqual(event["state"], "missing")
        self.assertEqual(event["missing_dates"], [D3])
        self.assertIsNone(event["return_pct"])
        self.assertIsNone(event["target_close"])
        self.assertEqual(event["target_day"], D4)
        self.assertGreater(result["summary"]["all"]["missing"], 0)

    def test_late_backfill_does_not_imply_disclosure_on_report_day(self):
        at = "2026-12-27T02:05:10+08:00"
        for r in self.rows.values():
            r.update(first_seen=at, observed=at, finished=at)
        study = self.query()
        self.assertGreater(study["summary"]["all"]["included"], 0)
        t = study["trackable"]["all"]
        self.assertEqual((t["known_by_end"], t["started"], t["complete"], t["included"]), (0, 0, 0, 0))
        self.assertEqual(t["pending"], t["count"])
        self.assertIsNone(t["median_pct"])
        for signal in study["events"]:
            self.assertIsNone(signal["published"])
            self.assertIsNone(signal["track_return_pct"])
            self.assertEqual(signal["track_day"], "2026-12-28")
            self.assertEqual(signal["track_target_day"], "2026-12-31")

    def test_later_version_of_either_endpoint_postpones_tracking(self):
        self.rows[D0].update(rev=2, observed=D2 + "T18:00:00+08:00", finished=D3 + "T00:10:00+08:00")
        row = next(x for x in self.query()["events"] if x["day"] == D1)
        self.assertEqual(row["previous_version"], 2)
        self.assertEqual(row["known_at"], D3 + "T00:10:00+08:00")
        self.assertEqual(row["track_day"], D4)
        self.assertEqual(row["track_target_day"], D7)
        self.assertEqual(row["track_return_pct"], -10)
        self.assertEqual(row["return_pct"], 10)

    def test_unknown_archive_time_never_uses_signal_day(self):
        self.rows[D1]["finished"] = None
        row = next(x for x in self.query()["events"] if x["day"] == D1)
        self.assertIsNone(row["track_day"])
        self.assertIsNone(row["track_return_pct"])
        self.assertTrue(row["included"])

    def test_default_asof_last_actual_price_and_absent_series(self):
        self.assertEqual(self.query(end=None)["end"], D9)
        self.bars = [{"date": D1, "close": 0}, {"date": D2, "close": float("nan")}]
        with self.assertRaisesRegex(ValueError, "真实未复权"):
            self.query()
        self.bars = [{"date": D2, "close": 1.0}]
        self.rows = {}
        with self.assertRaisesRegex(ValueError, "交易所份额"):
            self.query()

    def test_arguments(self):
        for kw in (
            {"market": "US"},
            {"threshold": 0},
            {"threshold": -1},
            {"threshold": float("nan")},
            {"threshold": float("inf")},
            {"threshold": True},
            {"horizon": 0},
            {"horizon": 61},
            {"days": 0},
            {"days": True},
            {"days": 251},
            {"end": "2026-12-27"},
            {"end": "2026-12-28"},
            {"end": "2024-01-02"},
            {"revision": True},
            {"revision": -1},
        ):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                self.query(**kw)
        for code in ("SZ.ETF.159770.CASE", "0", "../bad", "1597700"):
            with self.assertRaises(ValueError):
                events.study(code)

    def test_windows_follow_holidays(self):
        prices = {"2026-09-30": 10, "2026-10-08": 11}
        x = events._window("2026-09-30", 1, "2026-10-08", prices)
        self.assertEqual(x["target_day"], "2026-10-08")
        self.assertEqual(x["return_pct"], 10)


class SourceTests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[1] / "evidence" / "etf-events"
        root.mkdir(exist_ok=True, parents=True)
        td = TemporaryDirectory(dir=root)
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        env = patch.dict(os.environ, {"STOCK_DATA_DIR": td.name, "STOCK_OFFLINE": "1"})
        env.start()
        self.addCleanup(env.stop)
        guard = patch("socket.create_connection", side_effect=AssertionError("offline feed"))
        guard.start()
        self.addCleanup(guard.stop)

    def test_teaching_case_and_imported_or_adjusted_prices_rejected(self):
        (self.root / "research.sqlite3").touch()
        for patch_data in (
            {"source": "sample", "adjustment": "sample", "id": "SZ.ETF.159770.CASE"},
            {"source": "csv", "id": "CSV.SZ.ETF.159770"},
            {"adjustment": "qfq"},
            {"kind": "FUND"},
            {"market": "SH", "id": "SH.ETF.159770"},
        ):
            with (
                patch.object(events.quotes, "symbols", return_value=[{**META, **patch_data}]),
                self.assertRaises(ValueError),
            ):
                events._load_price("159770", "SZ", None)
        with (
            patch.object(events.quotes, "symbols", return_value=[META]),
            patch.object(events.quotes, "load", return_value=({**META, "adjustment": "hfq"}, [], 7)),
            self.assertRaises(ValueError),
        ):
            events._load_price("159770", "SZ", 7)

    def test_real_sql_reader_pins_quote_revision_and_keeps_store_unchanged(self):
        from stock.etf.store import SCHEMA

        (self.root / "etf").mkdir()
        (self.root / "research.sqlite3").touch()
        path = self.root / "etf" / "shares.sqlite3"
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript(SCHEMA)
            for n, day in enumerate(DATES, 1):
                at = day + "T17:00:00+08:00"
                db.execute(
                    "INSERT INTO batches(id,day,market,started,finished,state) VALUES(?,?,'SZ',?,?,'ok')",
                    (n, day, at, at),
                )
                db.execute(
                    "INSERT INTO revisions(market,day,code,rev,name,shares,page,raw,first_seen,observed,batch)"
                    " VALUES('SZ',?,'159770',1,'测试',?,1,'{}',?,?,?)",
                    (day, 1000000 + n * 10000, at, at, n),
                )
                db.execute("INSERT INTO active VALUES('SZ',?,'159770',1)", (day,))
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        bars = [{"date": d, "close": 1 + n * 0.1} for n, d in enumerate(DATES)]
        with (
            patch.object(events.quotes, "symbols", return_value=[META]),
            patch.object(events.quotes, "load", return_value=(META, bars, 7)) as load,
            patch.object(events.base, "today", return_value="2026-12-27"),
        ):
            r = events.study("159770", market="sz", days=9, end=D9, revision=7)
            load.assert_called_once_with("SZ.ETF.159770", 7)
            self.assertEqual(r["revision"], 7)
            self.assertEqual(r["summary"]["all"]["count"], 9)
            self.assertGreater(r["trackable"]["all"]["included"], 0)
        self.assertEqual(before, hashlib.sha256(path.read_bytes()).hexdigest())
