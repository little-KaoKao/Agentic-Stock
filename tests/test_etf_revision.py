"""Revision and idempotence checks for supplementary ETF data. All feeds stay local."""

import json
import os
import sqlite3
import unittest
from datetime import timedelta
from tempfile import TemporaryDirectory
from unittest.mock import patch

from stock import etf
from stock.etf import catalog, nav, replay, service, sources, store
from stock.etf.sources import InvalidReport, Unavailable, digest
from tests.test_etf import AT, DAY, PREV, ROOT, Feed
from tests.test_etf_enrichment import _nav_html, _xlsx

AFTER = "2026-12-28"


def _sh(index="000300", code="510300"):
    row = {
        "fundCode": code,
        "listingDate": "20120528",
        "secNameFull": "沪深300ETF",
        "fundAbbr": "300ETF",
        "INDEX_CODE": index,
        "INDEX_NAME": "沪深300指数",
        "subClass": "03",
    }
    return json.dumps(
        {"result": [row], "pageHelp": {"total": 1, "pageCount": 1}, "sqlId": "FUND_LIST"}
    ).encode()


def _sz(index, listed):
    def meta(kind, cols):
        return json.dumps(
            [{"metadata": {"catalogid": kind, "recordcount": 1, "cols": {"dqgm": DAY, **cols}}}]
        ).encode()

    return {
        catalog.SZ_META: meta("fund_etf", {"nhzs": "拟合指数"}),
        catalog.SZ_LIST: _xlsx(
            [
                ("证券代码", "证券简称", "拟合指数", "当前规模(份)", "基金管理人"),
                ("159770", "天弘机器人", index, "1250000", "公司"),
            ]
        ),
        catalog.SZ_FUNDS_META: meta("1000_lf", {"ssrq": "上市日期"}),
        catalog.SZ_FUNDS: _xlsx(
            [
                (
                    "基金代码",
                    "基金简称",
                    "基金类别",
                    "投资类别",
                    "上市日期",
                    "当前规模(份)",
                    "基金管理人",
                    "基金发起人",
                    "基金托管人",
                    "净值",
                ),
                ("159770", "天弘机器人", "ETF", "股票型", listed, "1250000", "公司", "", "", "1.2"),
            ]
        ),
    }


