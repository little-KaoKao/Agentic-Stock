"""Exercise the public chart API against independent numbers and timeline constraints."""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path
from statistics import fmean, pstdev
from xml.etree.ElementTree import fromstring

import pytest

from stock.technical import analyze, svg

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "个人文件背景" / "链接资料" / "专题" / "01-画线" / "练习行情.json"
FREEZE = "2025-09-16"
LAST = "2025-11-07"


@pytest.fixture(scope="module")
def robot():
    doc = json.loads(FIXTURE.read_text(encoding="utf-8-sig"))
    assert doc["fields"] == ["日期", "开", "收", "高", "低", "量"]
    assert doc["symbol"] == "159770" and len(doc["prices"]) == 447
    return [
        {
            "date": dt,
            "open": float(op),
            "close": float(c),
            "high": float(h),
            "low": float(low),
            "volume": float(v),
        }
        for dt, op, c, h, low, v in doc["prices"]
    ]


def nav(values):
    return [
        {"date": (date(2025, 1, 1) + timedelta(days=i)).isoformat(), "close": val}
        for i, val in enumerate(values)
    ]


def test_strict_anchors_require_two_future_closes(robot):
    sep_11 = analyze(robot, "2025-09-11")
    sep_12 = analyze(robot, "2025-09-12")
    sep_15 = analyze(robot, "2025-09-15")
    assert sep_11["pivots"]["low"] == sep_12["pivots"]["low"]
    assert sep_11["pivots"]["low"][-1]["date"] == "2025-09-04"
    expected = [("2025-09-04", 0.980, "2025-09-08"), ("2025-09-11", 1.044, "2025-09-15")]
    assert [
        (pt["date"], pt["price"], pt["confirmed"]) for pt in sep_15["pivots"]["low"][-2:]
    ] == expected
    assert sep_15["lines"]["support"]["slope"] == 0.0128
    assert sep_15["lines"]["support"]["intervals"] == 5


def test_frozen_line_replay_and_rewind(robot):
    start = analyze(robot, FREEZE, freeze=FREEZE)
    early = analyze(robot, "2025-09-18", freeze=FREEZE)
    after = analyze(robot, "2025-09-19", freeze=FREEZE)
    late = analyze(robot, LAST, freeze=FREEZE)
    rewind = analyze(robot, "2025-09-18", freeze=FREEZE)
    assert early == rewind
    assert start["lines"]["support"]["value"] == 1.0824
    assert start["lines"]["support"]["first_probe"]["date"] == FREEZE
    assert early["lines"]["support"]["invalid"] is None
    assert early["lines"]["resistance"]["invalid"]["date"] == "2025-09-11"
    fail = after["lines"]["support"]["invalid"]
    assert (fail["date"], fail["close"], fail["value"]) == ("2025-09-19", 1.106, 1.1208)
    assert "2025-09-19" not in json.dumps(rewind, ensure_ascii=False)
    assert "2025-09-19" not in svg(rewind)
    assert late["lines"]["support"]["invalid"] == fail
    assert start["pivots"] == late["pivots"]
    assert [z["anchors"] for z in start["zones"]] == [z["anchors"] for z in late["zones"]]
    assert start["bars"] == late["bars"][: len(start["bars"])]
    for name, series in start["indicators"].items():
        assert series == late["indicators"][name][: len(series)]


def test_bollinger_and_independent_macd(robot):
    last = analyze(robot, LAST)["latest"]
    closes = [row["close"] for row in robot]
    assert closes[-1] == 1.033
    assert tuple(round(last[f"boll_{name}"], 3) for name in ("mid", "upper", "lower")) == (
        1.057,
        1.089,
        1.026,
    )
    assert last["boll_std"] == pytest.approx(pstdev(closes[-21:]))
    custom = analyze(robot, LAST, boll_n=15, boll_k=2.25)["latest"]
    assert custom["boll_upper"] == pytest.approx(fmean(closes[-15:]) + 2.25 * pstdev(closes[-15:]))
    assert custom["boll_lower"] != last["boll_lower"]

    def recursive(period, values):
        a = 2 / (period + 1)
        prev = values[0]
        for value in values:
            prev = prev * (1 - a) + value * a
            yield prev

    fast, slow = recursive(12, closes), recursive(26, closes)
    dif = [a - b for a, b in zip(fast, slow)]
    dea = list(recursive(9, dif))
    assert last["dif"] == pytest.approx(dif[-1])
    assert last["dea"] == pytest.approx(dea[-1])
    assert last["macd"] == pytest.approx(2 * (dif[-1] - dea[-1]))
    assert last["ema338"] == pytest.approx(list(recursive(338, closes))[-1])
    assert last["j"] == pytest.approx(3 * last["k"] - 2 * last["d"])
    assert 0 <= last["rsi"] <= 100


