"""Archive SSE public HTTPS files through the stock network helper. No fallback to direct connections."""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
ALLOWED = {"www.sse.com.cn", "query.sse.com.cn"}
SOURCES = HERE / "sources"


def one(url, name, referer=""):
    from stock import network

    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,42}", name):
        raise ValueError("文件名无效")
    if referer and urlsplit(referer).hostname not in ALLOWED:
        raise ValueError("仅支持沪市站点")
    SOURCES.mkdir(exist_ok=True)
    path = SOURCES / (name + ".gz")
    meta = SOURCES / (name + ".json")
    if path.exists() or meta.exists():
        raise ValueError("保留已有文件")
    data = network.fetch(url, referer=referer, allowed=ALLOWED)
    info = {
        "url": url,
        "referer": referer,
        "sha256": hashlib.sha256(data).hexdigest(),
        "fetched": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
        "bytes": len(data),
    }
    path.write_bytes(gzip.compress(data, mtime=0))
    meta.write_bytes((json.dumps(info, ensure_ascii=False, indent=2) + "\n").encode())
    print(name, len(data), flush=True)


PRODUCTS = ("510300", "510500", "510880", "515180", "561630", "588000")
REPORT = "COMMON_SSE_CP_GPJCTPZ_GPLB_CJGK_MRGK_C"
REF = "https://www.sse.com.cn/assortment/fund/list/etfinfo/basic/index.shtml?FUNDID="


def query(code, day):
    return f"https://query.sse.com.cn/commonQuery.do?sqlId={REPORT}&SEC_CODE={code}&TX_DATE_MON=&TX_DATE_YEAR=&TX_DATE={day}"


def gather():
    from datetime import date

    # Only the six instruments already held locally and the observed window.
    days = [f"2026-12-{d:02}" for d in range(25, 0, -1) if date(2026, 12, d).weekday() < 5] + [
        "2026-11-30",
        "2026-11-27",
    ]
    next_request = 0
    for day in days:
        for code in PRODUCTS:
            name = f"d-{code}-{day}.json"
            path = SOURCES / (name + ".gz")
            if not path.exists():
                time.sleep(max(0, next_request - time.monotonic()))
                next_request = time.monotonic() + 3.0
                one(query(code, day), name, REF + code)
            result = json.loads(gzip.decompress(path.read_bytes()))["result"]
            if (
                len(result) != 1
                or result[0]["SEC_CODE"] != code
                or result[0]["TX_DATE"] != day.replace("-", "")
                or result[0]["DATE_TYPE"] != "D"
            ):
                raise ValueError("交易所返回口径有变，停止采集。")


if __name__ == "__main__":
    gather()
