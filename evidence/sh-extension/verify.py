"""Read the 15 archived exchange disclosures, verify dated index names and measure historical coverage."""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import sqlite3
from contextlib import closing
from datetime import date, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

from extract import page_reader

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MANIFEST = "4185cc3afd2052d2f603cd052154d4d98342e20f6aba99c7ad50680bda0ad64f"
CN = timezone(timedelta(hours=8))
# Cells chosen after inspecting the original report. All labels and links must also match its body.
# fund code -> (index reference, short name in the disclosure, page with identity, target page)
FIELDS = {
    "510310": ("000300", "沪深300ETF易方达", 1, 2),
    "510500": ("000905", "南方中证500ETF", 1, 2),
    "512480": ("H30184", "半导体ETF国联安", 1, 2),
    "512800": ("399986", "华宝中证银行ETF", 1, 1),
    "513330": ("HSIII", "恒生互联网ETF", 4, 11),
    "515050": ("931079", "通信ETF华夏", 1, 1),
    "515450": ("SPCLLHCP", "红利低波50ETF南方", 1, 2),
    "515880": ("931160", "通信ETF国泰", 1, 2),
    "560010": ("000852", "中证1000ETF广发", 1, 1),
    "563300": ("932000", "中证2000", 1, 1),
    "563360": ("000510", "A500ETF华泰柏瑞", 1, 2),
    "563800": ("000510", "中证A500ETF龙头", 1, 2),
    "588200": ("000685", "科创芯片ETF嘉实", 5, 10),
    "588710": ("950125", "科半导体", 1, 2),
    "589020": ("950125", "科创半导体设备ETF鹏华", 5, 13),
}


def check(test, reason):
    if not test:
        raise ValueError(reason)


def original_files():
    data = (HERE / "manifest.json").read_bytes()
    check(hashlib.sha256(data).hexdigest() == MANIFEST, "来源清单不同，需先复核版本")
    index = json.loads(data)
    files = {}
    for name, record in index.items():
        if name == "sp-reference.json":
            payload = (HERE / name).read_bytes()
        else:
            path = HERE / "sources" / (name + ".gz")
            payload = gzip.decompress(path.read_bytes())
            meta = json.loads((path.with_suffix(".json")).read_bytes())
            check(meta == record, name + " 来源信息与清单不符")
        check(
            len(payload) == record["bytes"] and hashlib.sha256(payload).hexdigest() == record["sha256"],
            name + " 来源摘要不符",
        )
        files[name] = payload
    return index, files


def day(text):
    m = re.match(r"(\d{4})[年-](\d{1,2})[月-](\d{1,2})", text)
    check(m is not None, "日期字段不完整")
    return date(*map(int, m.groups()))


def header_floor(meta):
    dt = parsedate_to_datetime(meta["headers"]["Last-Modified"]).astimezone(CN)
    return dt.date() + timedelta(days=1)


def authorities(code, manifest, files):
    if code == "HSIII":
        key = code + ".pdf"
        content = page_reader(files[key])(10)
        name = "恒生互联网科技业指数"
        check(name + ".HSIIIHSIII05-03-201017-08-2015" in content, code + " 代码或日期有变")
        check("于2026年11月30日更新" in content, code + " 目录版本不同")
        floor = max(date(2026, 12, 1), header_floor(manifest[key]))
        note = "恒生指数目录第10页。采用2026年11月30日版，使用下限为该版本最后修改次日。"
        return key, name, date(2015, 8, 17), floor, note
    if code == "SPCLLHCP":
        key = "sp-reference.json"
        sp = json.loads(files[key])
        info = sp["fields"]
        check(info["price"] == code and info["total_return"] == "SPCLLHCT", "标普价格与总收益混淆")
        check(info["currency"] == "CNY" and sp["version"] == "2026-03", "标普版本或币种不同")
        note = "标普道琼斯2026年3月版编制方法第22页人民币价格代码。离线仅留代码摘录。"
        return key, info["name"], date.fromisoformat(info["launched"]), date(2026, 4, 1), note
    key = code + ".json"
    original = json.loads(files[key])
    index = original["data"]
    check(original["code"] == "200" and index["indexCode"] == code, "中证指数代码不符")
    check(manifest[key]["url"].endswith("/index-basic-info/" + code), "指数来源代码不符")
    if code == "000905":
        check(
            index["indexShortNameCn"] == "中证500" and index["indexFullNameCn"] == "中证小盘500指数",
            "中证500简称与全名不一致",
        )
    launched = date.fromisoformat(index["publishDate"])
    return key, index["indexFullNameCn"], launched, launched, "中证指数基本信息核对指数全名和代码。"


