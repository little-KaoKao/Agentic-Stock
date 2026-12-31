"""Historical lessons must be reproducible with the same frozen chart and no future bars."""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from stock import quotes, research, teaching, technical
from stock.base import SAMPLE

LAST = "2025-11-07"
ASOF = "2025-09-16"


@pytest.fixture
def sample(monkeypatch):
    raw = json.loads(quotes.LOCAL_SERIES.read_text(encoding="utf-8-sig"))
    bars = [dict(zip(("date", "open", "close", "high", "low", "volume"), row)) for row in raw["prices"]]
    meta = {
        "id": SAMPLE,
        "name": "机器人 ETF",
        "kind": "ETF",
        "code": "159770",
        "basis": "前复权请求",
        "provider": "腾讯证券",
        "unit": "元",
        "source": "sample",
        "url": raw["url"],
        "adjustment": "sample",
        "raw_hash": "future-inclusive-source-must-not-leak",
    }
    monkeypatch.setattr(quotes, "load", lambda symbol, revision=None: (meta, bars, 41))
    return bars


def _row(day, key="support", **params):
    return teaching.examples(SAMPLE, day, key=key, **params)["rows"][0]


def _case(day, key="support", **params):
    return _row(day, key, **params)["cases"][0]


@pytest.mark.parametrize(
    "period,basis,radius,horizon",
    [
        ("day", "wick", 2, 5),
        ("day", "body", 3, 1),
        ("day", "close", 1, 20),
        ("week", "wick", 2, 5),
        ("week", "body", 1, 2),
        ("week", "close", 3, 60),
    ],
)
def test_eight_shared_rules_match_the_chart(sample, period, basis, radius, horizon):
    chart = technical.analyze(sample, LAST, period, radius=radius, basis=basis)
    expected = technical.study(chart, horizon=horizon)
    response = teaching.examples(SAMPLE, LAST, period, radius=radius, basis=basis, horizon=horizon)
    by_key = {row["key"]: row for row in response["rows"]}
    assert len(by_key) == 10 and len(expected["rows"]) == 8
    for group in expected["rows"]:
        row = by_key[group["key"]]
        for field in ("count", "complete", "pending", "rising", "falling", "flat", "median_pct"):
            assert row[field] == group[field]
        assert row["excluded"] == 0
        assert row["nonoverlap"]["count"] <= row["eligible"]
        if group["latest"]:
            for field in ("date", "confirmed", "end_date", "change_pct"):
                assert row["cases"][0][field] == group["latest"][field]
        if row["key"] in ("support", "resistance"):
            assert row["invalidated"] == group["invalidated"]
            assert row["eligible"] == row["complete"] - row["immediate"]
            assert row["failed"] == row["invalidated"] - row["immediate"]
            if row["eligible"]:
                assert row["failure_pct"] == round(100 * row["failed"] / row["eligible"], 4)
            else:
                assert row["failure_pct"] is None


def test_frozen_case_can_be_opened_blind_and_then_revealed(sample):
    first = _case("2025-09-15")
    start = _case(ASOF)
    known = _case("2025-09-19")
    matured = _case("2025-09-22")
    assert first["freeze"] == first["confirmed"] == "2025-09-15"
    assert first["observed"] == 0 and first["invalid"] is None
    assert start["replay"] == known["replay"] == matured["replay"] == first["replay"]
    assert start["slope"] == 0.0128 and start["line_value"] == 1.0696
    assert start["trace"][-1]["result"] == "盘中越线后收回"
    assert start["invalid"] is None and "2025-09-19" not in json.dumps(start)
    assert known["invalid"]["close"] == 1.106 and known["invalid"]["value"] == 1.1208
    assert known["observed"] == 4 and known["change_pct"] is None
    assert matured["invalid_date"] == "2025-09-19" and matured["end_date"] == "2025-09-22"
    assert matured["change_pct"] == pytest.approx((1.126 / 1.078 - 1) * 100)
    assert matured["trace"][-1]["result"] == "失效后仅观察"
    blind = research.chart(**matured["replay"])
    assert blind["actual"] == "2025-09-15" and blind["lines"]["support"]["invalid"] is None
    assert [p["price"] for p in blind["lines"]["support"]["anchors"]] == [0.980, 1.044]
    revealed = research.chart(**{**matured["replay"], "asof": "2025-09-19"})
    assert revealed["lines"]["support"]["invalid"]["value"] == known["invalid"]["value"]
    assert _case(ASOF) == start


