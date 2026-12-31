"""One request per public document via the project proxy. Existing files are immutable."""

from __future__ import annotations

import gzip
import hashlib
import http.client
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
PUBLIC = HERE / "public"
CODES = ("510500", "510880")
DAY_FROM = "2026-01-01"
DAY_TO = "2026-12-25"
LIST_SIZE = 100
DIV = "COMMON_SSE_ZQPZ_JJLB_JYGK_LNFHQK_L"
ANNOUNCEMENTS = "https://www.sse.com.cn/disclosure/fund/announcement/"
BASIC = "https://www.sse.com.cn/assortment/fund/list/etfinfo/basic/index.shtml?FUNDID="
SSE = "https://www.sse.com.cn/disclosure/fund/announcement/c/new/"
CSI = "https://www.csindex.com.cn/csindex-home/indexInfo/index-basic-info/"
FIXED = {
    "000015.json": (CSI + "000015", "https://www.csindex.com.cn/"),
    "510500-name.pdf": (SSE + "2026-03-20/510500_20260320_7GN7.pdf", ANNOUNCEMENTS),
    "510880-name.pdf": (SSE + "2026-01-27/510880_20260127_MB6M.pdf", ANNOUNCEMENTS),
    "510880-summary.pdf": (SSE + "2026-06-19/510880_20260619_Q8N2.pdf", ANNOUNCEMENTS),
    "510500-summary.pdf": (SSE + "2026-07-29/510500_20260729_2H5C.pdf", ANNOUNCEMENTS),
    "510880-method.pdf": (SSE + "2026-12-09/510880_20261209_XNRR.pdf", ANNOUNCEMENTS),
    "510880-div-01.pdf": (SSE + "2026-01-16/510880_20260116_DSHH.pdf", ANNOUNCEMENTS),
    "510500-div-07.pdf": (SSE + "2026-07-08/510500_20260708_0561.pdf", ANNOUNCEMENTS),
    "510500-div-01.pdf": (SSE + "2026-01-09/510500_20260109_5K7U.pdf", ANNOUNCEMENTS),
    "510880-contract.pdf": (SSE + "2026-02-06/510880_20260206_56VB.pdf", ANNOUNCEMENTS),
}


def urls():
    from stock.etf import disclosures as d

    files = {}
    for code in CODES:
        query = d._announcement_url(code, DAY_FROM, DAY_TO, 1)
        files[code + "-notices.json"] = (
            query.replace("pageHelp.pageSize=25", "pageHelp.pageSize=" + str(LIST_SIZE)),
            ANNOUNCEMENTS,
        )
        files[code + "-cash.json"] = (
            f"https://query.sse.com.cn/commonQuery.do?isPagination=false&sqlId={DIV}&FUNDID={code}&ABBR=",
            BASIC + code,
        )
    files.update(FIXED)
    return files


def capture(name, url, referer):
    from stock import network

    path = PUBLIC / (name + ".gz")
    info = PUBLIC / (name + ".json")
    if path.exists() or info.exists() or urls().get(name) != (url, referer):
        raise ValueError("仅可保存一次已列明的公开来源")
    headers = {}
    original = http.client.HTTPSConnection.getresponse

    def observe(conn):
        response = original(conn)
        for key in ("Date", "Last-Modified", "Content-Type"):
            if response.getheader(key):
                headers[key] = response.getheader(key)
        return response

    with patch.object(http.client.HTTPSConnection, "getresponse", observe):
        body = network.fetch(url, referer=referer, limit=6000000)
    meta = {
        "url": url,
        "referer": referer,
        "headers": headers,
        "fetched": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
        "sha256": hashlib.sha256(body).hexdigest(),
        "bytes": len(body),
    }
    path.write_bytes(gzip.compress(body, mtime=0))
    info.write_bytes((json.dumps(meta, ensure_ascii=False, indent=2) + "\n").encode())
    print(name, len(body), meta["sha256"][:12], flush=True)


def main():
    PUBLIC.mkdir(exist_ok=True)
    todo = [(k, *v) for k, v in urls().items() if not (PUBLIC / (k + ".gz")).exists()]
    for i, params in enumerate(todo):
        if i:
            time.sleep(3.1)
        capture(*params)


if __name__ == "__main__":
    main()