def read_candidate(code, manifest, files):
    index_code, name, identity, target = FIELDS[code]
    key, official, launched, floor, note = authorities(index_code, manifest, files)
    expected = {"510500": "中证500指数", "513330": "香港恒生互联网科技业指数"}.get(code, official)
    file = code + ".pdf"
    meta = manifest[file]
    page = page_reader(files[file])
    header, info, passage = page(1), page(identity), page(target)
    url = meta["url"]
    match = re.fullmatch(
        r"https://www\.sse\.com\.cn/disclosure/fund/announcement/c/new/([0-9-]{10})/([0-9]{6})_([0-9]{8})_[A-Z0-9]{4}\.pdf",
        url,
    )
    check(match and match[2] == code and match[1].replace("-", "") == match[3], code + " 公告地址不符")
    pub = date.fromisoformat(match[1])
    sent = header.split("送出日期：", 1)[1]
    if code == "513330":
        check(sent.startswith("二〇二六年三月三十一日") and pub == date(2026, 3, 31), "港股报告日期不符")
    else:
        check(day(sent) == pub, code + " PDF 送出日期与披露路径不符")
    check(re.search(r"基金主?代码" + code, info) and name in info, code + " 基金代码或简称不符")
    loc = re.search(
        r"上海证券交易所(?:基金合同生效日\d+年\d+月\d+日)?(?:上市日期)?(\d{4}[年-]\d{1,2}[月-]\d{1,2})",
        info,
    )
    check(bool(loc), code + " 无法核对交易所或上市日期")
    listed = day(loc[1])
    check(listed <= pub and launched <= pub, code + " 事件顺序异常")
    if identity == 1:
        check("交易币种人民币" in info, code + " 币种待核")
    if code == "588200":
        anchor = "本基金跟踪" + expected
    elif code in ("560010", "563800"):
        anchor = "标的指数（即" + expected + "）"
    else:
        anchor = "标的指数为" + expected
    check(anchor in passage, code + " 没有明确标的指数，不根据产品名或基准反推")
    if code == "589020":
        check(anchor + "（950125）" in passage, "材料设备原文代码不一致")
    if code == "513330":
        check("业绩比较基准" + official + "收益率" in info, "恒生指数名称需二次核验")
    # For legacy SSE uploads, preserve the later file migration as a conservative local bound.
    effective = max(pub, header_floor(meta), floor)
    check(effective <= date(2026, 12, 24), "上界晚于研究日")
    title = "基金产品资料概要" if identity == 1 else ("年度报告" if code == "513330" else "中期报告")
    return {
        "market": "SH",
        "code": code,
        "name": name,
        "listed": listed.isoformat(),
        "published": pub.isoformat(),
        "effective": effective.isoformat(),
        "index": official,
        "index_code": index_code,
        "raw_index_label": expected,
        "index_name_source": manifest[key]["url"],
        "index_name_as_of": floor.isoformat(),
        "index_launch": launched.isoformat(),
        "index_evidence": key,
        "index_evidence_sha256": manifest[key]["sha256"],
        "source": url,
        "sha256": meta["sha256"],
        "fetched": meta["fetched"],
        "locator": f"{title}第{identity}页基金代码、上市日和简称，第{target}页明确跟踪目标。" + note,
        "page": target,
        "last_modified": parsedate_to_datetime(meta["headers"]["Last-Modified"])
        .astimezone(CN)
        .isoformat(),
    }


def previous_candidates():
    """Use the previous public evidence set; no current or generated combined catalogue here."""
    older = HERE.parent / "historical-map"
    paths = [older / (name + "-candidates.json") for name in ("sh", "notice", "driver")]
    paths.append(ROOT / "stock" / "etf" / "mapping_anchors.json")
    prior = {}
    for path in paths:
        for row in json.loads(path.read_bytes()):
            if row["market"] != "SH":
                continue
            check(row["effective"] <= "2026-11-27", "旧样本非本区间全程有效")
            if row["code"] in prior:
                check(prior[row["code"]] == row["index_code"], "旧样本互相矛盾")
            prior[row["code"]] = row["index_code"]
    check(len(prior) == 77, "旧样本发生变化，请重建基准")
    return set(prior)


