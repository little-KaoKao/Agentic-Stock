"""Offline normalization and provenance checks at the boundary between volume, shares and NAV."""

from __future__ import annotations

import json
import socket
import tempfile

import pytest

from stock import etf, network
from stock.etf import nav, service, store
from stock.etf import turnover as t
from stock.etf.sources import InvalidReport
from tests.test_etf import AT, DAY, PREV, ROOT, Feed
from tests.test_etf_enrichment import _nav_html, _xlsx

STAMP = "2026-12-26T06:00:00+08:00"


def two_nav(current):
    # Both exchange fixtures are active. Cover both codes so this exercises valuation,
    # not the minimum coverage safeguard.
    text = _nav_html(current=current, prior="3.2000").decode("gb18030")
    body = text[text.index('<tr id="tr510300"') : text.index("</table>")]
    return text.replace(
        "</table>",
        body.replace("510300", "159770").replace("沪深300ETF华泰", "机器人ETF天弘") + "</table>",
    ).encode("gb18030")


@pytest.fixture
def markets(monkeypatch):
    folder = ROOT / ".cache" / "etf"
    folder.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=folder) as p:
        monkeypatch.setenv("STOCK_DATA_DIR", p)
        monkeypatch.setenv("STOCK_OFFLINE", "0")
        monkeypatch.setattr(socket, "create_connection", lambda *a, **kw: pytest.fail("offline test"))
        service._run(start=PREV, end=DAY, market=None, current=AT, transport=Feed(), catalog=False)
        monkeypatch.setenv("STOCK_OFFLINE", "1")
        with store.connection() as db:
            yield db


def sh(vol="35.27", **changes):
    row = {
        "SEC_CODE": "510300",
        "TX_DATE": "20261225",
        "DATE_TYPE": "D",
        "SEC_NAME": "510300沪",
        "CLOSE_PRICE": "3.124",
    }
    for suffix, q in (("VOL", vol), ("AMT", "119.98")):
        row["TRADE_" + suffix] = q
        for k in ("LOW_", "HIGH_"):
            row[k + suffix] = q
            row[k + suffix + "_DATE"] = "20261225"
    row.update(changes)
    return json.dumps(
        {"sqlId": t.SH_REPORT, "actionErrors": [], "fieldErrors": {}, "result": [row]}
    ).encode()


def sz(**params):
    fields = dict(zip(t.SZ_KEYS, t.SZ_COLS))
    row = (DAY, "159770", "159770深", "0.955", "0.9", "0.960", "0.875", "0.932", "-2.5", "0.00", "0.00")
    data = dict(zip(t.SZ_KEYS, row))
    m = {
        "catalogid": "1815_stock_snapshot",
        "tabkey": "tab2",
        "name": "基金行情",
        "subname": DAY + "至" + DAY,
        "pageno": 1,
        "footer": "所有交易方式汇总值",
        "cols": fields,
        "pagesize": 10,
        "recordcount": 1,
        "excel": "xlsx",
        **params,
    }
    return json.dumps([{"metadata": m, "data": [data]}]).encode(), row


def test_ingest_revision_reactivation_and_unknown_day(markets):
    db = markets
    for index, quantity in enumerate(("0", "0", "1.02", "0"), 1):
        result = t.ingest(db, "SH", "510300", DAY, DAY, sh(quantity), STAMP)
        assert result["revised"] == int(index in (3, 4))
        assert result["unchanged"] == int(index == 2)
    v = t.lookup("510300", end=DAY)["turnover"]
    assert (v["version"], v["volume"], v["amount"]) == (3, 0, 1199800)
    assert v["raw_volume_unit"] == "万份" and v["volume_unit"] == "份"
    assert t.lookup("510300", end=PREV)["turnover"] is None
    with pytest.raises(InvalidReport):
        t.ingest(db, "SH", "510300", DAY, DAY, sh("3"), "2026-12-25T23:55:01+08:00")
    assert t.lookup("510300", end=DAY)["turnover"] == v
    assert etf.detail("510300", end=DAY)["history"][-1]["delta"] == 1
    with pytest.raises(network.OfflineError):
        t.lookup("510300", end=DAY, refresh=True)
    assert t.lookup("510300", end=DAY)["turnover"] == v


