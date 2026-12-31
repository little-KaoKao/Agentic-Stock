"""Offline first-release reconciliation. Compare raw coverage to dated classifications."""

from __future__ import annotations

import os
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
os.environ["STOCK_OFFLINE"] = "1"
from stock import base, dividend, index_history
from stock.etf import analyze
from stock.etf.calendar import trading_days
from stock.etf.catalog import mappings
from stock.etf.store import connection


def search_day(code, day):
    with connection() as db:
        return mappings(db, day)[0].get(("SH", code), {}).get("index_code")


def main():
    dates = trading_days("2026-11-27", "2026-12-25")
    result = {
        "at": base.now(),
        "dates": [],
        "official_reference": [],
        "scope": "首版验收固定日期。重新获取到修订时应人工核对差异。",
    }
    for day in dates:
        subset = analyze(end=day)
        assert subset["end"] == day and not subset["retrospective"]
        indices = {r["index_code"]: r for r in subset["indices"]}
        assert len(indices) == len(subset["indices"])
        assert sum(r["count"] for r in indices.values()) == sum(
            bool(p["index_code"]) and p["comparable"] for p in subset["products"]
        )
        if day == "2026-12-24":
            assert (indices["000510"]["count"], indices["000510"]["delta"]) == (22, -57300)
            assert (indices["000852"]["count"], indices["000852"]["delta"]) == (9, 43800)
            result["pooled_indices"] = {code: indices[code] for code in ("000510", "000852")}
        coverage = {}
        with connection() as db:
            active, roster = mappings(db, day)
            assert all(x["effective"] <= day for x in active.values())
            count = Counter(
                row["market"]
                for row in db.execute("SELECT market FROM current_data WHERE day=?", (day,))
            )
        for market, m in subset["markets"].items():
            assert m["received"] == count[market]
            assert not m["scope_known"] or roster[market]["day"] == day
            assert m["scope_known"] or m["pending"] is None
            products = [
                p for p in subset["products"] if p["market"] == market and p["current"] is not None
            ]
            indexed = [p for p in products if p["index_code"]]
            known = [p for p in products if p["industry"] != "未分类"]
            assert len(indexed) + m["unknown_index"] == len(products) == m["received"]
            assert len(known) + m["unclassified"] == len(products)
            coverage[market] = {
                "received": len(products),
                "indexed": len(indexed),
                "grouped": len(known),
                "roster_known": m["scope_known"],
                "comparable": m["comparable"],
                "evidence": dict(Counter(p["mapping_kind"] for p in indexed)),
            }
        result["dates"].append({"day": day, "markets": coverage, "overlaps": subset["exceptions"]})
    assert (
        len(dates) == 21
        and sum(v["received"] for d in result["dates"] for v in d["markets"].values()) == 36239
    )
    prior = result["dates"][-2]["markets"]
    assert prior["SH"]["indexed"] == 93 and prior["SZ"]["indexed"] == 769
    assert result["dates"][0]["markets"]["SH"]["indexed"] == 92
    assert search_day("561630", "2026-12-24") == "932315"
    assert search_day("513330", "2026-12-04") is None
    assert search_day("513330", "2026-12-07") == "HSIII"
    assert search_day("515450", "2026-11-27") == "SPCLLHCP"
    assert (
        subset["exceptions"] == {"新上市": 1}
        and subset["total"]["count"] == 1737
        and subset["total"]["delta"] == 1266189.89
    )
    missing = [p for p in subset["products"] if not p["index_code"] and p["current"] is not None]
    result["no_unique_index"] = dict(
        Counter("简称含主动ETF" if "主动ETF" in p["name"] else p["industry"] for p in missing)
    )
    assert len(missing) == 30 and result["no_unique_index"]["简称含主动ETF"] == 18
    for mode in ("tri", "price"):
        v = dividend.compare(end=dates[-1], mode=mode)
        assert len(v["curve"]) == 601 and not v["holes"]
        assert v["sources"]["932315"]["close_only"] == (166 if mode == "price" else 0)
        assert v == dividend.compare(
            end=dates[-1],
            mode=mode,
            revisions=v["revisions"],
            price_revisions=v["price_revisions"],
            aux_versions=v["aux_versions"],
            history_versions=v["history_versions"],
        )
        result[mode] = {"rows": len(v["curve"]), "summary": v["summary"], "sources": v["sources"]}
    import json

    independently_checked = json.loads(
        (ROOT / "evidence" / "valuation-proof" / "history.json").read_text(encoding="utf-8")
    )
    for x in v["fundamentals"]["valuations"]:
        h = x["history"]
        actual = h["rows"]
        other = independently_checked[h["code"]]["rows"]
        assert len(actual) == len(other)
        assert {x["date"]: x["value"] for x in actual} == other
        result["official_reference"].append({k: z for k, z in h.items() if k != "rows"})
        if h.get("since_change"):
            assert index_history.weight_evidence(h["code"], h["since_change"]["date"])
    result["ok"] = True
    from stock.etf import search

    old = search("562730", end="2026-12-24")
    new = search("562730", end="2026-12-25")
    assert old["available"] and old["count"] == 0 and new["count"] == 1
    combined = [
        entry["id"]
        for offset in range(0, 1738, 200)
        for entry in search(end=dates[-1], offset=offset, limit=200)["items"]
    ]
    assert len(combined) == len(set(combined)) == 1738
    assert search("天弘 机器人", end=dates[-1])["items"][0]["id"] == "SZ.ETF.159770"
    assert search("中证机器人", end=dates[-1])["count"] == 10
    result["search"] = {"all_unique": len(combined), "new_listing_absent_before": True, "tokens": True}
    path = ROOT / "evidence" / "delivery" / "coverage.json"
    path.write_text(base.dumps(result, True), encoding="utf8")
    print(
        "21 sessions reconciled. 2770 independent references matched. Full returns and price comparison both 601 days."
    )


if __name__ == "__main__":
    main()
