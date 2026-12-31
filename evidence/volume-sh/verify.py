"""Read-only offline cross-check of the six fixed Shanghai ETF turnover samples."""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import sqlite3
import zlib
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SOURCES = HERE / "sources"
MARKET = ROOT / "data" / "research.sqlite3"
DAILY = ROOT / "data" / "etf" / "shares.sqlite3"
PRODUCTS = ("510300", "510500", "510880", "515180", "561630", "588000")
REPORT = "COMMON_SSE_CP_GPJCTPZ_GPLB_CJGK_MRGK_C"
REF = "https://www.sse.com.cn/assortment/fund/list/etfinfo/basic/index.shtml?FUNDID="
UNITS = "https://www.sse.com.cn/xhtml/home/2021public/querySearch/search_fund_2021.js"
MANIFEST = "60ffa0494d136ba06ed536a623fa3dbec259da564b7b51e9c47d902675b83fa2"


def check(condition, message):
    if not condition:
        raise ValueError(message)


def dump(filename, result):
    body = (json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode("utf8")
    target = HERE / filename
    if not target.exists() or target.read_bytes() != body:
        target.write_bytes(body)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def normalize(value):
    if value in ("-", None, ""):
        return None
    check(
        isinstance(value, str) and re.fullmatch(r"(?:0|[1-9]\d*)(?:\.\d{1,2})?", value),
        "成交原值精度或格式发生变化",
    )
    return int(Decimal(value) * 10000)


def item(code, day, meta, data):
    stamp = date.fromisoformat(day)
    check(stamp.isoformat() == day and stamp.weekday() < 5 and code in PRODUCTS, "不在核查范围")
    url = f"https://query.sse.com.cn/commonQuery.do?sqlId={REPORT}&SEC_CODE={code}&TX_DATE_MON=&TX_DATE_YEAR=&TX_DATE={day}"
    check(url == meta["url"] and meta["referer"] == REF + code, "上游查询字段不符")
    check(meta["sha256"] == digest(data) and meta["bytes"] == len(data), "来源内容与摘要不符")
    fetched = datetime.fromisoformat(meta["fetched"])
    check(fetched.tzinfo is not None and stamp <= fetched.date(), "采集时间无效")
    body = json.loads(data)
    check(
        body["sqlId"] == REPORT
        and not body["actionErrors"]
        and not body["fieldErrors"]
        and len(body["result"]) == 1,
        "日表不唯一或不完整",
    )
    raw = body["result"][0]
    compact = day.replace("-", "")
    check(
        raw["DATE_TYPE"] == "D" and raw["SEC_CODE"] == code and raw["TX_DATE"] == compact,
        "返还的市场品种、日期或周期不匹配",
    )
    for kind in ("VOL", "AMT"):
        for bound in ("LOW", "HIGH"):
            check(
                raw[bound + "_" + kind + "_DATE"] == compact
                and raw[bound + "_" + kind] == raw["TRADE_" + kind],
                "单日统计与极值字段不符",
            )
    volume = normalize(raw["TRADE_VOL"])
    amount = normalize(raw["TRADE_AMT"])
    check(volume not in (None, 0) and amount != 0, "样本成交量需正值，金额空白不能补零")
    return {
        "market": "SH",
        "code": code,
        "day": day,
        "volume": volume,
        "amount": amount,
        "raw_volume": raw["TRADE_VOL"],
        "volume_unit": "万份",
        "raw_amount": raw["TRADE_AMT"],
        "amount_unit": "万元",
        "source": url,
        "sha256": meta["sha256"],
        "fetched": meta["fetched"],
        "locator": "上交所 ETF 基本信息 · 成交概况（日） result[0].TRADE_VOL / TRADE_AMT",
    }


def read_daily(days):
    result = []
    for day_ in sorted(days):
        for code in PRODUCTS:
            path = SOURCES / f"d-{code}-{day_}.json"
            meta = json.loads(Path(str(path) + ".json").read_bytes())
            data = gzip.decompress(Path(str(path) + ".gz").read_bytes())
            result.append(item(code, day_, meta, data))
    return result


def checked_archive():
    raw = (HERE / "manifest.json").read_bytes()
    check(digest(raw) == MANIFEST, "原件清单变化，需要人工核查")
    archive = json.loads(raw)
    for name, info in archive.items():
        data = gzip.decompress((SOURCES / (name + ".gz")).read_bytes())
        check(info == json.loads((SOURCES / (name + ".json")).read_bytes()), "元数据发生变化")
        check(len(data) == info["bytes"] and digest(data) == info["sha256"], name + " 文件摘要不符")
    return archive


def published_units():
    def raw(name):
        return gzip.decompress((SOURCES / (name + ".gz")).read_bytes())

    html = raw("basic.html").decode("utf8")
    script = raw("fund.js").decode("utf8")
    check(UNITS.split("cn", 1)[1] in html and REPORT in script, "官方入口或报表名发生变化")
    anchor = script.index("function filtersArrDate(item)")
    part = script[anchor : anchor + 2700]
    terms = [
        'item.DATE_TYPE == "D"',
        "成交量（万份）",
        "成交金额（万元）",
        "dataObj[0].TRADE_VOL",
        "dataObj[0].TRADE_AMT",
    ]
    locations = [part.index(t) for t in terms]
    check(locations == sorted(locations), "字段与表头不对应")
    stale = []
    for day_ in ("2026-12-24", "2026-12-25"):
        legacy = json.loads(raw("510300-" + day_ + ".json"))
        check(legacy["FUNDID"] == "510300" and legacy["searchDate"] == day_, "旧表请求日期有变")
        daily, _, _, life = legacy["result"]
        check(
            not daily["id"] and daily["totalVol"] == 0 and life["closeTxDate"] == "2022-02-25",
            "旧接口需重新核查",
        )
        stale.append(
            {
                "day": day_,
                "code": "510300",
                "daily_id": daily["id"],
                "daily_totalVol": daily["totalVol"],
                "last_known_close_day": life["closeTxDate"],
            }
        )
    check('"success":"false"' in raw("daily-test.json").decode("utf8"), "全市尝试出现新结果")
    check(json.loads(raw("six-test.json"))["result"] == [], "多代码尝试出现新结果")
    check(
        "yunhq.sse.com.cn:32042" in html and "v1/sh1/list/exchange/ebs" in script, "行情快照路径有变化"
    )
    return stale


def observed_days():
    with closing(sqlite3.connect(DAILY.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        points = {
            (code, day_): qty
            for code, day_, qty in db.execute(
                """SELECT code, day, shares FROM current_data
              WHERE market='SH' AND day BETWEEN '2026-11-27' AND '2026-12-25'
              ORDER BY day,code"""
            )
            if code in PRODUCTS
        }
    days = sorted({d for _, d in points})
    check(len(days) == 21 and len(points) == 126, "日份额表参考窗口有变")
    return days, points


def price_sources():
    body = (HERE / "tencent.json").read_bytes()
    check(
        digest(body) == "29ae644a557460df0fbc0387d6216e5504b200eab9cd197f2c544528794ef0fc",
        "腾讯样本清单不符",
    )
    sources = json.loads(body)
    result = {}
    with closing(sqlite3.connect(MARKET.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        for code, info in sources.items():
            symbol = "SH.ETF." + code
            check(symbol == info["id"] and code in PRODUCTS, "本地市场代码不符")
            (record,) = db.execute(
                "SELECT created,info,bars FROM series WHERE symbol=? AND hash=?",
                (symbol, info["series_digest"]),
            ).fetchall()
            m = json.loads(record[1])
            check(
                record[0] == info["created"]
                and m["adjustment"] == info["adjustment"] == "raw"
                and m["source"] == "tencent"
                and m["code"] == code,
                "对照必须为相同产品的不复权版本",
            )
            check(info["raw_hash"] == m["raw_hash"] and m["url"] == info["source"], "行情来源不符")
            data = zlib.decompress(record[2])
            check(digest(data) == info["series_digest"], "本地原始K线受损")
            source = (ROOT / "data" / "sources" / "tencent" / m["raw_hash"]).read_bytes()
            check(digest(source) == m["raw_hash"], "原始接口摘要不符")
            bars = json.loads(data, parse_float=Decimal)
            official = json.loads(source)["data"]["sh" + code]["day"]
            check(len(bars) == len(official), "行情长度不一致")
            for b, raw in zip(bars, official, strict=True):
                check(
                    b["date"] == raw[0]
                    and Decimal(b["close"]) == Decimal(raw[2])
                    and Decimal(b["volume"]) == Decimal(raw[5]),
                    "本地和原始日线字段不符",
                )
                result[code, b["date"]] = raw
    return result


def comparison(rows, points):
    tencent = price_sources()
    sample = defaultdict(list)
    details = []
    for r in rows:
        code, d = r["code"], r["day"]
        raw = tencent[code, d]
        amount, volume = r["amount"], r["volume"]
        row = json.loads(gzip.decompress((SOURCES / f"d-{code}-{d}.json.gz").read_bytes()))["result"][0]
        check(Decimal(row["CLOSE_PRICE"]) == Decimal(raw[2]), "同日收盘价不一致")
        low, high = Decimal(raw[4]), Decimal(raw[3])
        if amount is not None:
            # Values are reported in 10,000-unit multiples with up to two decimals.
            # Allow one display increment of either measure for this reasonableness check.
            check(
                low * (volume - 100) - 100 <= amount <= high * (volume + 100) + 100,
                "成交金额和成交量无法通过价格范围的数量级核验",
            )
        hypothetical = Decimal(raw[5]) * 100
        check(hypothetical == int(hypothetical), "假设换算出现小数")
        difference = volume - int(hypothetical)
        sample[code].append(difference)
        details.append(
            {
                "day": d,
                "code": code,
                "sse_volume_shares": volume,
                "sse_amount_cny": amount,
                "tencent_day_field_5": raw[5],
                "scenario_100": int(hypothetical),
                "sse_minus_scenario_100": difference,
                "same_close": raw[2],
                "end_units_outstanding": points[code, d],
            }
        )

    def stats(values):
        return {
            "tested": len(values),
            "same": values.count(0),
            "sse_larger": sum(x > 0 for x in values),
            "sse_smaller": sum(x < 0 for x in values),
            "min_delta": min(values),
            "max_delta": max(values),
        }

    return {
        "note": "成交量以交易所数值换算为份。仅为对照将腾讯原始字段假设乘以100，不据此确立接口单位。两者不同时保留差值，原因未知。期末存量另列，未加入成交量或金额。",
        "combined": stats([v for group in sample.values() for v in group]),
        "by_code": {k: stats(v) for k, v in sample.items()},
        "rows": details,
    }


def main():
    files = checked_archive()
    stale = published_units()
    days, points = observed_days()
    records = read_daily(days)
    check(len(records) == len({(r["code"], r["day"]) for r in records}) == 126, "记录缺失或重复")
    check(
        {p for p in files if p.startswith("d-")} == {f"d-{r['code']}-{r['day']}.json" for r in records},
        "清单遗漏",
    )
    compared = comparison(records, points)
    summary = {
        "ok": True,
        "products": list(PRODUCTS),
        "first": days[0],
        "last": days[-1],
        "days": len(days),
        "records": len(records),
        "missing_amount": sum(r["amount"] is None for r in records),
        "unit_source": UNITS,
        "volume": "TRADE_VOL 万份",
        "amount": "TRADE_AMT 万元",
        "source_precision": "两列原始字段至多两位小数，乘以 10000 换算为份、元。不能视为精确到 1 份或 1 元。",
        "legacy_rejected": stale,
        "intersection_with_quote_data": compared["combined"],
        "batch_exclusions": {
            "daily-test.json": "无代码请求报错",
            "six-test.json": "多代码请求返回空列表",
            "quotes": "即时行情服务未访问，脚本未提供历史日期字段",
        },
        "manifest_sha256": MANIFEST,
    }
    dump("comparison.json", compared)
    dump("checks.json", summary)
    dump("candidates.json", records)
    print("Shanghai official ETF daily turnover:", len(records), "rows", len(days), "days")
    print("Tencent x 100 sensitivity only:", compared["combined"])


if __name__ == "__main__":
    main()
