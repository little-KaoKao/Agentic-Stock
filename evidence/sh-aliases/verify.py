"""Read dated identity, index and dividend evidence. No network and no writes outside this directory."""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import sqlite3
import sys
import zlib
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from email.utils import parsedate_to_datetime
from unittest.mock import patch

from collect import CODES, DAY_FROM, DAY_TO, HERE, LIST_SIZE, PUBLIC, ROOT

sys.path.insert(0, str(ROOT / "evidence" / "sh-extension"))
PIN = "508a104469b8752bb310314ca6cb76766588150e9edc6a91d038cb67ae9b5412"
REF = "df3f798eed8feb92cd91f03202b39dd784712ee1802fa5b1b65eef9e8a216883"
WINDOW = "2026-11-27"
CST = timezone(timedelta(hours=8))


def check(ok, detail):
    if not ok:
        raise ValueError(detail)


def locked(raw, sha):
    check(hashlib.sha256(raw).hexdigest() == sha, "来源摘要不一致")
    return raw


def save(name, record):
    out = (json.dumps(record, ensure_ascii=False, indent=2) + "\n").encode()
    file = HERE / name
    if not file.exists() or file.read_bytes() != out:
        file.write_bytes(out)


def field_day(text, field):
    m = re.search(re.escape(field) + r"(\d{4})年(\d{1,2})月(\d{1,2})日", text)
    check(m, field + " 日期缺失")
    return date(*map(int, m.groups())).isoformat()


def contract_text(raw):
    # Fixed official PDF only. Page 41 in the locked file uses stream 80 and a single /C2_0 Unicode map.
    objects = {
        int(key): block for key, block in re.findall(rb"(\d+) 0 obj\s*(.*?)endobj", raw, re.DOTALL)
    }

    def stream(k):
        return zlib.decompress(
            objects[k].split(b"stream", 1)[1].lstrip(b"\r\n").split(b"endstream", 1)[0]
        )

    table = {}
    for block in re.findall(rb"beginbfchar(.*?)endbfchar", stream(2840), re.DOTALL):
        table.update(
            {k: chr(int(v, 16)) for k, v in re.findall(rb"<([0-9A-F]{4})>\s*<([0-9A-F]{4})>", block)}
        )
    for block in re.findall(rb"beginbfrange(.*?)endbfrange", stream(2840), re.DOTALL):
        for a, b, c in re.findall(rb"<([0-9A-F]{4})>\s*<([0-9A-F]{4})>\s*<([0-9A-F]{4})>", block):
            for char in range(int(a, 16), int(b, 16) + 1):
                table[f"{char:04X}".encode()] = chr(int(c, 16) + char - int(a, 16))
    return "".join(
        table.get(code, "?")
        for chunk in re.findall(rb"<([0-9A-F]{4,})>", stream(80))
        for code in re.findall(rb".{4}", chunk)
    )


def originals():
    manifest = json.loads(locked((HERE / "manifest.json").read_bytes(), PIN))
    refs = json.loads(locked((HERE / "references.json").read_bytes(), REF))
    files = {}
    for name, m in manifest.items():
        check(m == json.loads((PUBLIC / (name + ".json")).read_bytes()), "原件记录发生变化")
        files[name] = locked(gzip.decompress((PUBLIC / (name + ".gz")).read_bytes()), m["sha256"])
    for name, folder in [("000905.json", "sh-extension"), ("fund.js", "volume-sh")]:
        files[name] = locked(
            gzip.decompress((HERE.parent / folder / "sources" / (name + ".gz")).read_bytes()),
            refs[name]["sha256"],
        )
    return manifest, refs, files


