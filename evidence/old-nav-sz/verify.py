"""Rebuild the SZSE NAV acceptance extract. Never contacts a remote site or changes the data store."""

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
os.environ.update(STOCK_OFFLINE="1", TEMP=str(HERE), TMP=str(HERE), TMPDIR=str(HERE))
sys.dont_write_bytecode = True


def offline(event, args):
    if event.startswith("socket.") and event != "socket.__new__":
        raise RuntimeError("Network access is disabled in this verification.")


sys.addaudithook(offline)
MANIFEST = "11839fe4a095f615b3d4ab10ade3b2048a17e87d8f4632a1b1e4794393616b67"
UNIVERSE = "ef72f4414ed4d50cc3d8b9521a653ee9ef9c9084c2cf51f74aefac329363bc65"
EAST = "951dd5edd89f6ce48399bfbcd417517dd9d4c8fbfaec9650cad1cb54af184a93"
LIST = "5c61a6cde13bc152207615b644383349c1a4c065419b09e29dfc4834a1f8652a"
PERIODS = (
    ("2026-11-27", "2026-12-01"),
    ("2026-12-02", "2026-12-04"),
    ("2026-12-07", "2026-12-11"),
    ("2026-12-14", "2026-12-18"),
    ("2026-12-21", "2026-12-22"),
    ("2026-12-23", "2026-12-24"),
)
FIELDS = ("nav_date", "fund_code", "security_short_name", "nav_per_share")
HEADERS = ("净值日期", "基金代码", "基金简称", "单位基金净值(元)")
SAMPLE = ("159770", "159915", "159758")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def plain(text):
    return html.unescape(re.sub("<[^>]+>", "", text)).strip()


def archive():
    raw = (HERE / "manifest.json").read_bytes()
    assert digest(raw) == MANIFEST
    manifest = json.loads(raw)
    files = {}
    for key, item in manifest.items():
        assert urlsplit(item["source"]).scheme == "https"
        assert urlsplit(item["source"]).hostname in {"www.szse.cn", "fund.eastmoney.com"}
        body = gzip.decompress((HERE / "sources" / f"{key}.gz").read_bytes())
        assert item["bytes"] == len(body) and item["sha256"] == digest(body)
        assert datetime.fromisoformat(item["fetched"]).utcoffset() == timedelta(hours=8)
        files[key] = body
    assert b'data-s-catalog-id="1833"' in files["sz-open"]
    return manifest, files


def table(body, title=None):
    from openpyxl import load_workbook
    from openpyxl.xml import DEFUSEDXML

    assert DEFUSEDXML
    with ZipFile(BytesIO(body)) as z:
        assert len(z.infolist()) < 80 and sum(f.file_size for f in z.infolist()) < 16_000_000
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Workbook contains no default style.*")
        book = load_workbook(BytesIO(body), read_only=True, data_only=True, keep_links=False)
    try:
        assert len(book.sheetnames) == 1 and (not title or book.sheetnames == [title])
        ws = book.worksheets[0]
        ws.reset_dimensions()
        return list(ws.iter_rows(values_only=True))
    finally:
        book.close()


def known_data():
    # Pin each date to its first successful, independently collected SZSE share batch.
    path = ROOT / "data" / "etf" / "shares.sqlite3"
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        rows = db.execute(
            "SELECT r.day,r.code,r.name FROM revisions r JOIN "
            "(SELECT day,MIN(id) id FROM batches WHERE market='SZ' AND state='ok' "
            "AND day BETWEEN ? AND ? GROUP BY day) b ON b.id=r.batch "
            "WHERE r.market='SZ' AND r.removed=0 ORDER BY r.day,r.code",
            (PERIODS[0][0], PERIODS[-1][1]),
        ).fetchall()
        assert digest(encode(rows).encode()) == UNIVERSE

        def response(sha):
            body = gzip.decompress(
                db.execute("SELECT payload FROM responses WHERE hash=?", (sha,)).fetchone()[0]
            )
            assert digest(body) == sha
            return body

        url, stamp, meta = db.execute(
            "SELECT url,fetched,metadata_hash FROM securities WHERE market='SZ' AND day='2026-12-25' AND hash=?",
            (LIST,),
        ).fetchone()
        listing_meta = json.loads(response(meta))[0]["metadata"]
        assert "2026-12-25" in listing_meta["cols"]["dqgm"]
        fund_table = table(response(LIST))
        assert len(fund_table) == listing_meta["recordcount"] + 1
        assert fund_table[0][:5] == ("基金代码", "基金简称", "基金类别", "投资类别", "上市日期")
        reference = {
            r[0].strip(): (r[1].strip(), r[3].strip(), r[4].strip())
            for r in fund_table[1:]
            if r[2] == "ETF"
        }
        daily, time = db.execute(
            "SELECT source,fetched FROM nav_batches WHERE day='2026-12-24' AND hash=?", (EAST,)
        ).fetchone()
        east = response(EAST)
    sources = {
        "shares": {"market": "SZ", "rows": len(rows), "membership_sha256": UNIVERSE},
        "later_listing": {
            "day": "2026-12-25",
            "source": url,
            "fetched": stamp,
            "sha256": LIST,
            "metadata_sha256": meta,
        },
        "east": {"source": daily, "fetched": time, "sha256": EAST},
    }
    return {(d, c): n for d, c, n in rows}, reference, east, sources


