"""Cash calendar, cutoffs and independent purchase bookkeeping."""

from datetime import date, timedelta
from random import Random

import pytest

from stock.ledger.common import D, money
from stock.ledger.model import fill
from stock.weekdays import compare


def daily(days=365, *, start="2025-01-06", price=1):
    first = date.fromisoformat(start)
    return [
        {"date": dt.isoformat(), "close": price}
        for i in range(days)
        if (dt := first + timedelta(days=i)).weekday() < 5
    ]


def test_scheduled_and_holiday_roll_distinct():
    rows = daily(18)
    rows = [r for r in rows if not "2025-01-09" <= r["date"] < "2025-01-20"]
    r = compare(rows, fee=0)
    assert r["start"] == "2025-01-06" and r["end"] == "2025-01-23"
    assert (
        r["weeks"] == 3
        and r["assets"] == [1500.0] * 5
        and r["highest"] == ["周一", "周二", "周三", "周四", "周五"]
    )
    for plan in r["accounts"]:
        deposits = [x for x in plan["ledger"] if x["kind"] == "deposit"]
        assert [x["date"] for x in deposits] == ["2025-01-06", "2025-01-13", "2025-01-20"]
        assert plan["gap"] == 0 and plan["max_drawdown_pct"] == 0 and plan["rank"] == 1
        assert all(t["planned"] == 500 for t in plan["ledger"])
    thu = r["accounts"][3]
    assert thu["delayed"] == 2
    due = [x for x in thu["ledger"] if x["execution_date"] == "2025-01-20" and x["kind"] == "weekly"]
    assert [q["signal_date"] for q in due] == ["2025-01-09", "2025-01-16"]
    assert r["accounts"][4]["cash"] == 500 and r["accounts"][4]["unscheduled"] == 1


def test_no_available_purchase_date_does_not_advance():
    r = compare([{**q, "can_buy": False} for q in daily(10)])
    for i, p in enumerate(r["accounts"]):
        assert p["assets"] == p["cash"] == 1000 and p["trades"] == 0
        assert len(p["pending"]) == (2 if i < 3 else 1)
        assert p["unscheduled"] == int(i > 2)
        assert not any(x["execution_date"] for x in p["pending"])


def test_close_weekend_nav_not_tradeable():
    rows = daily(4) + [{"date": "2025-01-11", "can_buy": False, "close": 1.1}]
    r = compare(rows, fee=0)
    assert r["end"] == "2025-01-11" and r["assets"] == [550.0] * 4 + [500.0]
    assert (
        r["curve"][-1]["date"] == r["end"]
        and r["accounts"][-1]["pending"][0]["signal_date"] == "2025-01-10"
    )
    with pytest.raises(ValueError, match="周末"):
        compare([*rows[:-1], {**rows[-1], "can_buy": True}])


def test_delayed_nav_and_invisible_future_are_ignored():
    rows = daily(12)
    rows[-1].update(close=1111, available_date="2025-01-20")
    assert compare(rows, end="2025-01-17") == compare(rows[:-1], end="2025-01-17")
    assert compare(rows, end="2025-01-17")["end"] == "2025-01-16"
    later = {"date": "2025-01-21", "close": -1, "distribution_event": True}
    assert compare([*rows, later], end="2025-01-17") == compare(rows, end="2025-01-17")
    with pytest.raises(ValueError, match="分红"):
        compare([*rows, later])


def test_reset_in_middle_of_a_week_and_split_year():
    r = compare(daily(47, start="2024-12-18"), budget=300, weeks=4)
    assert r["start"] == "2024-12-23"
    assert [w["start"] for w in r["annual"]] == ["2024-12-23", "2025-01-06"]
    assert r["annual"][0]["end"] == "2024-12-31"
    assert r["rolling"]["count"] == 1 and r["rolling"]["shared_top"] == 1
    assert r["rolling"]["sole_top"] == 0 and r["rolling"]["median_gap"] == 0
    assert r["rolling"]["rows"][0]["invested"] == 1200


def test_rolling_cutoff_when_last_market_closed():
    bars = daily(63)
    r = compare([b for b in bars if b["date"] != "2025-01-31"], weeks=4)
    q = r["rolling"]["rows"][0]
    assert (q["start"], q["end"], q["valued"]) == ("2025-01-06", "2025-01-31", "2025-01-30")
    barset = [b for b in bars if not "2025-01-27" <= b["date"] <= "2025-01-31"]
    r = compare(barset, weeks=4)
    assert r["rolling"]["count"] == 1 and r["rolling"]["skipped"][0]["end"] == "2025-01-31"


@pytest.mark.parametrize(
    "kw",
    [
        {"budget": "1.001"},
        {"budget": 0},
        {"weeks": 2},
        {"weeks": 105},
        {"weeks": True},
        {"fee": -1},
        {"lot": 1.2},
        {"fee": "nan"},
    ],
)
def test_parameters(kw):
    with pytest.raises(ValueError):
        compare(daily(), **kw)


def test_short_period_before_first_deposit():
    with pytest.raises(ValueError, match="周一"):
        compare(daily(3, start="2025-01-08"))
    r = compare(daily(1), fee=0)
    assert r["accounts"][0]["xirr_pct"] is None
    assert r["accounts"][1]["unscheduled"] == 1 and r["rolling"]["count"] == 0


def test_one_lot_fits_to_the_cent():
    assert fill(D("465.03"), D("4.648"), D("0.0005"), "raw", 100) == (D(100), D("464.80"), D("0.23"))
    assert fill(D("465.02"), D("4.648"), D("0.0005"), "raw", 100) == (0, 0, 0)


def test_maximum_lots_vs_full_enumeration():
    gen = Random(44)
    for _ in range(500):
        price = D(gen.randint(10, 13000)) / 1000
        size = gen.choice([1, 10, 100, 1000])
        rate = D(gen.randint(0, 9000)) / 10000
        n = gen.randint(1, 25)
        net = money(n * size * price)
        cap = net + money(net * rate) + D(gen.choice([-1, 0, 1])) / 100
        expected = []
        for many in range(1, 50):
            net = money(many * size * price)
            expense = money(net * rate)
            if net + expense <= cap:
                expected.append((D(many * size), net, expense))
        assert fill(cap, price, rate, "raw", size) == (expected[-1] if expected else (0, 0, 0))


def test_locked_orders_do_not_use_next_deposit():
    bars = [{**r, "open": 2, "close": 2, "can_buy": r["date"] != "2025-01-10"} for r in daily(16)]
    r = compare(bars, budget=120, fee=0, mode="raw", lot=100)
    fri = r["accounts"][4]
    orders = [x for x in fri["ledger"] if x["kind"] == "weekly"]
    assert orders[0]["planned"] == 120 and orders[0]["status"] == "未成交"
    assert orders[1]["planned"] == 240 and orders[1]["quantity"] == 100
    assert fri["assets"] == 360 and fri["cash"] == 160