@pytest.mark.parametrize("period", ["day", "week"])
@pytest.mark.parametrize("basis", ["wick", "body", "close"])
def test_future_changes_are_unobservable(robot, period, basis):
    original = deepcopy(robot)
    modified = [
        b
        if b["date"] <= FREEZE
        else {"date": b["date"], "close": float("nan"), "open": -1000, "secret": "不可见"}
        for b in robot
    ]
    expected = analyze(robot, FREEZE, period, basis=basis)
    actual = analyze(modified, FREEZE, period, basis=basis)
    assert actual == expected
    assert svg(actual, show_zones=True) == svg(expected, show_zones=True)
    assert all(day["date"] <= FREEZE for day in actual["bars"])
    assert robot == original
    json.dumps(actual, allow_nan=False)


def test_rewind_before_freeze_hides_later_anchor(robot):
    result = analyze(robot, "2025-09-11", freeze=FREEZE)
    assert result["freeze"] == "2025-09-11"
    assert FREEZE not in json.dumps(result)
    assert result["lines"]["support"]["anchors"][-1]["date"] == "2025-09-04"


def test_weekly_close_no_partial_week_or_future_holiday(robot):
    thu = analyze(robot, "2025-09-11", "week")
    fri = analyze(robot, "2025-09-12", "week")
    tue = analyze(robot, FREEZE, "week")
    assert thu["actual"] == "2025-09-05"
    assert fri["actual"] == "2025-09-12"
    assert tue["bars"] == fri["bars"]
    row = fri["bars"][-1]
    assert [row[k] for k in ("open", "high", "low", "close", "volume")] == [
        1.035,
        1.097,
        1.032,
        1.077,
        26084841,
    ]
    assert row["low_date"] == "2025-09-08"
    holiday = analyze(robot, "2025-10-03", "week")
    assert holiday["actual"] == "2025-09-30"
    assert holiday["bars"][-1]["available_date"] == "2025-10-03"
    assert holiday["bars"][-1]["sessions"] == 2
    assert analyze(robot, "2025-10-02", "week")["actual"] == "2025-09-26"
    assert analyze(robot, "2025-09-14")["actual"] == "2025-09-12"


def test_tied_prices_and_small_prefix_do_not_make_anchors():
    rows = nav([5, 3, 1, 1, 2, 2, 3])
    result = analyze(rows, "2025-01-07")
    assert result["pivots"] == {"low": [], "high": []}
    assert result["lines"] == {"support": None, "resistance": None}
    assert result["zones"] == []
    assert result["latest"]["boll_mid"] is None
    assert result["latest"]["ema8"] is None
    assert result["latest"]["macd"] is None
    assert result["warnings"]
    empty = analyze(rows, "2024-12-31")
    assert empty["actual"] is None and not empty["bars"]
    assert all(v is None for v in empty["latest"].values())
    assert "留白" in svg(empty)
    assert "2025-01" not in svg(empty)


def test_nav_no_fake_candles_no_kdj_rsi_boundaries():
    result = analyze(nav(range(1, 26)), "2025-02-01", basis="body")
    assert result["kind"] == "nav"
    assert result["params"]["basis"] == "close"
    assert all(b[k] is None for b in result["bars"] for k in ("open", "high", "low", "volume"))
    assert all(v is None for v in result["indicators"]["k"])
    assert result["latest"]["rsi"] == 100
    assert analyze(nav(range(25, 0, -1)), "2025-02-01")["latest"]["rsi"] == 0
    assert analyze(nav([1.0] * 25), "2025-02-01")["latest"]["rsi"] is None
    assert "仅有净值" in svg(result, oscillator="kdj")
    assert "净值" in svg(result, show_auto=False)


def test_late_release_not_known_or_silently_backfilled():
    before = nav([1, 2, 3, 4, 5])
    before[2]["available_date"] = "2025-01-05"
    early = analyze(before, "2025-01-04")
    frozen = analyze(before, "2025-01-05", freeze="2025-01-04")
    fresh = analyze(before, "2025-01-05")
    assert len(early["bars"]) == 3
    assert frozen["bars"][:-1] == early["bars"]
    assert len(fresh["bars"]) == 5


def test_matches_on_line_do_not_fail_pressure_and_support():
    # Equal prices at non-adjacent extremes form a horizontal level.
    sample = nav([3, 1, 4, 1, 4, 1, 4, 0.9, 4.1])
    frozen = "2025-01-06"
    eq = analyze(sample, "2025-01-07", radius=1, freeze=frozen, zone_pct=0)
    assert all(line["invalid"] is None for line in eq["lines"].values())
    assert len(eq["zones"]) == 2
    after = analyze(sample, "2025-01-09", radius=1, freeze=frozen, zone_pct=0)
    assert after["lines"]["support"]["invalid"]["date"] == "2025-01-08"
    assert after["lines"]["resistance"]["invalid"]["date"] == "2025-01-09"
    assert [z["invalid"]["date"] for z in after["zones"]] == ["2025-01-08", "2025-01-09"]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"period": "month"},
        {"basis": "future"},
        {"boll_n": 1},
        {"boll_n": 3.2},
        {"boll_k": float("nan")},
        {"radius": 0},
        {"zone_pct": -0.01},
        {"freeze": "2025-02-29"},
    ],
)
def test_validation_does_not_create_nonsense(kwargs):
    with pytest.raises(ValueError):
        analyze([], FREEZE, **kwargs)