class SupplementRevisionTests(unittest.TestCase):
    def setUp(self):
        work = ROOT / ".cache" / "etf"
        work.mkdir(parents=True, exist_ok=True)
        temp = TemporaryDirectory(prefix="revision-", dir=work)
        self.addCleanup(temp.cleanup)
        self.enterContext(patch.dict(os.environ, {"STOCK_DATA_DIR": temp.name, "STOCK_OFFLINE": "1"}))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("offline only")))
        self.enterContext(patch.object(service, "offline", return_value=False))
        self.feed = Feed()
        self.load_market("SH")

    def load_market(self, market, start=PREV, end=DAY):
        r = service._run(
            start=start,
            end=end,
            market=market,
            current=AT,
            transport=self.feed,
            force=True,
            catalog=False,
        )
        self.assertTrue(r["ok"])

    def update_nav(self, body):
        with store.connection() as db, store.locked(db) as owner:
            nav.update_nav(db, owner, body=body)
            return nav.load_nav(db, DAY)

    def update_market(self, market, pages):
        with store.connection() as db, store.locked(db) as owner:
            warnings = catalog.update_catalog(
                db, owner, DAY, lambda m, url: pages[url], markets=[market]
            )
            self.assertEqual(warnings, [])

    def test_nav_reactivates_prior_hash_and_preserves_source_rows(self):
        a, b, c = (_nav_html(current=n) for n in ("3.1122", "3.1150", "3.1358"))
        moments = [a, a, b, a, a, b, c, a, c, c]
        with patch.object(store, "stamp", return_value="2026-12-25T17:00:00+08:00"):
            for body in moments:
                values, source = self.update_nav(body)
                self.assertEqual(source["hash"], digest(body))
                self.assertEqual(values["510300"][2], nav.parse(body)[1]["510300"][2])
                self.assertAlmostEqual(
                    etf.analyze(end=DAY, market="SH")["estimate"]["amount"], float(values["510300"][2])
                )
            with store.connection() as db:
                raws = db.execute(
                    "SELECT id,hash FROM nav_batches WHERE day=? ORDER BY id", (DAY,)
                ).fetchall()
                self.assertEqual([r["hash"] for r in raws], list(map(digest, (a, b, c))))
                log = db.execute("SELECT head,record FROM supplement_revisions ORDER BY seq").fetchall()
                a_id, b_id, c_id = [r["id"] for r in raws]
                self.assertEqual(
                    [tuple(r) for r in log if r["record"] in (a_id, b_id, c_id)],
                    [(b_id, a_id), (b_id, b_id), (c_id, a_id), (c_id, c_id)],
                )
                self.assertIsNone(db.execute("PRAGMA foreign_key_check").fetchone())

    def test_nav_reactivation_keeps_original_observation_time(self):
        a, b = _nav_html(), _nav_html(current="3.2145")
        with patch.object(store, "stamp", return_value="2026-12-25T18:15:00+08:00"):
            _, source = self.update_nav(a)
        self.update_nav(b)
        with patch.object(store, "stamp", return_value="2026-12-25T18:55:00+08:00"):
            _, restored = self.update_nav(a)
        with store.connection() as db:
            first = db.execute(
                "SELECT fetched FROM nav_batches WHERE day=? AND hash=?", (DAY, digest(a))
            ).fetchone()[0]
            self.assertEqual(first, source["fetched"])
            self.assertEqual(restored["fetched"], "2026-12-25T18:55:00+08:00")
            self.assertEqual(nav.load_nav(db, DAY)[1], restored)
            self.assertEqual(nav.load_nav(db, AFTER), ({}, None))

    def test_nav_reuse_tracks_same_count_roster_replacement_and_return(self):
        both = _nav_html() + _nav_html(current="3.1119").replace(b"510300", b"510301")
        for code in ("510300", "510301", "510300"):
            self.feed.data["SH", DAY] = [(code, "127")]
            self.load_market("SH", start=DAY)
            values, source = self.update_nav(both)
            self.assertEqual(list(values), [code])
            self.assertEqual(source["received"], 1)
            self.assertEqual(source["hash"], digest(both))
        with store.connection() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM nav_batches").fetchone()[0], 2)
            self.assertEqual(list(nav.load_nav(db, PREV)[0]), ["510300"])
            self.assertEqual(db.execute("SELECT count(*) FROM supplement_revisions").fetchone()[0], 2)

    def test_nav_reuse_after_second_market_arrives(self):
        both = _nav_html() + _nav_html(name="天弘机器人").replace(b"510300", b"159770")
        self.assertEqual(self.update_nav(both)[1]["received"], 1)
        self.load_market("SZ")
        for _ in range(2):
            observed, source = self.update_nav(both)
            self.assertEqual(set(observed), {"510300", "159770"})
            self.assertEqual(source["received"], 2)
        with store.connection() as db:
            self.assertEqual(db.execute("SELECT sum(received) FROM nav_batches").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT count(*) FROM supplement_revisions").fetchone()[0], 2)
            self.assertEqual(len(nav.load_nav(db, PREV)[0]), 2)

    def test_sh_catalog_reactivates_prior_hash_and_matching_coverage(self):
        a, b = _sh(), _sh("999999", "510301")
        for body, code, index in (
            (a, "510300", "000300"),
            (b, "510301", "999999"),
            (a, "510300", "000300"),
        ):
            self.feed.data["SH", DAY] = [(code, "126")]
            self.load_market("SH", start=DAY)
            self.update_market("SH", {catalog.SH_LIST: body})
            with store.connection() as db:
                self.assertTrue(store.catalog_check(db, "SH", DAY)["valid"])
                self.assertFalse(store.catalog_check(db, "SH", AFTER)["present"])
                for day in (DAY, AFTER):
                    mappings, proof = catalog.mappings(db, day)
                    self.assertEqual(mappings["SH", code]["index_code"], index)
                    self.assertEqual(proof["SH"]["hash"], digest(body))
                self.assertNotIn("SH", catalog.mappings(db, PREV)[1])
            self.assertTrue(etf.analyze(end=DAY, market="SH")["markets"]["SH"]["scope_known"])
        with store.connection() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM catalogues").fetchone()[0], 2)

    def test_sz_listing_and_catalog_return_together_without_affecting_sh(self):
        self.load_market("SZ")
        self.update_market("SH", {catalog.SH_LIST: _sh()})
        a, b = _sz("H30590", "20240102"), _sz("888888", "20240221")
        for pages, index, listed in (
            (a, "H30590", "2024-01-02"),
            (b, "888888", "2024-02-21"),
            (a, "H30590", "2024-01-02"),
            (a, "H30590", "2024-01-02"),
        ):
            self.update_market("SZ", pages)
            with store.connection() as db:
                values, proof = catalog.mappings(db, DAY)
                info = values["SZ", "159770"]
                self.assertEqual((info["index_code"], info["listed"]), (index, listed))
                self.assertEqual(info["listing_hash"], digest(pages[catalog.SZ_FUNDS]))
                self.assertEqual(proof["SZ"]["hash"], digest(pages[catalog.SZ_LIST]))
                self.assertEqual(proof["SH"]["hash"], digest(_sh()))
        with store.connection() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM supplement_revisions").fetchone()[0], 2)

    def test_reader_snapshot_and_rollback(self):
        a, b = _nav_html(), _nav_html(current="3.1153")
        self.update_nav(a)
        self.update_nav(b)
        with store.connection() as reader:
            reader.execute("BEGIN")
            self.assertEqual(nav.load_nav(reader, DAY)[1]["hash"], digest(b))
            self.update_nav(a)
            self.assertEqual(nav.load_nav(reader, DAY)[1]["hash"], digest(b))
            reader.rollback()
            self.assertEqual(nav.load_nav(reader, DAY)[1]["hash"], digest(a))
            with reader:
                reader.execute(
                    "CREATE TRIGGER deny_second BEFORE INSERT ON supplement_revisions "
                    "WHEN NEW.record=(SELECT id FROM nav_batches WHERE day='2026-12-24' AND hash='"
                    + digest(b)
                    + "') BEGIN SELECT RAISE(ABORT, 'probe'); END"
                )
            with self.assertRaises(sqlite3.IntegrityError):
                self.update_nav(b)
            for day in (DAY, PREV):
                self.assertEqual(nav.load_nav(reader, day)[1]["hash"], digest(a))
            self.assertFalse(store.busy(reader))

    def test_archive_replay_ignores_next_sessions_rolling_nav_and_revisions(self):
        self.load_market("SZ")
        self.update_market("SZ", _sz("H30590", "20240102"))
        self.update_market("SH", {catalog.SH_LIST: _sh()})
        original = _nav_html() + _nav_html().replace(b"510300", b"159770")
        next_page = _nav_html(first=AFTER, previous=DAY, prior="3.1122", current="3.1323")
        next_page += next_page.replace(b"510300", b"159770")
        self.update_nav(original)
        with patch("stock.etf.nav.base.today", return_value=AFTER):
            self.update_nav(next_page)
        self.update_market("SH", {catalog.SH_LIST: _sh("999999")})
        self.feed.data["SH", DAY] = [("510300", "133.23")]
        self.load_market("SH", start=DAY)
        pages, extras = replay._archived_inputs(store.database())
        self.assertEqual(extras[nav.URL], original)
        self.assertEqual(extras[catalog.SH_LIST], _sh())
        self.assertEqual(
            sources.decode("SH", DAY, 1, pages[sources.page_url("SH", DAY, 1)]).rows[0]["shares"],
            1250000,
        )
        with store.connection() as db:
            self.assertEqual(catalog.mappings(db, DAY)[0]["SH", "510300"]["index_code"], "999999")
            self.assertEqual(nav.load_nav(db, DAY)[1]["hash"], digest(next_page))

    def test_failed_validation_cannot_reactivate_a_source(self):
        a, b = _nav_html(), _nav_html(current="3.1198")
        self.update_nav(a)
        self.update_nav(b)
        with self.assertRaises(InvalidReport):
            self.update_nav(a.replace(b"510300", b"510301"))
        with store.connection() as db:
            self.assertEqual(nav.load_nav(db, DAY)[1]["hash"], digest(b))
            self.assertIsNone(
                db.execute("SELECT 1 FROM sqlite_master WHERE name='supplement_revisions'").fetchone()
            )


class TargetedRecheckTests(unittest.TestCase):
    """Only a genuine roster contradiction warrants another daily share request."""

    def setUp(self):
        root = ROOT / ".cache" / "etf"
        root.mkdir(parents=True, exist_ok=True)
        temp = TemporaryDirectory(prefix="recheck-", dir=root)
        self.addCleanup(temp.cleanup)
        self.enterContext(patch.dict(os.environ, {"STOCK_DATA_DIR": temp.name, "STOCK_OFFLINE": "1"}))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("offline only")))
        self.time = AT
        self.offline = False
        self.enterContext(patch.object(service, "now", side_effect=lambda: self.time))
        self.enterContext(patch.object(sources, "now", side_effect=lambda: self.time))
        self.enterContext(patch.object(service, "offline", side_effect=lambda: self.offline))
        self.feed = Feed()
        self.lists = []
        self.pages = {catalog.SH_LIST: _sh(code="510301"), **_sz("H30590", "20240102")}
        self.nav = self.enterContext(
            patch.object(
                nav,
                "fetch",
                return_value=(
                    _nav_html()
                    + _nav_html().replace(b"510300", b"510301")
                    + _nav_html(name="天弘机器人").replace(b"510300", b"159770")
                ),
            )
        )

    def transport(self, market, url):
        if url in self.pages:
            self.lists.append(url)
            result = self.pages[url]
            if isinstance(result, Exception):
                raise result
            return result
        return self.feed(market, url)

    def tick(self, minute, auto=True, **kwargs):
        self.time = AT + timedelta(minutes=minute)
        self.lists.clear()
        self.feed.calls.clear()
        self.nav.reset_mock()
        return service._run(current=self.time, automatic=auto, transport=self.transport, **kwargs)

    def sh_only(self, minute):
        return self.tick(minute, auto=False, market="SH", start=DAY, end=DAY, force=True)

    def test_only_affected_market_after_backoff(self):
        initial = self.tick(0, startup=True)
        self.assertEqual(initial["requested"], 12)
        self.assertEqual(initial["next_check"], "2026-12-25T16:20:00+08:00")
        self.assertTrue(any("单独复核" in s for s in initial["warnings"]))
        for startup in (False, True):
            self.assertEqual(self.tick(19, startup=startup)["state"], "waiting")
            self.assertFalse(self.feed.calls or self.lists or self.nav.called)
        self.feed.data["SH", DAY] = [("510301", "127")]
        refreshed = self.tick(20)
        self.assertEqual(self.feed.calls, [("SH", DAY, 1)])
        self.assertEqual(self.lists, [catalog.SH_LIST])
        self.assertEqual(refreshed["warnings"], [])
        self.assertEqual(refreshed["next_check"], "2026-12-28T15:30:00+08:00")
        self.assertTrue(etf.status()["markets"]["SH"]["scope_known"])

    def test_persistent_conflict_checks_shares_only_once(self):
        self.tick(0, startup=True)
        again = self.tick(20)
        self.assertEqual(self.feed.calls, [("SH", DAY, 1)])
        self.assertTrue(any("次数已用完" in w for w in again["warnings"]))
        for minute in (80, 230, 975):
            result = self.tick(minute)
            self.assertEqual(result["requested"], 0)
            self.assertEqual(self.lists, [catalog.SH_LIST])
            self.assertFalse(self.feed.calls)
            self.assertTrue(any("次数已用完" in w for w in result["warnings"]))

    def test_late_wrong_date_or_empty_auxiliary_never_requests_shares(self):
        self.pages[catalog.SH_LIST] = Unavailable("延迟")
        self.pages[catalog.SZ_META] = self.pages[catalog.SZ_META].replace(DAY.encode(), PREV.encode())
        self.tick(0, startup=True)
        self.pages[catalog.SH_LIST] = json.dumps(
            {"result": [], "pageHelp": {"pageCount": 1, "total": 0}, "sqlId": "FUND_LIST"}
        ).encode()
        self.pages.update(_sz("H30590", "20240102"))
        self.pages[catalog.SZ_FUNDS] = Unavailable("上市名录延迟")
        for minute in (20, 80):
            self.assertEqual(self.tick(minute)["requested"], 0)
            self.assertFalse(self.feed.calls)
            self.assertIn(catalog.SZ_FUNDS, self.lists)
        with store.connection() as db:
            self.assertFalse(service._roster_checks(db, DAY))

    def test_same_date_sz_quantity_diff_requests_sz_only(self):
        self.pages[catalog.SH_LIST] = _sh()
        self.feed.data["SZ", DAY] = [("159770", "126")]
        self.tick(0, startup=True)
        self.feed.data["SZ", DAY] = [("159770", "125")]
        second = self.tick(20)
        self.assertEqual(self.feed.calls, [("SZ", DAY, 1)])
        self.assertNotIn(catalog.SH_LIST, self.lists)
        self.assertEqual(second["warnings"], [])
        self.assertTrue(etf.status()["markets"]["SZ"]["scope_known"])

    def test_pause_offline_resume_retain_pending_market(self):
        self.tick(0, startup=True)
        service.pause(True)
        self.assertEqual(self.tick(20)["state"], "paused")
        self.assertFalse(self.feed.calls or self.lists or self.nav.called)
        service.pause(False)
        self.offline = True
        self.assertEqual(self.tick(20)["state"], "offline")
        self.assertFalse(self.feed.calls or self.lists or self.nav.called)
        self.offline = False
        self.pages[catalog.SH_LIST] = _sh()
        self.assertEqual(self.tick(21)["requested"], 1)
        self.assertEqual(self.feed.calls, [("SH", DAY, 1)])

    def test_explicit_backfill_brings_forward_next_check_and_manual_refresh_counts(self):
        self.tick(0, startup=True, catalog=False)
        self.assertEqual(self.sh_only(5)["next_check"], "2026-12-25T16:25:00+08:00")
        self.sh_only(7)
        self.assertEqual(self.tick(25)["requested"], 0)
        self.assertFalse(self.feed.calls)
        self.assertEqual(self.tick(26, auto=False, market="SH")["requested"], 1)

    def test_interruption_does_not_rearm_recheck(self):
        self.tick(0, startup=True)
        self.feed.bad["SH", DAY, 1] = InterruptedError("offline probe")
        with self.assertRaises(InterruptedError):
            self.tick(20)
        del self.feed.bad["SH", DAY, 1]
        restart = self.tick(21, startup=True)
        self.assertEqual(restart["requested"], 0)
        self.assertFalse(self.feed.calls)
        with store.connection() as db:
            self.assertEqual(
                db.execute(
                    "SELECT state FROM batches WHERE market='SH' AND day=? ORDER BY id DESC LIMIT 1",
                    (DAY,),
                ).fetchone()[0],
                "interrupted",
            )
            self.assertTrue(service._roster_checks(db, DAY)["SH"]["pending"])
            self.assertFalse(service._roster_checks(db, AFTER))
        self.assertTrue(etf.analyze(end=DAY, market="SH")["ok"])

    def test_prior_same_day_snapshot_cannot_hide_a_later_conflict(self):
        self.pages[catalog.SH_LIST] = _sh()
        self.tick(0, startup=True)
        self.pages[catalog.SH_LIST] = _sh(code="510301")
        self.sh_only(3)
        self.assertEqual(self.tick(23)["requested"], 1)
        self.assertEqual(self.tick(83)["requested"], 0)
        self.assertIn(catalog.SH_LIST, self.lists)
        self.pages[catalog.SH_LIST] = _sh()
        self.assertFalse(self.tick(233)["warnings"])
        with store.connection() as db:
            self.assertFalse(service._roster_checks(db, DAY)["SH"]["pending"])
