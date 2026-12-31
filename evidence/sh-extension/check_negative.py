"""Deliberately mismatch identifiers, dates and index providers without writing to the data store."""

from __future__ import annotations

import io
import unittest
from unittest.mock import patch

import verify


class XrefCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m, cls.f = verify.original_files()

    def test_similar_name_different_index(self):
        # A literally matching legal product name or benchmark is insufficient.
        with patch.dict(verify.FIELDS, {"515880": ("931079", "通信ETF国泰", 1, 2)}):
            with self.assertRaisesRegex(ValueError, "没有明确标的指数"):
                verify.read_candidate("515880", self.m, self.f)

    def test_target_page(self):
        with patch.dict(verify.FIELDS, {"588200": ("000685", "科创芯片ETF嘉实", 5, 5)}):
            with self.assertRaisesRegex(ValueError, "没有明确标的指数"):
                verify.read_candidate("588200", self.m, self.f)

    def test_sent_date(self):
        row = self.m["512480.pdf"]
        with patch.dict(row, {"url": row["url"].replace("05-15", "05-16").replace("0515_", "0516_")}):
            with self.assertRaisesRegex(ValueError, "送出日期"):
                verify.read_candidate("512480", self.m, self.f)

    def test_provider_changed_after_cutoff(self):
        row = self.m["HSIII.pdf"]["headers"]
        with patch.dict(row, {"Last-Modified": "Fri, 25 Dec 2026 08:50:01 GMT"}):
            with self.assertRaisesRegex(ValueError, "晚于研究日"):
                verify.read_candidate("513330", self.m, self.f)

    def test_do_not_treat_total_return_ticker_as_price(self):
        body = self.f["sp-reference.json"].replace(b"SPCLLHCP", b"SPCLLHCT")
        with patch.dict(self.f, {"sp-reference.json": body}):
            with self.assertRaisesRegex(ValueError, "价格与总收益混淆"):
                verify.read_candidate("515450", self.m, self.f)

    def test_wrong_fund_identifier(self):
        row = self.m["563360.pdf"]
        with patch.dict(row, {"url": row["url"].replace("563360_", "563800_")}):
            with self.assertRaisesRegex(ValueError, "公告地址不符"):
                verify.read_candidate("563360", self.m, self.f)

    def test_mismatched_provider(self):
        with patch.dict(self.f, {"000510.json": self.f["000685.json"]}):
            with self.assertRaisesRegex(ValueError, "中证指数代码不符"):
                verify.read_candidate("563800", self.m, self.f)

    def test_manifest_lock(self):
        with patch.object(verify, "MANIFEST", "0" * 64):
            with self.assertRaisesRegex(ValueError, "来源清单不同"):
                verify.original_files()


if __name__ == "__main__":
    log = io.StringIO()
    suites = unittest.defaultTestLoader.loadTestsFromTestCase(XrefCheck)
    results = unittest.TextTestRunner(stream=log, verbosity=2).run(suites)
    print(log.getvalue(), end="")
    (verify.HERE / "negative-results.txt").write_text(log.getvalue(), encoding="utf-8")
    raise SystemExit(0 if results.wasSuccessful() else 1)
