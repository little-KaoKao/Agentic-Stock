"""Fund and index research calculations, using synthetic records in a disposable database."""

from __future__ import annotations

import json
import tempfile
from decimal import Decimal
from pathlib import Path

import pytest

from stock import base, dividend, feeder, quotes, reports, research
from stock.etf.calendar import trading_days

D = Decimal


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    cache = base.ROOT / ".cache" / "tests"
    cache.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=cache) as folder:
        monkeypatch.setenv("STOCK_DATA_DIR", folder)
        monkeypatch.setenv("STOCK_OFFLINE", "1")
        research.prepare()
        yield Path(folder)


def _nav(day, value, **attrs):
    return quotes.row(day, None, value, None, None, None, **attrs)


def _fund(key, bars):
    market, kind, code, share = feeder.CLASSES[key].split(".")
    meta = quotes.metadata(market, kind, code, "试算 " + key, "fund", "nav", share=share)
    return quotes.save(meta, bars)["revision"]


@pytest.mark.parametrize(
    "amount,pct",
    [
        ("999999.99", "1.20"),
        ("1000000", "0.9"),
        ("1999999.99", "0.90"),
        ("2000000", "0.60"),
        ("4999999.99", "0.60"),
        ("5000000", None),
        ("8000000", None),
    ],
)
def test_purchase_fee_tiers(amount, pct):
    value = D(amount)
    fee, base_pct, rate = feeder.front(value, D("10"))
    if pct is None:
        assert fee == D("1000") and base_pct is rate is None
    else:
        assert base_pct == D(pct) and rate == D(pct) / 10
        assert fee == value - (value / (1 + D(pct) / 1000)).quantize(D(".01"), rounding="ROUND_HALF_UP")


@pytest.mark.parametrize(
    "days,pct", [(0, "1.50"), (6, "1.50"), (7, "0.50"), (29, "0.50"), (30, "0"), (180, "0")]
)
def test_redemption_at_exact_boundary(days, pct):
    assert feeder.redemption(days) == D(pct)


def test_exact_cash_rounding_no_extra_service_fee_and_pinned_versions():
    # The A-class purchase amount is divided by 1.009 before quantity rounding.
    first, last = "2026-06-01", "2026-07-02"
    versions = [_fund(k, [_nav(first, "1.23"), _nav(last, "1.21")]) for k in feeder.CLASSES]
    r = feeder.compare(first, last, "1000000", 100)
    assert r["revisions"] == versions
    assert r["holding_days"] == 31
    a, c = r["results"]["A"], r["results"]["C"]
    assert a["front_fee"] == 8919.72 and a["shares"] == 805756.33
    assert c["front_fee"] == 0 and c["shares"] == 813008.13
    assert c["redemption_fee"] == a["redemption_fee"] == 0
    assert c["cash"] == 983739.84 and a["cash"] == 974965.16
    assert r["delta"] == -8774.68
    assert feeder.compare(first, last, 1000000, 0)["delta"] == 0
    _fund("A", [_nav(last, "1.99")])
    assert feeder.compare(first, last, 1000000, 100)["delta"] > 0
    assert feeder.compare(first, last, 1000000, 100, versions) == r
    with pytest.raises(ValueError):
        feeder.compare(first, last, 1000000, 100, versions[::-1])
    exported = reports.export("feeder", r)
    raw = json.loads(reports.find(exported["id"], "data.json").read_text(encoding="utf8"))
    assert raw["result"] == r and "--revisions" in raw["reproduce"]


def test_joint_calendar_suspension_publication_and_terminal_fee():
    for k in feeder.CLASSES:
        _fund(
            k,
            [
                _nav("2026-05-29", "1.20", can_buy=k == "A"),
                _nav("2026-05-30", "0.01"),
                _nav("2026-06-01", "1.00"),
                _nav("2026-06-02", "1.10"),
                _nav("2026-06-03", "1.30", known="2026-06-04" if k == "C" else None),
            ],
        )
    r = feeder.compare("2026-05-29", "2026-06-03", 1000, 0)
    assert (r["start"], r["end"], r["holding_days"]) == ("2026-06-01", "2026-06-02", 1)
    assert len(r["curve"]) == 2 and r["curve"][-1]["A"] == 1100
    assert r["results"]["C"]["redemption_fee"] == 16.50 and r["results"]["C"]["cash"] == 1083.5
    assert feeder.compare("2026-05-29", "2026-06-04")["end"] == "2026-06-03"
    with pytest.raises(ValueError, match="两个"):
        feeder.compare("2026-06-02", "2026-06-03")
    _fund("A", [dict(_nav("2026-06-02", 1.10), distribution_event=True)])
    with pytest.raises(ValueError, match="分红"):
        feeder.compare("2026-05-29", "2026-06-04")