def identity(code, manifest, refs, files):
    from extract import page_reader

    south = code == "510500"
    notice, summary = (code + "-" + kind + ".pdf" for kind in ("name", "summary"))
    change = page_reader(files[notice])(1)
    page = page_reader(files[summary])
    p1, p2 = page(1), page(2)
    m = manifest[notice]
    pub = m["url"].split("/")[-2]
    summary_day = field_day(p1, "送出日期：")
    new_day = field_day(change, "自")
    full, abbrev, short, old, expanded, index_id = (
        (
            "中证500交易型开放式指数证券投资基金",
            "南方中证500ETF",
            "500ETF",
            "中证500ETF",
            "中证500ETF南方",
            "000905",
        )
        if south
        else (
            "上证红利交易型开放式指数证券投资基金",
            "华泰柏瑞上证红利ETF",
            "红利ETF",
            "红利ETF",
            "红利ETF华泰柏瑞",
            "000015",
        )
    )
    check(code + full + old + expanded in change and "变更扩位证券简称" in change, "更名行不符")
    check(
        full + "基金产品资料概要" in p1
        and "基金简称" + abbrev + "基金代码" + code in p1
        and "上海证券交易所" in p1,
        "基金代码与简称不一致",
    )
    check(
        pub < new_day <= summary_day < WINDOW and manifest[summary]["url"].split("/")[-2] == summary_day,
        "事件日期顺序异常",
    )
    key = index_id + ".json"
    csi = json.loads(files[key])["data"]
    check(csi["indexCode"] == index_id and csi["publishDate"] < pub, "指数代码或发布日期异常")
    label = csi["indexFullNameCn"]
    if south:
        check("场内简称：" + short + "；" + expanded in p1, "场内简称异常")
        raw_label = csi["indexShortNameCn"] + "指数"
        target, key_page = summary, 2
        text = p2
    else:
        check("业绩比较基准" + label + "收益率" in p2, "业绩基准不符")
        raw_label = label
        target, key_page = "510880-contract.pdf", 41
        text = contract_text(files[target])
        check(full + "基金合同" in text, "合同名称异常")
    check("本基金的标的指数为" + raw_label + "。" in text, "未核到明文标的指数")

    def source(item, page):
        meta = manifest[item]
        return {
            "source": meta["url"],
            "sha256": meta["sha256"],
            "published": meta["url"].split("/")[-2],
            "page": page,
        }

    floor = max(
        (
            parsedate_to_datetime(manifest[item]["headers"]["Last-Modified"]).astimezone(CST).date()
            + timedelta(days=1)
        ).isoformat()
        for item in (notice, summary, target)
    )
    idx = refs[key] if south else manifest[key]
    return {
        "market": "SH",
        "code": code,
        "name": abbrev,
        "raw_name": short,
        "nav_name": expanded,
        "full_name": full,
        "old_expanded_name": old,
        "name_effective": new_day,
        "published": pub,
        "effective": max(floor, new_day, summary_day),
        "index": label,
        "index_code": index_id,
        "raw_index_label": raw_label,
        "source": m["url"],
        "sha256": m["sha256"],
        "fetched": m["fetched"],
        "locator": "更名公告第1页核对代码、全称、变更前后扩位简称及日期。产品资料概要第1页核对基金简称。"
        + ("概要第2页" if south else "基金合同第41页")
        + "核对标的指数。",
        "summary_evidence": source(summary, 1),
        "target_evidence": source(target, key_page),
        "index_name_source": idx["url"],
        "index_evidence_sha256": idx["sha256"],
    }


