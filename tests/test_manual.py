"""The same hand-drawn geometry is checked as of creation in the UI, CLI, and reports."""

import json
import tempfile
from pathlib import Path

import pytest

from stock import base, reports, research
from stock.__main__ import _annotations
from stock.ta.manual import inspect

TEMPLATE = base.ROOT / "templates/annotations-159770.json"
OBSERVE = "2025-09-16"
REVEAL = "2025-09-19"


@pytest.fixture
def drawings(monkeypatch):
    work = base.ROOT / ".cache" / "tests"
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as folder:
        monkeypatch.setenv("STOCK_DATA_DIR", folder)
        monkeypatch.setenv("STOCK_OFFLINE", "1")
        research.prepare()
        yield _annotations(TEMPLATE, {"symbol": base.SAMPLE, "period": "day"})


def chart(drawings, asof=REVEAL, **kwargs):
    return research.chart(asof=asof, drawings=drawings, **kwargs)


def test_manual_line_and_zone_have_separate_boundaries(drawings):
    result = chart(drawings, freeze=OBSERVE)
    line, zone = result["manual_checks"]
    assert line["intervals"] == 5 and line["slope"] == 0.0128
    assert [a["label"] for a in line["anchors"]] == ["低", "低"]
    assert [a["confirmed"][0]["confirmed"] for a in line["anchors"]] == ["2025-09-08", "2025-09-15"]
    test = line["tests"]["support"]
    assert test["first_probe"]["date"] == OBSERVE and test["invalid"]["date"] == REVEAL
    assert test["invalid"]["value"] == 1.1208 and test["at_creation"] == 1.0824
    assert "作画时" in line["tests"]["resistance"]["invalid"]["reason"]
    assert zone["tests"]["resistance"]["value"] == 0.91 and zone["tests"]["support"]["value"] == 0.908


def test_manual_rewind_hides_late_evidence(drawings):
    assert "manual_checks" not in chart(drawings, "2025-09-15")
    assert REVEAL not in base.dumps(chart(drawings, OBSERVE)["manual_checks"])
    assert chart(drawings, "2025-09-18")["manual_checks"][0]["tests"]["support"]["invalid"] is None
    drawings[0]["created_asof"] = "2025-09-11"
    a, b = chart(drawings)["manual_checks"][0]["anchors"]
    assert a["confirmed"] and b["confirmed"] == []


def test_price_equal_to_line_is_not_crossing(drawings):
    data = chart(drawings)
    data["bars"][-1]["close"] = 1.1208
    assert not inspect(data, drawings)[0]["tests"]["support"]["invalid"]


def test_late_or_unrecorded_drawing_cannot_backdate_signals(drawings):
    del drawings[0]["created_asof"]
    data = chart(drawings)
    data["bars"][10]["available_date"] = REVEAL
    line, zone = inspect(data, drawings)
    assert "缺少" in line["warning"] and "事后" in zone["warning"]
    for item in [line, zone]:
        assert not any(a["confirmed"] for a in item["anchors"])
        assert all(t["periods"] is None and t["invalid"] is None for t in item["tests"].values())


def test_nonpositive_extension_does_not_invent_break(drawings):
    drawings[0]["points"][1]["price"] = 0.001
    line = chart(drawings)["manual_checks"][0]
    assert "不为正" in line["warning"]
    assert all(t["value"] is None and t["invalid"] is None for t in line["tests"].values())
    assert reports.export("chart", chart(drawings))["id"]


def test_viewport_retained_and_reusable_report(drawings):
    r = chart(drawings, view={"viewport_end": OBSERVE, "window": 65}, freeze=OBSERVE)
    assert r["view"]["viewport_end"] == OBSERVE
    with pytest.raises(ValueError, match="视窗"):
        chart(drawings, asof=OBSERVE, view={"viewport_end": REVEAL})
    p = reports.export("chart", r)
    folder = Path(p["path"])
    files = json.loads((folder / "data.json").read_bytes())
    assert "--viewport-end " + OBSERVE in files["reproduce"] and "--annotations " in files["reproduce"]
    assert (folder / "chart.svg").read_text(encoding="utf8") == research.render(r)
    assert "作画观察日" in (folder / "report.md").read_text(encoding="utf8")
    args = {"symbol": base.SAMPLE, "period": "day"}
    assert _annotations(folder / "data.json", args) == drawings and args["revision"] == r["revision"]
    with pytest.raises(ValueError, match="版本"):
        _annotations(folder / "data.json", {**args, "revision": r["revision"] + 1})


@pytest.mark.parametrize(
    "kind", ["wrong-period", "wrong-code", "non-object", "missing", "wrong-format", "outside"]
)
def test_cli_annotations_reject_unrelated_inputs(drawings, kind):
    args = {"symbol": base.SAMPLE, "period": "day"}
    file = base.data_path() / "annotations.json"
    obj = {"symbol": base.SAMPLE, "period": "day", "drawings": drawings}
    if kind == "wrong-period":
        obj["period"] = "week"
    if kind == "wrong-code":
        obj["symbol"] = "SZ.ETF.159770"
    if kind == "non-object":
        obj = []
    if kind == "missing":
        del obj["drawings"]
    if kind == "wrong-format":
        file = file.with_suffix(".csv")
    file.write_text(base.dumps(obj), encoding="utf8")
    if kind == "outside":
        file = base.ROOT.parent / "unavailable.json"
    with pytest.raises(ValueError):
        _annotations(file, args)
