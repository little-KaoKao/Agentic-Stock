"""Local ETF detail exports use the visible session and the original disclosure fields."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from xml.etree.ElementTree import fromstring

import pytest

from stock import api, base, reports, research
from stock.__main__ import brief_summary
from stock.etf import factsheet, service
from tests.test_etf import AT, DAY, EARLIER, PREV, ROOT, Feed


@pytest.fixture
def local(monkeypatch):
    home = ROOT / ".cache" / "tests"
    home.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=home) as temp:
        monkeypatch.setenv("STOCK_DATA_DIR", temp)
        monkeypatch.setenv("STOCK_OFFLINE", "0")
        research.prepare()
        f = Feed()
        f.data["SH", PREV] = [("510300", "115.55")]
        f.data["SH", DAY] = [("510301", "100.30")]
        service._run(start=EARLIER, end=DAY, market="SH", current=AT, transport=f, catalog=False)
        monkeypatch.setenv("STOCK_OFFLINE", "1")
        yield api.build_app().test_client()


def post(client, route, **data):
    return client.post("/api/" + route, json=data, headers={"X-Stock": "local"})


def test_missing_last_day_no_carry_or_false_sale(local):
    params = {"code": "510300", "market": "SH", "start": EARLIER, "end": DAY}
    res = post(local, "detail", **params)
    assert res.status_code == 200
    r = res.json
    assert r["latest"] == PREV and r["end"] == DAY and r["coverage"]["reported"] == 2
    assert r["last_session"]["current"] is None and r["last_session"]["delta"] is None
    assert PREV in r["observations"][0] and "未将旧值结转" in r["observations"][0]
    assert brief_summary("detail", r)["last_session"] == r["history"][-1]
    assert "history" not in brief_summary("detail", r)
    assert res.headers["X-Stock-Revision"] == base.digest(r)
    response = post(
        local, "export", kind="detail", params=params, expected=res.headers["X-Stock-Revision"]
    )
    assert response.status_code == 200
    folder = Path(response.json["path"])
    exported = json.loads((folder / "data.json").read_bytes())
    assert exported["result"] == r
    assert "--start " + EARLIER + " --end " + DAY in exported["reproduce"]
    assert folder.is_relative_to(base.data_path())
    assert reports.listing()[0]["kind"] == "detail"
    assert "None" not in (folder / "report.md").read_text(encoding="utf8")
    assert post(local, "export", kind="detail", params=params, expected="outdated").status_code == 400
    assert len(reports.listing()) == 1


def test_new_code_no_baseline_no_amount_or_invented_line(local):
    r = post(local, "detail", code="510301", start=DAY, end=DAY).json
    a = r["history"][0]
    assert a["previous"] is None and a["estimated_amount"] is None and a["asset_bridge"] is None
    assert r["coverage"]["scale"] == 0 and not r["coverage"]["turnover"]
    svg = factsheet.graphic(r)
    assert "无已核实" in svg and "None" not in svg and "nan" not in svg
    assert len(fromstring(svg).findall(".//{http://www.w3.org/2000/svg}circle")) == 1
    report = reports.export("detail", r)
    assert Path(report["path"], "chart.svg").read_text(encoding="utf8") == svg


def test_earlier_report_does_not_reveal_later_absence(local):
    r = post(local, "detail", code="510300", start=EARLIER, end=PREV).json
    assert r["last_session"]["current"] == 115.55 and r["latest"] == PREV
    assert r["last_session"]["delta"] < 0
    assert DAY not in factsheet.graphic(r)
    assert all(DAY not in text for text in r["observations"])
    assert "未取得" not in r["observations"][0]
