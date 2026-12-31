"""Read only pinned SSE and CSI originals, independent of the later full exchange catalogue."""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import sys
from datetime import date, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evidence" / "sh-extension"))
PIN = "0c39d68b640d7b03c39aeffc3eea3f4a1e5e7f8db5b0c2fcbc51d57a387e080c"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def write(name, obj):
    path = HERE / name
    body = (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode()
    if not path.exists() or path.read_bytes() != body:
        path.write_bytes(body)


def main():
    from extract import page_reader

    from stock.etf import disclosures as d

    manifest = (HERE / "manifest.json").read_bytes()
    require(hashlib.sha256(manifest).hexdigest() == PIN, "清单变化")
    index = json.loads(manifest)
    docs = {}
    for key, meta in index.items():
        src = HERE / "sources"
        raw = gzip.decompress((src / (key + ".gz")).read_bytes())
        require(
            hashlib.sha256(raw).hexdigest() == meta["sha256"] and len(raw) == meta["bytes"],
            "原件摘要不符",
        )
        require(meta == json.loads((src / (key + ".json")).read_bytes()), "元数据变化")
        docs[key] = raw
    fetch_meta = index["announcements.json"]
    entry = dict(
        url=fetch_meta["url"],
        sha256=fetch_meta["sha256"],
        body=docs["announcements.json"].decode("utf8"),
        observed=fetch_meta["fetched"],
    )
    count, news = d._sh_page(entry, "561630", "2026-06-22", "2026-11-26", 1)
    meta = index["561630.pdf"]
    require(len(news) == count == 15, "公告分页数异动")
    (notice,) = [item for item in news if item["url"] == meta["url"]]
    require("基金产品资料概要更新" in notice["title"], "文件类型不符")
    page = page_reader(docs["561630.pdf"])(1)

    def parsed(label):
        m = re.search(re.escape(label) + r"(\d{4})年(\d{1,2})月(\d{1,2})日", page)
        require(bool(m), label + "未核实")
        return date(*[int(n) for n in m.groups()])

    published = parsed("送出日期：")
    contract = parsed("基金合同生效日")
    listed = parsed("上市交易所及上市日期上海证券交易所")
    require(
        published.isoformat() == notice["date"] and contract <= listed <= published,
        "公告日期或事件顺序不符",
    )
    name = "红利质量ETF华泰柏瑞"
    short = "华泰质量"
    for term in ("基金代码561630", "交易币种人民币", "场内简称：" + short, "扩位证券简称：" + name):
        require(term in page, "缺少产品字段")
    csi = json.loads(docs["932315.json"])["data"]
    label = csi["indexFullNameCn"]
    require(
        csi["indexCode"] == "932315" and label == "中证全指红利质量指数" and csi["currencyEn"] == "CNY",
        "指数代码或全名不符",
    )
    require("本基金的标的指数为" + label + "。" in page, "无明确标的指数")
    launch = date.fromisoformat(csi["publishDate"])
    modified = parsedate_to_datetime(meta["headers"]["Last-Modified"]).astimezone(
        timezone(timedelta(hours=8))
    )
    lower = max(published, launch, modified.date())
    require(launch < contract and lower < date(2026, 11, 27), "未能在历史窗口之前证实")
    idx = index["932315.json"]
    record = {
        "market": "SH",
        "code": "561630",
        "name": name,
        "listed": listed.isoformat(),
        "published": published.isoformat(),
        "effective": lower.isoformat(),
        "index": label,
        "index_code": csi["indexCode"],
        "raw_index_label": label,
        "index_name_source": idx["url"],
        "index_name_as_of": launch.isoformat(),
        "index_launch": launch.isoformat(),
        "index_evidence": "932315.json",
        "index_evidence_sha256": idx["sha256"],
        "source": meta["url"],
        "sha256": meta["sha256"],
        "fetched": meta["fetched"],
        "locator": f"基金产品资料概要更新第1页核对基金代码、合同生效日（{contract}）、上市日、场内简称{short}、扩位证券简称和标的指数。中证指数基本信息核对指数全名和代码。",
        "page": 1,
        "last_modified": modified.isoformat(),
    }
    write("candidates.json", [record])
    write(
        "checks.json",
        {
            "manifest_sha256": PIN,
            "ok": True,
            "contract_effective": contract.isoformat(),
            "abbreviation": short,
            "published": published.isoformat(),
            "available_from": lower.isoformat(),
            "listing_day": listed.isoformat(),
            "announcement_headers": count,
            "target": label,
            "code": "561630",
            "index_code": csi["indexCode"],
            "changed_target_headlines": [
                r
                for r in news
                if re.search("变更标的|调整标的|变更跟踪|转换运作|终止基金|终止上市|更名", r["title"])
            ],
        },
    )
    print(
        "561630 ->", csi["indexCode"], "available:", lower.isoformat(), "contract:", contract.isoformat()
    )


if __name__ == "__main__":
    main()
