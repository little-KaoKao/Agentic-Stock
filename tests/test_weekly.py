"""The archive is optional. None of these tests fetches or mutates an exchange sample."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from stock import etf, weekly

has_archive = pytest.mark.skipif(
    not weekly.SNAPSHOT.exists(), reason="Optional local comparison archive is not installed"
)


def _independent(start, end, warnings):
    """A controlled subset used only to exercise missing daily data."""
    return {
        "ok": True,
        "start": start,
        "end": end,
        "unit": "万份",
        "products": [
            {
                "market": "SZ",
                "code": "159770",
                "name": "机器人 ETF 示例行",
                "previous": 596958.77,
                "current": 587508.77,
                "comparable": True,
                "status": "可比",
                "index": "中证机器人指数",
                "index_code": "H30590",
            },
            {
                "market": "SZ",
                "code": "158037",
                "name": "仅末日示例行",
                "previous": None,
                "current": 88839.45,
                "comparable": False,
                "status": "缺少基期",
                "index": "中证机器人指数",
                "index_code": "H30590",
            },
        ],
    }


@has_archive
def test_original_offset_and_weekly_change(monkeypatch):
    monkeypatch.setattr(weekly, "_daily", _independent)
    snapshot = weekly.reference()
    assert snapshot["group_count"] == 354
    assert snapshot["start"] == "2026-12-18" and snapshot["end"] == "2026-12-25"
    assert snapshot["unit"] == "亿份"
    assert [p["value"] for p in snapshot["trend"]] == [305.84, 300.71, 299.74, 301.56, 294.63, 299.98]
    assert snapshot["delta"] == -5.86
    fields = weekly.reference("机器人", start="2021-10-14", end="2021-10-18")
    assert [p["value"] for p in fields["trend"]] == [None, 3.2, 2.5]
    assert fields["previous"] is None and fields["delta"] is None


@has_archive
def test_fixed_industry_window_and_rounding(monkeypatch):
    if not (weekly.SECTORS / "表01.tsv").exists():
        pytest.skip("Optional local industry table is absent")
    monkeypatch.setattr(weekly, "_daily", _independent)
    report = weekly.reference("机器人", start="2026-12-24")
    table = report["broad"]
    assert table["name"] == "宽基市场"
    assert table["previous"] == 7749.3 and table["current"] == 8129.2
    assert table["delta"] == 379.9
    assert table["reported_pct"] == round(table["pct"], 2) == 4.90
    assert table["start"] == "2026-12-18" and table["end"] == "2026-12-25"
    assert report["start"] == "2026-12-24"
    assert any("固定周" in warning for warning in report["warnings"])


@has_archive
def test_partial_product_coverage_is_not_zero_or_full(monkeypatch):
    monkeypatch.setattr(weekly, "_daily", _independent)
    record = weekly.reference()["comparison"]
    assert record["expected"] == 10 and record["matched"] == 2
    assert record["comparable"] == 1 and not record["full_match"]
    assert record["exchange_delta"] == -0.945
    assert record["delta_gap"] is None and record["group_gap"] is None
    products = {p["code"]: p for p in record["products"]}
    assert products["159770"]["exchange"] == 58.750877
    assert products["159770"]["snapshot"] == 58.75
    assert products["159770"]["gap"] == 0.000877
    assert products["158037"]["delta"] is None
    assert products["560770"]["exchange"] is None
    assert products["560770"]["gap"] is None


@has_archive
def test_exact_name_wins_over_substring_and_groups_stay_separate(monkeypatch):
    monkeypatch.setattr(weekly, "_daily", _independent)
    direct = weekly.reference(" 红利质量 ")
    other = weekly.reference("中证红利质量")
    assert direct["matches"] == ["红利质量", "中证红利质量"]
    assert direct["name"] == "红利质量" and direct["current"] == 14.46
    assert other["name"] == "中证红利质量" and other["current"] == 33.4
    assert direct["comparison"]["products"][0]["code"] == "159758"
    assert direct["comparison"]["expected"] == 1 and other["comparison"]["expected"] == 10
    assert not weekly.reference("红利")["ok"]
    assert weekly.reference("无此分组标识")["matches"] == []


@has_archive
def test_historical_view_hides_later_constituents_and_table(monkeypatch):
    def later(*args):
        pytest.fail("Historical lookup must not open latest product or sector comparisons")

    monkeypatch.setattr(weekly, "_daily", later)
    monkeypatch.setattr(weekly, "_sector_table", later)
    old = weekly.reference("机器人", end="2025-09-16")
    assert old["group_count"] < 354
    assert old["end"] == "2025-09-16" and old["comparison"] is None
    assert old["industries"] == [] and old["broad"] is None and old["category"] is None
    assert "2026-" not in json.dumps(old) and "159770" not in json.dumps(old)
    assert all(r["date"] <= "2025-09-16" for r in old["trend"])
    assert not weekly.reference("科创创业AI", end="2025-09-16")["matches"]


@has_archive
def test_missing_values_and_unavailable_sources(monkeypatch):
    monkeypatch.setattr(weekly, "_daily", lambda *args: {})
    missing = weekly.reference("国企改革")
    assert missing["current"] is None and missing["delta"] is None
    assert all(p["value"] is None for p in missing["trend"])
    assert missing["comparison"]["exchange_sum"] is None
    assert weekly.reference("机器人")["comparison"]["matched"] == 0
    monkeypatch.setattr(weekly, "SECTORS", weekly.SECTORS / "absent")
    assert weekly.reference("机器人")["broad"] is None
    assert weekly.reference("机器人")["delta"] == -5.86
    monkeypatch.setattr(weekly, "SNAPSHOT", weekly.SNAPSHOT.with_suffix(".absent"))
    assert not weekly.reference()["ok"]


@has_archive
def test_overseas_names_do_not_enter_mainland_sample(monkeypatch):
    monkeypatch.setattr(weekly, "_daily", lambda *args: {})
    match = weekly.reference("沪深300")["comparison"]
    assert match["expected"] == 30 and match["outside"] == 25
    assert all(not r["matched"] and r["exchange"] is None for r in match["products"] if not r["market"])


@pytest.mark.parametrize(
    "kwargs",
    [
        {"name": ""},
        {"name": 159770},
        {"start": "2025-02-30"},
        {"end": "bad"},
        {"start": "2026-12-25", "end": "2026-12-24"},
    ],
)
def test_validation(kwargs):
    with pytest.raises(ValueError):
        weekly.reference(**kwargs)


def test_zero_denominator_and_incomplete_interval():
    assert weekly._change(0, 1)["pct"] is None
    assert weekly._change(1, None)["delta"] is None
    assert weekly._change(1, 1, False)["delta"] is None


def test_wrong_end_is_never_substituted(monkeypatch):
    def deferred(start=None, end=None, market=None):
        effective = "2026-12-24" if market != "SZ" else end
        return {
            "ok": True,
            "unit": "万份",
            "end": effective,
            "start": start,
            "products": [{"market": market, "code": "159770", "current": 101}],
        }

    monkeypatch.setattr(etf, "analyze", deferred)
    original = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda file: file.name == "shares.sqlite3" or original(file))
    warnings = []
    read = weekly._daily("2026-12-18", "2026-12-25", warnings)
    assert read["end"] == "2026-12-25" and not read["ok"]
    assert len(read["products"]) == 1 and read["products"][0]["market"] == "SZ"
    assert any("公共日" in hint for hint in warnings)


def test_wrong_unit_is_rejected(monkeypatch):
    monkeypatch.setattr(etf, "analyze", lambda **kw: {"end": kw["end"], "unit": "份"})
    original = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda file: file.name == "shares.sqlite3" or original(file))
    warnings = []
    assert not weekly._daily("2026-12-18", "2026-12-25", warnings)
    assert any("单位" in text for text in warnings)


@has_archive
def test_same_snapshot_and_exchange_rows_round_differently(monkeypatch):
    def one_product(start, end, warnings):
        values = _independent(start, end, warnings)
        values["products"] = [
            {
                "market": "SZ",
                "code": "159758",
                "name": "案例",
                "index": "中证红利质量指数",
                "index_code": "931468",
                "previous": 157229.07,
                "current": 144629.07,
                "comparable": True,
            }
        ]
        return values

    monkeypatch.setattr(weekly, "_daily", one_product)
    detail = weekly.reference("红利质量")["comparison"]
    assert detail["full_match"] and detail["matched"] == detail["comparable"] == 1
    assert detail["exchange_sum"] == 14.462907 and detail["snapshot_sum"] == 14.46
    assert detail["gap"] == 0.002907
    assert detail["delta_gap"] == 0 and detail["exchange_delta"] == -1.26
    assert detail["indices"][0]["code"] == "931468"


@has_archive
def test_only_in_range_sessions_are_used(monkeypatch):
    monkeypatch.setattr(weekly, "_daily", _independent)
    span = weekly.reference(start="2026-12-19", end="2026-12-26")
    assert (span["start"], span["end"]) == ("2026-12-21", "2026-12-25")
    assert len(span["trend"]) == 5
    assert any("交易日对齐" in message for message in span["warnings"])
    weekend = weekly.reference(start="2026-12-19", end="2026-12-20")
    assert not weekend["ok"] and not weekend["trend"]
    assert weekend["comparison"] is None and not weekend["industries"]
