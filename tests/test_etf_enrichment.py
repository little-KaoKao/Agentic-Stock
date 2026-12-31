"""Unit boundaries, market-specific metadata, explicit as-of reconstruction and NAV safeguards."""

import json
import os
import unittest
from io import BytesIO
from tempfile import TemporaryDirectory
from unittest.mock import patch

from openpyxl import Workbook

from stock import etf
from stock.etf import catalog, nav, service, store
from stock.etf.sources import InvalidReport, decode
from stock.etf.workbooks import displayed_shares, read_xlsx, sz_export
from tests.test_etf import AT, DAY, PREV, ROOT, Feed, _payload


def _xlsx(rows):
    wb = Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    f = BytesIO()
    wb.save(f)
    wb.close()
    return f.getvalue()


SZ_COLUMNS = ("日期", "基金代码", "基金简称", "基金规模(份)")


class ExcelTests(unittest.TestCase):
    def test_exact_unit_no_rounding(self):
        self.assertEqual(displayed_shares("5,875,087,762.00"), 5875087700)
        for x in ("12.5", "1.9999", "USD", "20,00,001", "-1.00"):
            with self.assertRaises(InvalidReport):
                displayed_shares(x)

    def test_xlsx_header_rows_and_normalization(self):
        first = decode("SZ", DAY, 1, _payload("SZ", DAY, [("159770", "2,005.67")]))
        rows = [SZ_COLUMNS, (DAY, "159770   ", "159770深", "20056799.00")]
        body = _xlsx(rows)
        result = sz_export(DAY, body, first)
        self.assertEqual(result["159770"]["shares"], 20056700)
        self.assertEqual(json.loads(result["159770"]["raw"])["基金规模(份)"], "20056799.00")
        with self.assertRaises(InvalidReport):
            read_xlsx(body, SZ_COLUMNS, 2)
        with self.assertRaises(InvalidReport):
            read_xlsx(body, (*SZ_COLUMNS[:3], "基金规模(万份)"), 1)
        with self.assertRaises(InvalidReport):
            sz_export(PREV, body, first)
        with self.assertRaises(InvalidReport):
            sz_export(DAY, _xlsx([SZ_COLUMNS, (DAY, "159770", "159770深", "20056800")]), first)
        with self.assertRaises(InvalidReport):
            read_xlsx(b"stale gateway response", SZ_COLUMNS, 1)

    def test_sz_catalog_no_wrong_day_or_cross_unit(self):
        sheet = _xlsx(
            [
                ("证券代码", "证券简称", "拟合指数", "当前规模(份)", "基金管理人"),
                ("159770", "天弘机器人", "H30590   ", "12,399", "公司"),
            ]
        )
        meta = json.dumps(
            [
                {
                    "metadata": {
                        "catalogid": "fund_etf",
                        "cols": {"dqgm": DAY, "nhzs": "拟合指数"},
                        "recordcount": 1,
                    }
                }
            ]
        ).encode()
        valid = catalog._sz_rows(sheet, meta, DAY, {"159770": 12300})
        self.assertEqual(valid["159770"]["raw_index"], "H30590")
        with self.assertRaises(InvalidReport):
            catalog._sz_rows(sheet, meta, PREV, {"159770": 12300})
        with self.assertRaises(InvalidReport):
            catalog._sz_rows(sheet, meta, DAY, {"159770": 12400})

    def test_sh_catalog_no_date_requires_code_set(self):
        entries = [
            {
                "fundCode": "510300",
                "listingDate": "20120528",
                "secNameFull": "沪深300ETF",
                "fundAbbr": "300ETF",
                "INDEX_CODE": "000300",
                "INDEX_NAME": "沪深300指数",
                "subClass": "03",
            }
        ]
        body = json.dumps(
            {"result": entries, "pageHelp": {"total": 1, "pageCount": 1}, "sqlId": "FUND_LIST"}
        ).encode()
        self.assertEqual(catalog._sh_rows(body, DAY, {"510300": 200})["510300"]["listed"], "2012-05-28")
        with self.assertRaises(InvalidReport):
            catalog._sh_rows(body, DAY, {"510301": 200})
        with self.assertRaises(InvalidReport):
            catalog._sh_rows(body, "2012-05-10", {"510300": 200})


