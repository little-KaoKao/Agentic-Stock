"""Single bounded sampling run for seven fixed NAV histories. Never evaluates remote scripts."""

from __future__ import annotations

import gzip
import hashlib
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
PUBLIC = HERE / "public"
PRODUCTS = ("510300", "588060", "510500", "510880", "515180", "561630", "588000")
CST = timezone(timedelta(hours=8))
URL = "https://fund.eastmoney.com/pingzhongdata/{}.js"


def stamp():
    return datetime.now(CST).isoformat(timespec="milliseconds")


def literals(raw, code):
    from stock.quotes import _js_value

    content = raw.decode("utf-8-sig")
    id_ = _js_value(content, "fS_code")
    name = _js_value(content, "fS_name")
    trend = _js_value(content, "Data_netWorthTrend")
    if id_ != code or not isinstance(name, str) or not name or "ETF" not in name or "联接" in name:
        raise ValueError("代码或名称不符")
    if not isinstance(trend, list) or not trend:
        raise ValueError("无单位净值序列")
    selected = []
    for row in trend:
        ts = row["x"]
        if type(ts) is not int:
            raise ValueError("时间格式异常")
        day = datetime.fromtimestamp(ts // 1000, CST).date().isoformat()
        if "2026-11-27" <= day <= "2026-12-25":
            if type(row["y"]) not in (int, float) or row["y"] <= 0:
                raise ValueError("净值格式异常")
            selected.append((day, row))
    if not selected or len(selected) != len({d for d, _ in selected}):
        raise ValueError("目标区间无数据或日期重复")
    return name, selected


def run():
    from stock import network

    if PUBLIC.exists() or (HERE / "attempts.json").exists():
        raise ValueError("已运行过或存在历史样本，不重复访问。")
    PUBLIC.mkdir()
    attempts = {}

    def log():
        (HERE / "attempts.json").write_bytes(
            (json.dumps(attempts, ensure_ascii=False, indent=2) + "\n").encode()
        )

    for i, code in enumerate(PRODUCTS):
        if i:
            time.sleep(3.1)
        entry = attempts[code] = {"url": URL.format(code), "started": stamp()}
        log()
        try:
            raw = network.fetch(entry["url"], limit=5000000)
            entry.update(fetched=stamp(), bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
            (PUBLIC / (code + ".js.gz")).write_bytes(gzip.compress(raw, mtime=0))
            name, rows = literals(raw, code)
            entry.update(name=name, rows=len(rows))
            print(
                code,
                name,
                len(rows),
                rows[0],
                rows[-1],
                [(day, r.get("unitMoney")) for day, r in rows if r.get("unitMoney")],
                flush=True,
            )
        except (ValueError, OverflowError, KeyError, IndexError, TypeError, OSError) as exc:
            entry["error"] = type(exc).__name__ + (
                ": " + str(exc) if isinstance(exc, network.OfflineError) else ""
            )
            print("Stopped at", code, entry["error"], flush=True)
            log()
            raise SystemExit(1) from None
        log()


if __name__ == "__main__":
    run()