@pytest.mark.parametrize(
    "args",
    [
        {"start": "2026-05-28"},
        {"start": "2026-07-02", "end": "2026-07-02"},
        {"amount": "0"},
        {"amount": "1.311"},
        {"discount": 101},
        {"discount": -1},
        {"discount": "NaN"},
        {"revisions": [1, True]},
    ],
)
def test_unverified_terms_bad_inputs_rejected(args):
    with pytest.raises(ValueError):
        feeder.compare(**args)


def _indices(gap=False):
    dates = trading_days("2026-04-30", "2026-06-02")
    for i, (k, (tr, name, _)) in enumerate(dividend.PAIRS.items()):
        bars = [
            _nav(
                d,
                100
                if j == 0
                else [80, 88, 82, 75][i]
                if j == 1
                else [90, 95, 90, 89][i]
                if j < len(dates) - 2
                else 100,
            )
            for j, d in enumerate(dates)
            if not (gap and i == 3 and j == 4)
        ]
        m = quotes.metadata("CSI", "TRI", tr, name, "csi", "tri")
        quotes.save(m, bars)
    return dates


def test_returns_and_recovery_same_window():
    ds = _indices()
    r = dividend.compare(ds[0], ds[-1])
    assert len(r["curve"]) == len(ds) and r["holes"] == []
    assert len(r["monthly"]) == 1 and r["monthly"][0]["month"] == "2026-05"
    assert r["down_months"] == 1
    assert [m["defensive"] for m in r["metrics"]] == [0, 1, 0, 0]
    assert r["metrics"][1]["average_excess"] == pytest.approx(5)
    assert r["metrics"][0]["drawdown_pct"] == pytest.approx(20)
    assert r["metrics"][0]["trough"] == ds[1] and r["metrics"][0]["recovered"] == ds[-2]
    assert r["metrics"][0]["recovery_sessions"] == len(ds) - 3
    prior = dividend.compare(ds[0], ds[-3])
    assert prior["metrics"][0]["recovered"] is None
    assert prior["curve"][-1]["000300"] == 90 and prior["fundamentals"]["fund"]["contract"] is None


def test_missing_date_excludes_incomplete_month_for_all_series():
    ds = _indices(gap=True)
    r = dividend.compare(ds[0], ds[-1])
    assert len(r["curve"]) == len(ds) - 1 and r["holes"] == [ds[4]]
    assert not r["monthly"] and not r["down_months"]
    assert all(m["average_excess"] is None for m in r["metrics"])
    assert all(ds[4] != p["date"] for p in r["curve"])
    with pytest.raises(ValueError):
        dividend.compare(ds[0], ds[0])
    with pytest.raises(ValueError):
        dividend.compare(ds[0], ds[1], "mixed")


def _valuation(dt, v):
    return {"date": dt, "pe1": v, "pe2": v + 1, "yield1": 4.5, "yield2": 4}


def test_valuation_requires_adjacent_sessions_and_visible_distributions():
    key = "valuation:932315"
    bars = [
        _valuation("2026-12-09", 99),
        _valuation("2026-12-11", 10),
        _valuation("2026-12-14", 8),
        dict(_valuation("2026-12-15", 20), available_date="2026-12-16"),
    ]
    base.save_extra(key, {"rows": bars, "url": "local"})
    base.save_extra(
        "distribution:" + dividend.NAV,
        {
            "rows": [
                {"record": "2026-12-10", "date": "2026-12-11", "paid": "2026-12-16", "per_ten": 0.1}
            ],
            "url": "local",
        },
    )
    m = quotes.metadata("CSI", "INDEX", "932315", "示例", "csi", "price")
    quotes.save(
        m,
        [
            quotes.row("2026-12-11", 100, 100, 100, 100, None),
            quotes.row("2026-12-14", 98, 101, 102, 97, None),
        ],
    )
    s = dividend.fundamentals("2026-12-15")
    rec = s["valuations"][-1]
    assert not s["fund"]["dividends"]
    assert len(rec["rows"]) == 3
    assert rec["jump"]["date"] == "2026-12-14" and rec["jump"]["delta"] == pytest.approx(-20)
    assert rec["diagnostic"]["price_pct"] == pytest.approx(1)
    assert rec["diagnostic"]["scheduled"] is True and "无法证明因果" in rec["diagnostic"]["uncertainty"]
    nxt = dividend.fundamentals("2026-12-16")
    assert nxt["valuations"][-1]["jump"]["date"] == "2026-12-15" and nxt["fund"]["dividends"]
    base.save_extra(key, {"rows": bars[1:3], "url": "local"})
    assert dividend.fundamentals("2026-12-15", s["versions"], s["price_versions"]) == s
    assert dividend.fundamentals("2026-12-10")["valuations"][-1]["jump"] is None


def test_markdown_escaped():
    title = "观察 | ![图](https://example.invalid/pic.png) <script>bad</script>"
    doc = reports.Document(title, "2026-12-25", "<svg/>")
    doc.p(title)
    doc.table(["名称"], [[title]])
    doc.illustration()
    html, md = doc.close("local")
    assert "<script>" not in md and "<script>" not in html
    assert "![图](" not in md and md.count("](chart.svg)") == 1
