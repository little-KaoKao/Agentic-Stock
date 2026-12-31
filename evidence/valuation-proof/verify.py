"""Recheck a dated CSI rebalance and the historical valuation field.

Default mode is offline and read-only. --check-ui (optional) downloads only
two public CSI scripts through the local proxy to verify the quoted labels.
The scripts are read as bytes and never executed.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import re
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

import xlrd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RAW = HERE / "raw"
sys.path.insert(0, str(ROOT))
MANIFEST_SHA = "5c48f426ee05f4e2be640ef65e97fe4bb1cfbe8656e34be3bf9cf6d0ca25a179"
PERF = {
    "000300": "d952f22dd7377c17a487d3ad85e09c40884a935f01a253cb14afdea2811ade52",
    "000922": "142f4293566cf29bb2c772a9f9ca6d8fd1a4a3823971415c3c20cb3104cf4d86",
    "931468": "86c139f4590e1e0bedba1b7c69a6248408b970e2b700649d244f842490460d0d",
    "932315": "13a67c1b551d5ab4df42460f32ea54e4612ce87cb470be7c173fe8814ceb2277",
}
BEFORE = "20261130"
PREVIOUS = "20261211"
DAY = "20261214"
LATEST = "20261225"
ID = "3006324"
HOSTS = {"www.csindex.com.cn", "oss-ch.csindex.com.cn"}
EVENT_NOTE = (
    "事后比较 11 月 30 日和 12 月 14 日两份官方权重表，日期为表中所属日。"
    "缺 12 月 11 日持仓权重、逐股盈利和股本调整明细，无法把市盈率变化归因于单一因素。"
)


def ensure(test, message):
    if not test:
        raise ValueError(message)


def digest(body):
    return hashlib.sha256(body).hexdigest()


def stamp(day):
    return date.fromisoformat(day).isoformat()


def read_sources():
    contents = (HERE / "manifest.json").read_bytes()
    ensure(digest(contents) == MANIFEST_SHA, "来源清单和验收时不一致。")
    manifest = json.loads(contents)
    ensure({p.name for p in RAW.iterdir()} == set(manifest), "原件目录与清单不一致。")
    for filename, meta in manifest.items():
        uri = urlsplit(meta["url"])
        ensure(uri.scheme == "https" and uri.hostname in HOSTS, "来源不符合中证官网域名约束。")
        ensure(datetime.fromisoformat(meta["fetched"]).utcoffset() is not None, "抓取时间缺少时区。")
        body = (RAW / filename).read_bytes()
        if meta.get("storage") == "gzip":
            body = gzip.decompress(body)
        ensure(len(body) == meta["bytes"] and digest(body) == meta["sha256"], filename)
    return manifest


def payload(filename):
    data = (RAW / filename).read_bytes()
    if filename.endswith(".gz"):
        data = gzip.decompress(data)
    doc = json.loads(data)
    ensure(doc["code"] == "200" and doc["success"] is True, filename)
    return doc["data"]


def verify_announcement():
    listed = payload("headlines.json")["indexrebalancingAnnouncements"]
    for selected in (ID, "3006333"):
        news = payload(selected + ".json")
        ensure(news["publishDate"] == "2026-11-27" and str(news["id"]) == selected, selected)
        ensure(
            any(row["id"] == news["id"] and row["title"] == news["title"] for row in listed), selected
        )
        ensure("12月11日收市后" in news["content"], "发布日期和调整时点应分开核验。")
    text = payload(ID + ".json")["content"]
    ensure("拟生效样本" in text and "932315" not in text and "931468" not in text, "需查各指数资料。")


def sheet(filename):
    return xlrd.open_workbook(file_contents=(RAW / filename).read_bytes()).sheet_by_index(0)


def holdings(code, short, suffix, day):
    filename = code + suffix
    src = sheet(filename)
    weighted = suffix != "cons.xls"
    ensure(src.nrows == 51 and src.ncols == (10 if weighted else 9), filename)
    ensure(src.cell_value(0, 4) == "成份券代码Constituent Code", "成份券代码列变化。")
    if weighted:
        ensure(src.cell_value(0, 9) == "权重(%)weight", "权重单位变化。")
    members = {}
    for i in range(1, src.nrows):
        cells = src.row_values(i)
        ensure(cells[:3] == [day, code, short], f"{filename} 记录 {i} 日期或代码不符。")
        ticker, name = cells[4], cells[5]
        ensure(re.fullmatch(r"[0-9]{6}", ticker) and ticker not in members, "股票代码格式或重复。")
        ensure(name and cells[7] in ("上海证券交易所", "深圳证券交易所", "北京证券交易所"), name)
        entry = {"code": ticker, "name": name}
        if weighted:
            ensure(math.isfinite(cells[9]) and 0 < cells[9] <= 100, ticker)
            entry["weight_pct"] = cells[9]
        members[ticker] = entry
    if weighted:
        # Rounding to three decimals allows a combined error of 50 * 0.0005 pp.
        ensure(abs(weight(members.values()) - 100) <= 0.025, filename)
    return members


def weight(entries):
    return float(sum(Decimal(str(x["weight_pct"])) for x in entries))


def ranked(entries, selected):
    return sorted((entries[k] for k in selected), key=lambda x: (-x["weight_pct"], x["code"]))


def event(code, meta):
    from stock.etf.calendar import shift

    info = payload(code + ".json")
    ensure(info["indexCode"] == code and info["adjFreqCn"] == "每半年", code)
    references = payload(code + "-detail.json")
    for field, suffix in (
        ("样本权重", "-weight.xls"),
        ("样本列表", "cons.xls"),
        ("指数估值", "indicator.xls"),
        ("编制方案", "-method.pdf"),
    ):
        linked = references[field][0]["filePath"]
        ensure(linked == meta[code + suffix]["url"], field)
    ni = payload(code + "-ni.json")
    ensure(not ni["拟生效文件"] and not ni["拟生效历史文件"], "请单独核对拟生效样本。")
    ensure((RAW / (code + "-method.pdf")).read_bytes().startswith(b"%PDF-"), "编制方案文件错误。")
    prior = date.fromisoformat(PREVIOUS)
    ensure(
        8 <= prior.day <= 14 and prior.weekday() == 4 and shift(stamp(PREVIOUS), 1) == stamp(DAY),
        "编制方案约定的第二个星期五的下一交易日。",
    )
    short = info["indexShortNameCn"]
    old = holdings(code, short, "closeweight.xls", BEFORE)
    new = holdings(code, short, "-weight.xls", DAY)
    check = holdings(code, short, "cons.xls", LATEST)
    ensure(new.keys() == check.keys(), "后续名单有新变化，不能假设其完全一致。")
    added = ranked(new, new.keys() - old.keys())
    removed = ranked(old, old.keys() - new.keys())
    kept = len(new.keys() & old.keys())
    first, last = meta[code + "closeweight.xls"], meta[code + "-weight.xls"]
    result = {
        "code": code,
        "name": info["indexFullNameCn"],
        "before_date": stamp(BEFORE),
        "date": stamp(DAY),
        "count": len(new),
        "kept": kept,
        "added_count": len(added),
        "removed_count": len(removed),
        "added_weight_pct": weight(added),
        "removed_weight_pct": weight(removed),
        "added": added,
        "removed": removed,
        "source_before": first["url"],
        "source_after": last["url"],
        "hash_before": first["sha256"],
        "hash_after": last["sha256"],
        "method": meta[code + "-method.pdf"]["url"],
        "announcement": f"https://www.csindex.com.cn/#/about/newsDetail?id={ID}",
        "announcement_date": payload(ID + ".json")["publishDate"],
        "fetched": max(first["fetched"], last["fetched"]),
        "note": EVENT_NOTE,
    }
    audit = {
        "weight_before": weight(old.values()),
        "weight_after": weight(new.values()),
        "latest_verified": stamp(LATEST),
        "same_as_dec25": new.keys() == check.keys(),
        "cohort": kept,
    }
    return result, audit, old, new


def valuation(code, history):
    src = sheet(code + "indicator.xls")
    info = payload(code + ".json")
    ensure(
        src.ncols == 10
        and src.row_values(0)[6:]
        == [
            "市盈率1（总股本）P/E1",
            "市盈率2（计算用股本）P/E2",
            "股息率1（总股本）D/P1",
            "股息率2（计算用股本）D/P2",
        ],
        "估值列或口径变化。",
    )
    values = {}
    for i in range(1, src.nrows):
        day, target, full, short, _, _, pe1, pe2, dp1, dp2 = src.row_values(i)
        ensure([target, full, short] == [code, info["indexFullNameCn"], info["indexShortNameCn"]], code)
        ensure(day not in values and all(math.isfinite(v) for v in (pe1, pe2, dp1, dp2)), day)
        values[day] = {"pe1": pe1, "pe2": pe2, "yield1_pct": dp1, "yield2_pct": dp2}
    ensure(len(values) == 20 and min(values) == BEFORE and max(values) == LATEST, "估值快照范围异常。")
    prices = payload(code + "-close.json")
    ensure([x["tradeDate"] for x in prices] == [PREVIOUS, DAY], code)
    compare = []
    for entry in prices:
        d = entry["tradeDate"]
        ensure(entry["indexCode"] == code and entry["indexNameCnAll"] == info["indexFullNameCn"], code)
        ensure(entry["peg"] == history["rows"][stamp(d)], "短、长期查询值不一致。")
        compare.append({"date": stamp(d), "close": entry["close"], "peg": entry["peg"], **values[d]})
    base, current = compare
    return {
        "before": base,
        "after": current,
        "relative_change_pct": {
            k: round(100 * (current[k] / base[k] - 1), 6) for k in ("close", "pe1", "pe2", "peg")
        },
        "yield_change_pp": {k: round(current[k] - base[k], 4) for k in ("yield1_pct", "yield2_pct")},
    }


def history_for(code, sha, meta):
    from stock.etf.calendar import is_open, trading_days

    info = payload(code + ".json")
    ensure(info["indexCode"] == code and info["indexType"] == "stock", code)
    local = (ROOT / "data" / "sources" / "csi" / sha).read_bytes()
    ensure(digest(local) == sha, "工作台原始响应摘要变化。")
    market = json.loads(local)["data"]
    peer = payload(code + "-pe.json.gz")
    ensure(all(x["indexName"] == info["indexShortNameCn"] for x in peer), code)
    peer_by_day = {stamp(x["tradeDate"]): x["peg"] for x in peer}
    ensure(len(peer) == len(peer_by_day), "独立估值接口存在日期重复。")
    start = max("2024-01-02", info["publishDate"])
    rows = {}
    incomplete_ohlc = 0
    for entry in market:
        ensure(entry["indexCode"] == code and entry["indexNameCnAll"] == info["indexFullNameCn"], code)
        d = stamp(entry["tradeDate"])
        if not start <= d <= stamp(LATEST):
            continue
        ensure(is_open(date.fromisoformat(d)) and d not in rows, "非交易日或重复交易日。")
        ensure(math.isfinite(entry["close"]) and entry["close"] > 0, d)
        ensure(math.isfinite(entry["peg"]) and entry["peg"] > 0, d)
        ensure(entry["peg"] == peer_by_day.get(d), f"{code} 在 {d} 的两个公开接口不一致。")
        if any(entry[k] is None for k in ("open", "high", "low")):
            incomplete_ohlc += 1
        rows[d] = entry["peg"]
    end = stamp(LATEST)
    ensure(list(rows) == trading_days(start, end), "交易日有遗漏。")
    other = peer_by_day.keys() - rows.keys()
    before = sum(d < start for d in other)
    closed = sum(d >= start and not is_open(date.fromisoformat(d)) for d in other)
    ensure(before + closed == len(other), "独立估值接口有未解释的额外日期。")
    hot = payload(code + "-ifHot.json")
    ensure(payload(code + "-ifStock.json") is True and type(hot) is bool, code)
    last = rows[end]
    le = sum(v <= last for v in rows.values())
    return {
        "code": code,
        "name": info["indexFullNameCn"],
        "field": "peg",
        "generic_ui_label": "滚动市盈率 / PETTM",
        "ifHot": hot,
        "history_default_condition": not hot,
        "source": "https://www.csindex.com.cn/csindex-home/perf/index-perf?"
        f"indexCode={code}&startDate=20240102&endDate=20261225",
        "sha256": sha,
        "crosscheck": meta[code + "-pe.json.gz"]["url"],
        "observed": meta[code + "-pe.json.gz"]["fetched"],
        "start": start,
        "end": end,
        "count": len(rows),
        "incomplete_ohlc": incomplete_ohlc,
        "comparison_rows": len(peer),
        "excluded_prelaunch": before,
        "excluded_closed": closed,
        "last": last,
        "min": min(rows.values()),
        "max": max(rows.values()),
        "le": le,
        "equal": sum(v == last for v in rows.values()),
        "percentile": round(le / len(rows) * 100, 6),
        "rows": rows,
    }


def split_history(history):
    """Describe the choice of sample window; no hindsight trading signals."""
    full = history["rows"]
    last = history["last"]

    def describe(points):
        count = len(points)
        low = sum(v <= last for v in points.values())
        return {
            "start": min(points),
            "end": max(points),
            "count": count,
            "min": min(points.values()),
            "max": max(points.values()),
            "le_last": low,
            "percentile_of_last": round(low / count * 100, 6),
        }

    first = describe({k: v for k, v in full.items() if k < stamp(DAY)})
    second = describe({k: v for k, v in full.items() if k >= stamp(DAY)})
    ensure(first["count"] + second["count"] == history["count"], "估值分段累计行数不符。")
    ensure(first["le_last"] + second["le_last"] == history["le"], "估值分段累计排序不符。")
    return {"before": first, "since": second}


def verify_ui(online):
    scripts = json.loads((RAW / "ui.json").read_bytes())
    for src in scripts.values():
        ensure(urlsplit(src["url"]).hostname == "www.csindex.com.cn", "界面证据域名异常。")
        if online:
            from stock.network import fetch

            script = fetch(src["url"], referer="https://www.csindex.com.cn/", limit=2_000_000)
            ensure(digest(script) == src["sha256"] and len(script) == src["bytes"], "网站已更新。")
            for part in src["snippets"]:
                ensure(script.startswith(part["evidence"].encode(), part["offset"]), "未找到对应字段。")
    return sum(len(x["snippets"]) for x in scripts.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="仅重建本目录的三个派生 JSON")
    parser.add_argument(
        "--check-ui", action="store_true", help="经本机代理复验两个官网前端文件摘要及标签"
    )
    args = parser.parse_args()
    meta = read_sources()
    verify_announcement()
    labels = verify_ui(args.check_ui)
    history = {k: history_for(k, sha, meta) for k, sha in PERF.items()}
    events, changes, older, newer = {}, {}, {}, {}
    for code in ("931468", "932315"):
        events[code], changes[code], older[code], newer[code] = event(code, meta)
        changes[code].update(valuation(code, history[code]))
        changes[code]["sample_window"] = split_history(history[code])
    overlap = {
        dt: sorted(a["931468"].keys() & a["932315"].keys())
        for dt, a in ((stamp(BEFORE), older), (stamp(DAY), newer))
    }
    summary = {
        "archive_sha256": MANIFEST_SHA,
        "files": len(meta),
        "ui_markers": labels,
        "price_public_response_count": len(PERF),
        "matched_historical_values": sum(v["count"] for v in history.values()),
        "market_history": {
            key: {k: v for k, v in item.items() if k != "rows"} for key, item in history.items()
        },
        "comparisons": changes,
        "common_tickers": overlap,
    }
    for key, content in (("event", events), ("history", history), ("summary", summary)):
        path = HERE / (key + ".json")
        if args.write:
            path.write_bytes((json.dumps(content, ensure_ascii=False, indent=2) + "\n").encode())
        ensure(json.loads(path.read_bytes()) == content, f"{path.name} 与原件计算不一致。")
    print(
        f"核验通过 · {len(meta)} 个原件或摘录，{len(PERF)} 份原始行情，"
        f"{summary['matched_historical_values']} 个历史估值同日匹配。"
    )
    print("界面标签", "已联网校验原始字节与偏移。" if args.check_ui else "离线校验原有摘录。")
    for code, e in events.items():
        print(
            code,
            "新增",
            e["added_count"],
            e["added_weight_pct"],
            "退出",
            e["removed_count"],
            e["removed_weight_pct"],
        )


if __name__ == "__main__":
    main()
