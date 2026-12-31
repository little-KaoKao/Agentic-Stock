"""Independent calendar test using the three archived upstream responses only.

No imports from stock. Cash is an integer number of fen. A purchase is valued
with exact rational arithmetic. An unfilled order never consumes another
order's budget, even if several orders first become eligible on one day.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from bisect import bisect_left
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CST = timezone(timedelta(hours=8))
NAMES = ("周一", "周二", "周三", "周四", "周五")
KEYS = ("mon", "tue", "wed", "thu", "fri")


@dataclass(frozen=True)
class Case:
    symbol: str
    mode: str
    start: str
    end: str
    rate_bp: int  # 1 bp = 0.01%
    revision: int
    series_sha256: str
    source_sha256: str
    rows: int
    grant: int = 50_000  # fen
    weeks: int = 26


CASES = (
    Case(
        "SZ.ETF.159770.CASE",
        "adjusted",
        "2024-01-02",
        "2025-11-07",
        5,
        1,
        "59e7eeebc985346a2ae3a2554f52b4096165d1e976b2c74ca1987b1932897e3a",
        "9a00d479282c8caa8dda3690413821cd54c500d8f463e79693496d65d0554a2e",
        447,
    ),
    Case(
        "OF.FUND.460300.A",
        "nav",
        "2025-10-09",
        "2026-12-25",
        100,
        24,
        "3e7c5641eb8d261019ecb287c344774d6ce368fdd220029cf4812fd23daf63ce",
        "d5c0c30ef91c2cf8cd30f8f7f0508548dad7affa45baae75d36c2b37015394f9",
        298,
    ),
    Case(
        "SH.ETF.510300",
        "raw",
        "2025-10-09",
        "2026-12-25",
        5,
        3,
        "964f14d5c26af285a008a1c85b70fef422cebe2ce8485cfaf46573335710d667",
        "a111558a749a82eb281bd4b82677d8fc2e9d8459192e3a0ef6e57c36b203b6e9",
        298,
    ),
)


@dataclass(frozen=True)
class Price:
    day: date
    buy: Fraction  # fen
    close: Fraction  # fen
    tradable: bool


def read_source(case):
    if case.mode == "adjusted":
        path = ROOT / "个人文件背景/链接资料/专题/01-画线/练习行情.json"
    else:
        kind = "fund" if case.mode == "nav" else "tencent"
        path = ROOT / "data/sources" / kind / case.source_sha256
    raw = path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == case.source_sha256
    text = raw.decode("utf-8-sig")
    data = []
    if case.mode == "nav":
        start = re.search(r"\bvar\s+Data_netWorthTrend\s*=\s*", text).end()
        rows, _ = json.JSONDecoder(parse_float=Fraction).raw_decode(text, start)
        for r in rows:
            d = datetime.fromtimestamp(r["x"] // 1000, CST).date()
            if case.start <= str(d) <= case.end:
                assert not r.get("unitMoney")
                data.append(Price(d, 100 * r["y"], 100 * r["y"], True))
    else:
        obj = json.loads(text)
        if case.mode == "adjusted":
            assert obj["fields"] == ["日期", "开", "收", "高", "低", "量"]
            rows = obj["prices"]
        else:
            rows = obj["data"]["sh510300"]["day"]
        for stamp, op, close, _high, _low, volume in rows:
            if case.start <= stamp <= case.end:
                data.append(
                    Price(
                        date.fromisoformat(stamp),
                        100 * Fraction(op),
                        100 * Fraction(close),
                        Fraction(volume) > 0,
                    )
                )
    assert len(data) == case.rows
    assert all(a.day < b.day for a, b in zip(data, data[1:]))
    assert all(p.day.weekday() < 5 and p.buy > 0 and p.close > 0 for p in data)
    assert str(data[0].day) == case.start and str(data[-1].day) == case.end
    return data


def nearest(value):
    """Half-up for a non-negative rational number."""
    assert value >= 0
    return math.floor(value + Fraction(1, 2))


def yuan(fen):
    return nearest(fen) / 100


def purchase(case, cap, price):
    r = Fraction(case.rate_bp, 10_000)
    if case.mode == "raw":
        # These archived prices and small grants make exhaustive enumeration
        # cheap. Check affordability only after rounding each debit to fen.
        shares = net = fee = 0
        while True:
            cost = nearest(price * (shares + 100))
            charge = nearest(cost * r)
            if cost + charge > cap:
                break
            shares, net, fee = shares + 100, cost, charge
    else:
        net = nearest(cap / (1 + r))
        shares = Fraction(net, price)
        if case.mode == "nav":
            shares = Fraction(nearest(shares * 100), 100)
        fee = cap - net
    return shares, net, fee


def annualized(mondays, end, final, grant):
    """Equal weekly inflows only. Solve directly for the annual growth factor."""
    low, high = 0.0, 100.0
    durations = [(end - stamp).days / 365 for stamp in mondays]
    for _ in range(90):
        mid = (high + low) / 2
        future_value = grant * math.fsum(mid**t for t in durations)
        if future_value > final:
            high = mid
        else:
            low = mid
    return round((low - 1) * 100, 6)


def plan(case, bars, mondays, end, offset, detail):
    book = {row.day: row for row in bars}
    tradable = [row.day for row in bars if row.tradable]
    releases = {}
    costs, units = {}, {}
    paid = total_fee = payouts = delays = pending = failed = unscheduled = 0
    executed = []
    # For each weekly grant, find the first usable price by lower_bound.
    # Residual cash is reusable only AFTER the actual fill day.
    for monday in mondays:
        target = monday + timedelta(days=offset)
        if target > end:
            unscheduled += 1
            continue
        cap = case.grant + sum(releases.pop(d) for d in list(releases) if d < target)
        j = bisect_left(tradable, target)
        if j == len(tradable):
            pending += 1
            continue
        d = tradable[j]
        qty, net, fee = purchase(case, cap, book[d].buy)
        assert net + fee <= cap
        releases[d] = releases.get(d, 0) + cap - net - fee
        costs[d] = costs.get(d, 0) + net + fee
        units[d] = units.get(d, 0) + qty
        paid += net + fee
        total_fee += fee
        payouts += bool(qty)
        failed += not qty
        delays += bool(qty) and d > target
        if detail:
            executed.append(
                {
                    "scheduled": str(target),
                    "attempted": str(d),
                    "filled": bool(qty),
                    "budget": yuan(cap),
                    "net": yuan(net),
                    "fee": yuan(fee),
                    "price": float(book[d].buy / 100),
                    "units": round(float(qty), 12),
                }
            )
    cash = case.grant * len(mondays) - paid
    total_units = sum(units.values(), Fraction(0))
    market = total_units * bars[-1].close
    final = nearest(market + cash)
    assert cash >= 0
    assert pending + failed + unscheduled + payouts == len(mondays)
    result = {
        "name": NAMES[offset],
        "assets": yuan(final),
        "market": yuan(market),
        "cash": yuan(cash),
        "fees": yuan(total_fee),
        "trades": payouts,
        "delayed_fills": delays,
        "failed": failed,
        "pending": pending,
        "not_due": unscheduled,
    }
    if detail:
        # Revalue units and expenses as of each observed close. Funds are
        # available each calendar Monday, even without a tradable bar.
        qty, spent, prev_count, last = Fraction(0), 0, 0, 0
        nav = peak = 1.0
        deepest = exposure = 0.0
        series = []
        for row in bars:
            qty += units.get(row.day, 0)
            spent += costs.get(row.day, 0)
            count = 1 + (row.day - mondays[0]).days // 7
            balance = count * case.grant - spent
            assert balance >= 0
            value = qty * row.close + balance
            nav *= float(Fraction(value, last + (count - prev_count) * case.grant))
            peak = max(peak, nav)
            deepest = max(deepest, 1 - nav / peak)
            exposure += float(qty * row.close / value)
            series.append({"date": str(row.day), "assets": yuan(value), "cash": yuan(balance)})
            prev_count, last = count, value
        assert nearest(last) == final and prev_count == len(mondays)
        result.update(
            units=round(float(total_units), 12),
            max_drawdown_pct=round(100 * deepest, 6),
            avg_exposure_pct=round(100 * exposure / len(bars), 6),
            twr_pct=round(100 * (nav - 1), 6),
            return_pct=round(100 * (float(last / (case.grant * len(mondays))) - 1), 6),
            xirr_pct=annualized(mondays, end, final, case.grant),
            orders=executed,
            series=series,
        )
    return result


def window(case, prices, start, end, *, detail=False):
    assert start.weekday() == 0
    available = [r for r in prices if start <= r.day <= end]
    if not available or (end - available[-1].day).days > end.weekday():
        return None
    mondays = [start + timedelta(weeks=n) for n in range(1 + (end - start).days // 7)]
    accounts = [plan(case, available, mondays, end, dow, detail) for dow in range(5)]
    amounts = [x["assets"] for x in accounts]
    highest = [NAMES[i] for i, x in enumerate(amounts) if x == max(amounts)]
    return {
        "start": str(start),
        "end": str(end),
        "valuation_date": str(available[-1].day),
        "deposits": len(mondays),
        "invested": yuan(len(mondays) * case.grant),
        "leaders": highest,
        "assets": amounts,
        **({"accounts": accounts} if detail else {}),
    }


def recompute(case):
    prices = read_source(case)
    first = prices[0].day + timedelta(days=(-prices[0].day.weekday()) % 7)
    final = prices[-1].day
    full = window(case, prices, first, final, detail=True)
    rolling, excluded = [], []
    monday = first
    while (friday := monday + timedelta(weeks=case.weeks - 1, days=4)) <= final:
        w = window(case, prices, monday, friday)
        if w is None:
            excluded.append(str(friday))
        else:
            assert w["deposits"] == case.weeks
            rolling.append(w)
        monday += timedelta(weeks=4)
    annual = []
    for year in range(first.year, final.year + 1):
        begin = max(first, date(year, 1, 1))
        begin += timedelta(days=(-begin.weekday()) % 7)
        last = max((p.day for p in prices if p.day >= begin and p.day.year == year), default=None)
        if last is not None:
            annual.append(window(case, prices, begin, last))
    return {
        **vars(case),
        "weekly_yuan": case.grant / 100,
        "annual": annual,
        "full": full,
        "rolling": rolling,
        "omitted_fridays": excluded,
        "single_leads": [sum(w["leaders"] == [name] for w in rolling) for name in NAMES],
        "shared_leads": [
            sum(name in w["leaders"] and len(w["leaders"]) > 1 for w in rolling) for name in NAMES
        ],
    }


def save(name, obj):
    (HERE / name).write_text(
        json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )


def main():
    results = [recompute(case) for case in CASES]
    for r in results:
        for account in r["full"]["accounts"]:
            account.pop("orders")
            account.pop("series")
        print(
            r["symbol"],
            r["full"]["deposits"],
            r["full"]["assets"],
            len(r["rolling"]),
            r["single_leads"],
            r["shared_leads"],
        )
    save("independent.json", results)


if __name__ == "__main__":
    main()
