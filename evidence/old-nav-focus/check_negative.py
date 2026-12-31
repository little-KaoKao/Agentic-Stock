"""In-memory mutations of the original public sample. The evidence is never overwritten."""

from __future__ import annotations

import gzip
import json
import unittest

import sample
import verify as v


class NavControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = gzip.decompress((sample.PUBLIC / "510300.js.gz").read_bytes())

    def change(self, left, right):
        self.assertIn(left, self.source)
        return self.source.replace(left, right, 1)

    def rejects(self, left, right):
        changed = self.change(left, right)
        with self.assertRaises(ValueError):
            v.read_points(changed, "510300")

    def test_wrong_code(self):
        self.rejects(b'var fS_code = "510300"', b'var fS_code = "510500"')

    def test_feeder_not_etf(self):
        self.rejects("沪深300ETF华泰柏瑞".encode(), "沪深300ETF联接A".encode())

    def test_duplicate_variable(self):
        with self.assertRaises(ValueError):
            v.read_points(self.source + b'var fS_code = "510300";', "510300")

    def test_only_json_literals(self):
        self.rejects(b'var fS_code = "510300";', b'var fS_code = "510300" + "";')

    def test_no_cumulative_substitution(self):
        self.rejects(b"var Data_netWorthTrend", b"var Data_ACWorthTrend")

    def test_wrong_timestamp(self):
        self.rejects(b'"x":1798128000000,"y":3.9802', b'"x":1798128000001,"y":3.9802')

    def test_duplicate_date(self):
        self.rejects(b'"x":1798128000000,"y":3.9802', b'"x":1798041600000,"y":3.9802')

    def test_zero_nav(self):
        self.rejects(b'"x":1798128000000,"y":3.9802', b'"x":1798128000000,"y":0')

    def test_unexplained_gap(self):
        self.rejects(b'"x":1798128000000,"y":3.9802', b'"x":1798128000000,"y":3.9602')

    def test_known_earlier_event(self):
        _, rows, prior, _ = v.read_points(self.source, "510300")
        self.assertEqual(prior["day"], "2026-01-19")
        self.assertIn("分红", prior["raw"])
        self.assertTrue(all(p[1]["unitMoney"] == "" for p in rows))

    def test_bad_digest(self):
        with self.assertRaises(ValueError):
            v.check_hash(self.source, "0" * 64)

    def test_wrong_manager_match(self):
        records = json.loads((sample.HERE / "candidates.json").read_bytes())
        rec = next(r for r in records if r["code"] == "588000" and r["day"] == "2026-12-23")
        rec["unit_nav"] = "0.9165"
        with self.assertRaises(ValueError):
            v.independent_checks(v.check_sources()[1], records)


if __name__ == "__main__":
    unittest.main(verbosity=2)
