"""Offline reconstruction of the 2026-11-27..12-25 SZSE ETF volume reference.

Only --write creates or replaces this directory's derived JSON files. Public source
responses, the business database, and third-party archives are always read-only.
"""

from __future__ import annotations

import gzip
import hashlib
import html
import json
import os
import re
import sqlite3
import sys
import warnings
from collections import Counter
from contextlib import closing
from datetime import date, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.dont_write_bytecode = True
os.environ.update(STOCK_OFFLINE="1", TMP=str(HERE), TEMP=str(HERE), TMPDIR=str(HERE))


def offline(event, args):
    if event.startswith("socket.") and event != "socket.__new__":
        raise RuntimeError("This verification is offline.")


sys.addaudithook(offline)
MANIFEST = "3f00dacec67e43a19beac829e38153b3151a5b7281bf50584e89aa97a8e3f9d1"
MEMBERS = "a5c416d8bfaf9b5ade89731a5ed88776524493841aa02a54850c7dd918173252"
LIST = "5c61a6cde13bc152207615b644383349c1a4c065419b09e29dfc4834a1f8652a"
TENCENT = {
    "159770": "8b0ba82f4fe1e2018bcab619425f5cf92812f435dd3a6764d889c74d6cce751c",
    "159915": "1f8b84d295315a2828d335c301d0da43e672dad3ea7470a214518019fd3e2a12",
    "159758": "3deb5edbde8fab7fd91166232d5289f4c8c5656583d1264f3ca4d46bae157e81",
}
DATES = [
    ("2026-11-27", "2026-11-27"),
    ("2026-11-30", "2026-12-04"),
    ("2026-12-07", "2026-12-11"),
    ("2026-12-14", "2026-12-18"),
    ("2026-12-21", "2026-12-25"),
]
COLUMNS = (
    "交易日期",
    "证券代码",
    "证券简称",
    "前收",
    "开盘",
    "最高",
    "最低",
    "今收",
    "涨跌幅（%）",
    "成交量（万份）",
    "成交金额(万元)",
)
FIELDS = ("jyrq", "zqdm", "zqjc", "qss", "ks", "zg", "zd", "ss", "sdf", "cjgs", "cjje")
ALLOWED = {"www.szse.cn"}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def field(text):
    return re.sub(r"<[^>]*>|\s+", "", html.unescape(text))


def convert(raw):
    assert re.fullmatch(r"(?:0|[1-9]\d{0,2}(?:,\d{3})*|[1-9]\d*)\.\d{2}", raw), raw
    value = Decimal(raw.replace(",", "")) * 10_000
    assert value == int(value) and value % 100 == 0
    return int(value)


def archive():
    body = (HERE / "manifest.json").read_bytes()
    assert sha(body) == MANIFEST
    manifest = json.loads(body)
    inputs = {}
    for key, record in manifest.items():
        body = gzip.decompress((HERE / "sources" / f"{key}.gz").read_bytes())
        assert sha(body) == record["sha256"] and len(body) == record["bytes"]
        parsed = urlsplit(record["source"])
        assert parsed.scheme == "https" and parsed.hostname in ALLOWED
        assert datetime.fromisoformat(record["fetched"]).utcoffset() == timedelta(hours=8)
        inputs[key] = body
    return manifest, inputs


def sheet(data, expected, title=None):
    from openpyxl import load_workbook
    from openpyxl.xml import DEFUSEDXML

    assert DEFUSEDXML
    with ZipFile(BytesIO(data)) as z:
        assert len(z.infolist()) < 100 and sum(k.file_size for k in z.infolist()) < 20_000_000
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Workbook contains no default style.*")
        book = load_workbook(BytesIO(data), read_only=True, data_only=True, keep_links=False)
    try:
        assert len(book.sheetnames) == 1 and (not title or book.sheetnames == [title])
        ws = book.worksheets[0]
        ws.reset_dimensions()
        rows = list(ws.iter_rows(values_only=True))
        assert len(rows) == expected + 1
        return rows
    finally:
        book.close()


