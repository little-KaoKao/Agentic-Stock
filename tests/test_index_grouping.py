"""Cross-market index identities, including same-day code-only observations."""

from stock.etf.analysis import _groups
from stock.etf.catalog import _align_labels


def _product(code, name, change):
    return {
        "index_code": code,
        "index": name,
        "previous": 100.0,
        "current": 100 + change,
        "delta": change,
        "comparable": True,
        "industry": "宽基",
    }


def test_one_index_one_group_conflicting_and_incomplete_labels():
    products = [
        _product("000852", "拟合指数 000852", 12),
        _product("000852", "中证1000指数", -6),
        _product("000300", "沪深300指数", 7),
        _product("000905", "旧名称", -21),
        _product("000905", "新名称", 9),
        _product("000123", "沪深300指数", 2),
        _product(None, "未分类", 14),
        dict(_product("000852", "另一种称呼", 30), comparable=False),
    ]
    rows = _groups(products, "index")
    assert len(rows) == 4
    by_id = {r["index_code"]: r for r in rows}
    a = by_id["000852"]
    assert a["name"] == "中证1000指数" and a["delta"] == 6 and a["count"] == 2 and a["pct"] == 3
    assert by_id["000905"]["name"] == "拟合指数 000905"
    assert by_id["000905"]["delta"] == -12
    assert by_id["000123"]["count"] == by_id["000300"]["count"] == 1


def test_dual_origin_retains_reference_and_time():
    sz = {
        "name": "产品甲",
        "index": "拟合指数 000852",
        "index_code": "000852",
        "raw_label": "拟合指数 000852",
        "source": "深市月报",
        "effective": "2026-11-04",
        "mapping_hash": "a",
    }
    sh = {
        "name": "产品乙",
        "index": "中证1000指数",
        "index_code": "000852",
        "source": "沪市产品资料",
        "effective": "2026-12-15",
        "mapping_hash": "b",
        "index_source": "中证资料",
    }
    _align_labels({("SZ", "159000"): sz})
    assert sz["index"] == "拟合指数 000852"
    _align_labels({("SH", "510000"): sh, ("SZ", "159000"): sz})
    assert sz["source"] == "深市月报" and sz["index_source"] == "中证资料" and sz["mapping_hash"] == "a"
    assert sz["index"] == sh["index"] and sz["raw_label"] == "拟合指数 000852"
    assert sz["effective"] == "2026-11-04"
    assert sz["index_label_evidence"] == {
        "effective": "2026-12-15",
        "source": "沪市产品资料",
        "hash": "b",
    }


def test_name_alone_cannot_create_a_mapping():
    entry = {"index": "拟合指数 000852", "index_code": "000852"}
    by_key = {
        1: entry,
        2: {"index": "中证1000指数", "index_code": None},
        3: {"index": "中证1000指数", "index_code": "000853"},
    }
    _align_labels(by_key)
    assert entry["index"] == "拟合指数 000852" and by_key[2]["index_code"] is None
