"""Reconstruct a fixed seven-product NAV set without fetching or executing external code."""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import sqlite3
from contextlib import closing
from datetime import date, datetime
from decimal import Decimal

from sample import CST, HERE, PRODUCTS, ROOT, URL, literals

MANIFEST = "7b38c69a4e25efab5875f62e1fabe322e5de5dc25d58aab9a4cd2b768b20949e"
REFERENCES = "109e9b4b33e012fbee1a12d3c638a0a25b4942d9e176cf8276f9f03bcb8c709f"
CANDIDATES = "ab2066e4885a00424e9a6dd6acda4403e5ac8a9b55e23d993a3303d36318ddff"
DB = ROOT / "data" / "etf" / "shares.sqlite3"


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def check_hash(raw, sha):
    require(hashlib.sha256(raw).hexdigest() == sha, "原件摘要不符")
    return raw


def dump(name, data, sha=None):
    body = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()
    if sha:
        check_hash(body, sha)
    file = HERE / name
    if not file.exists() or file.read_bytes() != body:
        file.write_bytes(body)


def check_sources():
    manifest = json.loads(check_hash((HERE / "manifest.json").read_bytes(), MANIFEST))
    refs = json.loads(check_hash((HERE / "references.json").read_bytes(), REFERENCES))
    attempts = json.loads((HERE / "attempts.json").read_bytes())
    require(tuple(manifest) == tuple(attempts) == PRODUCTS, "固定 7 只样本清单异常")
    last = None
    for code, m in manifest.items():
        require(
            m == {**attempts[code], "file": "public/" + code + ".js.gz"}
            and m["url"] == URL.format(code),
            "清单路径或代码不符",
        )
        start, end = (datetime.fromisoformat(m[f]) for f in ("started", "fetched"))
        require(
            start <= end and (not last or (start - last).total_seconds() >= 3), "访问间隔或时间戳不符"
        )
        last = end
    return manifest, refs


