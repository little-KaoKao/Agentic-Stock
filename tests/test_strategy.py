"""Financial invariants for the shared research engine. All fixtures are offline."""

import copy
import json
import math
import random
import unittest
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from stock.ledger.common import xirr
from stock.strategy import budget_check, compare


def bars(values, *, first="2025-01-01", net=False):
    start = date.fromisoformat(first)
    return [
        {"date": (start + timedelta(days=i)).isoformat(), "close": v, "open": None if net else v}
        for i, v in enumerate(values)
    ]


def study(values, **opts):
    p = {"fee": 0, "threshold": 10, "reserve": 30, "window": 2}
    p.update(opts)
    return compare(bars(values), **p)


def row_list(result, account="timing", kind="drop"):
    return [row for row in result[account]["ledger"] if row["kind"] == kind]


class StrategyTests(unittest.TestCase):
    def test_exact_budget_check(self):
        a, b = budget_check().values()
        self.assertEqual((a["market"], a["cash"], b["market"], b["cash"]), (2100, 0, 2000, 100))
        self.assertEqual(a["assets"], b["assets"])
        self.assertEqual(b["ledger"][-1]["amount"], 900)
        self.assertEqual(a["twr_pct"], 10)
        self.assertEqual(a["return_pct"], 5)

    def test_prior_window_and_next_open_only(self):
        data = bars([100, 96, 90, 80])
        data[-1]["open"] = 84
        r = compare(data, fee=0, threshold=10, window=2)
        self.assertEqual(len(r["signals"]), 1)
        (order,) = row_list(r)
        self.assertEqual(order["signal_date"], "2025-01-03")
        self.assertEqual(order["date"], "2025-01-04")
        self.assertEqual(order["price"], 84)
        self.assertAlmostEqual(order["quantity"], 300 / 84)
        self.assertEqual(r["signals"][0]["drawdown_pct"], 10)

    def test_last_bar_never_fills(self):
        r = study([100, 95, 90])
        (order,) = row_list(r)
        self.assertEqual(order["status"], "待成交")
        self.assertIsNone(order["price"])
        self.assertIsNone(order["execution_date"])
        self.assertEqual(r["timing"]["pending"], [order])
        self.assertEqual((r["timing"]["cash"], r["timing"]["trades"]), (300, 1))

    def test_signal_cannot_spend_next_deposit(self):
        data = bars([100, 99, 80, 75], first="2025-01-29")
        r = compare(data, window=2, fee=0)
        (fill,) = row_list(r)
        self.assertEqual(fill["planned"], 300)
        self.assertEqual(fill["date"], "2025-02-01")
        self.assertEqual(r["timing"]["cash"], 300)
        for key in ("fixed", "timing"):
            self.assertEqual([v["amount"] for v in row_list(r, key, "deposit")], [1000, 1000])

    def test_falling_market_and_rearm(self):
        r = study([100, 100, 85, 70, 59, 45, 34, 28])
        self.assertEqual(len(row_list(r)), 1)
        r = study([100, 100, 85, 70, 81, 88, 75, 70])
        first, second = row_list(r)
        self.assertEqual(first["status"], "已成交")
        self.assertEqual(second["status"], "未成交")
        self.assertEqual(second["planned"], 0)
        self.assertEqual(r["timing"]["cash"], 0)

    def test_drawdown_strips_external_flows_and_tracks_recovery(self):
        data = bars([100, 50, 50, 100], first="2025-01-30")
        r = compare(data, fee=0)
        self.assertEqual([v["fixed_nav"] for v in r["curve"]], [1, 0.5, 0.5, 1])
        self.assertEqual(r["fixed"]["max_drawdown_pct"], 50)
        self.assertEqual(r["fixed"]["drawdown_trough"], "2025-01-31")
        self.assertEqual(r["fixed"]["recovery_date"], "2025-02-02")

    def test_remains_cash_if_no_trigger(self):
        r = study([10, 11, 12], reserve=100)
        self.assertEqual(r["timing"]["assets"], 1000)
        self.assertEqual(r["timing"]["cash"], 1000)
        self.assertEqual(r["timing"]["trades"], 0)
        self.assertEqual(r["delta"], -200)
        self.assertTrue(r["worst_gap"]["lagged"])

    def test_fee_reduces_purchasing_power(self):
        r = study([10, 10], fee=1)
        (order,) = row_list(r, "fixed", "monthly")
        self.assertEqual((order["amount"], order["fee"]), (990.10, 9.90))
        self.assertEqual(r["fixed"]["fees"], 9.90)
        self.assertEqual(r["fixed"]["max_drawdown_pct"], 0.99)
        self.assertEqual(r["fixed"]["profit"], -9.90)

    def test_fixed_monthly_carry_and_zero_reserve_match(self):
        r = compare(bars([6, 6, 6], first="2025-01-30"), mode="raw", fee=0, reserve=0)
        self.assertEqual(r["params"]["lot"], 100)
        self.assertEqual(r["fixed"]["units"], 300)
        self.assertEqual(r["fixed"]["cash"], 200)
        self.assertEqual(r["delta"], 0)
        self.assertEqual([v["quantity"] for v in row_list(r, "fixed", "monthly")], [100, 200])

    def test_unaffordable_lot_held_in_cash(self):
        r = study([21, 22], mode="raw")
        self.assertEqual(r["fixed"]["assets"], 1000)
        self.assertEqual(r["fixed"]["trades"], 0)
        self.assertEqual(r["fixed"]["ledger"][-1]["status"], "未成交")
        self.assertEqual(r["fixed"]["units"], 0)

    def test_closed_or_zero_volume_defers_orders(self):
        data = bars([10, 10, 8, 7, 6])
        data[0]["volume"] = 0
        data[3]["can_buy"] = False
        r = compare(data, fee=0, window=2)
        self.assertEqual(row_list(r, "fixed", "monthly")[0]["date"], "2025-01-02")
        self.assertEqual(row_list(r)[0]["date"], "2025-01-05")

    def test_nav_uses_announcement_not_valuation_day(self):
        data = bars([10, 10, 8, 7, 6, 4], net=True)
        for i, row in enumerate(data):
            row["available_date"] = f"2025-01-{i + 2:02d}"
        data[4]["can_buy"] = False
        r = compare(data, fee=0, window=2)
        self.assertEqual(r["params"]["mode"], "nav")
        (order,) = row_list(r)
        self.assertEqual(
            (order["observation_date"], order["signal_date"], order["execution_date"]),
            ("2025-01-03", "2025-01-04", "2025-01-06"),
        )
        self.assertEqual(order["price"], 4)
        self.assertEqual(order["quantity"], 75)
        before = compare(data, end="2025-01-03", window=2, fee=0)
        self.assertEqual(before["end"], "2025-01-02")
        self.assertFalse(before["signals"])

    def test_unconfirmed_price_hidden_and_early_errors(self):
        data = bars([1, 2, 3], net=True)
        data[-1]["available_date"] = "2025-01-06"
        r = compare(data, end="2025-01-03")
        data[-1]["close"] = float("nan")
        self.assertEqual(compare(data, end="2025-01-03"), r)
        data[-1]["available_date"] = "2025-01-01"
        with self.assertRaises(ValueError):
            compare(data)

    def test_post_cutoff_changes_do_not_affect_any_output(self):
        data = bars([100, 95, 90, 80, 70, 60])
        prior = compare(data, end="2025-01-03", window=2)
        data[3].update(open=0, close=math.nan, can_buy=42)
        data[4].update(open=1e12, close=0.01)
        data[5].update(close=None)
        self.assertEqual(compare(data, end="2025-01-03", window=2), prior)

    def test_input_validation(self):
        for opts in (
            {"budget": True},
            {"budget": 0},
            {"budget": 3.1415},
            {"window": 0},
            {"window": "1.5"},
            {"threshold": -2},
            {"reserve": 101},
            {"fee": "NaN"},
            {"fee": -1},
            {"fee": 0.0000001},
            {"mode": "fake"},
            {"lot": 0},
            {"start": "2025-02-29"},
            {"start": "2025-01-02", "end": "2025-01-01"},
        ):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                compare(bars([1, 2, 3]), **opts)
        for data in (
            [],
            bars([float("inf")]),
            bars([0]),
            bars([1, 2])[::-1],
            bars([1]) * 2,
            bars([1]) + bars([1, 2], net=True)[1:],
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                compare(data)
        with self.assertRaises(ValueError):
            compare(bars([1, 2]), mode="nav")

    def test_cash_conservation_randomized_and_idempotent(self):
        for seed in range(8):
            rng = random.Random(seed)
            values = [round(rng.uniform(0.42, 15), 3) for _ in range(170)]
            mode = ["adjusted", "raw", "nav"][seed % 3]
            data = bars(values, net=mode == "nav")
            for row in data:
                row["can_buy"] = rng.random() > 0.15
            saved = copy.deepcopy(data)
            params = {
                "budget": 367.23,
                "fee": 0.13,
                "mode": mode,
                "window": 6,
                "threshold": 16.5,
                "reserve": 26,
            }
            r = compare(data, **params)
            self.assertEqual(r, compare(data, **params))
            self.assertEqual(data, saved)
            json.dumps(r, allow_nan=False)
            for key in ("fixed", "timing"):
                account = r[key]
                cash = Decimal(0)
                for row in account["ledger"]:
                    if row["kind"] == "deposit":
                        cash += Decimal(str(row["amount"]))
                    elif row["status"] == "已成交":
                        cash -= Decimal(str(row["amount"])) + Decimal(str(row["fee"]))
                    self.assertGreaterEqual(cash, 0)
                    self.assertEqual(float(cash), row["cash"])
                self.assertEqual(float(cash), account["cash"])
                self.assertAlmostEqual(account["market"] + account["cash"], account["assets"])

    def test_real_sample_uses_correct_close_and_is_reproducible(self):
        path = Path(__file__).resolve().parents[1] / "个人文件背景/链接资料/专题/01-画线/练习行情.json"
        if not path.is_file():
            self.skipTest("可独立迁移的测试目录未附原始练习行情")
        data = [
            dict(zip(["date", "open", "close", "high", "low", "volume"], row))
            for row in json.loads(path.read_text("utf-8-sig"))["prices"]
        ]
        result = compare(data)
        self.assertEqual((result["days"], result["invested"]), (447, 23000))
        # Independent reconstruction of monthly share purchases.
        first = {}
        for row in data:
            first.setdefault(row["date"][:7], float(row["open"]))
        assets = sum(999.50 / p for p in first.values()) * float(data[-1]["close"])
        self.assertAlmostEqual(result["fixed"]["assets"], round(assets, 2))
        self.assertEqual(result["delta"], -120.22)
        self.assertEqual(result["timing"]["assets"], 29716.67)
        self.assertLess(result["timing"]["max_drawdown_pct"], result["fixed"]["max_drawdown_pct"])
        self.assertNotEqual(compare(data, threshold=12)["delta"], result["delta"])


class DatedCashflowTests(unittest.TestCase):
    def test_one_year_gain_and_loss(self):
        for proceeds, pct in [(110, 10), (50, -50), (100, 0)]:
            self.assertEqual(xirr([("2023-01-01", -100), ("2024-01-01", proceeds)]), (pct, None))

    def test_microsoft_example(self):
        result, issue = xirr(
            [
                ("2008-01-01", -10000),
                ("2008-03-01", 2750),
                ("2008-10-30", 4250),
                ("2009-02-15", 3250),
                ("2009-04-01", 2750),
            ]
        )
        self.assertIsNone(issue)
        self.assertAlmostEqual(result, 37.3362535, places=5)

    def test_no_root_multiple_roots_and_netting(self):
        for flows in (
            [],
            [("2020-01-01", -1)],
            [("2020-01-01", -1), ("2020-01-02", -1)],
            [("2021-01-01", -100), ("2022-01-01", 230), ("2023-01-01", -132)],
        ):
            result, note = xirr(flows)
            self.assertIsNone(result)
            self.assertTrue(note)
        self.assertEqual(
            xirr([("2023-01-01", -50), ("2024-01-01", 105), ("2024-01-01", -50)]), (10, None)
        )


if __name__ == "__main__":
    unittest.main()
