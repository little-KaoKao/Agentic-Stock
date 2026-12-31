"""Deterministic offline tests for exchange ingestion. No HTTP requests, no broker or weekly input."""

import json
import os
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from stock import etf
from stock.etf import calendar, service, sources, store
from stock.etf.analysis import _flag, _group
from stock.etf.sources import SH_REPORT, SZ_REPORT, InvalidReport, Pending, Unavailable, decode

ROOT = Path(__file__).resolve().parents[1]
DAY = "2026-12-25"
PREV = "2026-12-24"
EARLIER = "2026-12-23"
AT = datetime(2026, 12, 25, 16, tzinfo=sources.CN)
REAL = {"SH": "510300", "SZ": "159770"}


def _payload(market, day, entries, number=1, size=2, custom=None):
    rows = []
    total = len(entries)
    pagecount = (total + size - 1) // size
    for code, value in entries[(number - 1) * size : number * size]:
        if market == "SH":
            rows.append(
                {
                    "STAT_DATE": day,
                    "SEC_CODE": code,
                    "SEC_NAME": code + "沪",
                    "TOT_VOL": value,
                    "ETF_TYPE": "跨市",
                }
            )
        else:
            rows.append(
                {
                    "size_date": day,
                    "fund_code": code + "  ",
                    "security_short_name": code + "深",
                    "current_size": value,
                }
            )
    if market == "SH":
        obj = {
            "sqlId": SH_REPORT,
            "pageHelp": {"pageNo": number, "pageCount": pagecount, "pageSize": size, "total": total},
            "result": rows,
        }
    else:
        obj = [
            {
                "metadata": {
                    "catalogid": SZ_REPORT,
                    "pageno": number,
                    "pagecount": pagecount,
                    "pagesize": size,
                    "recordcount": total,
                    "cols": {"current_size": "基金规模<br>(万份)"},
                },
                "data": rows,
            }
        ]
    if custom:
        custom(obj)
    return json.dumps(obj, ensure_ascii=False).encode()


class Feed:
    def __init__(self):
        self.calls = []
        self.data = {}
        self.bad = {}
        self.missing = set()

    def __call__(self, market, url):
        query = parse_qs(urlparse(url).query)
        day = (query.get("STAT_DATE") or query.get("txtStart"))[0]
        page = int((query.get("PAGENO") or query.get("pageHelp.pageNo"))[0])
        self.calls.append((market, day, page))
        if (market, day, page) in self.bad:
            val = self.bad[market, day, page]
            if isinstance(val, Exception):
                raise val
            return val
        if (market, day) in self.missing:
            return _payload(market, day, [])
        entries = self.data.get((market, day), [(REAL[market], str(100 + int(day[-2:])))])
        return _payload(market, day, entries, page)