def coverage(rows):
    prior = previous_candidates()
    check(not (prior & set(FIELDS)), "候选与旧样本重叠")
    uri = (ROOT / "data" / "etf" / "shares.sqlite3").as_uri() + "?mode=ro&immutable=1"
    observations = {}
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        for day_, code, shares in db.execute(
            """SELECT day, code, shares FROM current_data
               WHERE market='SH' AND day BETWEEN '2026-11-27' AND '2026-12-24'
               ORDER BY day, code"""
        ):
            snapshot = observations.setdefault(day_, {})
            check(code not in snapshot and isinstance(shares, int), "日表重复或份额异常")
            snapshot[code] = shares
    check(len(observations) == 20, "历史交易日数有变")
    intervals = {}
    added = {code: 0 for code in FIELDS}
    last = None
    prior_available = None
    for stamp, today in observations.items():
        candidates = {r["code"] for r in rows if r["effective"] <= stamp}
        available = prior | candidates
        check(candidates <= set(today), "目标产品在当日日表缺失")
        current = {
            "products": len(today),
            "previous": len(prior & set(today)),
            "new": len(available & set(today)),
        }
        if last is not None:
            before = observations[last]
            both = set(today) & set(before)
            change = {c: today[c] - before[c] for c in both}
            covered = both & available & prior_available
            subset = set(FIELDS) & covered
            old = both & prior
            for c in subset:
                added[c] += abs(change[c])
            current.update(
                start=last,
                matched=len(both),
                matched_previous=len(old),
                matched_new=len(covered),
                absolute_sum=sum(abs(v) for v in change.values()),
                previous_sum=sum(abs(change[c]) for c in old),
                new_sum=sum(abs(change[c]) for c in covered),
                added_deltas={k: change[k] for k in sorted(subset)},
            )
        last, prior_available = stamp, available
        intervals[stamp] = current
    end = intervals["2026-12-24"]
    check((end["products"], end["previous"], end["new"]) == (951, 77, 92), "末日交集发生变化")
    check("513330" not in intervals["2026-12-07"]["added_deltas"], "禁止回填较早端点")
    check("513330" in intervals["2026-12-08"]["added_deltas"], "首个双端可用日错误")
    sums = {
        key: sum(row.get(key, 0) for row in intervals.values())
        for key in ("absolute_sum", "previous_sum", "new_sum")
    }
    check(sums["previous_sum"] + sum(added.values()) == sums["new_sum"], "绝对变化复算不符")
    return {
        "scope": "沪市，当前库中 2026-11-27 至 12-24 的 20 日交集。只比较相邻两日同时存在的产品，指数关系必须两端可用。按份计，不估算金额。选样事后偏向大幅变化，结果不代表今后覆盖能力。",
        "unit": "份",
        "totals": {
            **sums,
            "added_sum": sum(added.values()),
            "previous_fraction": sums["previous_sum"] / sums["absolute_sum"],
            "new_fraction": sums["new_sum"] / sums["absolute_sum"],
            "matched": sum(r.get("matched", 0) for r in intervals.values()),
        },
        "added_sum_per_code": added,
        "daily": intervals,
    }


def exclusions(files):
    empty = json.loads(files["product.json"])
    overview = json.loads(files["list.json"])
    check(empty["pageHelp"]["total"] == 0, "市场表返回内容有变")
    material = overview["pageHelp"]["data"]
    check(
        len(material) == 15 and all("LISTING_DATE" in r and "INDEX_NAME" in r for r in material),
        "列表字段有变",
    )
    check(not any(("STAT_DATE" in r or "TRADE_DATE" in r) for r in material), "日期字段有变")
    return {
        "fund_list": {
            "report": overview["sqlId"],
            "first_page": len(material),
            "reason": "有上市日，没有独立统计日。",
        },
        "product": {
            "report": empty["sqlId"],
            "records": empty["pageHelp"]["total"],
            "reason": "本次查询未返回数据。",
        },
        "sp_reference": "只有网页核实的指数代码摘录，无法在本地重读标普 PDF 原件。可独立重读基金公告中的跟踪目标。",
    }


def write(name, output):
    content = (json.dumps(output, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    target = HERE / name
    if not target.exists() or target.read_bytes() != content:
        target.write_bytes(content)


def main():
    index, files = original_files()
    rows = [read_candidate(code, index, files) for code in FIELDS]
    measures = coverage(rows)
    notes = exclusions(files)
    write("candidates.json", rows)
    write("coverage.json", measures)
    write(
        "checks.json",
        {
            "ok": True,
            "manifest_sha256": MANIFEST,
            "verified_records": len(index),
            "sse_pdfs": len(rows),
            "indices": len({r["index_code"] for r in rows}),
            "csi_api_copies": sum(
                k.endswith(".json") and re.fullmatch(r"[0-9A-Z]{6}\.json", k) is not None for k in files
            ),
            "hsi_pdf": 1,
            "sp_manual_excerpt": 1,
            "exclusions": notes,
            "prior": 77,
            "new": 92,
            "observed": 951,
            "through": "2026-12-24",
        },
    )
    print("Checked", len(rows), "SH ETF disclosures and 19 consecutive day pairs")
    print("2026-12-24: 77 / 951 -> 92 / 951")
    print(measures["totals"])


if __name__ == "__main__":
    main()
