"""Cross-check merged product metadata and daily totals against the read-only official observations."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from collections import Counter
from contextlib import closing, contextmanager
from decimal import Decimal
from unittest.mock import patch

from verify import HERE, ROOT, check, write

sys.path.insert(0, str(ROOT))
os.environ["STOCK_OFFLINE"] = "1"


@contextmanager
def readonly():
    path = ROOT / "data" / "etf" / "shares.sqlite3"
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.row_factory = sqlite3.Row
        yield db


def observations():
    daily = {}
    with readonly() as db:
        for row in db.execute(
            """SELECT day,market,code,shares FROM current_data
               WHERE day BETWEEN '2026-11-27' AND '2026-12-25' ORDER BY day,market,code"""
        ):
            day, market, code, qty = row
            daily.setdefault(day, {})[market, code] = qty
    check(len(daily) == 21, "两市参考交易日数有变")
    return daily


def row_check(maps, candidates, stamp):
    count = 0
    for product in candidates:
        data = maps.get(("SH", product["code"]))
        if stamp < product["effective"]:
            check(not data, "较晚披露的目标提前出现")
            continue
        code = product["index_code"]
        check(
            data and data["index_code"] == code and data["listed"] == product["listed"],
            "目标或上市日匹配失败",
        )
        if stamp < "2026-12-25":
            for key, original in (
                ("mapping_hash", "sha256"),
                ("effective", "effective"),
                ("source", "source"),
            ):
                check(data[key] == product[original], "证据来源不一致")
            check(not data["snapshot"], "历史手工取证不能代替当日名录")
        else:
            check(data["snapshot"], "完整名录应优先")
        count += 1
    return count


def group_check(daily, start, end, report):
    items = Counter()
    shares = Counter()
    for product in report["products"]:
        if not product["comparable"] or not product["index_code"]:
            continue
        key = product["market"], product["code"]
        target = product["index_code"]
        items[target] += 1
        shares[target] += daily[end][key] - daily[start][key]
    found = report["indices"]
    by_code = {r["index_code"]: r for r in found}
    duplicates = Counter(r["index_code"] for r in found)
    split = sorted(c for c, n in duplicates.items() if n > 1)
    check(not split, f"{end} 同代码拆组 {split}")
    check(set(by_code) == set(items), f"{end} 跟踪指数分组遗漏")
    for code, x in by_code.items():
        check(x["count"] == items[code], f"{end} {code} 产品计数不一致")
        check(Decimal(str(x["delta"])) * 10000 == shares[code], f"{end} {code} 日差不一致")
    return by_code


def label_check(maps, stamp):
    # Name evidence must already exist on the requested day. The assignment
    # itself must use the product's own disclosure; never a peer's roster.
    eligible = {
        (p["index_code"], p["index"], p["effective"], p["source"], p["mapping_hash"])
        for p in maps.values()
        if p.get("index_code") and not p.get("index_label_evidence") and p["effective"] <= stamp
    }
    linked = 0
    for product in maps.values():
        alias = product.get("index_label_evidence")
        if not alias:
            continue
        code = product["index_code"]
        key = (code, product["index"], alias["effective"], alias["source"], alias["hash"])
        check(key in eligible, f"{stamp} {code} 引用当日不可见的名称依据")
        check(product["raw_label"] == "拟合指数 " + code, "替换了已有正式名称")
        linked += 1
    if stamp in ("2026-12-04", "2026-12-07"):
        data = maps["SZ", "159202"]
        title = "拟合指数 HSIII" if stamp == "2026-12-04" else "恒生互联网科技业指数"
        check(data["index"] == title, "恒生指数名称跨日期误用")
    return linked


def main():
    from stock.etf import analysis

    candidates = json.loads((HERE / "candidates.json").read_bytes())
    focus = json.loads((HERE.parent / "old-nav-focus/mapping/candidates.json").read_bytes())
    check([(x["code"],x["index_code"]) for x in focus]==[("561630","932315")],"本次额外验证 561630")
    candidates.extend(focus)
    before = json.loads((HERE / "same-code-before.json").read_bytes())
    daily = observations()
    days = list(daily)
    summary = {}
    repaired = {}
    underlying = {}
    with patch.object(analysis, "connection", readonly):
        for i, stamp in enumerate(days):
            with readonly() as db:
                maps, catalog = analysis.mappings(db, stamp)
            if stamp < "2026-12-25":
                check("SH" not in catalog, "较晚的名录泄漏到过去")
            count = row_check(maps, candidates, stamp)
            summary[stamp] = {"verified_products": count, "labels": label_check(maps, stamp)}
            if not i:
                continue
            start = days[i - 1]
            report = analysis.analyze(start=start, end=stamp)
            check(report["ok"] and report["start"] == start and report["end"] == stamp, "交易日期不一致")
            grouped = group_check(daily, start, stamp, report)
            summary[stamp]["verified_index_groups"] = len(grouped)
            if stamp == "2026-12-24":
                for code, parts in before["split_codes"].items():
                    r = grouped[code]
                    additions = [("SH",p["code"]) for p in focus if p["index_code"]==code]
                    added = sum(daily[stamp][k]-daily[start][k] for k in additions)
                    if additions:
                        check(added == -1000000,"561630 原始日差有变")
                    check(sum(x["count"] for x in parts)+len(additions) == r["count"], code + " 样本数量变化")
                    check(
                        sum(Decimal(str(x["delta"])) for x in parts)+Decimal(added)/10000 == Decimal(str(r["delta"])),
                        code + " 净额变化",
                    )
                    repaired[code] = {k: r[k] for k in ("name", "count", "delta")}
                    contribution = {}
                    for market in ("SH", "SZ"):
                        subset = [
                            (market, p["code"])
                            for p in report["products"]
                            if p["comparable"] and p["market"] == market and p["index_code"] == code
                        ]
                        difference = sum(daily[stamp][k] - daily[start][k] for k in subset)
                        contribution[market] = {"count": len(subset), "delta": difference / 10000}
                    underlying[code] = contribution
    outcome = {
        "ok": True,
        "unit": "万份",
        "note": "逐日汇总每条可比明细，日差直接使用两端只读数据库的整数份额。未以产品简称合并。",
        "pairs": len(days) - 1,
        "products_checked": sum(row["verified_products"] for row in summary.values()),
        "labels_checked": sum(row["labels"] for row in summary.values()),
        "group_checks": sum(row.get("verified_index_groups", 0) for row in summary.values()),
        "cross_market_2026_12_24": repaired,
        "per_market_2026_12_24": underlying,
        "daily": summary,
    }
    outcome["supplement"] = "另核对 561630。12 月 24 日 932315 在原两只基础上增加一只，贡献 -100 万份。"
    write("with-supplements.json", outcome)
    print(
        outcome["products_checked"],
        "product/date matches,",
        outcome["labels_checked"],
        "name references,",
        outcome["group_checks"],
        "daily index checks",
    )
    print(repaired)


if __name__ == "__main__":
    main()
