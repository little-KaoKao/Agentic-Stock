"""Build compact dated product-index relations from independently archived public reports.

These files have no share observations. Monthly report values cannot enter the
daily quote database, counts of expected disclosures, or the daily calculation.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "evidence" / "historical-map"
NAMES = ROOT / "evidence" / "index-identities"
MODULE = ROOT / "stock" / "etf"
ALIAS = {
    "399300": (
        "000300",
        "https://www.sse.com.cn/aboutus/publication/factbook/documents/c/10170571/files/f43f33c247f242d48780c3097548281b.pdf#page=207",
    ),
    "399905": (
        "000905",
        "https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/indices/detail/files/zh_CN/000905_Index_Methodology_cn.pdf#page=1",
    ),
    "399903": ("000903", "https://www.szse.cn/disclosure/notice/t20060516_499580.html"),
}
STOP = {"159528": "2026-11-30", "159895": "2026-12-22"}


def read(p):
    return json.loads(p.read_text(encoding="utf-8"))


def resolve_names():
    names = read(MODULE / "index_names.json")
    for code, m in read(NAMES / "official.json").items():
        src = NAMES / (code + (".pdf" if code in ("399438", "980018") else ".json"))
        assert hashlib.sha256(src.read_bytes()).hexdigest() == m["sha256"]
        if src.suffix == ".json":
            original = read(src)["data"]
            assert original["indexCode"] == code and original["indexFullNameCn"] == m["name"]
            assert original["publishDate"] == m.get("original_published", m["published"])
        names[code] = m
    return names


def produce(names, with_sh):
    sources = []
    observations = []
    unique = set()
    monthly = read(SOURCES / "sz-candidates.json")
    entries = [*read(SOURCES / "notice-candidates.json"), *monthly]
    if with_sh:
        extra = {x["code"]: x for x in read(SOURCES / "sh-listings.json")}
        sh = read(SOURCES / "sh-candidates.json")
        for x in sh:
            if x["code"] in extra:
                listing = extra[x["code"]]
                assert x["sha256"] == listing["sha256"] and x["effective"] >= listing["published"]
                assert not x["listed"] or x["listed"] == listing["listed"]
                x["listed"] = listing["listed"]
                x["listing_pages"] = listing["pages"]
        entries.extend(sh)
        entries.extend(read(SOURCES / "driver-candidates.json"))
        extension = read(SOURCES.parent / "sh-extension" / "candidates.json")
        assert len(extension) == len({r["code"] for r in extension}) == 15
        assert all(r["market"] == "SH" and r["effective"] >= r["published"] for r in extension)
        entries.extend(extension)
        focus = read(SOURCES.parent / "old-nav-focus" / "mapping" / "candidates.json")
        assert [(r["market"], r["code"], r["index_code"]) for r in focus] == [("SH", "561630", "932315")]
        entries.extend(focus)
    for row in entries:
        market = row["market"]
        raw = row["index_code"]
        day = row["effective"]
        assert market in ("SZ", "SH") and re.fullmatch("[0-9]{6}", row["code"])
        assert re.fullmatch("[0-9a-zA-Z._-]+", raw), raw
        uri = urlsplit(row["source"])
        assert uri.scheme == "https" and uri.hostname.endswith(
            (".szse.cn", ".sse.com.cn", ".chinaamc.com", ".efunds.com.cn")
        )
        if row.get("published"):
            assert row["published"] <= day
        if row.get("last_modified") and row.get("month") and not row.get("published"):
            checked = (
                datetime.fromisoformat(row["last_modified"]).date() + timedelta(days=1)
            ).isoformat()
            assert day == checked and row["period_end"] < day
        assert day == date.fromisoformat(day).isoformat()
        assert not row.get("listed") or row["listed"] <= day
        key = (market, row["code"], day)
        assert key not in unique, key
        unique.add(key)
        # The SZSE history table contains the raw SZ ticker. Normalize only
        # three verified aliases; retain the original code and proof URL.
        code, alias = ALIAS.get(raw, (raw, None))
        official = names.get(code, {})
        title = row["index"]
        title_source = row.get("index_name_source")
        if official and official["published"] <= day:
            title = official["name"]
            title_source = official["source"]
        elif row.get("index_name_as_of") and row["index_name_as_of"] > day:
            title = "拟合指数 " + raw
            title_source = None
        meta = {
            k: row.get(k)
            for k in (
                "source",
                "month",
                "period_end",
                "last_modified",
                "published",
                "effective",
                "report_url",
                "sha256",
                "fetched",
            )
            if row.get(k)
        }
        if meta not in sources:
            sources.append(meta)
        x = {
            "market": market,
            "code": row["code"],
            "name": row["name"],
            "index_code": code,
            "index": title,
            "proof": sources.index(meta),
        }
        for k, v in (
            ("raw_index", raw if alias else None),
            ("alias", alias),
            ("index_source", title_source),
            ("page", row.get("page")),
            ("listing_pages", row.get("listing_pages")),
            ("table_attribution", row.get("table_attribution")),
            ("raw_label", row.get("raw_index_label")),
            ("listed", row.get("listed")),
            ("row", row.get("row")),
            ("locator", row.get("locator")),
            ("ends_before", STOP.get(row["code"]) if market == "SZ" else None),
        ):
            if v is not None:
                x[k] = v
        observations.append(x)
    assert len(monthly) == 1535
    return {"sources": sources, "relations": observations}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--with-sh", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    names = resolve_names()
    catalog = produce(names, args.with_sh)
    aliases = read(SOURCES.parent / "sh-aliases" / "candidates.json")
    assert {(r["market"], r["code"], r["index_code"]) for r in aliases} == {
        ("SH", "510500", "000905"),
        ("SH", "510880", "000015"),
    }
    assert all(
        r["published"] <= r["name_effective"] <= r["effective"]
        and r["source"].startswith("https://www.sse.com.cn/")
        for r in aliases
    )
    for path, content in (
        (MODULE / "index_names.json", json.dumps(names, ensure_ascii=False, indent=2, sort_keys=True)),
        (MODULE / "sh_aliases.json", json.dumps(aliases, ensure_ascii=False, indent=2, sort_keys=True)),
        (
            MODULE / "historical_indices.json",
            json.dumps(catalog, ensure_ascii=False, separators=(",", ":")),
        ),
    ):
        if args.write:
            path.write_bytes((content + "\n").encode("utf8"))
        assert read(path) == json.loads(content)
        print(path.name, len(content), hashlib.sha256(path.read_bytes()).hexdigest())
    print(len(catalog["relations"]), "historical relations", len(catalog["sources"]), "sources")


if __name__ == "__main__":
    main()
