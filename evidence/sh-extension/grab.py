"""Fetch one official URL through the already configured local loopback proxy only.

No retries, no login, no redirects, no browser identity or cloud key. Names are local
and immutable. Copies in this directory are personal research material.
"""

from __future__ import annotations

import gzip
import hashlib
import http.client
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

ALLOWED = {
    "www.sse.com.cn",
    "query.sse.com.cn",
    "etf.sse.com.cn",
    "www.csindex.com.cn",
    "www.hsi.com.hk",
}
CN = timezone(timedelta(hours=8))


def one(url: str, name: str, referer: str = "") -> None:
    from stock import network

    if not re.fullmatch(r"[A-Za-z0-9.-]{1,45}", name) or name.startswith("."):
        raise ValueError("仅允许短文件名。")
    out = HERE / "sources"
    out.mkdir(exist_ok=True)
    path, info = out / (name + ".gz"), out / (name + ".json")
    if path.exists() or info.exists():
        raise FileExistsError("请保留已有证据文件。")
    fields = {}
    original = http.client.HTTPSConnection.getresponse

    def observe(conn):
        response = original(conn)
        for field in ("Date", "Content-Type", "Last-Modified", "ETag"):
            if response.getheader(field):
                fields[field] = response.getheader(field)
        return response

    with patch.object(http.client.HTTPSConnection, "getresponse", observe):
        data = network.fetch(url, allowed=ALLOWED, referer=referer, limit=20_000_000)
    manifest = {
        "url": url,
        "fetched": datetime.now(CN).isoformat(timespec="seconds"),
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "headers": fields,
    }
    print(manifest, flush=True)
    path.write_bytes(gzip.compress(data, mtime=0))
    info.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    # The archived acquisition function is not a general URL downloader.
    (name,) = sys.argv[1:]
    sources = json.loads((HERE / "manifest.json").read_bytes())
    if name not in sources or name == "sp-reference.json":
        raise ValueError("仅可按清单文件名读取公开来源。")
    entry = sources[name]
    one(entry["url"], name)