def membership():
    # Keep the acceptance universe fixed to the first validated share batch.
    src = ROOT / "data" / "etf" / "shares.sqlite3"
    with closing(sqlite3.connect(src.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        rows = db.execute(
            "SELECT r.day,r.code,r.name FROM revisions r JOIN "
            "(SELECT day, MIN(id) id FROM batches WHERE market='SZ' AND state='ok' "
            "AND day BETWEEN ? AND ? GROUP BY day) b ON b.id=r.batch "
            "WHERE r.market='SZ' AND r.removed=0 ORDER BY r.day,r.code",
            (DATES[0][0], DATES[-1][1]),
        ).fetchall()
        assert sha(encode(rows).encode()) == MEMBERS
        listing = db.execute(
            "SELECT url,fetched,metadata_hash FROM securities WHERE day=? AND market='SZ' AND hash=?",
            (DATES[-1][1], LIST),
        ).fetchone()

        def blob(digest):
            payload = gzip.decompress(
                db.execute("SELECT payload FROM responses WHERE hash=?", (digest,)).fetchone()[0]
            )
            assert sha(payload) == digest
            return payload

        meta = json.loads(blob(listing[2]))[0]["metadata"]
        assert DATES[-1][1] in meta["cols"]["dqgm"] and meta["cols"]["ssrq"] == "上市日期"
        table = sheet(blob(LIST), int(meta["recordcount"]))
    assert table[0][:5] == ("基金代码", "基金简称", "基金类别", "投资类别", "上市日期")
    listed = {
        r[0].strip(): (r[1].strip(), date.fromisoformat(r[4]).isoformat(), i)
        for i, r in enumerate(table[1:], 2)
        if r[2] == "ETF"
    }
    return (
        {(day, code): name for day, code, name in rows},
        listed,
        dict(
            listed_snapshot="2026-12-25",
            url=listing[0],
            fetched=listing[1],
            sha256=LIST,
            metadata_sha256=listing[2],
        ),
    )


def official(manifest, inputs, universe):
    all_quotes = {}
    matched = {}
    weeks = []
    for week, (start, end) in enumerate(DATES, 48):
        meta_key = f"week-{week}"
        key = f"daily-{week}.xlsx"
        (tab,) = json.loads(inputs[meta_key])
        m = tab["metadata"]
        assert m["catalogid"] == "1815_stock_snapshot" and m["tabkey"] == "tab2"
        assert m["name"] == "基金行情" and m["excel"] == "xlsx"
        assert m["subname"] == start + "至" + end
        assert "所有交易方式汇总值" in field(m["footer"])
        assert tuple(field(m["cols"][k]) for k in FIELDS) == COLUMNS
        assert (date.fromisoformat(end) - date.fromisoformat(start)).days <= 4
        for source in (manifest[meta_key], manifest[key]):
            parsed = urlsplit(source["source"])
            query = parse_qs(parsed.query, keep_blank_values=True)
            assert query["CATALOGID"] == [m["catalogid"]] and query["TABKEY"] == ["tab2"]
            assert [query["txtBeginDate"], query["txtEndDate"]] == [[start], [end]]
            assert query["txtDMorJC"] == [""]
        src = manifest[key]
        table = sheet(inputs[key], m["recordcount"], "基金行情")
        assert table[0] == COLUMNS
        prefix = [tuple(r[k] for k in FIELDS) for r in tab["data"]]
        assert m["pageno"] == 1 and len(prefix) == m["pagesize"] == 10 and table[1:11] == prefix
        weeks.append(
            dict(
                start=start,
                end=end,
                observations=m["recordcount"],
                first_rows=len(prefix),
                xlsx_sha256=src["sha256"],
                metadata_sha256=manifest[meta_key]["sha256"],
            )
        )
        for i, row in enumerate(table[1:], 2):
            day, code, name = row[:3]
            assert start <= day <= end and date.fromisoformat(day).weekday() < 5
            assert re.fullmatch("[0-9]{6}", code) and name
            pair = (day, code)
            assert pair not in all_quotes
            all_quotes[pair] = row
            if pair not in universe:
                continue
            assert name == universe[pair]
            matched[pair] = dict(
                market="SZ",
                code=code,
                day=day,
                volume=convert(row[9]),
                amount=convert(row[10]),
                raw_volume=row[9],
                volume_unit="万份",
                raw_amount=row[10],
                amount_unit="万元",
                source=src["source"],
                sha256=src["sha256"],
                fetched=src["fetched"],
                locator=f"基金行情!J{i}:K{i}",
            )
    # A separate code-specific two-day JSON request verifies the sample directly.
    (focus,) = json.loads(inputs["159770-two"])
    assert focus["metadata"]["tabkey"] == "tab2" and focus["metadata"]["recordcount"] == 2
    assert {x["jyrq"] for x in focus["data"]} == {"2026-12-24", "2026-12-25"}
    for row in focus["data"]:
        assert tuple(row[k] for k in FIELDS) == all_quotes[row["jyrq"], "159770"]
    return all_quotes, matched, weeks


def overview(data, quotes):
    out = []
    for day, key in (("2026-12-24", "daily-24"), ("2026-12-25", "daily-probe")):
        (tab,) = json.loads(data[key])
        m = tab["metadata"]
        assert m["catalogid"] == "scsj_jjrdgk"
        assert any(x["name"] == "txtQueryDate" and x["defaultValue"] == day for x in m["conditions"])
        assert (
            field(m["cols"]["cjl"]) == "成交量（万份）"
            and field(m["cols"]["cjje"]) == "成交金额（万元）"
        )
        (etf,) = [row for row in tab["data"] if field(row["lbmc"]) == "ETF"]
        lines = [r for r in quotes.values() if r["day"] == day]
        checks = {}
        for name, attr in (("volume", "cjl"), ("amount", "cjje")):
            total = sum(r[name] for r in lines)
            official = convert(etf[attr])
            checks[name] = dict(
                sum_of_displayed_rows=total,
                official_total=official,
                difference=total - official,
                official_raw=etf[attr],
            )
        out.append(dict(day=day, rows=len(lines), source_key=key, **checks))
    return out


def comparison(rows, all_quotes):
    out = []
    for code, digest in TENCENT.items():
        body = (ROOT / "data" / "sources" / "tencent" / digest).read_bytes()
        assert sha(body) == digest
        key = "sz" + code
        obj = json.loads(body)["data"][key]
        assert obj["qt"][key][2] == code
        samples = []
        for bar in obj["day"]:
            day = bar[0]
            pair = (day, code)
            if pair not in rows:
                continue
            row = rows[pair]
            raw = all_quotes[pair]
            numbers = (raw[4], raw[7], raw[5], raw[6])
            equal = all(Decimal(a) == Decimal(b) for a, b in zip(bar[1:5], numbers, strict=True))
            estimate = Decimal(row["volume"]) / Decimal(bar[5])
            samples.append(
                dict(
                    day=day,
                    raw_volume_tencent=bar[5],
                    volume_szse=row["volume"],
                    amount_szse=row["amount"],
                    ohlc_equal=equal,
                    quotient=str(estimate.quantize(Decimal("0.000001"))),
                )
            )
        assert len(samples) == len({s["day"] for s in samples}) == 21
        out.append(
            dict(
                code=code,
                tencent_sha256=digest,
                observations=len(samples),
                ohlc_equal=sum(s["ohlc_equal"] for s in samples),
                different_quotients=len({s["quotient"] for s in samples}),
                rows=samples,
            )
        )
    return out


def main(write):
    manifest, raw = archive()
    names, listed, listing_source = membership()
    all_quotes, matched, weeks = official(manifest, raw, names)
    miss = sorted(names.keys() - matched.keys())
    assert len(miss) == 6
    prelisting = []
    for day, code in miss:
        name, first, n = listed[code]
        assert name == names[day, code] and day < first
        prelisting.append(dict(day=day, code=code, name=name, listing_date=first, listing_row=n))
    # These codes identify a separate set of quote records. No missing share value is filled.
    departures = [
        list(all_quotes[p])
        for p in sorted(all_quotes.keys() - names.keys())
        if p[1] in {"159528", "159895"}
    ]
    assert len(names) == 16430 and len(matched) == 16424 and len(all_quotes) == 23062
    days = sorted({d for d, _ in names})
    assert len(days) == 21 and all((d, c) in matched for d in days for c in TENCENT)
    counts = []
    src = Counter(k[0] for k in all_quotes)
    etfs = Counter(k[0] for k in names)
    joined = Counter(k[0] for k in matched)
    for day in days:
        counts.append(
            dict(
                day=day,
                funds=src[day],
                members=etfs[day],
                matched=joined[day],
                missing=etfs[day] - joined[day],
            )
        )
    evidence = {
        "ok": True,
        "scope": "按份额表统计日、代码、简称与深交所基金历史行情逐只匹配。成交量和金额涵盖所有交易方式。",
        "precision": "原表万份、万元，均为两位小数。换算到份及元后的显示粒度均为一百。",
        "manifest_sha256": MANIFEST,
        "membership_sha256": MEMBERS,
        "fund_quotes": len(all_quotes),
        "members": len(names),
        "matched": len(matched),
        "days": counts,
        "windows": weeks,
        "prelisting": prelisting,
        "listing_source": listing_source,
        "known_departure_quote_only": departures,
        "zero_display": [r for r in matched.values() if r["volume"] == 0 or r["amount"] == 0],
        "aggregates": overview(raw, matched),
        "tencent": comparison(matched, all_quotes),
        "comparison_note": "quotient 为交易所展示值换算为份后除以腾讯接口原数。未认定后者单位，未用其填补任何成交量。",
        "focused_json_sha256": manifest["159770-two"]["sha256"],
    }
    lines = [encode(matched[p]) for p in sorted(matched)]
    encoded = ("[\n" + ",\n".join(lines) + "\n]\n").encode()
    evidence["candidate_sha256"] = sha(encoded)
    outputs = {
        "candidates.json": encoded,
        "verified.json": (json.dumps(evidence, ensure_ascii=False, indent=2) + "\n").encode(),
    }
    for name, output in outputs.items():
        target = HERE / name
        if write:
            target.write_bytes(output)
        assert target.read_bytes() == output, f"{name} 与原件复算结果不同"
    print(
        "PASS",
        len(days),
        "days",
        len(all_quotes),
        "fund rows",
        len(matched),
        "matches",
        len(miss),
        "prelisting",
        sha(encoded),
    )


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in ([], ["--write"]):
        raise SystemExit("Use python verify.py [--write] without -O")
    main(sys.argv[1:] == ["--write"])
