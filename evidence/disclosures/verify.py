"""Offline verification of public ETF evidence. No research database is opened."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import sys
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from stock.etf import disclosures, sources

CODE, PREV, DAY = "588060", "2026-12-24", "2026-12-25"


def original(entry):
    raw = (HERE / entry["file"]).read_bytes()
    if entry["file"].endswith(".gz"):
        raw = gzip.decompress(raw)
    assert hashlib.sha256(raw).hexdigest() == entry["sha256"], entry["file"]
    return raw


def verify():
    manifest = json.loads((HERE / "manifest.json").read_bytes())
    assert manifest["market"] == "SH" and manifest["code"] == CODE
    records = manifest["files"]
    for entry in manifest["disclosure_snapshots"]:
        snapshot = json.loads(original(entry))
        assert snapshot["market"] == "SH" and snapshot["code"] == entry["code"]
        assert (snapshot["start"], snapshot["end"]) == (entry["start"], entry["end"])
        assert len(disclosures._announcements(snapshot, entry["code"])) == entry["count"]
        assert [p["sha256"] for p in snapshot["pages"]] == [p["sha256"] for p in entry["pages"]]
        if "pcf" in snapshot:
            assert disclosures._pcf(snapshot["pcf"], entry["code"])["sha256"] == entry["pcf"]["sha256"]
    shares = {}
    for day in (PREV, DAY):
        entry = records[day]
        page = sources.decode("SH", day, 1, original(entry))
        assert page.pages == 1 and len(page.rows) == page.total
        (row,) = [item for item in page.rows if item["code"] == CODE]
        assert json.loads(row["raw"]) == entry["original_row"]
        assert Decimal(entry["original_row"]["TOT_VOL"]) * 10000 == row["shares"]
        shares[day] = row["shares"]
    nav_payload = json.loads(original(records["nav"]))
    assert nav_payload["errorno"] == "20000"
    assert len(nav_payload["data"]) == int(nav_payload["totalrows"]) == 5
    assert all(row["FUNDCODE"] == CODE for row in nav_payload["data"])
    values = {row["NAVDATE"]: row for row in nav_payload["data"]}
    t, prior = values["20261225"], values["20261224"]
    assert t["PRENAVEDATE"] == prior["NAVDATE"] and t["PRENAVUNIT"] == prior["NAVUNIT"]
    dividend = json.loads(original(records["dividend"]))
    assert dividend["errorno"] == "20000" and int(dividend["totalrows"]) == 0
    direct_day_query = json.loads(original(records["empty_day"]))
    assert direct_day_query["pageHelp"]["total"] == 0 and direct_day_query["result"] == []

    recent = disclosures.lookup(CODE, end=DAY)
    one_day = disclosures.lookup(CODE, start=DAY, end=DAY)
    full = disclosures.lookup(CODE, start="2026-01-01", end=DAY)
    earlier = disclosures.lookup(CODE, end=PREV)
    positive = disclosures.lookup(CODE, start="2024-02-21", end="2024-02-21")
    assert all(
        result["ok"] and result["cached"] for result in (recent, one_day, full, earlier, positive)
    )
    assert full["count"] == 36 and recent["count"] == 4 and one_day["count"] == 0
    assert not [item for item in full["items"] if item["keywords"]]
    assert positive["items"][0]["keywords"] == ["申购", "赎回"]
    assert earlier["pcf"] is None
    pcf = one_day["pcf"]
    assert pcf["day"] == DAY and pcf["nav_day"] == PREV
    assert Decimal(str(pcf["nav"])) == Decimal(prior["NAVUNIT"])
    for day, nav_day in ((PREV, "2026-12-23"), (DAY, PREV)):
        html = original(records["gf_pcf_" + day[-2:]]).decode("utf-8")
        assert f"<title>上证科创({CODE})-({day})</title>" in html
        previous_info, current_info = html.split(f"<span>{day}日内容信息</span>")
        nav = values[nav_day.replace("-", "")]["NAVUNIT"]
        assert f"<span>{nav_day}日内容信息</span>" in previous_info
        assert f"基金份额净值(单位:元)：</th><td>{nav}</td>" in previous_info
        assert f"最小申购、赎回单位(单位:份)：</th><td>{pcf['unit']:,.2f}</td>" in current_info
        assert f"申购赎回的允许情况：</th><td>{pcf['permission']}</td>" in current_info
        assert "申购赎回模式：</th><td>沪市成分证券实物对价</td>" in current_info
    delta = shares[DAY] - shares[PREV]
    units, remainder = divmod(delta, pcf["unit"])
    assert (delta, units, remainder) == (10_200_000_000, 1700, 0)
    mechanical = Decimal(prior["NAVUNIT"]) * shares[PREV] / shares[DAY]
    return {
        "market": "SH",
        "code": CODE,
        "as_of": DAY,
        "mode": "offline",
        "shares": shares,
        "delta_shares": delta,
        "delta_wan": delta // 10000,
        "change_pct": str(round(Decimal(delta) * 100 / shares[PREV], 6)),
        "nav_cny": {PREV: prior["NAVUNIT"], DAY: t["NAVUNIT"]},
        "nav_change_pct_provider": t["DAYINCREMENTRATE"],
        "unit_shares": pcf["unit"],
        "delta_in_units": units,
        "remainder_shares": remainder,
        "hypothetical_nav_if_constant_assets_and_pure_conversion": str(round(mechanical, 4)),
        "pcf": pcf,
        "provider_pcf_urls": [records["gf_pcf_" + day[-2:]]["url"] for day in (PREV, DAY)],
        "announcements": {
            "archive_from": full["start"],
            "archive_until": full["end"],
            "count": full["count"],
            "keyword_hits": 0,
            "exact_day_count": one_day["count"],
            "recent_from": recent["start"],
            "recent_until": recent["end"],
            "recent": recent["items"],
            "prior_unit_change": positive["items"][0],
        },
        "observed": {
            "shares": {day: records[day]["seen"] for day in shares},
            "nav": records["nav"]["seen"],
            "announcements": full["observed"],
        },
        "conclusion": "份额变化已复核，成因待核。不能由对应单位数确认申购笔数、买方或现金流。",
    }


def verify_sz():
    manifest = json.loads((HERE / "sz-manifest.json").read_bytes())
    assert manifest["market"] == "SZ" and manifest["method"] == "POST"
    independent = json.loads(original(manifest["crosscheck_50"]))
    assert independent["announceCount"] == 42
    page_lengths = []
    for entry in manifest["snapshots"]:
        snapshot = json.loads(original(entry))
        assert snapshot["market"] == entry["market"] == "SZ"
        assert snapshot["code"] == entry["code"]
        assert (snapshot["start"], snapshot["end"]) == (entry["start"], entry["end"])
        assert len(disclosures._announcements(snapshot, entry["code"])) == entry["count"]
        assert [{k: v for k, v in pg.items() if k != "body"} for pg in snapshot["pages"]] == entry[
            "pages"
        ]
        if entry["code"] == "159895" and entry["start"] == "2026-01-01":
            pages = [json.loads(page["body"])["data"] for page in snapshot["pages"]]
            page_lengths = [len(page) for page in pages]
            assert [item for page in pages for item in page] == independent["data"]
    assert page_lengths == [25, 17]
    recent = [disclosures.lookup(code, start="2026-11-25", end=DAY) for code in ("159770", "159895")]
    assert all(item["ok"] and item["cached"] and item["pcf"] is None for item in recent)
    assert [item["count"] for item in recent] == [3, 11]
    assert disclosures.lookup("159770", start=DAY, end=DAY)["count"] == 0
    listing_end, split = manifest["manual_checks"]
    assert any(
        row["date"] == listing_end["announced"] and "终止上市" in row["keywords"]
        for row in recent[1]["items"]
    )
    before, after = [disclosures.lookup("159538", end=day) for day in ("2026-07-16", "2026-07-17")]
    assert before["ok"] and after["ok"]
    assert not any("拆分结果" in row["title"] for row in before["items"])
    split_items = [i for i in after["items"] if "拆分" in i["keywords"]]
    assert [i["date"] for i in split_items] == [split["announced"], "2026-07-13"]
    assert split_items[0]["url"] == split["url"] and "拆分结果" in split_items[0]["title"]
    assert split["after_shares"] == 2 * split["before_shares"]
    assert Decimal(split["after_nav_cny"]) * 2 == Decimal(split["before_nav_cny"])
    return {
        "market": "SZ",
        "mode": "offline",
        "pcf": None,
        "pagination_check": {"lengths": page_lengths, "matches_separate_query": True},
        "recent": [
            {k: result[k] for k in ["code", "start", "end", "observed", "count", "items"]}
            for result in recent
        ],
        "split_titles": split_items,
        "manual_checks": manifest["manual_checks"],
        "note": manifest["note"],
    }


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("请使用默认模式运行以保留校验。")
    parser = argparse.ArgumentParser()
    parser.add_argument("--market", choices=["SH", "SZ"], default="SH")
    market = parser.parse_args().market
    temp = ROOT / ".cache" / "disclosures"
    temp.mkdir(parents=True, exist_ok=True)
    with (
        TemporaryDirectory(dir=temp) as folder,
        patch.dict(os.environ, {"STOCK_DATA_DIR": folder, "STOCK_OFFLINE": "1"}),
    ):
        print(json.dumps(verify_sz() if market == "SZ" else verify(), ensure_ascii=False, indent=2))
