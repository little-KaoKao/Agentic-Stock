"""Recheck original documents for bulk Shanghai NAV applicability. No fetch and no business writes."""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import sqlite3
import sys
from contextlib import closing
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
MANIFEST = "cbca7c8720830acc01df5e2545d4878008fcc2eafe900155823dff82ad1c31d9"
DB = ROOT / "data" / "etf" / "shares.sqlite3"


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def verify_hash(raw, sha):
    require(hashlib.sha256(raw).hexdigest() == sha, "原件摘要不一致，请重新核查")
    return raw


def originals(manifest):
    sources = {}
    for kind, folder in (
        ("sources", HERE / "sources"),
        ("sse_vol", HERE.parent / "volume-sh" / "sources"),
    ):
        for name, meta in manifest[kind].items():
            require(json.loads((folder / (name + ".json")).read_bytes()) == meta, "来源记录变化")
            raw = gzip.decompress((folder / (name + ".gz")).read_bytes())
            verify_hash(raw, meta["sha256"])
            require(len(raw) == meta["bytes"], "原件大小不符")
            sources[name] = raw.decode("utf8")
    return sources


def database_sources(manifest):
    from stock.etf import nav

    universe = {}
    with closing(sqlite3.connect(DB.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")

        def raw(sha):
            (blob,) = db.execute("SELECT payload FROM responses WHERE hash=?", (sha,)).fetchone()
            return verify_hash(gzip.decompress(blob), sha)

        for ref in manifest["sse_quantity"]:
            day = ref["day"]
            rows = json.loads(raw(ref["sha256"]))["result"]
            fields = {"STAT_DATE", "SEC_CODE", "SEC_NAME", "ETF_TYPE", "TOT_VOL", "NUM"}
            require(
                all(set(row) == fields and row["STAT_DATE"] == day for row in rows),
                "份额表字段或日期有变",
            )
            universe[day] = {row["SEC_CODE"] for row in rows}
            require(len(universe[day]) == len(rows) == ref["n"], "份额表数量或唯一性异常")
        dates, values = nav.parse(raw(manifest["daily_net"]["sha256"]))
    require(
        len(universe) == 19 and min(universe) == "2026-11-27" and max(universe) == "2026-12-23",
        "历史窗口异常",
    )
    require(
        dates == ["2026-12-25", "2026-12-24"] and not set(dates).intersection(universe),
        "最近两日净值表不能覆盖该窗口",
    )
    return universe, dates, values


def check_pcf(documents, manifest, values):
    from stock.etf import disclosures

    script = documents["pcf.js"]
    require(
        "search_fundInformation_2021.js" in documents["list.html"]
        and "js_etfList_new" in documents["list.html"],
        "清单页面异常",
    )
    fields = script.split("etfListParams: {", 1)[1].split("}", 1)[0]
    require(
        "COMMON_SSE_PL_ETFGGSGSHQD_L" in fields and "DATE" not in fields and "TRADING_DAY" not in fields,
        "清单参数变化",
    )
    for part in (
        "基金份额净值(元)",
        "最新公告日期",
        "res.NAV +",
        "beforeDate = res.PRE_TRADING_DAY",
        "html(beforeDate +",
    ):
        require(part in script, "净值日期或表头无法核实")
    require(
        documents["pcf-cross.json"] == documents["pcf-date-control.json"], "两次清单响应不同，应重新评估"
    )
    payload = json.loads(documents["pcf-cross.json"])
    rows = payload["result"]
    require(
        len(rows) == 25
        and len({r["FUNDID2"] for r in rows}) == 25
        and all(r["TRADING_DAY"] == "20261225" and "PRE_TRADING_DAY" not in r for r in rows),
        "日期或代码不符",
    )
    match_previous = sum("￥" + values[r["FUNDID2"]][3] == r["NAV"] for r in rows)
    match_same = sum("￥" + values[r["FUNDID2"]][2] == r["NAV"] for r in rows)
    require(match_previous == 25, "清单与上一日单位净值不符")
    ref = manifest["pcf_sample"]
    entry = json.loads((ROOT / ref["file"]).read_bytes())["pcf"]
    verify_hash(entry["body"].encode(), ref["sha256"])
    sample = disclosures._pcf(entry, "510300")
    require(
        (sample["day"], sample["nav_day"], sample["nav"]) == ("2026-12-25", "2026-12-24", 4.0073),
        "产品明细日期或单位不符",
    )
    require(next(r["NAV"] for r in rows if r["FUNDID2"] == "510300") == "￥4.0073", "列表与明细不一致")
    return {
        "class": "03",
        "page_items": len(rows),
        "reported_total": payload["pageHelp"]["total"],
        "control_trading_day": "2026-12-24",
        "returned_trading_day": "2026-12-25",
        "responses_identical": True,
        "same_as_1224_unit_nav": match_previous,
        "same_as_1225_unit_nav": match_same,
        "detail_510300": sample,
    }


def check_lof(documents, universe):
    script = documents["fund.js"].split("var fundNetWorth_new = {", 1)[1].split("init: function", 1)[0]
    require(
        "js_fundNetWorth_2022" in documents["lof.html"]
        and "LOF净值" in script
        and "SEARCH_DATE" in script,
        "LOF 报表定位失效",
    )
    payload = json.loads(documents["lof-1223.json"])
    rows = payload["result"]
    day = "2026-12-23"
    require(
        len(rows) == 25
        and all(r["ASSESS_DATE"] == day and r["PRODUCT_TYPE"] in ("11", "14") for r in rows),
        "LOF 控制样本不符",
    )
    matches = universe[day] & {r["FUND_CODE"] for r in rows}
    require(not matches, "重新评估基金类型")
    return {
        "assess_date": day,
        "page_items": len(rows),
        "reported_total": payload["pageHelp"]["total"],
        "sse_etf_size": len(universe[day]),
        "matched_on_page": len(matches),
    }


def check_managers(documents, values):
    pcf = documents["chinaamc-pcf.html"]
    require(
        "if (!code || !time) return" in pcf and "fundCode: code" in pcf and "queryDate: time" in pcf,
        "申赎清单查询参数变更",
    )
    require(
        "data.publish_date" in documents["chinaamc-etf.html"]
        and "front/es/fundInfo" in documents["chinaamc-etf.html"],
        "华夏列表有变",
    )
    require("/etf-list-search" in documents["ht-home.html"], "华泰柏瑞目录入口有变")
    ht = documents["ht-etf.html"]
    count = len(set(re.findall(r'<p class="etf-code">(\d{6})</p>', ht)))
    require(count == ht.count("#sgshqd") == 70, "管理人目录数量有变")
    sample = documents["chinaamc-588000.html"]
    require(
        'name="fundcode"  value="588000"' in sample
        and sample.index("单位净值") < sample.index("累计净值"),
        "管理人净值样本字段异常",
    )
    sequence = re.findall(
        r"<td>(20\d\d-\d\d-\d\d)</td>\s*<td><span>(\d+\.\d+)</span></td>\s*<td><span>(\d+\.\d+)</span></td>",
        sample,
    )
    by_date = {d: (unit, cumulative) for d, unit, cumulative in sequence}
    require(
        len(by_date) == len(sequence) == 20
        and by_date["2026-12-24"][0] == values["588000"][3]
        and by_date["2026-12-25"][0] == values["588000"][2],
        "管理人相邻两日核对不符",
    )
    day = "2026-12-23"
    unit, cumulative = by_date[day]
    close = json.loads(documents["d-588000-2026-12-23.json"])["result"][0]
    require(
        close["SEC_CODE"] == "588000" and date.fromisoformat(close["TX_DATE"]).isoformat() == day,
        "样本收盘日期有变",
    )
    require(
        (unit, cumulative, close["CLOSE_PRICE"]) == ("1.3197", "0.9165", "1.317"),
        "单位净值、累计净值或收盘价有变",
    )
    return {
        "huatai_pcf_product_links": count,
        "chinaamc_pcf_requires_code_and_day": True,
        "single_product": {
            "code": "588000",
            "day": day,
            "unit_nav": unit,
            "cumulative_nav": cumulative,
            "close_price": close["CLOSE_PRICE"],
            "checked_against_daily_net": ["2026-12-24", "2026-12-25"],
        },
    }


def main():
    manifest = json.loads(verify_hash((HERE / "manifest.json").read_bytes(), MANIFEST))
    docs = originals(manifest)
    universe, dates, values = database_sources(manifest)
    result = {
        "manifest_sha256": MANIFEST,
        "checks_passed": True,
        "reliable_historical_batch_found": False,
        "market": "SH",
        "first": min(universe),
        "last": max(universe),
        "days": len(universe),
        "shares_records": sum(map(len, universe.values())),
        "nav_snapshot_dates": dates,
        "pcf": check_pcf(docs, manifest, values),
        "lof": check_lof(docs, universe),
        "managers": check_managers(docs, values),
        "accepted_batch_rows": 0,
    }
    body = (json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode()
    target = HERE / "checks.json"
    if not target.exists() or target.read_bytes() != body:
        target.write_bytes(body)
    print(
        "Historical NAV search verified. Days:",
        len(universe),
        "Accepted bulk NAV rows:",
        result["accepted_batch_rows"],
    )


if __name__ == "__main__":
    main()
