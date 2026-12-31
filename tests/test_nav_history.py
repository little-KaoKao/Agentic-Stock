"""Optional historical unit NAV must not overwrite the fund or share record or mix dates."""

from __future__ import annotations

import json
import socket
import tempfile
from datetime import datetime
from decimal import Decimal

import pytest

from stock import base, etf
from stock.etf import nav, service, sh_nav, store, sz_nav
from stock.etf.sources import InvalidReport
from tests.test_etf import AT, DAY, EARLIER, PREV, ROOT, Feed
from tests.test_etf_enrichment import _nav_html, _xlsx
from tests.test_turnover import two_nav

T1 = "2026-12-26T13:00:00+08:00"
T2 = "2026-12-26T13:05:00+08:00"
FUTURE = "2100-12-26T15:00:00+08:00"


@pytest.fixture
def db(monkeypatch):
    folder = ROOT / ".cache" / "etf"
    folder.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=folder) as root:
        monkeypatch.setenv("STOCK_DATA_DIR", root)
        monkeypatch.setenv("STOCK_OFFLINE", "0")
        monkeypatch.setattr(socket, "create_connection", lambda *a, **kw: pytest.fail("offline only"))
        service._run(start=EARLIER, end=DAY, current=AT, transport=Feed(), catalog=False)
        monkeypatch.setenv("STOCK_OFFLINE", "1")
        with store.connection() as connection:
            yield connection


def regular(db, body=None):
    with store.locked(db) as owner:
        return nav.update_nav(db, owner, body=two_nav("3.1000") if body is None else body)


def sheet(value="3.2000", extra=False, **override):
    rows = [(PREV, "159770", "159770深", value), (EARLIER, "159770", "159770深", "3.2400")]
    if extra:
        rows.append(rows[0])
    fields = sz_nav.FIELDS
    m = {
        "catalogid": "1833",
        "name": "开放式基金净值",
        "tabkey": "tab1",
        "excel": "xlsx",
        "pageno": 1,
        "recordcount": len(rows),
        "pagecount": 1,
        "pagesize": 20,
        "subname": PREV,
        "cols": dict(zip(fields, sz_nav.COLUMNS)),
        "conditions": [
            {"name": k, "defaultValue": v}
            for k, v in (("txtDmorjc", ""), ("txtKsrq", EARLIER), ("txtZzrq", PREV))
        ],
    }
    m.update(override)
    return json.dumps([{"metadata": m, "data": [dict(zip(fields, r)) for r in rows]}]).encode(), _xlsx(
        [sz_nav.COLUMNS, *rows]
    )


def save_sz(db, value="3.2000", time=T1, **override):
    return sz_nav.ingest(db, EARLIER, PREV, *sheet(value, **override), time)


def curve(code="510300", name="沪深300ETF华泰柏瑞", early=3.24, current=3.1, event="", repeat=False):
    def row(day, v, flag=""):
        t = datetime.fromisoformat(day + "T00:00:00+08:00")
        return {"x": int(t.timestamp() * 1000), "y": v, "unitMoney": flag}

    rows = [row(EARLIER, early), row(PREV, 3.2), row(DAY, current, event)]
    if repeat:
        rows.append(rows[-1])
    return "".join(
        "var " + key + " = " + json.dumps(x) + ";"
        for key, x in [("fS_code", code), ("fS_name", name), ("Data_netWorthTrend", rows)]
    ).encode()


def save_sh(db, time=T1, **kwargs):
    return sh_nav.ingest(db, "510300", EARLIER, DAY, curve(**kwargs), time)


def test_rolling_page_does_not_rewind_or_take_a_future_column(db, monkeypatch):
    regular(db)
    prior = nav.load_nav(db, PREV)
    monkeypatch.setattr(base, "today", lambda: "2026-12-27")
    for raw in [
        two_nav("3.1100").replace(DAY.encode(), b"2026-12-28").replace(PREV.encode(), DAY.encode()),
        two_nav("3.1100").replace(PREV.encode(), EARLIER.encode()).replace(DAY.encode(), PREV.encode()),
        _nav_html(),
        _nav_html() + _nav_html(first=PREV, previous=EARLIER).replace(b"510300", b"159770"),
    ]:
        with pytest.raises(InvalidReport):
            regular(db, raw)
        assert nav.load_nav(db, PREV) == prior
    assert nav.load_nav(db, EARLIER) == ({}, None)