def parse_archive(manifest, files, universe):
    all_rows = {}
    result = {}
    batches = []
    for start, end in PERIODS:
        key = "sz-open-" + start[-2:] + "-" + end[-2:]
        xlsx = key + ".xlsx"
        for name in (key, xlsx):
            url = urlsplit(manifest[name]["source"])
            query = parse_qs(url.query)
            assert url.hostname == "www.szse.cn" and url.path == "/api/report/ShowReport" + (
                "/data" if name == key else ""
            )
            assert query["CATALOGID"] == ["1833"] and query["TABKEY"] == ["tab1"]
            assert query["txtKsrq"] == [start] and query["txtZzrq"] == [end]
        (summary,) = json.loads(files[key])
        m = summary["metadata"]
        assert m["catalogid"] == "1833" and m["name"] == "开放式基金净值"
        assert m["tabkey"] == "tab1" and m["excel"] == "xlsx"
        assert tuple(plain(m["cols"][k]) for k in FIELDS) == HEADERS
        params = {r["name"]: r["defaultValue"] for r in m["conditions"]}
        assert (params["txtKsrq"], params["txtZzrq"]) == (start, end)
        assert date.fromisoformat(end) - date.fromisoformat(start) <= timedelta(days=4)
        values = table(files[xlsx], m["name"])
        assert values[0] == HEADERS and len(values) == m["recordcount"] + 1
        prefix = [tuple(r[k] for k in FIELDS) for r in summary["data"]]
        assert m["pageno"] == 1 and m["pagesize"] == len(prefix) == 20
        assert m["pagecount"] == (m["recordcount"] + 19) // 20
        assert prefix == values[1:21]
        evidence = manifest[xlsx]
        batches.append(
            dict(
                start=start,
                end=end,
                records=m["recordcount"],
                first_rows=len(prefix),
                json=key,
                xlsx=xlsx,
                meta_sha256=manifest[key]["sha256"],
                sha256=evidence["sha256"],
            )
        )
        for i, (day, code, name, nav) in enumerate(values[1:], 2):
            assert start <= day <= end and date.fromisoformat(day).weekday() < 5
            assert re.fullmatch("[0-9]{6}", code) and name == name.strip() and name
            assert re.fullmatch("[0-9]+[.][0-9]{4}", nav) and Decimal(nav) > 0
            marker = day, code
            assert marker not in all_rows
            all_rows[marker] = (name, nav)
            if marker not in universe:
                continue
            assert name == universe[marker]
            result[marker] = dict(
                market="SZ",
                code=code,
                day=day,
                name=name,
                nav=nav,
                unit="元/份",
                source=evidence["source"],
                sha256=evidence["sha256"],
                fetched=evidence["fetched"],
                locator=f"开放式基金净值!D{i}",
            )
    # The code-level detail is only a ten-row control. It never supplies coverage.
    reference = json.loads(files["sz-sample"])[0]
    assert reference["metadata"]["catalogid"] == "fund_jjjz"
    assert len(reference["data"]) == 10
    for row in reference["data"]:
        day, code, name, value = (row[k] for k in FIELDS)
        assert code == "159770" and all_rows[day, code] == (name, value)
    return all_rows, result, batches


