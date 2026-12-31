"""All personal-book tests use newly created private directories under the project."""

import json
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from stock import portfolio as p

HEADER = "流水号,日期,类型,标的,名称,份额,金额,费用,净值\n"
BASE = Path(__file__).resolve().parents[1] / ".cache" / "accounts"
FUND = "OF.FUND.990001.A"
DEPOSIT = "A1,2024-01-02,入金,,,,10000,,"
BUY = "A2,2024-01-03,申购,OF.FUND.990001.A,测试A,1000,5000,5,"
MARK = "A3,2024-12-31,估值,OF.FUND.990001.A,测试A,,,,5.50"
SELL = "A4,2025-01-02,赎回,OF.FUND.990001.A,测试A,1000,5600,5,"


def batch(*rows):
    return HEADER + "\n".join(rows) + "\n"


class PortfolioTests(unittest.TestCase):
    def setUp(self):
        BASE.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(dir=BASE)
        self.base = Path(self.temporary.name) / "空 格"
        self.addCleanup(self.temporary.cleanup)

    def preview(self, *rows):
        return p.preview(batch(*rows), base=self.base)

    def commit(self, *rows):
        review = self.preview(*rows)
        self.assertTrue(review["ok"], review["errors"])
        return p.commit(batch(*rows), review["digest"], base=self.base)

    def test_readonly_demo_and_no_implied_personal_balance(self):
        demo = p.status(sample=True, base=self.base)
        self.assertEqual(demo["cash"], 2240)
        self.assertEqual(demo["assets"], 9890)
        self.assertEqual(demo["realized"], 247)
        self.assertEqual(demo["unrealized"], 643)
        self.assertEqual(demo["profit"], 890)
        self.assertEqual(demo["net_deposits"], 9000)
        self.assertEqual(demo["fees"], 10)
        self.assertEqual(demo["dividends"], 150)
        self.assertAlmostEqual(demo["xirr_pct"], 9.333363)
        self.assertEqual(len(demo["external_flows"]), 2)
        personal = p.status(base=self.base)
        self.assertIsNone(personal["assets"])
        self.assertIsNone(personal["cash"])
        self.assertFalse(personal["ledger"])
        self.assertFalse(self.base.exists())
        for text in (p.SAMPLE.read_bytes(), p.SAMPLE.read_text("utf-8-sig")):
            self.assertFalse(p.preview(text, base=self.base)["ok"])
            sample = p.preview(text, sample=True, base=self.base)
            self.assertTrue(sample["read_only"])
            self.assertEqual(sample["projected"], demo)
            with self.assertRaises(ValueError):
                p.commit(text, sample["digest"], base=self.base, sample=True)
        self.assertFalse(self.base.exists())

    def test_preview_does_not_write_and_import_survives_reopening(self):
        review = self.preview(DEPOSIT, BUY, MARK)
        self.assertTrue(review["ok"])
        self.assertEqual(review["added"], 3)
        self.assertEqual(review["projected"]["assets"], 10495)
        self.assertFalse(self.base.exists())
        with self.assertRaises(ValueError):
            p.commit(batch(DEPOSIT), None, base=self.base)
        saved = self.commit(DEPOSIT, BUY, MARK)
        self.assertTrue(saved["batch_id"])
        current = p.status(base=self.base)
        self.assertEqual(current["assets"], review["projected"]["assets"])
        self.assertEqual(current["ledger"], saved["ledger"])
        self.assertEqual(current["positions"][0]["avg_cost"], 5.005)
        self.assertEqual(current["profit"], 495)
        self.assertTrue(current["batches"][0]["can_undo"])
        json.dumps(current, allow_nan=False)

    def test_malformed_upload_keeps_valid_prior_history(self):
        self.commit(DEPOSIT, BUY)
        original = p.status(base=self.base)
        for row in [
            MARK.replace("5.50", "NaN"),
            MARK.replace("5.50", "1,000"),
            MARK.replace("5.50", "-1"),
            MARK.replace("5.50", "0"),
            MARK.replace("2024-12-31", "2025-02-29"),
            MARK.replace("A3", "=DDE"),
            MARK.replace("测试A", "<svg>"),
            MARK.replace("测试A", "其他名称"),
            MARK.replace(FUND, "000001"),
            MARK.replace("2024-12-31", "2099-01-01"),
            'x,2025-01-01,"oops',
            SELL.replace(",1000,", ",2000,"),
            SELL.replace(",5,", ",,"),
            BUY.replace("A2", "A5").replace("5000", "6000"),
            "A9,2024-01-01,入金,,,,1,,",
            "X,2024-01-04,出金,,,,8000,,",
        ]:
            with self.subTest(row=row):
                review = self.preview(row)
                self.assertFalse(review["ok"])
                self.assertEqual(review["errors"][0]["line"], 2)
                self.assertIsNone(review["digest"])
                self.assertIsNone(review["projected"])
                self.assertEqual(review["added"], 0)
                with self.assertRaises(ValueError):
                    p.commit(batch(row), "0" * 64, base=self.base)
                self.assertEqual(p.status(base=self.base), original)

    def test_malformed_headers_and_encoding(self):
        for text in ("", "流水号,日期\n", HEADER, "\ufeff" + HEADER, "1,2"):
            self.assertFalse(p.preview(text, base=self.base)["ok"])
        with self.assertRaises(ValueError):
            p.preview(bytes((0xFF, 0xFE)), base=self.base)
        with self.assertRaises(ValueError):
            p.preview("x" * (8 * 1024 * 1024 + 1), base=self.base)

    def test_missing_fee_cost_and_cash_are_explicit(self):
        for rows in [
            [BUY],
            [DEPOSIT, BUY.replace("5000", "")],
            [DEPOSIT, BUY.replace(",5,", ",,")],
            [DEPOSIT, BUY.replace(",5,", ",0.001,")],
            [DEPOSIT, SELL],
            [MARK],
            [DEPOSIT, BUY.replace("1000", "0")],
        ]:
            review = self.preview(*rows)
            self.assertFalse(review["ok"])
            self.assertTrue(review["errors"])
        self.assertTrue(self.preview(DEPOSIT, BUY.replace(",5,", ",0,"))["ok"])

    def test_stale_and_missing_quotes_are_never_carried_forward(self):
        state = self.commit(DEPOSIT, BUY)
        self.assertIsNone(state["assets"])
        self.assertEqual(state["cash"], 4995)
        self.assertEqual(state["missing"], [FUND])
        self.assertIsNone(state["xirr_pct"])
        valued = self.commit(MARK)
        self.assertEqual(valued["market"], 5500)
        older = p.status(base=self.base, asof="2024-02-01")
        self.assertEqual(older["count"], 2)
        self.assertFalse(older["batches"])
        self.assertIsNone(older["assets"])
        stale = p.status(base=self.base, asof="2025-01-01")
        self.assertIsNone(stale["assets"])
        self.assertIsNone(stale["positions"][0]["price"])
        self.assertEqual(stale["positions"][0]["price_date"], "2024-12-31")

    def test_duplicate_ids_normalized_and_conflicts_rejected(self):
        saved = self.commit(DEPOSIT, DEPOSIT, BUY)
        self.assertEqual(saved["added"], 2)
        self.assertEqual(saved["duplicates"], 1)
        r = self.commit(DEPOSIT.replace("10000", "10000.00"), BUY.replace("申购", "买入"))
        self.assertEqual(r["added"], 0)
        self.assertEqual(r["duplicates"], 2)
        self.assertIsNone(r["batch_id"])
        self.assertEqual(len(r["batches"]), 1)
        conflict = self.preview(BUY.replace("5000", "5001"))
        self.assertFalse(conflict["ok"])
        self.assertIn("流水号", conflict["errors"][0]["message"])

    def test_digest_blocks_changed_text_and_concurrent_edits(self):
        review = self.preview(DEPOSIT)
        with self.assertRaises(ValueError):
            p.commit(batch(DEPOSIT.replace("10000", "100000")), review["digest"], base=self.base)
        self.commit(DEPOSIT.replace("A1", "A0"))
        with self.assertRaises(ValueError):
            p.commit(batch(DEPOSIT), review["digest"], base=self.base)
        self.assertEqual(p.status(base=self.base)["cash"], 10000)

    def test_write_lock_avoids_duplicate_cash_on_parallel_retries(self):
        review = self.preview(DEPOSIT, BUY, MARK)

        def once(_):
            return p.commit(batch(DEPOSIT, BUY, MARK), review["digest"], base=self.base)

        with ThreadPoolExecutor(max_workers=5) as runner:
            calls = list(runner.map(once, range(10)))
        self.assertEqual(sum(call["added"] for call in calls), 3)
        self.assertEqual(len(p.status(base=self.base)["batches"]), 1)
        self.assertEqual(p.status(base=self.base)["cash"], 4995)

    def test_only_last_batch_can_be_undone_and_audit_rows_remain(self):
        one = self.commit(DEPOSIT, BUY)
        two = self.commit(MARK)
        with self.assertRaises(ValueError):
            p.undo(one["batch_id"], base=self.base)
        restored = p.undo(two["batch_id"], base=self.base)
        self.assertEqual(restored["ledger"], one["ledger"])
        self.assertIsNone(restored["market"])
        self.assertTrue(restored["batches"][0]["can_undo"])
        empty = p.undo(one["batch_id"], base=self.base)
        self.assertEqual(empty["count"], 0)
        self.assertFalse(empty["batches"])
        with self.assertRaises(ValueError):
            p.undo(one["batch_id"], base=self.base)
        conn = sqlite3.connect(self.base / p.FILENAME)
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM events").fetchone()[0], 3)
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM imports WHERE undone IS NOT NULL").fetchone()[0], 2
            )
        finally:
            conn.close()
        self.assertEqual(self.commit(DEPOSIT, BUY)["added"], 2)

    def test_multiple_buys_partial_exit_full_close_and_fees(self):
        r = self.commit(
            DEPOSIT,
            BUY,
            "A3,2024-01-04,申购,OF.FUND.990001.A,测试A,500,3000,2,",
            "A4,2024-02-01,赎回,OF.FUND.990001.A,测试A,200,1400,1,",
            "A5,2024-03-01,分红,OF.FUND.990001.A,测试A,,30,0,",
            "A6,2024-03-01,费用,,,,3,,",
            "A7,2024-04-01,赎回,OF.FUND.990001.A,测试A,1300,7020,1,",
        )
        self.assertEqual(r["fees"], 12)
        self.assertEqual(r["realized"], 438)
        self.assertEqual(r["profit"], 438)
        self.assertEqual(r["assets"], 10438)
        self.assertEqual(r["market"], 0)
        self.assertTrue(r["positions"][0]["closed"])
        self.assertEqual(r["positions"][0]["cost"], 0)
        self.assertEqual(len(r["external_flows"]), 1)

    def test_ids_preserve_class_market_and_distinct_instruments(self):
        rows = [DEPOSIT]
        for i, code in enumerate(
            [
                "OF.FUND.990001.A",
                "OF.FUND.990001.C",
                "CSV.OF.FUND.990001.A",
                "CSV.OTHER.ETF.DEMO01",
                "SH.ETF.510300",
                "SZ.ETF.159770",
            ]
        ):
            rows.append(f"T{i},2024-01-03,申购,{code},测试,10,10,0,")
        state = self.commit(*rows)
        self.assertEqual(len(state["positions"]), 6)
        self.assertEqual(len(state["missing"]), 6)
        self.assertIsNone(state["market"])

    def test_environment_data_root_respected(self):
        with patch.dict(os.environ, STOCK_DATA_DIR=str(self.base)):
            summary = p.preview(batch(DEPOSIT))
            p.commit(batch(DEPOSIT), summary["digest"])
            self.assertEqual(p.status()["cash"], 10000)
            self.assertTrue((self.base / "accounts" / p.FILENAME).is_file())
            self.assertIsNone(p.status(base=self.base)["cash"])

    def test_local_quote_preview_uses_exact_day_and_preserves_provenance(self):
        from stock import base, quotes

        with patch.dict(os.environ, STOCK_DATA_DIR=str(self.base / "quotes"), STOCK_OFFLINE="1"):
            base.initialize()
            self.commit(DEPOSIT, BUY)
            meta = quotes.metadata("OF", "FUND", "990001", "测试A", "fund", "nav", share="A")
            saved = quotes.save(meta, [quotes.row("2024-01-05", None, 5.68, None, None, None)])
            with patch.object(quotes, "refresh", side_effect=AssertionError("持仓不能自行联网")):
                missing = p.marks(asof="2024-01-04", base=self.base)
                self.assertFalse(missing["ok"])
                self.assertEqual(missing["missing"][0]["code"], FUND)
                review = p.marks(asof="2024-01-05", base=self.base)
                self.assertEqual(review["projected"]["assets"], 10675)
                self.assertEqual(review["sources"][0]["revision"], saved["revision"])
                self.assertIsNone(p.status(base=self.base)["assets"])
                marked = p.commit(review["text"], review["digest"], base=self.base)
                self.assertEqual(marked["assets"], 10675)
                self.assertEqual(marked["ledger"][-1]["source"]["code"], FUND)
                self.assertEqual(marked["ledger"][-1]["source"]["provider"], meta["provider"])
                self.assertEqual(p.marks(asof="2024-01-05", base=self.base)["existing"], [FUND])
                self.assertEqual(p.commit(review["text"], review["digest"], base=self.base)["added"], 0)
                restored = p.undo(marked["batch_id"], base=self.base)
                self.assertIsNone(restored["assets"])
                self.assertEqual(restored["cash"], marked["cash"])
                self.assertEqual(restored["positions"][0]["units"], marked["positions"][0]["units"])

    def test_quote_revision_between_preview_and_commit_is_blocked(self):
        from stock import base, quotes

        with patch.dict(os.environ, STOCK_DATA_DIR=str(self.base / "quotes"), STOCK_OFFLINE="1"):
            base.initialize()
            self.commit(DEPOSIT, BUY)
            meta = quotes.metadata("OF", "FUND", "990001", "测试A", "fund", "nav", share="A")
            quotes.save(meta, [quotes.row("2024-01-05", None, 5.68, None, None, None)])
            review = p.marks(asof="2024-01-05", base=self.base)
            quotes.save(meta, [quotes.row("2024-01-05", None, 5.67, None, None, None)])
            with self.assertRaisesRegex(ValueError, "本地价格或数据版本"):
                p.commit(review["text"], review["digest"], base=self.base)
            self.assertEqual(p.status(base=self.base)["count"], 2)
            with self.assertRaises(ValueError):
                p.marks(asof="2024-01-01", base=self.base)
            with self.assertRaises(ValueError):
                p.marks(asof="2099-01-01", base=self.base)
            with self.assertRaises(ValueError):
                p.marks(sample=True, base=self.base)

    def test_mark_rejects_adjusted_missing_class_and_unpublished_quotes(self):
        from stock import base, quotes

        with patch.dict(os.environ, STOCK_DATA_DIR=str(self.base / "quotes"), STOCK_OFFLINE="1"):
            base.initialize()
            self.commit(DEPOSIT, BUY, "R,2024-01-03,申购,SH.ETF.510300,测试B,100,400,1,")
            c = quotes.metadata("OF", "FUND", "990001", "测试C", "fund", "nav", share="C")
            quotes.save(c, [quotes.row("2024-02-01", None, 5.68, None, None, None)])
            e = quotes.metadata("SH", "ETF", "510300", "测试B", "tencent", "qfq")
            quotes.save(e, [quotes.row("2024-02-01", 3.5, 4, 4.1, 3.4, 100)])
            no_class = p.marks(asof="2024-02-01", base=self.base)
            self.assertFalse(no_class["ok"])
            self.assertEqual(len(no_class["missing"]), 2)
            self.assertIn("不复权", no_class["missing"][1]["message"])
            a = quotes.metadata("OF", "FUND", "990001", "测试A", "fund", "nav", share="A")
            quotes.save(
                a,
                [
                    quotes.row("2024-02-01", None, 5.68, None, None, None, known="2024-02-02"),
                    quotes.row("2024-02-02", None, 5.7, None, None, None),
                ],
            )
            before = p.marks(asof="2024-02-01", base=self.base)
            self.assertIn("尚未披露", before["missing"][0]["message"])
            correct = p.marks(asof="2024-02-02", base=self.base)
            self.assertTrue(correct["ok"])
            self.assertEqual(correct["added"], 1)
            self.assertIsNone(correct["projected"]["assets"])
            self.assertEqual(len(correct["missing"]), 1)

    def test_market_source_unit_values_are_not_adjusted_or_guessed(self):
        from stock import base, quotes

        with patch.dict(os.environ, STOCK_DATA_DIR=str(self.base / "quotes"), STOCK_OFFLINE="1"):
            base.initialize()
            self.commit(DEPOSIT, "R,2024-01-03,申购,SZ.ETF.159770,测试B,1000,900,1,")
            e = quotes.metadata("SZ", "ETF", "159770", "测试B", "tencent", "raw")
            quotes.save(
                e,
                [
                    quotes.row("2024-02-01", 0.75, 0.78, 0.8, 0.71, 123),
                    quotes.row("2024-02-02", 0.88, 0.89, 0.9, 0.84, 0),
                ],
            )
            valid = p.marks(asof="2024-02-01", base=self.base)
            self.assertTrue(valid["ok"])
            self.assertEqual(valid["projected"]["market"], 780)
            self.assertFalse(p.marks(asof="2024-02-02", base=self.base)["ok"])
            with self.assertRaises(ValueError):
                p.preview(valid["text"], base=self.base)


if __name__ == "__main__":
    unittest.main()
