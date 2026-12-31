"""Close-only prices, historical valuation references and split/weight evidence."""

import tempfile
from pathlib import Path

import pytest

from stock import base, dividend, index_history, quotes, research
from stock.etf.analysis import _event


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    p = base.ROOT / ".cache" / "tests"
    p.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=p) as folder:
        monkeypatch.setenv("STOCK_DATA_DIR", folder)
        monkeypatch.setenv("STOCK_OFFLINE", "1")
        research.prepare()
        yield Path(folder)


def synthetic(early=101, late=105, ratio=11):
    return [
        {"tradeDate": "20240705", "indexCode": "932315", "close": 90, "peg": 3},
        {"tradeDate": "20240708", "indexCode": "932315", "close": early, "peg": 9},
        {
            "tradeDate": "20240709",
            "indexCode": "932315",
            "close": 100,
            "peg": 9,
            "open": 99,
            "high": 100,
            "low": 99,
        },
        {
            "tradeDate": "20240710",
            "indexCode": "932315",
            "close": late,
            "peg": ratio,
            "open": 99,
            "high": late,
            "low": 99,
        },
    ]


def parse(items):
    raw = base.dumps({"data": items}).encode()
    meta = quotes.metadata(
        "CSI",
        "INDEX",
        "932315",
        "测试收盘",
        "csi",
        "price",
        launched="2024-07-08",
        raw_hash=base.digest(raw),
    )
    return meta, index_history.parse(meta, raw, "2024-07-10")


def record(items):
    meta, history = parse(items)
    bars = [
        quotes.row(row["date"], 99, row["close"], row["close"], 99, None)
        for row in history["rows"]
        if not row["close_only"]
    ]
    return quotes.save(meta, bars, history=history, full=True)


def test_snapshot_reuse_and_consecutive_revisions():
    items = synthetic()
    first = record(items)
    early = dividend.fundamentals("2024-07-09")
    before = early["valuations"][-1]["history"]
    assert before["count"] == 2 and before["first"] == "2024-07-08"
    assert before["percentile"] == 100 and before["le"] == 2
    assert before["last"] == "2024-07-09" and before["since_change"] is None
    assert record(items)["revision"] == first["revision"]
    assert dividend.fundamentals("2024-07-09") == early
    # A valuation-only correction must leave the canonical candlestick version intact.
    assert record(synthetic(ratio=7))["revision"] == first["revision"]
    replaced = dividend.fundamentals("2024-07-10")
    assert replaced["history_versions"] != early["history_versions"]
    assert replaced["valuations"][-1]["history"]["percentile"] == pytest.approx(100 / 3)
    old = dividend.fundamentals("2024-07-10", history_versions=early["history_versions"])
    assert old["valuations"][-1]["history"]["current"] == 11
    assert len(quotes.load("CSI.INDEX.932315")[1]) == 2


def test_bad_response_rolls_back_price_and_reference_together():
    record(synthetic())
    old = quotes.load("CSI.INDEX.932315")
    value = dividend.fundamentals("2024-07-10")
    with pytest.raises(ValueError, match="缺失"):
        record(synthetic(late=115, ratio=None))
    assert quotes.load("CSI.INDEX.932315") == old
    assert dividend.fundamentals("2024-07-10") == value
    with pytest.raises(ValueError, match="缺失"):
        record(synthetic(late=116)[2:])
    assert quotes.load("CSI.INDEX.932315") == old


@pytest.mark.parametrize(
    "change",
    [
        {"peg": "N/A"},
        {"indexCode": "000300"},
        {"tradeDate": "20240710"},
        {"close": -1},
    ],
)
def test_ambiguous_payload_rejected(change):
    items = synthetic()
    items[2].update(change)
    with pytest.raises(ValueError):
        parse(items)


def test_stale_or_nonpositive_values_not_carried_forward():
    record(synthetic(ratio=-1))
    x = dividend.fundamentals("2024-07-10")["valuations"][-1]["history"]
    assert x["current"] is None and x["percentile"] is None and x["missing"] == 1


def test_close_only_rows_never_create_bars():
    for k in dividend.PAIRS:
        # Use plain deterministic quotes for the other three series in this isolated test.
        if k == "932315":
            record(synthetic())
        else:
            meta = quotes.metadata("CSI", "INDEX", k, "测试", "csi", "price")
            quotes.save(
                meta, [quotes.row("2024-07-" + d, 100, 100, 100, 100, None) for d in ("08", "09", "10")]
            )
    r = dividend.compare("2024-07-08", "2024-07-10", mode="price")
    assert not r["holes"] and len(r["curve"]) == 3
    assert r["sources"]["932315"]["close_only"] == 1
    assert r["metrics"][-1]["return_pct"] == pytest.approx((105 / 101 - 1) * 100)
    cut = dividend.compare("2024-07-08", "2024-07-10", mode="price", history_versions=[0] * 4)
    assert cut["start"] == "2024-07-09" and cut["holes"] == ["2024-07-08"]
    saved = index_history.read_all(["932315"], "2024-07-10")["932315"]
    p = {}
    assert index_history.supplement(p, saved, 9999, "2024-07-08") == 0 and p == {}
    assert len(quotes.load("CSI.INDEX.932315")[1]) == 2


@pytest.mark.parametrize("versions", [[1, 2], [-1] * 4, ["v"] * 4, [False] * 4])
def test_requested_history_versions_are_strict(versions):
    with pytest.raises(ValueError, match="版本"):
        dividend.fundamentals(history_versions=versions)


def test_official_evidence_released_only_from_relevant_dates():
    assert _event(("SZ", "159538"), "2026-07-16") is None
    assert _event(("SZ", "159538"), "2026-07-17")["effective"] == "2026-07-16"
    assert index_history.weight_evidence("932315", "2026-12-11", exact=False) is None
    assert index_history.weight_evidence("932315", "2026-12-15") is None
    assert index_history.weight_evidence("000300", "2026-12-14") is None
    for code in ("931468", "932315"):
        x = index_history.weight_evidence(code, "2026-12-14")
        assert x["code"] == code and x["added_count"] == x["removed_count"] == 24
        for side in ("added", "removed"):
            assert sum(row["weight_pct"] for row in x[side]) == pytest.approx(x[side + "_weight_pct"])


def test_empirical_percentile_after_weight_change():
    def build(end):
        rows = [
            {"date": d, "value": v}
            for d, v in [("2026-12-10", 17), ("2026-12-11", 18), ("2026-12-14", 14), ("2026-12-15", 15)]
            if d <= end
        ]
        return index_history.reference("932315", "测试", {"source": "", "hash": "", "rows": rows})

    assert build("2026-12-11")["since_change"] is None
    s = build("2026-12-15")
    assert s["percentile"] == 50 and s["since_change"]["percentile"] == 100