def test_bad_rows_are_rejected():
    row = {"date": FREEZE, "close": 1}
    for sequence in (
        [row, row],
        [dict(row, close=0)],
        [dict(row, high=1.1)],
        [row, {"date": "2025-01-01", "close": 2}],
        [dict(row, low=1.01, high=2, open=1.2)],
        [dict(row, volume=-1)],
        [dict(row, close=float("inf"))],
        [dict(row, date="12-01-2002")],
    ):
        with pytest.raises(ValueError):
            analyze(sequence, FREEZE)


@pytest.mark.parametrize(
    "layer,oscillator", [("bare", "macd"), ("ema", "rsi"), ("long", "kdj"), ("boll", "none")]
)
def test_svg_escapes_annotations_and_omits_future_hand_points(robot, layer, oscillator):
    data = analyze(robot, FREEZE)
    visible = [
        {
            "type": "line",
            "points": [{"date": "2025-09-04", "price": 0.98}, {"date": "2025-09-11", "price": 1.044}],
        },
        {
            "type": "zone",
            "points": [{"date": "2025-09-04", "price": 0.98}, {"date": "2025-09-11", "price": 0.99}],
        },
    ]
    later = [
        {
            "type": "line",
            "points": [{"date": "2025-09-11", "price": 1.044}, {"date": "2025-09-19", "price": 1.130}],
        }
    ]
    opts = {
        "layer": layer,
        "oscillator": oscillator,
        "title": "短标题 & <script>x</script>\x00",
        "source": '本地<来源> & "练习"',
        "show_auto": False,
    }
    output = svg(data, drawings=visible + later, **opts)
    assert output == svg(data, drawings=visible, **opts)
    assert "手绘" in output
    assert "候选" not in output and "2025-09-19" not in output
    assert "<script>" not in output and "href=" not in output and "javascript:" not in output
    assert "手绘" not in svg(data, drawings=later, **opts)
    root = fromstring(output)
    assert root.tag == "{http://www.w3.org/2000/svg}svg"
    assert "候选支撑" in svg(data, show_auto=True)


def test_study_rows_are_consistent_and_confirmation_is_respected(robot):
    result = analyze(robot, FREEZE)
    rows = {row["key"]: row for row in result["study"]["rows"]}
    for row in rows.values():
        assert row["complete"] + row["pending"] == row["count"]
        assert row["rising"] + row["falling"] + row["flat"] == row["complete"]
        if row["latest"]:
            assert row["latest"]["confirmed"] <= FREEZE
        if row["latest_complete"]:
            assert row["latest_complete"]["end_date"] <= FREEZE
    assert rows["bull_divergence"]["latest"]["confirmed"] == "2025-06-12"
    assert "2025-06-10" in rows["bull_divergence"]["latest"]["reason"]
    assert rows["bull_divergence"]["latest"]["change_pct"] < 0
    assert rows["macd_up"]["latest"]["confirmed"] == FREEZE
    assert rows["macd_up"]["latest"]["end_date"] is None
    assert rows["support"]["latest"]["confirmed"] == "2025-09-15"
    assert rows["support"]["latest"]["invalid_date"] is None
    assert rows["support"]["latest"]["change_pct"] is None


def test_study_reveal_only_complete_windows(robot):
    from stock.technical import study

    result = analyze(robot, "2025-09-19", freeze=FREEZE)
    start = analyze(robot, FREEZE, freeze=FREEZE)
    assert [s["count"] for s in start["study"]["rows"]] == [s["count"] for s in result["study"]["rows"]]
    sample = {row["key"]: row for row in result["study"]["rows"]}["support"]
    assert sample["latest"]["invalid_date"] == "2025-09-19"
    assert sample["pending"] == 1 and sample["latest"]["change_pct"] is None
    short = {row["key"]: row for row in study(result, horizon=4)["rows"]}["support"]
    assert short["latest"]["end_date"] == "2025-09-19"
    assert short["latest"]["change_pct"] == pytest.approx((1.106 / 1.078 - 1) * 100)
    assert result["study"]["horizon"] == 5
    with pytest.raises(ValueError):
        study(result, horizon=0)


def test_study_never_counts_unobserved_samples():
    result = analyze(nav([1, 2, 3, 4]), "2025-01-04")
    for row in result["study"]["rows"]:
        assert row["latest"] is None
        assert row["count"] == 0
        assert row["median_pct"] is None


def test_price_only_index_is_not_mislabeled_as_nav():
    data = nav([3000, 2910, 3100, 2922, 3140, 2800, 3250, 3050])
    result = analyze(data, FREEZE, price_only=True, price_label="全收益点位", radius=1)
    assert result["kind"] == "nav" and result["price_only"] is True
    assert result["price_label"] == "全收益点位"
    assert "净值" not in json.dumps(result, ensure_ascii=False)
    assert "净值" not in svg(result, unit="点", oscillator="kdj")
    assert "全收益点位" in result["summary"]
    assert analyze(data, FREEZE, **result["params"]) == result
    with pytest.raises(ValueError):
        analyze(data, FREEZE, price_only=True, price_label="<script>")