def test_same_day_shares_nav_volume_asset_numbers(markets):
    db = markets
    t.ingest(db, "SH", "510300", DAY, DAY, sh(), STAMP)
    with store.locked(db) as owner:
        nav.update_nav(db, owner, body=two_nav("3.1000"))
    item = etf.detail("510300", end=DAY)["history"][-1]
    assert item["turnover"]["volume"] == 352700 and item["turnover"]["amount"] == 1199800
    assert item["premium_pct"] == round((3.124 / 3.1 - 1) * 100, 6)
    a = item["asset_bridge"]
    assert (a["scale_start"], a["scale_end"], a["scale_change"]) == (396.8, 387.5, -9.3)
    assert (a["share_effect"], a["nav_effect"], a["residual"]) == (3.1, -12.4, 0)
    assert item["estimated_amount"] == 3.1
    latest = etf.analyze(end=DAY, market="SH")["products"][0]
    assert "asset_bridge" not in latest and "turnover" not in latest


@pytest.mark.parametrize(
    "error",
    [
        {"SEC_NAME": "无关产品"},
        {"SEC_CODE": "000123"},
        {"TX_DATE": "20261224"},
        {"DATE_TYPE": "M"},
        {"LOW_AMT_DATE": "20251225"},
        {"TRADE_VOL": "-1.11"},
        {"TRADE_AMT": None},
        {"CLOSE_PRICE": "NaN"},
        {"HIGH_VOL": "4.00"},
    ],
)
def test_sh_quarantine_does_not_change_good_day(markets, error):
    t.ingest(markets, "SH", "510300", DAY, DAY, sh(), STAMP)
    with pytest.raises(InvalidReport):
        t.ingest(markets, "SH", "510300", DAY, DAY, sh(**error), STAMP)
    assert t.lookup("510300", end=DAY)["turnover"]["version"] == 1


@pytest.mark.parametrize(
    "bad", ["", "1e3", "-1", "1,2", "1,2.3", "1.123", "1.1份", "1,2000", "０.００", None, 0.0]
)
def test_convert_reject_bad_units(bad):
    with pytest.raises(InvalidReport):
        t._integer(bad)


def test_sz_validate_workbook_and_json_zero(markets):
    meta, row = sz()
    book = _xlsx([t.SZ_COLS, row])
    saved = t.ingest(markets, "SZ", "", DAY, DAY, book, STAMP, meta=meta)
    assert saved["inserted"] == 1
    x = t.lookup("159770", end=DAY)["turnover"]
    assert (x["volume"], x["amount"], x["locator"]) == (0, 0, "基金行情!J2:K2")
    assert t.ingest(markets, "SZ", "159770", DAY, DAY, meta, STAMP)["unchanged"] == 1
    for other in (
        sz(recordcount=2)[0],
        sz(tabkey="tab1")[0],
        sz(footer="其他口径")[0],
        sz(subname=DAY)[0],
    ):
        with pytest.raises(InvalidReport):
            t.ingest(markets, "SZ", "159770", DAY, DAY, other, STAMP)
    with pytest.raises(InvalidReport):
        t.ingest(
            markets,
            "SZ",
            "",
            DAY,
            DAY,
            _xlsx([t.SZ_COLS, (*row[:-2], "1.33", "0.00")]),
            STAMP,
            meta=meta,
        )
    assert t.lookup("159770", end=DAY)["turnover"] == x


def test_wrong_market_and_pinned_day_do_not_download(markets, monkeypatch):
    monkeypatch.setattr(t, "fetch", lambda *a, **kw: pytest.fail("must validate before a request"))
    for code, market, day in (
        ("510300", "SZ", DAY),
        ("159770", None, "2026-12-26"),
        ("510300?q", None, DAY),
        ("999999", None, DAY),
        ("159770", "other", DAY),
        ("510300", "SH", "bad"),
    ):
        with pytest.raises(ValueError):
            t.lookup(code, market, day, refresh=True)


def test_mismatch_retains_shares_without_asset_inference(markets):
    db = markets
    t.ingest(db, "SH", "510300", DAY, DAY, sh(), STAMP)
    with store.locked(db) as owner:
        nav.update_nav(db, owner, body=two_nav("0.5000"))
    item = etf.detail("510300", end=DAY)["history"][-1]
    assert item["asset_bridge"] is None and item["nav"] is None and item.get("premium_pct") is None
    assert item["turnover"]["close"] == 3.124 and item["current"] == 125
    assert "跳变" in item["estimate_note"]