def anchors(refs):
    from stock.etf import nav, sources

    def raw(ref):
        (blob,) = db.execute("SELECT payload FROM responses WHERE hash=?", (ref["sha256"],)).fetchone()
        return check_hash(gzip.decompress(blob), ref["sha256"])

    with closing(sqlite3.connect(DB.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        dates, day_table = nav.parse(raw(refs["nav"]))
        require(dates == ["2026-12-25", "2026-12-24"], "日净值表日期不匹配")
        for i, d in enumerate(dates):
            (entries,) = db.execute(
                "SELECT entries FROM nav_batches WHERE day=? AND hash=?", (d, refs["nav"]["sha256"])
            ).fetchone()
            values = json.loads(entries)
            for code in PRODUCTS:
                name, kind, now, prev = day_table[code]
                require(values[code] == [name, kind, (now, prev)[i]], "日净值表与原件有差异")
        data = json.loads(raw(refs["catalogue"]))["result"]
        products = {r["fundCode"]: r for r in data if r["fundCode"] in PRODUCTS}
        require(len(products) == len(PRODUCTS), "沪市名录缺失目标产品")
        for d, meta in refs["daily_sh"].items():
            page = sources.decode("SH", d, 1, raw(meta))
            filtered = {r["code"]: r for r in page.rows if r["code"] in PRODUCTS}
            require(page.pages == 1 and set(filtered) == set(PRODUCTS), "份额原件缺目标产品或日期")
            require(
                all(row["name"] == products[c]["fundAbbr"] for c, row in filtered.items()),
                "日表简称发生变化",
            )
    days = sorted(refs["daily_sh"])
    require(len(days) == 21 and days[0] == "2026-11-27" and days[-1] == "2026-12-25", "日期窗口不符")
    matched_nav = {d: {c: day_table[c][2 + i] for c in PRODUCTS} for i, d in enumerate(dates)}
    return days, products, matched_nav, day_table


def read_points(raw, code):
    text = raw.decode("utf-8-sig")
    name, selected = literals(raw, code)
    require(
        "/*单位净值走势 equityReturn-净值回报 unitMoney-每份派送金*/var Data_netWorthTrend" in text,
        "原件单位标记不符",
    )
    for key in ("fS_code", "fS_name", "Data_netWorthTrend"):
        hits = list(re.finditer(r"\bvar\s+" + key + r"\s*=\s*", text))
        require(len(hits) == 1, "字段重复或缺失")
        v, end = json.JSONDecoder(parse_float=Decimal).raw_decode(text, hits[0].end())
        require(text[end:].lstrip().startswith(";"), "仅接受独立 JSON 字面量")
        if key == "Data_netWorthTrend":
            rows = v
    before = []
    points = []
    for i, row in enumerate(rows):
        dt = datetime.fromtimestamp(row["x"] // 1000, CST)
        day = dt.date().isoformat()
        if day < "2026-11-27":
            if row.get("unitMoney"):
                before.append({"day": day, "raw": row["unitMoney"]})
            continue
        if day > "2026-12-25":
            continue
        require(
            row["x"] % 1000 == 0 and (dt.hour, dt.minute, dt.second) == (0, 0, 0),
            "净值日期未对齐北京时间零点",
        )
        require(type(row["unitMoney"]) is str, "分红拆分字段未核实")
        require(
            i > 0 and isinstance(row["y"], Decimal) and row["y"].is_finite() and row["y"] > 0,
            "单位净值需为十进制正数",
        )
        previous = rows[i - 1]
        previous_day = datetime.fromtimestamp(previous["x"] // 1000, CST).date().isoformat()
        require(previous_day == (points[-1][0] if points else "2026-11-26"), "缺少前日净值")
        delta = abs((row["y"] / previous["y"] - 1) * 100 - row["equityReturn"])
        require(row["unitMoney"] or delta <= Decimal("0.005"), "无事件标记，但净值涨跌和收益字段不符")
        points.append((day, row, i, delta))
    require([d for d, _ in selected] == [p[0] for p in points], "项目解析器返回日期不一致")
    require(
        all(Decimal(str(v["y"])) == p[1]["y"] for (_, v), p in zip(selected, points, strict=True)),
        "十进制数与项目返回不一致",
    )
    return name, points, before[-1] if before else None, "测试数据" in text[:80]


def checked_candidates(manifest, refs):
    days, products, daily, day_table = anchors(refs)
    records = []
    audit = {}
    for code, m in manifest.items():
        data = check_hash(gzip.decompress((HERE / m["file"]).read_bytes()), m["sha256"])
        require(m["bytes"] == len(data), "原件字节数不符")
        name, points, prior_event, marker = read_points(data, code)
        require(len(points) == m["rows"] and [r[0] for r in points] == days, "净值缺日或与交易日不一致")
        product = products[code]
        short, category = day_table[code][:2]
        require(
            name == m["name"] == product["secNameFull"] and short and name.startswith(short),
            "名录名称、基金代码或截断简称不匹配",
        )
        require(
            product["fundType"] == "00"
            and product["subClass"] in ("01", "03", "09")
            and category == "指数型-股票",
            "非本次核实的股票指数类别",
        )
        matched = []
        for day, row, i, _delta in points:
            if day in daily:
                require(Decimal(daily[day][code]) == row["y"], "重叠净值不符")
                matched.append(day)
            records.append(
                {
                    "market": "SH",
                    "code": code,
                    "day": day,
                    "name": name,
                    "category": category,
                    "unit_nav": str(row["y"]),
                    "distribution_event": bool(row["unitMoney"]),
                    "unit_money": row["unitMoney"],
                    "source": m["url"],
                    "sha256": m["sha256"],
                    "fetched": m["fetched"],
                    "locator": f"Data_netWorthTrend[{i}].y",
                }
            )
        audit[code] = {
            "name": name,
            "sse_abbreviation": product["fundAbbr"],
            "daily_short_name": short,
            "dates": len(points),
            "overlap_verified": matched,
            "prior_event_marker": prior_event,
            "header_test_comment": marker,
            "max_absolute_return_gap_pp": format(max(p[3] for p in points), ".8f"),
        }
    records.sort(key=lambda row: (row["day"], row["code"]))
    require(len(records) == len({(r["code"], r["day"]) for r in records}) == 147, "候选数量或唯一性不符")
    return records, audit


def independent_checks(refs, records):
    from stock.etf import disclosures

    nav = {(r["code"], r["day"]): Decimal(r["unit_nav"]) for r in records}
    independent = []

    def raw(key):
        item = refs[key]
        data = (ROOT / item["file"]).read_bytes()
        if item["file"].endswith(".gz"):
            data = gzip.decompress(data)
        return check_hash(data, item["sha256"])

    def compare(source, code, day, value):
        require(nav[code, day] == Decimal(value), "管理人或交易所独立核对不一致")
        independent.append({"source": source, "code": code, "day": day, "value": value})

    html = raw("chinaamc").decode("utf8")
    require(
        'name="fundcode"  value="588000"' in html and html.index("单位净值") < html.index("累计净值"),
        "华夏单位净值列无法定位",
    )
    rows = re.findall(
        r"<td>(20\d\d-\d\d-\d\d)</td>\s*<td><span>(\d+\.\d+)</span></td>\s*<td><span>(\d+\.\d+)</span></td>",
        html,
    )
    require(len(rows) == len({r[0] for r in rows}) == 20, "华夏日期不完整")
    for day, unit, _ in rows:
        compare("chinaamc", "588000", day, unit)
    gf = json.loads(raw("gf_nav"))["data"]
    require(len(gf) == len({r["NAVDATE"] for r in gf}) == 5, "广发净值样本日期不符")
    for point in gf:
        require(point["FUNDCODE"] == "588060", "广发产品不符")
        compare("gf_nav", "588060", date.fromisoformat(point["NAVDATE"]).isoformat(), point["NAVUNIT"])
    div = json.loads(raw("gf_dividend"))
    require(
        div["errorno"] == "20000" and div["totalrows"] == "0" and not div["data"], "广发分红样本有变"
    )

    for code, meta in refs["pcf"].items():
        entry = json.loads((ROOT / meta["file"]).read_bytes())["pcf"]
        check_hash(entry["body"].encode(), meta["sha256"])
        pcf = disclosures._pcf(entry, code)
        require(pcf["day"] == "2026-12-25" and pcf["nav_day"] == "2026-12-24", "申赎清单净值日有误")
        compare("pcf", code, pcf["nav_day"], str(pcf["nav"]))

    return independent


def main():
    manifest, refs = check_sources()
    records, audit = checked_candidates(manifest, refs)
    independent = independent_checks(refs, records)
    overlap = sum(len(r["overlap_verified"]) for r in audit.values())
    events = [r for r in records if r["distribution_event"]]
    require(not events and overlap == 14, "需要核查分红拆分或日表交集")
    summary = {
        "ok": True,
        "market": "SH",
        "source": "天天基金公开单位净值走势",
        "source_limit": "七只指定产品，非全市场。源文件头含测试数据注释，部分日期有独立对照。仅作研究补样。未标示分红或拆分不能证明不存在相关事件。",
        "first": records[0]["day"],
        "last": records[-1]["day"],
        "count": len(records),
        "products": len(audit),
        "daily_overlap": overlap,
        "additional": len(records) - overlap,
        "events_in_window": events,
        "independent_checks": len(independent),
        "independent_distinct": len({(r["code"], r["day"]) for r in independent}),
        "gf_distribution_records": 0,
        "manifest_sha256": MANIFEST,
        "references_sha256": REFERENCES,
        "candidates_sha256": CANDIDATES,
        "by_code": audit,
        "independent": independent,
    }
    dump("candidates.json", records, CANDIDATES)
    dump("checks.json", summary)
    print(
        "Seven-product NAV sample:",
        len(records),
        "overlap:",
        overlap,
        "additional:",
        len(records) - overlap,
        "independent checks:",
        len(independent),
    )


if __name__ == "__main__":
    main()
