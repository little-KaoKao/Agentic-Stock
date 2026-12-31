"""Exercise the public disclosure archives without a browser, database or network."""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from stock.etf import disclosures as d

DAY = "2026-12-25"
CODE = "588060"


def archived(code, start, market="SH", end=None):
    for path in d._SAMPLE.glob(f"{market}-{code}-*.json"):
        snapshot = json.loads(path.read_bytes())
        if snapshot["start"] == start and (not end or snapshot["end"] == end):
            return snapshot
    raise AssertionError("证据目录缺少对应的上交所原始快照。")


class DisclosureTests(unittest.TestCase):
    def setUp(self):
        tmp = d.base.ROOT / ".cache" / "disclosures"
        tmp.mkdir(parents=True, exist_ok=True)
        folder = self.enterContext(TemporaryDirectory(dir=tmp))
        self.path = Path(folder) / "disclosures"
        self.enterContext(patch.dict(os.environ, {"STOCK_DATA_DIR": folder, "STOCK_OFFLINE": "1"}))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("禁止联网")))
        self.enterContext(patch.object(d.base, "today", return_value="2026-12-27"))
        self.enterContext(patch.object(d.time, "sleep"))

    def test_actual_archive_two_pages_and_as_of(self):
        with patch.object(d.network, "fetch", side_effect=AssertionError("不得自动联网")):
            whole = d.lookup(CODE, start="2026-01-01", end="2026-12-27")
            recent = d.lookup(CODE, end=DAY)
            earlier = d.lookup(CODE, start="2026-12-16", end="2026-12-16")
        self.assertEqual(whole["count"], 36)
        self.assertEqual(len(whole["sources"][0]["sha256"]), 2)
        self.assertEqual(recent["start"], "2026-11-26")
        self.assertEqual(recent["count"], 4)
        self.assertTrue(recent["ok"] and recent["cached"])
        self.assertTrue(all(item["url"].startswith(d.ANNOUNCEMENTS) for item in recent["items"]))
        self.assertEqual([i["date"] for i in earlier["items"]], ["2026-12-16"])
        self.assertNotIn("2026-12-23", str(earlier))
        self.assertIsNone(earlier["pcf"])
        self.assertFalse(self.path.exists())

    def test_zero_differs_from_unavailable_and_second_code(self):
        empty = d.lookup(CODE, start=DAY, end=DAY)
        self.assertEqual((empty["status"], empty["count"]), ("ok", 0))
        pcf = empty["pcf"]
        self.assertEqual((pcf["day"], pcf["nav_day"]), (DAY, "2026-12-24"))
        self.assertEqual((pcf["unit"], pcf["nav"]), (6_000_000, 0.8017))
        self.assertIsNone(d.lookup(CODE, end="2026-12-24")["pcf"])
        missing = d.lookup(CODE, start="2025-12-31", end="2026-01-01")
        self.assertEqual(
            (missing["ok"], missing["count"], missing["status"]), (False, None, "unavailable")
        )
        another = d.lookup("510300", start="2026-12-01", end=DAY)
        self.assertEqual(another["pcf"]["unit"], 900_000)
        self.assertNotIn("2026-12-26", str(another))
        self.assertEqual(d.lookup("510300", start="2026-12-26", end="2026-12-26")["count"], 2)
        self.assertIsNone(d.lookup("510300", start="2026-12-26", end="2026-12-26")["pcf"])

    def test_real_adjustment_title_is_not_an_automatic_classification(self):
        result = d.lookup(CODE, start="2024-02-21", end="2024-02-21")
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["items"][0]["keywords"], ["申购", "赎回"])
        self.assertIn("调整最小申购", result["items"][0]["title"])
        self.assertIn("不能据此认定", "".join(result["warnings"]))

    def test_exchange_empty_page_requires_its_own_valid_metadata(self):
        empty = (d._SAMPLE.parent / "raw" / "sse-588060-day-2026-12-25.json").read_bytes()
        item = archived(CODE, "2026-11-26")["pcf"]["body"].encode()
        with patch.object(d, "_SAMPLE", self.path.parent / "no-sample"):
            with patch.object(d.network, "fetch", side_effect=[empty, item]):
                good = d.lookup(CODE, start=DAY, end=DAY, refresh=True)
                self.assertEqual((good["status"], good["count"], good["cached"]), ("ok", 0, False))
            corrupt = json.loads(empty)
            corrupt["pageHelp"]["total"] = 1
            with patch.object(d.network, "fetch", return_value=json.dumps(corrupt).encode()):
                bad = d.lookup(CODE, start=DAY, end=DAY, refresh=True)
                self.assertEqual((bad["status"], bad["count"], bad["cached"]), ("fallback", 0, True))
                self.assertEqual(good["sources"], bad["sources"])
                self.assertEqual(len(list(self.path.glob("*.json"))), 1)

    def test_explicit_refresh_is_required_and_proxy_failure_preserves_history(self):
        fallback = d.lookup(CODE, end=DAY, refresh=True)
        self.assertEqual(fallback["status"], "fallback")
        self.assertEqual(fallback["count"], 4)
        self.assertIn("离线", "".join(fallback["warnings"]))
        unknown = d.lookup("510880", end=DAY, refresh=True)
        self.assertFalse(unknown["ok"])
        self.assertIsNone(unknown["count"])
        self.assertFalse(self.path.exists())

    def test_refresh_replay_and_damaged_file(self):
        snap = archived(CODE, "2026-01-01")
        replies = [*snap["pages"], snap["pcf"]]
        with (
            patch.object(d, "_SAMPLE", self.path.parent / "no-sample"),
            patch.object(d.network, "fetch", side_effect=[r["body"].encode() for r in replies]) as fetch,
        ):
            result = d.lookup(CODE, start=snap["start"], end=snap["end"], refresh=True)
            self.assertTrue(result["ok"])
            self.assertFalse(result["cached"])
            self.assertEqual(
                [call.args[0] for call in fetch.call_args_list], [r["url"] for r in replies]
            )
            cached = d.lookup(CODE, end=DAY)
            self.assertTrue(cached["cached"])
            self.assertEqual(cached["count"], 4)
            self.assertEqual(cached["pcf"]["nav"], 0.8017)
            (path,) = self.path.glob("*.json")
            path.write_text("{}", encoding="utf-8")
            broken = d.lookup(CODE, end=DAY)
            self.assertIsNone(broken["count"])
            self.assertIn("校验", "".join(broken["warnings"]))

    def test_incomplete_second_page_never_replaces_a_good_snapshot(self):
        snap = archived(CODE, "2026-01-01")
        good = snap["pages"][0]["body"].encode()
        for bad in [good, b"{}", b"not-json", d.network.OfflineError("离线")]:
            with patch.object(d.network, "fetch", side_effect=[good, bad]):
                result = d.lookup(CODE, start=snap["start"], end=snap["end"], refresh=True)
                self.assertEqual(result["status"], "fallback")
                self.assertEqual(result["count"], 36)
        self.assertFalse(self.path.exists())

    def test_mismatched_fields_and_external_links_are_rejected(self):
        snap = archived(CODE, "2026-11-26")
        for key, bad in [
            ("SECURITY_CODE", "510300"),
            ("SSEDATE", "2026-12-26"),
            ("NUM", "2"),
            ("URL", "//example.invalid/notice.pdf"),
            ("URL", "/disclosure/fund/announcement/c/new/2026-12-26/588060_20261226_1.pdf"),
            ("URL", "/disclosure/fund/announcement/c/new/2026-12-23/510300_20261223_1.pdf"),
            ("URL", "/disclosure/fund/announcement/c/new/2026-12-23/../x.pdf"),
        ]:
            body = json.loads(snap["pages"][0]["body"])
            body["result"][0][key] = body["pageHelp"]["data"][0][key] = bad
            with patch.object(d.network, "fetch", return_value=json.dumps(body).encode()):
                self.assertEqual(d.lookup(CODE, end=DAY, refresh=True)["status"], "fallback")
        self.assertFalse(self.path.exists())

    def test_invalid_or_future_pcf_does_not_contaminate_valid_announcements(self):
        snap = archived(CODE, "2026-11-26")
        with patch.object(d, "_SAMPLE", self.path.parent / "no-sample"):
            for key, bad in [
                ("TRADE_CODE", "510300"),
                ("NAV", "0.8017"),
                ("CREATION_REDEMPTION_UNIT", "600万"),
                ("TRADING_DAY", "20261228"),
                ("PRE_TRADING_DAY", "20261225"),
                ("PRE_TRADING_DAY", "20261223"),
            ]:
                pcf = json.loads(snap["pcf"]["body"])
                pcf["result"][0][key] = bad
                bodies = [snap["pages"][0]["body"].encode(), json.dumps(pcf).encode()]
                with patch.object(d.network, "fetch", side_effect=bodies):
                    result = d.lookup(CODE, end=DAY, refresh=True)
                    self.assertTrue(result["ok"])
                    self.assertEqual(result["count"], 4)
                    self.assertIsNone(result["pcf"])
                    self.assertIsNone(d.lookup(CODE, end=DAY)["pcf"])

    def test_parameters_fail_before_network_or_file_access(self):
        for kwargs in [
            {"market": "SZ"},
            {"market": "HK"},
            {"code": "159770", "market": "SH"},
            {"code": "../../"},
            {"code": "５８８０６０"},
            {"refresh": "false"},
            {"end": "2026-12-28"},
            {"start": "2026-02-29"},
            {"start": "2026-12-26", "end": DAY},
        ]:
            with self.subTest(**kwargs), self.assertRaises(ValueError):
                d.lookup(**{"code": CODE, **kwargs})

    def test_sz_dates_product_market_and_links(self):
        with patch.object(d.network, "fetch", side_effect=AssertionError("离线检索不可联网")):
            robot = d.lookup("159770", start="2026-11-25", end=DAY)
            iot = d.lookup("159895", market="SZ", start="2026-11-25", end=DAY)
        self.assertEqual((robot["market"], robot["count"], iot["count"]), ("SZ", 3, 11))
        self.assertEqual(
            [item["date"] for item in robot["items"]], ["2026-12-19", "2026-12-12", "2026-12-02"]
        )
        self.assertTrue(all("机器人ETF天弘" in item["title"] for item in robot["items"]))
        self.assertTrue(all("物联网ETF易方达" in item["title"] for item in iot["items"]))
        for result in [robot, iot]:
            self.assertTrue(result["ok"] and result["cached"])
            self.assertIsNone(result["pcf"])
            self.assertIn("未接入申赎清单", "".join(result["warnings"]))
            self.assertEqual(result["sources"][0]["url"], d.SZ_ANNOUNCEMENTS)
            self.assertTrue(
                all(i["url"].startswith("https://disc.static.szse.cn/disc/") for i in result["items"])
            )
            self.assertNotIn("上交所", str(result))

    def test_sz_split_and_delisting_preserve_announcement_dates(self):
        before = d.lookup("159538", end="2026-07-16")
        after = d.lookup("159538", end="2026-07-17")
        self.assertEqual([i["date"] for i in before["items"] if "拆分" in i["keywords"]], ["2026-07-13"])
        self.assertNotIn("拆分结果", str(before))
        self.assertIn("拆分结果", after["items"][0]["title"])
        notice = d.lookup("159895", start="2026-12-12", end="2026-12-12")
        self.assertIn("可能触发", notice["items"][0]["title"])
        self.assertNotIn("终止上市", str(notice["items"]))
        liquidation = d.lookup("159895", start="2026-12-15", end="2026-12-15")
        self.assertEqual(liquidation["count"], 3)
        self.assertTrue(any("清算" in i["keywords"] for i in liquidation["items"]))
        end = d.lookup("159895", start="2026-12-17", end="2026-12-17")
        self.assertEqual(end["items"][0]["keywords"], ["终止上市"])
        self.assertNotIn("2026-12-21", str(end))

    def test_sz_empty_unknown_and_refresh_error(self):
        empty = d.lookup("159770", start=DAY, end=DAY)
        missing = d.lookup("159770", start="2026-11-24", end=DAY)
        fallback = d.lookup("159770", start=DAY, end=DAY, refresh=True)
        self.assertEqual((empty["status"], empty["count"]), ("ok", 0))
        self.assertEqual((missing["status"], missing["count"]), ("unavailable", None))
        self.assertEqual((fallback["status"], fallback["count"]), ("fallback", 0))
        self.assertEqual(empty["sources"], fallback["sources"])

    def test_sz_official_post_two_page_response_and_offline_restart(self):
        snap = archived("159895", "2026-01-01", "SZ")
        responses = [page["body"].encode() for page in snap["pages"]]
        with (
            patch.object(d, "_SAMPLE", self.path.parent / "no-sample"),
            patch.object(d.network, "fetch", side_effect=responses) as fetch,
        ):
            result = d.lookup("159895", start=snap["start"], end=snap["end"], refresh=True)
            self.assertEqual((result["status"], result["count"], result["cached"]), ("ok", 42, False))
            self.assertEqual(fetch.call_count, 2)
            for page, call in enumerate(fetch.call_args_list, 1):
                self.assertEqual(call.args[0], "https://www.szse.cn/api/disc/announcement/annList")
                self.assertEqual(call.kwargs["referer"], d.SZ_ANNOUNCEMENTS)
                self.assertEqual(
                    json.loads(call.kwargs["json_body"]),
                    {
                        "stock": ["159895"],
                        "channelCode": ["fundinfoNotice_disc"],
                        "pageSize": 25,
                        "pageNum": page,
                        "seDate": ["2026-01-01", "2026-12-27"],
                    },
                )
            cached = d.lookup("159895", market="sz", start="2026-11-25", end=DAY)
            self.assertEqual((cached["count"], cached["cached"]), (11, True))
            self.assertEqual(len(list(self.path.glob("SZ-159895-*.json"))), 1)
            self.assertFalse(list(self.path.glob("SH-*.json")))

    def test_sz_malformed_response_preserves_existing_version(self):
        snap = archived("159770", "2026-11-25", "SZ", DAY)
        for field, value in [
            ("secCode", ["159895"]),
            ("publishTime", "2026-12-26 00:00:00"),
            ("publishTime", "2026-12-19 25:00:00"),
            ("attachPath", "//example.invalid/other.pdf"),
            ("attachPath", "/disc/disk03/finalpage/2026-12-26/94318f83-7ad0-4423-b31f-2439a015dfda.PDF"),
            ("attachFormat", "html"),
            ("content", "正文不进入标题检索缓存"),
        ]:
            payload = json.loads(snap["pages"][0]["body"])
            payload["data"][0][field] = value
            with (
                self.subTest(field=field),
                patch.object(d.network, "fetch", return_value=json.dumps(payload).encode()),
            ):
                result = d.lookup("159770", start=snap["start"], end=DAY, refresh=True)
                self.assertEqual((result["status"], result["count"]), ("fallback", 3))
        self.assertFalse(self.path.exists())

    def test_sz_missing_duplicate_pages_and_wrong_metadata_are_never_zero(self):
        snap = archived("159895", "2026-01-01", "SZ")
        first, second = [json.loads(p["body"]) for p in snap["pages"]]
        wrong = {"announceCount": 42, "data": first["data"][:17]}
        for page in [
            wrong,
            {**second, "announceCount": 43},
            {"announceCount": 0, "data": []},
            {"data": []},
        ]:
            with patch.object(
                d.network, "fetch", side_effect=[json.dumps(row).encode() for row in [first, page]]
            ):
                result = d.lookup("159895", start=snap["start"], end=snap["end"], refresh=True)
                self.assertEqual((result["status"], result["count"]), ("fallback", 42))
        for response in [
            {"error": "fail", "announceCount": 0, "data": []},
            {"announceCount": False, "data": []},
        ]:
            with patch.object(d.network, "fetch", return_value=json.dumps(response).encode()):
                result = d.lookup("159915", end=DAY, refresh=True)
                self.assertEqual((result["status"], result["count"]), ("unavailable", None))
        self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()