def test_early_dates_cannot_reveal_either_the_signal_or_its_outcome(sample):
    assert _case("2025-09-11")["anchors"][-1]["date"] == "2025-09-04"
    assert _case("2025-09-12")["confirmed"] == "2025-09-08"
    assert _case("2025-09-15")["anchors"][-1]["date"] == "2025-09-11"
    assert _row(ASOF)["complete"] == 46
    assert _row(ASOF)["eligible"] == 45
    assert _row(ASOF)["failed"] == 18
    assert _row(ASOF)["failure_pct"] == 40


@pytest.mark.parametrize("period", ["day", "week"])
def test_future_values_metadata_and_new_latest_date_do_not_leak(sample, period):
    before = teaching.examples(SAMPLE, ASOF, period)
    for row in sample:
        if row["date"] > ASOF:
            row.update(close=float("nan"), low=-1000, evidence="forbidden-later-observation")
    sample.append({"date": "2026-11-11", "close": -5})
    after = teaching.examples(SAMPLE, ASOF, period)
    assert before == after
    payload = json.dumps(after, allow_nan=False)
    assert "raw_hash" not in payload and "future-inclusive-source" not in payload
    assert "2025-09-19" not in payload and "2026-" not in payload
    assert all(case["confirmed"] <= ASOF for row in after["rows"] for case in row["cases"])


def test_real_divergence_and_crossovers(sample):
    macd = _case(ASOF, "macd_up")
    first, second = macd["evidence"]
    assert first["dif"] <= first["dea"] and second["dif"] > second["dea"]
    assert macd["confirmed"] == ASOF and macd["change_pct"] is None
    ema = _case(ASOF, "ema_up")
    assert ema["replay"]["view"]["layer"] == "ema"
    assert ema["evidence"][0]["ema13"] <= ema["evidence"][0]["ema21"]
    assert ema["evidence"][1]["ema13"] > ema["evidence"][1]["ema21"]
    for key, oscillator in [("bull_divergence", "macd"), ("rsi_bull_divergence", "rsi")]:
        case = _case(ASOF, key)
        lo, hi = case["anchors"]
        assert lo["price"] > hi["price"] and lo["value"] < hi["value"]
        assert hi["date"] == "2025-06-10" and case["confirmed"] == "2025-06-12"
        assert case["replay"]["view"]["oscillator"] == oscillator
        assert case["replay"]["view"]["side"] == "support"
        assert case["change_pct"] == pytest.approx((0.846 / 0.862 - 1) * 100)
    for key in ("bear_divergence", "rsi_bear_divergence"):
        case = _case(ASOF, key)
        first, second = case["anchors"]
        assert first["price"] < second["price"] and first["value"] > second["value"]
        assert case["replay"]["view"]["side"] == "resistance"


def test_latest_cases_and_observations_use_visible_complete_weeks_only(sample):
    fri = teaching.examples(SAMPLE, "2025-09-12", "week", limit=1)
    tue = teaching.examples(SAMPLE, ASOF, "week", limit=1)
    assert fri["actual"] == tue["actual"] == "2025-09-12" and fri["rows"] == tue["rows"]
    assert all(len(row["cases"]) <= 1 for row in tue["rows"])
    for row in tue["rows"]:
        for case in row["cases"]:
            assert date.fromisoformat(case["confirmed"]).weekday() == 4
            chart = research.chart(**case["replay"])
            assert chart["actual"] == case["date"]
            if case["anchors"]:
                anchors = chart["lines"][case["side"]]["anchors"]
                assert [p["date"] for p in anchors] == [p["date"] for p in case["anchors"]]