class ParserTests(unittest.TestCase):
    def test_units_and_leading_zeros_and_codes(self):
        for market in ("SH", "SZ"):
            page = decode(market, DAY, 1, _payload(market, DAY, [("000009", "12,345.6789")]))
            self.assertEqual(page.rows[0]["code"], "000009")
            self.assertEqual(page.rows[0]["shares"], 123456789)

    def test_bad_formatted_numbers(self):
        for val in ("-0.1", "1,23.45", "6.00001", "*", "NaN", "1e4", "inf", "0 12", ""):
            with self.assertRaises(InvalidReport):
                decode("SH", DAY, 1, _payload("SH", DAY, [("000123", val)]))

    def test_publication_empty_not_zero(self):
        for m in ("SH", "SZ"):
            with self.assertRaises(Pending):
                decode(m, DAY, 1, _payload(m, DAY, []))

    def test_shifted_date_rejected(self):
        with self.assertRaises(InvalidReport):
            decode("SZ", DAY, 1, _payload("SZ", PREV, [("100000", "1")]))

    def test_metadata_errors(self):
        for m, action in (
            ("SZ", lambda obj: obj[0]["metadata"]["cols"].update(current_size="基金规模(十万份)")),
            ("SZ", lambda obj: obj[0]["metadata"].update(recordcount=5)),
            ("SZ", lambda obj: obj[0]["metadata"].update(pageno=2)),
            (
                "SZ",
                lambda obj: obj[0]["metadata"].update(
                    conditions=[{"name": "jjlb", "defaultValue": "LOF"}]
                ),
            ),
            ("SH", lambda obj: obj.update(sqlId="invalid")),
            ("SH", lambda obj: obj["result"][0].update(TOT_VOL_UNIT="份")),
            ("SH", lambda obj: obj["pageHelp"].update(pageCount=3)),
            ("SH", lambda obj: obj["pageHelp"].update(pageSize=0)),
            ("SH", lambda obj: obj.update(actionErrors=["field_error"])),
        ):
            with self.assertRaises(InvalidReport):
                decode(m, DAY, 1, _payload(m, DAY, [("000010", "150.0")], custom=action))
        for body in (b"", b"<html>bad gateway</html>", b"null", b"[]", b"{}"):
            with self.assertRaises(InvalidReport):
                decode("SZ", DAY, 1, body)

    def test_empty_later_page_quarantined(self):
        body = _payload(
            "SZ",
            DAY,
            [("000001", "10"), ("000002", "11"), ("000003", "20")],
            2,
            custom=lambda obj: obj[0].update(data=[]),
        )
        with self.assertRaises(InvalidReport) as exc:
            decode("SZ", DAY, 2, body)
        self.assertNotIsInstance(exc.exception, Pending)

    def test_invalid_proxy_never_tries_direct(self):
        with (
            patch.dict(os.environ, {"STOCK_OFFLINE": "0", "STOCK_PROXY": "http://192.0.2.5:8080"}),
            patch("socket.create_connection", side_effect=AssertionError("network prohibited")),
        ):
            with self.assertRaises(Unavailable):
                sources.Transport()("SH", sources.page_url("SH", DAY, 1))
            with self.assertRaises(Unavailable):
                sources.Transport()("SH", "https://example.org/")
        with (
            patch.dict(os.environ, {"STOCK_OFFLINE": "1", "HTTPS_PROXY": "http://127.0.0.1:7890"}),
            self.assertRaises(Unavailable),
        ):
            sources.proxy()

    def test_no_proxy_exclusion_ignored(self):
        with (
            patch.dict(
                os.environ,
                {"STOCK_OFFLINE": "0", "STOCK_PROXY": "http://localhost:7777", "NO_PROXY": "*"},
            ),
            patch("stock.etf.sources.http.client.HTTPSConnection") as conn,
        ):
            response = conn.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b"sample"
            result = sources.Transport()("SZ", sources.page_url("SZ", DAY, 1))
            self.assertEqual(result, b"sample")
            self.assertEqual(conn.call_args.args[:2], ("127.0.0.1", 7777))
            conn.return_value.set_tunnel.assert_called_once_with("www.szse.cn", 443)


class CalendarTests(unittest.TestCase):
    def test_sessions(self):
        self.assertEqual(calendar.shift("2026-10-08", -1), "2026-09-30")
        self.assertEqual(calendar.shift("2026-02-24", -1), "2026-02-13")
        self.assertEqual(calendar.shift("2027-01-04", -1), "2026-12-31")
        self.assertEqual(calendar.trading_days("2026-12-26", "2026-12-27"), [])
        self.assertEqual(calendar.shift("2025-09-15", -2), "2025-09-11")
        self.assertEqual(calendar.shift("2024-02-19", -1), "2024-02-08")

    def test_midnight_and_close(self):
        self.assertEqual(calendar.due_session(AT.replace(hour=14)), PREV)
        self.assertEqual(calendar.due_session(AT.replace(hour=15)), DAY)
        self.assertEqual(calendar.due_session(AT + timedelta(days=3, hours=-11)), DAY)
        self.assertEqual(calendar.next_check(AT).isoformat(), "2026-12-28T15:30:00+08:00")
        self.assertEqual(calendar.next_check(AT.replace(hour=14)).hour, 15)

    def test_unknown_year_and_invalid_dates(self):
        self.assertIsNone(calendar.shift("2024-01-02", -1))
        self.assertIsNone(calendar.shift("2027-12-31", 1))
        for day in ("2023-12-01", "2028-01-01", "2026-13-02", "20261225", None, {}):
            with self.assertRaises(ValueError):
                calendar.parse_day(day)