def compare_east(source, selected, listing, missing):
    # This HTML file is fixed by SHA. Read the second date's *unit* value at offset
    # eight, never cumulative value (offset nine), nor price/discount (12/13).
    html_text = source.decode("gb18030")
    assert 'id="tr159770"' in html_text
    preamble = re.split(r'<tr\b[^>]* id="tr[0-9]{6}"', html_text, maxsplit=1)[0]
    headings = [plain(x) for x in re.findall(r"<td\b[^>]*>(.*?)</td>", preamble, re.S | re.I)]
    assert headings[-13:] == [
        "基金代码",
        "基金简称",
        "类型",
        "2026-12-25",
        "2026-12-24",
        "增长值",
        "增长率",
        "市价",
        "折价率",
        "单位净值",
        "累计净值",
        "单位净值",
        "累计净值",
    ], headings[-13:]
    table_rows = {}
    for code, content in re.findall(r'<tr\b[^>]* id="tr([0-9]{6})"[^>]*>(.*?)</tr>', html_text, re.S):
        cells = [plain(x) for x in re.findall(r"<td\b[^>]*>(.*?)</td>", content, re.S | re.I)]
        assert len(cells) == 14 and code == cells[3] and code not in table_rows
        table_rows[code] = (cells[4].removesuffix("行情吧档案"), cells[8])
    linked = []
    absent = []
    shortened = []
    for (day, c), item in selected.items():
        if day != "2026-12-24":
            continue
        if c not in table_rows or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", table_rows[c][1]):
            absent.append(dict(code=c, name=item["name"], kind_on_25=listing[c][1]))
            continue
        name, v = table_rows[c]
        if name != item["name"]:
            shortened.append({"code": c, "sz": item["name"], "east": name})
        assert Decimal(v) == Decimal(item["nav"])
        linked.append(c)
    only_east = []
    neither = []
    for item in missing:
        code = item["code"]
        name, value = table_rows[code]
        assert item["day"] == "2026-12-24" and name and item["name"].startswith(name)
        entry = {
            "code": code,
            "day": item["day"],
            "sz": item["name"],
            "east": name,
            "nav": None if value == "---" else value,
            "unit": "元/份",
            "locator": f"tr#tr{code} > td:nth-child(9)",
        }
        if entry["nav"] is None:
            neither.append(entry)
        else:
            assert re.fullmatch(r"[0-9]+\.[0-9]{4}", value) and Decimal(value) > 0
            only_east.append(entry)
    assert len(only_east) == 20 and sum(x["sz"] == x["east"] for x in only_east) == 17
    assert [x["code"] for x in neither] == ["159822"]
    return dict(
        day="2026-12-24",
        compared=len(linked),
        unit_value_equal=len(linked),
        exact_name_equal=len(linked) - len(shortened),
        different_names=sorted(shortened, key=lambda r: r["code"]),
        no_numeric_east=sorted(absent, key=lambda r: r["code"]),
        only_east=only_east,
        neither=neither,
        union_by_code=len(linked) + len(absent) + len(only_east),
    )


def verify(write):
    manifest, files = archive()
    names, listing, east, sources = known_data()
    rows, selected, batches = parse_archive(manifest, files, names)
    assert (len(rows), len(names), len(selected)) == (21277, 15644, 15623)
    days = sorted({d for d, _ in names})
    assert len(days) == 20 and days == sorted({d for d, _ in rows})
    m = Counter(d for d, _ in names)
    n = Counter(d for d, _ in selected)
    t = Counter(d for d, _ in rows)
    coverage = [
        dict(day=d, open_funds=t[d], etf_shares=m[d], matched=n[d], missing=m[d] - n[d]) for d in days
    ]
    missing = []
    for d, c in sorted(names.keys() - selected.keys()):
        assert d == "2026-12-24" and names[d, c] == listing[c][0]
        missing.append(dict(day=d, code=c, name=names[d, c], kind_on_25=listing[c][1]))
    assert len(missing) == 21 and {r["kind_on_25"] for r in missing} == {"其它基金"}
    overlap = compare_east(east, selected, listing, missing)
    assert overlap["compared"] == 762 and len(overlap["no_numeric_east"]) == 3
    assert overlap["exact_name_equal"] == 575 and overlap["union_by_code"] == 785
    samples = [selected[d, c] for d in ("2026-12-23", "2026-12-24") for c in SAMPLE]
    encoded = ("[\n" + ",\n".join(encode(selected[k]) for k in sorted(selected)) + "\n]\n").encode()
    checks = {
        "ok": True,
        "manifest_sha256": MANIFEST,
        "candidate_sha256": digest(encoded),
        "dates": len(coverage),
        "fund_observations": len(rows),
        "share_observations": len(names),
        "matched": len(selected),
        "code_name_disagreements": 0,
        "nonpositive_or_invalid": 0,
        "duplicate_keys": 0,
        "query": "深交所开放式基金净值 1833。按同日规模表、代码、简称交集，保留单位基金净值原字面值。",
        "timing": "统计日期是单位净值所属日。资料为事后补采，不能据此认定当日收盘时已可见。",
        "sources": sources,
        "batches": batches,
        "coverage": coverage,
        "missing": missing,
        "later_listing_note": "12 月 25 日基金名单仅用于事后检查未匹配项，不参与历史准入。",
        "comparisons": {"szse_159770_matching_days": 10, "east": overlap},
        "samples": samples,
    }
    for name, data in (
        ("candidates.json", encoded),
        ("verified.json", (json.dumps(checks, ensure_ascii=False, indent=2) + "\n").encode()),
    ):
        path = HERE / name
        if write:
            path.write_bytes(data)
        assert path.read_bytes() == data, f"{name} 与原件复算结果不符"
    print(
        "PASS",
        len(days),
        "days",
        len(rows),
        "fund values",
        len(selected),
        "ETF matches",
        len(missing),
        "missing",
        overlap["compared"],
        "same-day checks",
        digest(encoded),
    )


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in ([], ["--write"]):
        raise SystemExit("Use python verify.py [--write] without -O")
    verify(sys.argv[1:] == ["--write"])
