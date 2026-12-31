"""Fixed 561630 public listing and tracking evidence. Only the existing proxy is used."""

from __future__ import annotations

import gzip
import hashlib
import http.client
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
START = "2026-06-22"
END = "2026-11-26"
CODE = "561630"
SOURCES = HERE / "sources"
FILES = {
    "561630.pdf": "https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-07-24/561630_20260724_6V3S.pdf"
}


def one(name):
    from stock import network
    from stock.etf import disclosures as d

    if name == "announcements.json":
        url = d._announcement_url(CODE, START, END, 1)
    else:
        url = FILES[name]
    SOURCES.mkdir(exist_ok=True)
    path = SOURCES / (name + ".gz")
    info = SOURCES / (name + ".json")
    if path.exists() or info.exists():
        raise FileExistsError("保留原件，不覆盖")
    fields = {}
    original = http.client.HTTPSConnection.getresponse

    def observe(conn):
        response = original(conn)
        for field in ("Date", "Last-Modified", "Content-Type"):
            if response.getheader(field):
                fields[field] = response.getheader(field)
        return response

    with patch.object(http.client.HTTPSConnection, "getresponse", observe):
        raw = network.fetch(url, referer=d.ANNOUNCEMENTS, limit=5500000)
    item = {
        "url": url,
        "referer": d.ANNOUNCEMENTS,
        "fetched": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "headers": fields,
    }
    path.write_bytes(gzip.compress(raw, mtime=0))
    info.write_bytes((json.dumps(item, ensure_ascii=False, indent=2) + "\n").encode())
    print(name, len(raw), item["sha256"])


if __name__ == "__main__":
    one(sys.argv[1])