@pytest.mark.parametrize(
    "changes",
    [
        {"value": "0.0000"},
        {"value": "3.1"},
        {"value": "-1.0000"},
        {"value": "33,200.00"},
        {"extra": True},
        {"time": FUTURE},
        {"pagecount": 5},
        {"conditions": []},
        {"subname": DAY},
        {"catalogid": "1815"},
        {"name": "ETF规模"},
        {"recordcount": 200},
        {"excel": "xls"},
        {"tabkey": "tab2"},
        {"pageno": 2},
        {"time": "2026-12-23T20:00:00+08:00"},
    ],
)
def test_bad_sz_snapshot_preserves_valid_rows(db, changes):
    save_sz(db)
    saved = sz_nav.read(db, PREV)
    with pytest.raises(InvalidReport):
        save_sz(db, **changes)
    assert sz_nav.read(db, PREV) == saved


def test_sz_versions_and_conflict_suspend_two_intervals(db):
    regular(db)
    assert len(save_sz(db)["updated"]) == 2
    assert len(save_sz(db)["unchanged"]) == 2
    assert sz_nav.status(EARLIER, DAY)["matched"] == 2
    assert sz_nav.status(EARLIER, DAY)["days"][-1]["missing"] == ["159770"]
    r = save_sz(db, "3.2100", time=T2)
    assert r["updated"] == [PREV] and r["unchanged"] == [EARLIER]
    with pytest.raises(InvalidReport):
        save_sz(db)
    for tag in (DAY, PREV):
        item = etf.detail("159770", end=tag)["history"][-1]
        assert item["asset_bridge"] is None and "冲突" in item["estimate_note"]
        assert item["nav_conflicts"][0] == {
            "day": PREV,
            "daily": "3.2000",
            "additional": "3.2100",
            "unit": "元/份",
        }
    assert nav.load_nav(db, PREV)[0]["159770"][2] == "3.2000"
    assert save_sz(db, time=T2)["updated"] == [PREV]
    assert db.execute("SELECT count(*) FROM sz_nav WHERE day=?", (PREV,)).fetchone()[0] == 3
    assert not etf.detail("159770", end=DAY)["history"][-1]["nav_conflicts"]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"name": "非交易所基金"},
        {"name": "另一只ETF"},
        {"code": "510301"},
        {"early": 0},
        {"current": 3.25},
        {"early": -4},
        {"repeat": True},
        {"time": FUTURE},
        {"time": DAY},
        {"time": "bad-date"},
    ],
)
def test_bad_sh_curve_preserves_previous(db, kwargs):
    regular(db)
    save_sh(db)
    original = sh_nav.read(db, EARLIER)
    with pytest.raises(InvalidReport):
        save_sh(db, **kwargs)
    assert original == sh_nav.read(db, EARLIER)


def test_sh_only_uses_corroborated_curve_and_stops_at_event(db):
    with pytest.raises(InvalidReport):
        save_sh(db)
    regular(db)
    assert save_sh(db)["updates"] == 3 and save_sh(db)["updates"] == 0
    assert sh_nav.status("510300")["days"][0]["unit_nav"] == "3.24"
    assert save_sh(db, early=3.20, event="每份派现", time=T2)["updates"] == 2
    with pytest.raises(InvalidReport):
        save_sh(db)
    report = etf.analyze(end=DAY, market="SH")
    assert report["estimate"]["errors"] == {"历史净值含分红或折算标记": 1}
    row = etf.detail("510300", end=DAY)["history"][-1]
    assert (
        row["asset_bridge"] is None and row["nav"] is None and row["daily_nav"]["unit_nav"] == "3.1000"
    )
    assert save_sh(db, time=T2)["updates"] == 2
    assert etf.analyze(end=DAY, market="SH")["estimate"]["covered"] == 1


@pytest.mark.parametrize("code", ["510500", "510880"])
def test_sse_alias_requires_two_names_code_index_and_publication(code):
    a = nav.SH_NAMES[code]
    row = dict(a, mapping_source="verified")
    day = {code: [a["nav_name"], sh_nav.TYPE, "2.1234"]}
    v, err = nav._validate(row, day, day, start=PREV)
    assert v == Decimal("2.1234") and not err and row["nav_identity"]["sha256"] == a["sha256"]
    for k in ["name", "market", "raw_name", "index_code", "mapping_source"]:
        assert nav._validate({**row, k: ""}, day, day, start=PREV)[0] is None
    assert nav._validate(row, day, day, start="2025-01-01")[0] is None


def test_offline_controls_and_limits(db):
    with pytest.raises(ValueError):
        sz_nav.status("2026-10-01", DAY)
    with pytest.raises(ValueError):
        sh_nav.status("159770")
    with pytest.raises(ValueError):
        sh_nav.status("510300", refresh=True)
    r = sz_nav.status(PREV, DAY, refresh=True)
    assert not r["ok"] and r["matched"] == 0 and "error" in r["downloads"][0]