class StoreTests(unittest.TestCase):
    def setUp(self):
        root = ROOT / ".cache" / "etf"
        root.mkdir(parents=True, exist_ok=True)
        td = TemporaryDirectory(dir=root)
        self.addCleanup(td.cleanup)
        env = patch.dict(os.environ, {"STOCK_DATA_DIR": td.name, "STOCK_OFFLINE": "0"})
        env.start()
        self.addCleanup(env.stop)
        prevent = patch(
            "socket.create_connection",
            side_effect=AssertionError("offline fixture made network request"),
        )
        prevent.start()
        self.addCleanup(prevent.stop)
        self.feed = Feed()

    def run_days(self, start=PREV, end=DAY, *, force=True, market=None, current=None):
        return service._run(
            start=start,
            end=end,
            market=market,
            force=force,
            current=current or AT,
            transport=self.feed,
            catalog=False,
        )

    def automatic(self, at, startup=False):
        return service._run(
            automatic=True, startup=startup, transport=self.feed, catalog=False, current=at
        )

    def test_empty_store_has_no_invented_dates_or_ranks(self):
        result = etf.analyze()
        self.assertFalse(result["ok"])
        self.assertEqual(result["products"], [])
        self.assertIsNone(result["markets"]["SH"]["expected"])
        self.assertEqual(result["industries"], [])
        self.assertIsNone(result["total"]["delta"])
        self.assertFalse(result["estimate"]["available"])
        self.assertEqual(etf.trend()["series"], [])
        self.assertIsNone(etf.status()["latest"])

    def test_repeated_run_and_revision(self):
        self.assertTrue(self.run_days()["ok"])
        self.assertEqual(self.run_days(force=False)["requested"], 0)
        second = self.run_days()
        self.assertEqual(sum(b["unchanged"] for b in second["batches"]), 4)
        self.feed.data["SZ", DAY] = [("159770", "127.00")]
        revised = self.run_days(DAY, DAY, market="SZ")
        self.assertEqual(revised["batches"][0]["revised"], 1)
        hist = etf.detail("159770", end=DAY)["history"]
        self.assertEqual(hist[-1]["version"], 2)
        self.assertEqual(hist[-1]["delta"], 3)
        self.assertEqual([r["value"] for r in hist[-1]["versions"]], [125, 127])
        self.assertEqual(hist[-1]["raw"]["fund_code"], "159770  ")
        with store.connection() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM current_data").fetchone()[0], 4)

    def test_rollback_incomplete_batch_and_other_market(self):
        self.run_days()
        self.feed.data["SZ", DAY] = [("159770", "999"), ("159701", "5"), ("159702", "8")]
        self.feed.bad["SZ", DAY, 2] = Unavailable("断源")
        self.feed.data["SH", DAY] = [("510300", "126")]
        result = self.run_days(DAY, DAY)
        self.assertEqual(result["state"], "partial")
        self.assertEqual(etf.detail("159770", end=DAY)["history"][-1]["current"], 125)
        self.assertEqual(etf.detail("510300", end=DAY)["history"][-1]["current"], 126)
        self.assertIn("断源", etf.status()["markets"]["SZ"]["last_attempt"]["message"])
        self.assertIn("断源", etf.analyze(end=DAY)["markets"]["SZ"]["last_issue"]["message"])

    def test_duplicate_code_late_page(self):
        self.run_days()
        self.feed.data["SZ", DAY] = [("159770", "999"), ("159701", "5"), ("159770", "8")]
        result = self.run_days(DAY, DAY, market="SZ")
        self.assertEqual(result["batches"][0]["state"], "quarantine")
        self.assertEqual(etf.detail("159770", end=DAY)["history"][-1]["current"], 125)
        self.assertIn("重复代码", result["message"])

    def test_source_restatement_removal_and_reappearance(self):
        self.feed.data["SZ", DAY] = [("159770", "121"), ("159701", "12")]
        self.run_days(DAY, DAY, market="SZ")
        self.feed.data["SZ", DAY] = [("159770", "121")]
        result = self.run_days(DAY, DAY, market="SZ")
        self.assertEqual(result["batches"][0]["removed"], 1)
        with self.assertRaises(ValueError):
            etf.detail("159701", end=DAY)
        self.feed.data["SZ", DAY].append(("159701", "12.01"))
        self.run_days(DAY, DAY, market="SZ")
        self.assertEqual(etf.detail("159701", end=DAY)["history"][-1]["version"], 3)

    def test_mass_unit_jump_isolated(self):
        self.feed.data["SH", PREV] = [(f"{i:06}", "3.25") for i in range(5)]
        self.feed.data["SH", DAY] = [(f"{i:06}", "32500") for i in range(5)]
        self.run_days(PREV, PREV, market="SH")
        result = self.run_days(DAY, DAY, market="SH")
        self.assertEqual(result["batches"][0]["state"], "quarantine")
        self.assertEqual(etf.status()["markets"]["SH"]["latest"], PREV)

    def test_missing_day_cannot_be_daily(self):
        self.run_days(EARLIER, EARLIER)
        self.run_days(DAY, DAY)
        broken = etf.analyze(end=DAY)
        self.assertIsNone(broken["total"]["delta"])
        self.assertEqual(broken["missing"]["SH"], [PREV])
        self.assertEqual(etf.analyze(start=EARLIER, end=DAY)["total"]["delta"], 4)
        hist = etf.detail("159770", end=DAY)["history"]
        self.assertIsNone(hist[-1]["delta"])
        self.assertIsNone(hist[-2]["current"])
        result = self.run_days(EARLIER, DAY, force=False)
        self.assertEqual([b["day"] for b in result["batches"]], [PREV, PREV])
        self.assertEqual(etf.analyze(end=DAY)["total"]["delta"], 2)

    def test_cross_market_uses_last_pair(self):
        self.run_days(EARLIER, PREV)
        self.run_days(DAY, DAY, market="SH")
        self.assertEqual(etf.analyze()["end"], PREV)
        self.assertEqual(etf.analyze(end=DAY)["end"], PREV)
        self.assertEqual(etf.analyze(market="SH")["end"], DAY)
        self.assertEqual(etf.status()["markets"]["SH"]["latest"], DAY)
        self.assertEqual(etf.analyze()["markets"]["SZ"]["latest"], PREV)

    def test_zero_denominator_and_weighting(self):
        self.feed.data["SH", PREV] = [("510300", "0")]
        self.feed.data["SH", DAY] = [("510300", "10")]
        self.run_days()
        p = next(r for r in etf.analyze()["products"] if r["market"] == "SH")
        self.assertEqual(p["delta"], 10)
        self.assertIsNone(p["pct"])
        g = _group(
            "样本",
            [{"current": 15, "previous": 10, "delta": 5}, {"current": 95, "previous": 90, "delta": 5}],
        )
        self.assertEqual(g["pct"], 10.0)
        self.assertEqual(g["count"], 2)

    def test_scope_and_grouping_and_returns(self):
        self.run_days(EARLIER, DAY)
        r = etf.analyze(scope="a", end=DAY)
        self.assertEqual(r["total"]["count"], 2)
        self.assertEqual({g["index_code"] for g in r["indices"]}, {"000300", "H30590"})
        self.assertEqual(etf.trend(end=DAY, days=2, index_code="000300")["series"][-1]["delta"], 1)
        self.assertEqual(etf.trend(end=DAY, days=2, industry="宽基")["series"][0]["count"], 1)
        with self.assertRaises(ValueError):
            etf.analyze(end=PREV, mapping_day=DAY)

    def test_mechanical_split_and_group_change(self):
        k = ("SH", "510300")
        self.assertIn("折算", _flag(k, {"shares": 200000}, {"shares": 400000}, {}, {}, PREV, DAY))
        self.assertIn(
            "变更",
            _flag(
                k,
                {"shares": 200000},
                {"shares": 200100},
                {k: {"index_code": "abc"}},
                {k: {"index_code": "def"}},
                PREV,
                DAY,
            ),
        )
        self.assertEqual(
            _flag(k, None, {"shares": 400000}, {}, {k: {"listed": DAY}}, PREV, DAY), "新上市"
        )
        self.assertEqual(_flag(("SZ", "159895"), {"shares": 1}, None, {}, {}, PREV, DAY), "已终止上市")

    def test_offline_snapshot_and_isolation(self):
        self.run_days()
        with patch.dict(os.environ, {"STOCK_OFFLINE": "1"}):
            self.assertEqual(etf.refresh(start=DAY, end=DAY, force=True)["state"], "offline")
            self.assertEqual(etf.analyze()["total"]["delta"], 2)
            self.assertTrue(etf.status()["offline"])
            self.assertEqual(etf.check(startup=True)["state"], "offline")

    def test_paused_autocheck_and_late_publication(self):
        etf.pause(True)
        self.assertEqual(self.automatic(AT, startup=True)["state"], "paused")
        self.assertEqual(len(self.feed.calls), 0)
        etf.pause(False)
        self.feed.missing.add(("SZ", DAY))
        run = self.automatic(AT, startup=True)
        self.assertEqual(run["state"], "partial")
        self.assertEqual(etf.status()["markets"]["SZ"]["latest"], PREV)
        self.assertEqual(self.automatic(AT + timedelta(minutes=10))["state"], "waiting")
        self.feed.missing.clear()
        retry = self.automatic(AT + timedelta(minutes=21))
        self.assertTrue(retry["ok"])
        self.assertTrue(any(b["day"] == DAY and b["market"] == "SZ" for b in retry["batches"]))
        self.assertEqual(etf.analyze()["end"], DAY)
        self.assertEqual(self.automatic(AT + timedelta(days=1))["state"], "waiting")
        self.assertEqual(self.automatic(AT + timedelta(days=3))["state"], "ok")
        self.assertEqual(etf.status()["latest"], "2026-12-28")

    def test_unpublished_retry_bounded_next_morning(self):
        self.feed.missing.add(("SZ", DAY))
        for minutes in (0, 21, 82, 235):
            self.automatic(AT + timedelta(minutes=minutes), startup=not minutes)
        next_at = etf.status()["next_check"]
        self.assertEqual(next_at, "2026-12-26T08:15:00+08:00")
        self.feed.missing.clear()
        self.assertTrue(self.automatic(AT + timedelta(hours=17))["ok"])

    def test_second_writer_and_crash_lease(self):
        with store.connection() as db, store.locked(db):
            self.assertTrue(etf.status()["busy"])
            self.assertEqual(self.run_days()["state"], "busy")
        with store.connection() as db, db:
            db.execute("INSERT INTO lease VALUES(1,'old',0)")
            db.execute("INSERT INTO batches(market,day,started) VALUES('SZ',?,'old')", (DAY,))
        self.run_days()
        with store.connection() as db:
            self.assertEqual(
                db.execute("SELECT state FROM batches WHERE started='old'").fetchone()[0], "interrupted"
            )

    def test_queue_recovers_after_interruption_and_limits_requests(self):
        self.feed.bad["SH", DAY, 1] = Unavailable("中止")
        result = self.run_days("2026-12-03", DAY, force=False, market="SH")
        self.assertEqual(result["state"], "failed")
        self.assertEqual(etf.status()["queued"], 17)
        self.feed.bad.clear()
        resume = self.automatic(AT, startup=True)
        self.assertTrue(resume["ok"])
        self.assertLessEqual(resume["requested"], 12)
        self.assertGreater(etf.status()["queued"], 0)
        self.assertEqual(etf.status()["next_check"], "2026-12-25T16:10:00+08:00")
        self.automatic(AT + timedelta(minutes=11))
        self.automatic(AT + timedelta(minutes=22))
        self.assertEqual(etf.status()["queued"], 0)
        self.assertTrue(etf.analyze(end=DAY, start="2026-12-03", market="SH")["ok"])

    def test_historical_lookup_does_not_create_multiyear_backfill(self):
        self.run_days("2024-01-02", "2024-01-02")
        result = self.automatic(AT, startup=True)
        self.assertEqual(result["requested"], 12)
        with patch.object(service, "now", return_value=AT):
            current = etf.status()
        self.assertEqual(current["queued"], 0)
        self.assertEqual(current["markets"]["SH"]["missing"], [])
        # An idle weekend adds no gaps. Only the following trading days are due.
        with patch.object(service, "now", return_value=AT + timedelta(days=6)):
            later = etf.status()
        for market in ("SH", "SZ"):
            self.assertEqual(
                later["markets"][market]["missing"],
                ["2026-12-28", "2026-12-29", "2026-12-30", "2026-12-31"],
            )

    def test_pause_interrupts_next_page_and_resume_works(self):
        self.feed.data["SZ", DAY] = [("159770", "110"), ("159501", "80"), ("159500", "10")]

        def stopping(m, url):
            body = self.feed(m, url)
            etf.pause(True)
            return body

        r = service._run(start=DAY, end=DAY, current=AT, market="SZ", transport=stopping, catalog=False)
        self.assertFalse(r["ok"])
        self.assertEqual(len(self.feed.calls), 1)
        self.assertTrue(etf.status()["paused"])
        self.assertEqual(etf.status()["queued"], 1)
        etf.pause(False)
        self.assertTrue(self.automatic(AT, startup=True)["ok"])
        self.assertEqual(etf.status()["queued"], 0)
        self.assertEqual(etf.status()["markets"]["SZ"]["received"], 3)

    def test_invalid_user_input(self):
        for kwargs in (
            {"scope": "untrusted"},
            {"end": "2026-12-26"},
            {"market": "BJ"},
            {"start": DAY, "end": PREV},
            {"days": 0},
            {"days": True},
            {"days": 999},
        ):
            with self.assertRaises(ValueError):
                etf.analyze(**kwargs)
        for code in ("", "A12345", "00000", "../bad"):
            with self.assertRaises(ValueError):
                etf.detail(code)
        with self.assertRaises(ValueError):
            self.run_days(start="2025-02-03", end=DAY)
        with self.assertRaises(ValueError):
            self.run_days(start="2026-12-28", end="2026-12-29")
        with self.assertRaises(ValueError):
            etf.pause("false")

    def test_explicit_intraday_end_rejected(self):
        with self.assertRaisesRegex(ValueError, "尚未收盘"):
            self.run_days(start=DAY, end=DAY, current=AT.replace(hour=14))
        self.assertFalse(self.feed.calls)
        self.assertTrue(self.run_days(start=PREV, end=PREV, current=AT.replace(hour=14))["ok"])

    def test_holiday_download_skipped(self):
        r = self.run_days(start="2026-10-01", end="2026-10-07")
        self.assertTrue(r["ok"])
        self.assertEqual(r["requested"], 0)
        self.assertFalse(self.feed.calls)
