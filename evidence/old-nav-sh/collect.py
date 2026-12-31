"""Small fixed set of public documents. Keep successful responses for offline review."""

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
SOURCES = HERE / "sources"
FRONT = "https://www.sse.com.cn"
LIST = FRONT + "/disclosure/fund/etflist/"
LOF = FRONT + "/assortment/fund/lof/netvalue/"
QUERY = "https://query.sse.com.cn/commonQuery.do?"
FIRST = "isPagination=true&pageHelp.pageSize=25&pageHelp.pageNo=1&pageHelp.beginPage=1&pageHelp.cacheSize=1&pageHelp.endPage=1&"
ITEMS = {
    "list.html": (LIST, FRONT + "/"),
    "lof.html": (LOF, FRONT + "/"),
    "pcf.js": (FRONT + "/xhtml/home/2021public/querySearch/search_fundInformation_2021.js", LIST),
    "pcf-cross.json": (
        QUERY
        + FIRST
        + "sqlId=COMMON_SSE_PL_ETFGGSGSHQD_L&ETF_CLASS=03&ETF_AP_TYPE=0&type=inParams&FUND_CODE=&KEY_WORDS=",
        LIST,
    ),
    # A single negative control for the date returned by this same public list.
    # Its front-end does not advertise historical selection by TRADING_DAY.
    "pcf-date-control.json": (
        QUERY
        + FIRST
        + "sqlId=COMMON_SSE_PL_ETFGGSGSHQD_L&ETF_CLASS=03&ETF_AP_TYPE=0&type=inParams&FUND_CODE=&KEY_WORDS=&TRADING_DAY=20261224",
        LIST,
    ),
    "lof-1223.json": (
        QUERY
        + FIRST
        + "sqlId=COMMON_SSE_CP_JJ_LOF_SSKFSJJJZ_L&PRODUCT_TYPE=11%2C14&SEARCH_DATE=20261223&type=inParams&pagecache=false",
        LOF,
    ),
    "chinaamc-etf.html": (
        "https://www.chinaamc.com/jgb/zszq/etfcp/?type=new",
        "https://www.chinaamc.com/",
    ),
    "chinaamc-588000.html": (
        "https://www.chinaamc.com/product/fundLishijingzhi.do?fundcode=588000",
        "https://www.chinaamc.com/",
    ),
    "ht-home.html": ("https://www.huatai-pb.com/", "https://www.huatai-pb.com/"),
    "ht-etf.html": ("https://www.huatai-pb.com/etf-list-search/", "https://www.huatai-pb.com/"),
    "chinaamc-pcf.html": (
        "https://www.chinaamc.com/jgb/zszq/etfssqd/?type=new",
        "https://www.chinaamc.com/jgb/zszq/etfcp/?type=new",
    ),
}


def one(name, url, referer):
    from stock import network

    if (
        name not in ITEMS
        or ITEMS[name] != (url, referer)
        or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,42}", name)
    ):
        raise ValueError("仅可获取固定公开文件")
    if urlsplit(referer).hostname not in network.ALLOWED:
        raise ValueError("来源不在清单")
    SOURCES.mkdir(exist_ok=True)
    path = SOURCES / (name + ".gz")
    meta = SOURCES / (name + ".json")
    if path.exists() or meta.exists():
        return
    data = network.fetch(url, referer=referer, limit=4000000)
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


if __name__ == "__main__":
    for filename, (source, referer) in ITEMS.items():
        if not (SOURCES / (filename + ".gz")).exists():
            one(filename, source, referer)
            time.sleep(2)