def test_invalid_at_birth_does_not_inflate_the_forward_rate(sample):
    group = _row(LAST, limit=1)
    assert (group["count"], group["complete"], group["pending"]) == (52, 51, 1)
    assert (group["invalidated"], group["immediate"], group["failed"]) == (22, 1, 21)
    assert group["eligible"] == 50 and group["failure_pct"] == 42
    assert _row(LAST, limit=20)["complete"] == group["complete"]


def test_start_only_filters_signal_confirmation_not_indicator_warmup(sample):
    row = _row("2025-09-22", start="2025-09-15")
    assert row["count"] == 1 and row["complete"] == 1 and row["failed"] == 1
    assert row["cases"][0]["anchors"][0]["date"] == "2025-09-04"
    excluded = _row("2025-09-22", start="2025-09-16")
    assert not excluded["count"] and excluded["failure_pct"] is None
    assert _row("2025-09-16", "macd_up", start="2025-09-16")["count"] == 1


def test_release_day_and_observation_count(sample):
    for bar in sample:
        bar["available_date"] = (date.fromisoformat(bar["date"]) + timedelta(days=1)).isoformat()
    before = _case("2025-09-15")
    now = _case("2025-09-16")
    assert before["anchors"][-1]["date"] == "2025-09-04"
    assert now["date"] == "2025-09-15" and now["confirmed"] == "2025-09-16"
    assert now["observed"] == 0
    assert research.chart(**now["replay"])["actual"] == "2025-09-15"
    assert _case("2025-09-19")["invalid"] is None
    assert _case("2025-09-20")["invalid"]["available_date"] == "2025-09-20"


def test_irregular_disclosure_is_flagged_if_not_replayable(sample):
    next(bar for bar in sample if bar["date"] == "2025-09-15")["available_date"] = "2025-09-19"
    result = teaching.examples(SAMPLE, "2025-09-19", key="support")
    assert result["rows"][0]["excluded"] > 0
    assert all(case["date"] != "2025-09-15" for case in result["rows"][0]["cases"])
    assert any("发布时间错序" in warning for warning in result["warnings"])


def test_no_records_and_ties_are_empty(sample):
    early = teaching.examples(SAMPLE, "2024-01-01")
    assert early["actual"] is None and early["visible"] == 0 and early["warnings"]
    assert all(not row["count"] and row["median_pct"] is None for row in early["rows"])
    for b in sample:
        b.update(open=1.0, close=1.0, low=1.0, high=1.0)
    assert all(not row["count"] for row in teaching.examples(SAMPLE, LAST)["rows"])


@pytest.mark.parametrize(
    "params",
    [
        {"key": "mystery"},
        {"horizon": -1},
        {"horizon": 61},
        {"limit": 0},
        {"limit": 21},
        {"radius": 0},
        {"basis": "unsupported"},
        {"revision": -1},
        {"period": "month"},
        {"asof": "2025-02-29"},
        {"asof": "2999-01-01"},
        {"asof": ASOF, "start": "2025-09-17"},
    ],
)
def test_invalid_options_are_rejected(sample, params):
    with pytest.raises(ValueError):
        teaching.examples(SAMPLE, **params)


def test_weekend_nav_does_not_rewrite_the_completed_friday(monkeypatch):
    # A period-end NAV can be published on a non-trading day.
    bars = [
        {"date": "2025-08-29", "close": 1.0},
        {"date": "2025-09-05", "close": 1.1},
        {"date": "2025-09-12", "close": 1.2},
        {"date": "2025-09-13", "close": 0.95},
    ]
    meta = {"id": "OF.FUND.DEV.A", "kind": "FUND", "adjustment": "nav"}
    monkeypatch.setattr(quotes, "load", lambda symbol, revision=None: (meta, bars, 1))
    fri = teaching.examples(meta["id"], "2025-09-12", "week")
    sat = teaching.examples(meta["id"], "2025-09-13", "week")
    next_week = teaching.examples(meta["id"], "2025-09-19", "week")
    assert fri["actual"] == sat["actual"] == "2025-09-12"
    assert fri["instrument"]["data_version"] == sat["instrument"]["data_version"]
    assert fri["visible"] == sat["visible"] == 3
    assert next_week["visible"] == 4 and next_week["actual"] == "2025-09-13"
    assert next_week["price_label"] == "净值"
