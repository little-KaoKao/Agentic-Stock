"""A watch list is not a portfolio, and a fund class is not a second target ETF."""

from stock import desk, dividend, feeder


def watched(*ids):
    return [{"id": uid, "code": uid.split(".")[2], "name": "示例"} for uid in ids]


def report(target="SH.ETF.510300", index="000300", end="2026-12-25", count=30, **changes):
    market, _, code = target.split(".")
    row = {
        "market": market,
        "code": code,
        "name": "样本",
        "delta": 34380.0,
        "pct": 0.5071,
        "comparable": True,
        "current": 6814668.77,
        "index_code": index,
        "index": "测试",
        "industry": "宽基",
        "status": "可比",
        "effective": end,
        "mapping_source": "当日名录",
        **changes,
    }
    return {
        "ok": True,
        "end": end,
        "products": [row],
        "indices": [
            {"index_code": index, "count": count, "delta": 209290.0, "pct": 0.71, "name": "测试"}
        ]
        if index
        else [],
    }


def test_exact_contract_and_direct_merged():
    links = desk._connections(watched("SH.ETF.510300", dividend.NAV), report())
    assert len(links["products"]) == 1 and not links["unknown"]
    row = links["products"][0]
    assert row["other_delta"] == 174910 and row["group"]["count"] == 30
    assert [r["direct"] for r in row["related"]] == [True, False]
    assert row["related"][1]["document"] == dividend.CONTRACT["date"]
    assert row["related"][1]["url"] == dividend.CONTRACT["url"]


def test_multiple_fund_classes_preserve_identity_with_one_total():
    links = desk._connections(
        watched(*feeder.CLASSES.values(), feeder.PRODUCT["target"]),
        report(feeder.PRODUCT["target"], "931468", delta=2.0301),
    )
    assert not links["unknown"]
    (row,) = links["products"]
    assert [r["code"] for r in row["related"]] == ["016440", "016441", "159758"]
    assert row["other_delta"] == 209287.9699


def test_missing_date_or_changed_index_do_not_project_later_mapping():
    ids = watched(dividend.NAV, "SH.ETF.510300")
    for data in (report(end="2026-11-26"), report(index=None), report(index="000510")):
        links = desk._connections(ids, data)
        assert [x["id"] for x in links["unknown"]] == [dividend.NAV]
        assert len(links["products"][0]["related"]) == 1
    assert not desk._connections(ids, report(end="2026-11-27"))["unknown"]


def test_no_inferences_from_case_or_csv_and_no_missing_as_zero():
    links = desk._connections(
        watched("SH.ETF.510300.CASE", "CSV.ETF.510300", dividend.NAV), report(current=None)
    )
    assert len(links["unknown"]) == 3 and links["products"] == []
    assert not desk._connections(watched(dividend.NAV), {"ok": False})["products"]
    for data in (report(count=1), report(comparable=False, delta=None), report(index=None)):
        (row,) = desk._connections(watched("SH.ETF.510300"), data)["products"]
        assert row["other_delta"] is None