def cash_and_name(item, manifest, refs, files):
    from extract import page_reader

    from stock.etf import disclosures
    from stock.quotes import _js_value

    code = item["code"]
    key = code + "-notices.json"
    m = manifest[key]
    entry = {**m, "body": files[key].decode("utf8"), "observed": m["fetched"]}
    with patch.object(disclosures, "_SIZE", LIST_SIZE):
        total, news = disclosures._sh_page(entry, code, DAY_FROM, DAY_TO, 1)
    check(total == len(news) == ({"510500": 28, "510880": 17}[code]), "公告列表不完整")
    by_url = {r["url"]: r for r in news}
    for name, meta in manifest.items():
        if name.startswith(code) and name.endswith(".pdf"):
            check(meta["url"] in by_url, "PDF 与产品公告名单不符")
    notices = [r for r in news if WINDOW <= r["date"] <= DAY_TO]
    check(
        not any(
            re.search("分红|除权|除息|收益分配|折算|分拆|拆分|合并基金|变更简称", r["title"])
            for r in notices
        ),
        "窗口内有待核事件",
    )
    cash = []
    for name, m in manifest.items():
        if not name.startswith(code + "-div-"):
            continue
        detail = page_reader(files[name])(2)
        check(
            "基金主代码" + code in detail
            and "基金简称" + item["name"] in detail
            and item["full_name"] in detail,
            "分红产品不符",
        )
        amount = re.search(r"本次分红方案（单位：元/10份基金份额）([\d.]+)", detail)[1]
        record, ex, pay = (field_day(detail, k) for k in ["权益登记日", "除息日", "现金红利发放日"])
        published = by_url[m["url"]]["date"]
        check(published <= record < ex <= pay < WINDOW, "区间内存在分红或日期异常")
        cash.append(
            {
                "published": published,
                "record": record,
                "ex_day": ex,
                "paid": pay,
                "cash_per_ten_cny": amount,
                "cash_per_unit_cny": str(Decimal(amount) / 10),
                "source": m["url"],
                "page": 2,
                "sha256": m["sha256"],
            }
        )
    check(
        {r["source"] for r in cash} == {r["url"] for r in news if "分红公告" in r["title"]},
        "还有分红公告未读",
    )
    ref = refs["old-nav-" + code]
    source = locked(
        gzip.decompress((HERE.parent / "old-nav-focus" / ref["file"]).read_bytes()), ref["sha256"]
    ).decode("utf-8-sig")
    check(
        _js_value(source, "fS_code") == code and _js_value(source, "fS_name") == item["nav_name"],
        "净值曲线标识不符",
    )
    markers = []
    days = []
    for p in _js_value(source, "Data_netWorthTrend"):
        d = datetime.fromtimestamp(p["x"] // 1000, CST).date().isoformat()
        if DAY_FROM <= d <= DAY_TO and p["unitMoney"]:
            markers.append(d)
        if WINDOW <= d <= DAY_TO:
            days.append(d)
    check(markers == sorted(r["ex_day"] for r in cash), "曲线除息标记与公告不同")
    check(
        json.loads(files[code + "-cash.json"])["result"] == []
        and cash
        and b"COMMON_SSE_ZQPZ_JJLB_JYGK_LNFHQK_L" in files["fund.js"],
        "历年分红接口需复核",
    )
    return {
        "code": code,
        "notices": total,
        "window_disclosures": notices,
        "cash": sorted(cash, key=lambda x: x["ex_day"]),
        "unit_money_marker_dates": markers,
        "window_ex_dates": [],
        "excluded_source": "历年分红接口返回空表，与明确的年度分红公告矛盾。",
    }, days


def main():
    from extract import page_reader

    from stock.etf.sources import decode

    manifest, refs, files = originals()
    items = [identity(c, manifest, refs, files) for c in CODES]
    ref = locked(
        (HERE.parent / "old-nav-focus" / "references.json").read_bytes(), refs["daily_references"]
    )
    daily = json.loads(ref)["daily_sh"]
    check(len(daily) == 21 and min(daily) == WINDOW and max(daily) == DAY_TO, "份额日期范围不符")
    db_file = ROOT / "data" / "etf" / "shares.sqlite3"
    with closing(sqlite3.connect(db_file.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        for day, m in daily.items():
            (blob,) = db.execute("SELECT payload FROM responses WHERE hash=?", (m["sha256"],)).fetchone()
            rows = decode("SH", day, 1, locked(gzip.decompress(blob), m["sha256"])).rows
            known = {r["code"]: r["name"] for r in rows}
            check(
                all(known[r["code"]] == r["raw_name"] and r["effective"] <= day for r in items),
                "上交所日表简称或时点有变",
            )
    results = []
    for item in items:
        report, days = cash_and_name(item, manifest, refs, files)
        check(days == sorted(daily), "净值曲线与交易所份额不能逐日对齐")
        results.append(report)
    note = page_reader(files["510880-method.pdf"])(1)
    check(
        "指数编制方案" in note and "标的指数均为上证红利指数" in note and "2026年12月14日起生效" in note,
        "指数规则修订需核查",
    )
    save(
        "checks.json",
        {
            "verified": True,
            "manifest_sha256": PIN,
            "references_sha256": REF,
            "first": WINDOW,
            "last": DAY_TO,
            "days": len(daily),
            "verified_nav_dates": len(daily) * len(items),
            "observations": results,
            "index_change": {
                "code": "510880",
                "published": "2026-12-09",
                "effective": "2026-12-14",
                "note": "上证红利指数权重上限规则修订，标的指数仍为上证红利指数。",
                "source": manifest["510880-method.pdf"]["url"],
            },
        },
    )
    save("candidates.json", items)
    print(
        "Validated 2 aliases, 42 product-days, 45 announcement titles, 3 distributions outside the window."
    )


if __name__ == "__main__":
    main()