def _nav_html(
    first=DAY,
    previous=PREV,
    current="3.1122",
    prior="3.1003",
    designation="单位净值",
    name="沪深300ETF华泰",
    category="指数型-股票",
):
    table = "<table>"
    for row, row_id in (
        (["关注", "比较", "序号", "基金代码", "基金简称", "类型", first, previous], ""),
        ([designation, "累计净值", "单位净值", "累计净值"], ""),
        (
            [
                "",
                "",
                "1",
                "510300",
                name + "行情吧档案",
                category,
                current,
                "8.8888",
                prior,
                "9.9999",
                "--",
                "--",
                "0.0000",
                "--",
            ],
            ' id="tr510300"',
        ),
    ):
        table += f"<tr{row_id}>" + "".join("<td>" + v + "</td>" for v in row) + "</tr>"
    return (table + "</table>").encode("gb18030")


class EstimateTests(unittest.TestCase):
    def setUp(self):
        root = ROOT / ".cache" / "etf"
        root.mkdir(parents=True, exist_ok=True)
        temp = TemporaryDirectory(dir=root)
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, {"STOCK_DATA_DIR": temp.name, "STOCK_OFFLINE": "0"})
        env.start()
        self.addCleanup(env.stop)
        offline = patch("socket.create_connection", side_effect=AssertionError("forbidden"))
        offline.start()
        self.addCleanup(offline.stop)
        self.feed = Feed()
        self.feed.data["SH", DAY] = [("510300", "120.03")]
        self.feed.data["SH", PREV] = [("510300", "100.00")]
        service._run(start=PREV, end=DAY, market="SH", current=AT, transport=self.feed, catalog=False)

    def load(self, **kw):
        with store.connection() as db, store.locked(db) as owner:
            return nav.update_nav(db, owner, body=_nav_html(**kw))

    def test_current_unit_value_not_cumulative_or_market_price(self):
        self.load()
        a = etf.analyze(end=DAY, market="SH")
        x = a["estimate"]
        self.assertTrue(x["available"])
        self.assertEqual((x["eligible"], x["covered"], x["coverage"]), (1, 1, 100.0))
        self.assertAlmostEqual(x["amount"], 20.03 * 3.1122)
        self.assertEqual(a["products"][0]["nav"], 3.1122)
        self.assertEqual(etf.detail("510300", end=DAY)["history"][-1]["estimated_amount"], x["amount"])
        self.assertIn("实际现金流", x["note"])
        self.assertIsNone(etf.analyze(end=PREV, market="SH")["estimate"]["amount"])

    def test_sensitivity_without_other_samples_is_blank(self):
        self.load()
        self.feed.data["SH", DAY] = [("510300", "150.0")]
        service._run(
            start=DAY, end=DAY, market="SH", force=True, current=AT, transport=self.feed, catalog=False
        )
        estimate = etf.analyze(end=DAY, market="SH")["estimate"]
        self.assertTrue(estimate["available"])
        s = estimate["sensitivity"]
        self.assertEqual(s["threshold_pct"], 50)
        self.assertEqual((s["flagged"], s["remaining"]), (1, 0))
        self.assertEqual(s["flagged_amount"], estimate["amount"])
        self.assertIsNone(s["without_flagged"])
        self.assertEqual(s["products"][0]["code"], "510300")

    def test_missing_multiple_days_and_inconsistent_price(self):
        self.assertIsNone(etf.analyze(end=DAY, market="SH")["estimate"]["amount"])
        self.load(prior="0.11")
        r = etf.analyze(end=DAY, market="SH")
        self.assertEqual(r["estimate"]["covered"], 0)
        self.assertIsNone(r["estimate"]["amount"])
        self.assertIn("净值异常", r["products"][0]["estimate_note"])
        self.load()
        service._run(
            start="2026-12-23",
            end="2026-12-23",
            market="SH",
            current=AT,
            transport=self.feed,
            catalog=False,
        )
        self.assertIsNone(etf.analyze(end=DAY, days=2, market="SH")["estimate"]["amount"])

    def test_unknown_names_and_categories_do_not_count(self):
        for args in ({"name": "同代码不同产品"}, {"category": "指数型-海外股票"}):
            self.load(**args)
            a = etf.analyze(end=DAY, market="SH")
            self.assertIsNone(a["estimate"]["amount"])
            self.assertEqual(a["estimate"]["missing"], 1)

    def test_layout_and_future_days_rejected(self):
        for args in ({"first": PREV}, {"first": "2026-12-27"}, {"designation": "累计净值"}):
            with self.assertRaises(InvalidReport):
                self.load(**args)
        self.load()
        with self.assertRaises(InvalidReport):
            self.load(first="2026-12-30", previous="2026-12-29")
        self.assertEqual(etf.analyze(end=DAY, market="SH")["estimate"]["covered"], 1)

    def test_future_snapshot_requires_explicit_request(self):
        with store.connection() as db, db:
            value = {
                "510300": {
                    "name": "另一个新名",
                    "raw_index": "999999",
                    "label": "新行业指数",
                    "listed": "2025-12-25",
                    "class": "01",
                    "abbreviation": "新名字",
                }
            }
            db.execute("INSERT INTO responses VALUES(?,?)", ("test", b"test"))
            db.execute(
                "INSERT INTO catalogues(market,day,fetched,source,url,hash,entries,expected)"
                " VALUES(?,?,?,?,?,?,?,?)",
                ("SH", DAY, DAY, "官方名录", "https://www.sse.com.cn/", "test", json.dumps(value), 1),
            )
        old = etf.analyze(end=PREV, market="SH")
        after = etf.analyze(end=PREV, market="SH", mapping_day=DAY)
        self.assertEqual(old["products"][0]["index_code"], "000300")
        self.assertEqual(after["products"][0]["index_code"], "999999")
        self.assertFalse(old["retrospective"])
        self.assertTrue(after["retrospective"])
        self.assertIn("事后重建", after["warnings"][0])
        self.assertEqual(old["markets"]["SH"]["unclassified"], after["markets"]["SH"]["unclassified"])
        self.assertEqual(old["catalog"], after["catalog"])
        self.assertEqual(etf.detail("510300", end=PREV)["index_code"], "000300")
        self.assertEqual(etf.detail("510300", end=PREV, mapping_day=DAY)["index_code"], "999999")

    def test_delayed_metadata_retry_does_not_redownload_shares(self):
        # Fill all six automatic trading sessions once without any auxiliary feed.
        service._run(automatic=True, startup=True, transport=self.feed, current=AT, catalog=False)
        before = len(self.feed.calls)
        with (
            patch("stock.etf.catalog.update_catalog", return_value=["名录迟发"]) as cat,
            patch("stock.etf.service.update_nav", side_effect=InvalidReport("净值迟发")) as nav_feed,
        ):
            attempt = service._run(automatic=True, startup=True, transport=self.feed, current=AT)
            self.assertEqual(attempt["requested"], 0)
            self.assertTrue(attempt["ok"])
            self.assertTrue(any("净值迟发" in v for v in attempt["warnings"]))
            self.assertEqual(attempt["next_check"], "2026-12-25T16:20:00+08:00")
            self.assertEqual(
                service._run(automatic=True, transport=self.feed, current=AT)["state"], "waiting"
            )
            cat.assert_called_once()
            nav_feed.assert_called_once()
        both = _nav_html() + _nav_html(name="机器人ETF天弘").replace(b"510300", b"159770")
        with (
            patch("stock.etf.catalog.update_catalog", return_value=[]),
            patch("stock.etf.nav.fetch", return_value=both),
        ):
            recovered = service._run(automatic=True, transport=self.feed, current=AT.replace(minute=21))
            self.assertEqual(recovered["requested"], 0)
            self.assertEqual(recovered["warnings"], [])
            self.assertEqual(recovered["next_check"], "2026-12-28T15:30:00+08:00")
        self.assertEqual(before, len(self.feed.calls))
        self.assertEqual(etf.analyze(end=DAY, market="SH")["estimate"]["covered"], 1)

    def test_late_baseline_restores_nav(self):
        with store.connection() as db, db:
            db.execute("DELETE FROM active WHERE day=?", (PREV,))
        self.load()
        with store.connection() as db:
            self.assertEqual(nav.load_nav(db, PREV), ({}, None))
        with (
            patch("stock.etf.catalog.update_catalog", return_value=[]),
            patch("stock.etf.nav.fetch", return_value=_nav_html()) as feed,
        ):
            with store.connection() as db, db:
                db.execute(
                    "INSERT INTO active SELECT market, day,code, rev FROM revisions WHERE day=?", (PREV,)
                )
            with store.connection() as db, store.locked(db) as owner:
                service._enrich(
                    db,
                    owner,
                    DAY,
                    ["SH"],
                    [{"market": "SH", "day": PREV, "state": "ok"}],
                    self.feed,
                    False,
                )
                self.assertIn("510300", nav.load_nav(db, PREV)[0])
                self.assertEqual(db.execute("SELECT count(*) FROM responses").fetchone()[0], 3)
            feed.assert_called_once()
        self.assertEqual(etf.analyze(end=DAY, market="SH")["estimate"]["covered"], 1)

    def test_roster_restatement_same_count_changes_coverage(self):
        value = {
            "510300": {
                "name": "沪深300ETF",
                "raw_index": "000300",
                "label": "沪深300指数",
                "listed": "2012-05-28",
                "class": "03",
                "abbreviation": "300ETF",
            }
        }
        with store.connection() as db, db:
            db.execute("INSERT INTO responses VALUES(?,?)", ("test", b"test"))
            db.execute(
                "INSERT INTO catalogues(market,day,fetched,source,url,hash,entries,expected)"
                " VALUES(?,?,?,?,?,?,?,?)",
                ("SH", DAY, DAY, "名录", "https://www.sse.com.cn/", "test", json.dumps(value), 1),
            )
        self.assertTrue(etf.status()["markets"]["SH"]["scope_known"])
        self.feed.data["SH", DAY] = [("510301", "10")]
        service._run(
            start=DAY, end=DAY, market="SH", force=True, current=AT, transport=self.feed, catalog=False
        )
        result = etf.analyze(end=DAY, market="SH")
        for market in (result["markets"]["SH"], etf.status()["markets"]["SH"]):
            self.assertFalse(market["scope_known"])
            self.assertEqual(market["roster_missing"], ["510300"])
            self.assertEqual(market["roster_extra"], ["510301"])
            self.assertIsNone(market["pending"])
        self.assertTrue(any("不一致" in v for v in result["warnings"]))

    def test_non_adjacent_nav_days_are_rejected(self):
        with self.assertRaises(InvalidReport):
            self.load(previous="2026-12-23")

    def test_intermediate_index_change_survives_return_to_baseline(self):
        first = "2026-12-23"
        service._run(start=first, end=first, market="SH", current=AT, transport=self.feed, catalog=False)
        with store.connection() as db, db:
            for day, code, label in ((PREV, "000905", "中证500指数"), (DAY, "000300", "沪深300指数")):
                entry = {
                    "510300": {
                        "name": "沪深300ETF华泰柏瑞",
                        "raw_index": code,
                        "label": label,
                        "listed": "2012-05-28",
                        "class": "03",
                        "abbreviation": "300ETF",
                    }
                }
                db.execute("INSERT INTO responses VALUES(?,?)", (day, b"test"))
                db.execute(
                    "INSERT INTO catalogues(market,day,fetched,source,url,hash,entries,expected)"
                    " VALUES(?,?,?,?,?,?,?,?)",
                    ("SH", day, day, "测试名录", "https://www.sse.com.cn/", day, json.dumps(entry), 1),
                )
        self.load()
        span = etf.analyze(start=first, end=DAY, market="SH")
        self.assertEqual(span["exceptions"], {"跟踪指数变更": 1})
        self.assertEqual(span["total"]["count"], 0)
        self.assertIsNone(span["products"][0]["delta"])
        hist = etf.detail("510300", start=PREV, end=DAY, market="SH")
        self.assertEqual(hist["mapping_changes"], {PREV: "跟踪指数变更", DAY: "跟踪指数变更"})
        self.assertTrue(all(r["delta"] is None for r in hist["history"]))
        self.assertIsNone(hist["history"][-1]["estimated_amount"])
        series = etf.trend(end=DAY, days=2, market="SH", index_code="000300")
        self.assertTrue(all(r["count"] == 0 and r["excluded_changes"] for r in series["series"]))

    def test_historical_anchors_are_dated_and_source_attributed(self):
        with store.connection() as db:
            early, _ = catalog.mappings(db, "2026-11-19")
            late, _ = catalog.mappings(db, "2026-11-20")
            self.assertNotIn(("SH", "588060"), early)
            self.assertEqual(late["SH", "588060"]["index_code"], "000688")
            self.assertEqual(late["SH", "515180"]["index_code"], "000922")
            self.assertEqual(late["SH", "515460"]["index_code"], "932315")
            self.assertEqual(late["SZ", "159758"]["index_code"], "931468")
            self.assertTrue(all(r["source"].startswith("https://") for r in late.values()))
            self.assertTrue(all(r["effective"] <= "2026-11-20" for r in late.values()))
        row = etf.analyze(end=DAY, market="SH")["products"][0]
        self.assertEqual(row["mapping_kind"], "历史披露文件")
        self.assertIn("sse.com.cn", row["mapping_source"])

    def test_dual_listing_and_dividend_quality_are_distinct(self):
        self.assertEqual(catalog._canonical("399300", "沪深300"), "000300")
        self.assertEqual(catalog._canonical("399300", "未知"), "399300")
        self.assertNotEqual(
            catalog._canonical("931468", "中证红利质量"),
            catalog._canonical("932315", "中证全指红利质量"),
        )
        self.assertEqual(catalog._canonical("931024/931028", "A/H"), "")
