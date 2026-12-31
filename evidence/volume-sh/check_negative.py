"""Exercise the parser against modified copies in memory. No network or database writes."""

import gzip
import json
import unittest

import verify as v

DAY = "2026-12-25"
CODE = "510300"
NAME = f"d-{CODE}-{DAY}.json"


class TurnoverEvidence(unittest.TestCase):
    def setUp(self):
        self.body = json.loads(gzip.decompress((v.SOURCES / (NAME + ".gz")).read_bytes()))
        self.meta = json.loads((v.SOURCES / (NAME + ".json")).read_bytes())
        self.row = self.body["result"][0]

    def parse(self, invalid_sha=False):
        data = json.dumps(self.body).encode()
        self.meta.update(bytes=len(data), sha256="0" * 64 if invalid_sha else v.digest(data))
        return v.item(CODE, DAY, self.meta, data)

    def set_metric(self, kind, value):
        for k in ("LOW_", "HIGH_", "TRADE_"):
            self.row[k + kind] = value

    def test_scaling(self):
        row = self.parse()
        self.assertEqual((row["volume"], row["amount"]), (937184300, 3746465800))
        self.assertEqual((row["volume_unit"], row["amount_unit"]), ("万份", "万元"))

    def test_no_amount_stays_missing(self):
        self.set_metric("AMT", "-")
        self.assertIsNone(self.parse()["amount"])

    def test_malformed(self):
        for bad in ("-13", "3.456", "151e7", "NaN", " 1000", "12,345", 0.1):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.set_metric("VOL", bad)
                self.parse()

    def test_empty_volume_is_not_zero(self):
        for bad in (None, "-", "", "0.00"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.set_metric("VOL", bad)
                self.parse()

    def test_stale_day(self):
        self.row.update(TX_DATE="20261224")
        with self.assertRaises(ValueError):
            self.parse()

    def test_duplicate(self):
        self.body["result"].append(self.row)
        with self.assertRaises(ValueError):
            self.parse()

    def test_monthly(self):
        self.row.update(DATE_TYPE="M")
        with self.assertRaises(ValueError):
            self.parse()

    def test_wrong_product(self):
        self.row.update(SEC_CODE="510500")
        with self.assertRaises(ValueError):
            self.parse()

    def test_inconsistent_max(self):
        self.row.update(HIGH_VOL="123456.78")
        with self.assertRaises(ValueError):
            self.parse()

    def test_wrong_endpoint(self):
        self.meta.update(url=v.REF + CODE)
        with self.assertRaises(ValueError):
            self.parse()

    def test_bad_digest(self):
        with self.assertRaises(ValueError):
            self.parse(invalid_sha=True)

    def test_future_of_capture(self):
        self.meta.update(fetched="2026-12-24T11:15:00+08:00")
        with self.assertRaises(ValueError):
            self.parse()

    def test_exchange_error(self):
        self.body.update(actionErrors=["unavailable"])
        with self.assertRaises(ValueError):
            self.parse()


if __name__ == "__main__":
    unittest.main(verbosity=2)
