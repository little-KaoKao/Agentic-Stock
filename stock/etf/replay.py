"""Offline integration test of the next-session clock, using unchanged archived exchange responses.

This is a simulation of publication delays, never another live capture or a source of application data.
Run as its own process with python -m stock.etf.replay.
"""

from __future__ import annotations

import gzip
import json
import os
import sqlite3
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import catalog, nav, service, sources
from .analysis import analyze
from .proof import BASE, EVIDENCE, ROOT, TARGET, _assert
from .sources import CN, Unavailable, digest, stamp
from .store import database

FIRST = "2026-12-17"


def _archived_inputs(source):
    """Use a read-only connection. Keep all temporary DB state outside the project data tree."""
    db = sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:

        def raw(key):
            row = db.execute("SELECT payload FROM responses WHERE hash=?", (key,)).fetchone()
            _assert(row, "验收回放缺少原件。")
            body = gzip.decompress(row[0])
            _assert(digest(body) == key, "回放原件摘要不符。")
            return body

        # Freeze this particular acceptance exercise at the first full archive
        # for each day. A later restatement belongs to the operational store.
        pages = {}
        db.execute("BEGIN")
        for item in db.execute(
            "SELECT p.url,p.hash FROM pages p JOIN ("
            " SELECT MIN(id) id FROM batches WHERE state='ok' AND day BETWEEN ? AND ?"
            " AND (market='SH' OR pages>1) GROUP BY day,market) b ON p.batch=b.id",
            (FIRST, TARGET),
        ):
            pages[item["url"]] = raw(item["hash"])
        extras = {}
        for table_name, market, metadata_url in (
            ("catalogues", "SH", None),
            ("catalogues", "SZ", catalog.SZ_META),
            ("securities", "SZ", catalog.SZ_FUNDS_META),
        ):
            row = db.execute(
                f"SELECT url,hash,metadata_hash FROM {table_name} WHERE day=? AND market=?"
                " ORDER BY id LIMIT 1",
                (TARGET, market),
            ).fetchone()
            _assert(row, "需先保留验收日产品名录及元数据。")
            extras[row["url"]] = raw(row["hash"])
            if metadata_url:
                extras[metadata_url] = raw(row["metadata_hash"])
        # The next trading day's NAV page also contains TARGET, but as the
        # *previous* day. Only the original two dates can replay this scenario.
        for row in db.execute("SELECT hash FROM nav_batches WHERE day=? ORDER BY id", (TARGET,)):
            body = raw(row["hash"])
            if nav.parse(body)[0] == [TARGET, BASE]:
                extras[nav.URL] = body
                break
        _assert(nav.URL in extras, "需先保留同时覆盖验收日及前一交易日的单位净值表。")
        return pages, extras
    finally:
        db.close()


def _scenario(pages, extras):
    steps = []
    count = Counter()
    delayed = False

    def exchange(market, url):
        if url in pages:
            count[market + "_shares"] += 1
            return pages[url]
        _assert(url in extras, "回放不允许未归档的地址。")
        count["metadata"] += 1
        if delayed:
            raise Unavailable("离线测试模拟名录迟发。")
        return extras[url]

    def unit_nav(url, **_kwargs):
        _assert(url == nav.URL, "回放只接受预期净值来源。")
        count["nav"] += 1
        if delayed:
            raise service.OfflineError("离线测试模拟净值迟发。")
        return extras[url]

    def tick(label, date, hour, minute, **kwargs):
        count.clear()
        at = datetime.fromisoformat(date).replace(tzinfo=CN, hour=hour, minute=minute)
        # Supply only archive-backed callables. The underlying network proxy remains disabled.
        with (
            patch.object(service, "offline", return_value=False),
            patch.object(service, "now", return_value=at),
            patch.object(sources, "now", return_value=at),
            patch.object(nav, "fetch", unit_nav),
        ):
            run = service._run(current=at, transport=exchange, **kwargs)
            state = service.status()
        steps.append(
            {
                "label": label,
                "clock": at.isoformat(),
                "state": run["state"],
                "offline_archive_reads": dict(count),
                "warnings": run.get("warnings", []),
                "requested": run.get("requested", 0),
                "completed": run.get("completed", 0),
                "sessions": sorted({b["day"] for b in run["batches"]}),
                "latest": state["latest"],
                "next": run.get("next_check"),
                "catalog_days": state["catalog_days"],
                "nav_dates": state["nav_dates"],
            }
        )
        return steps[-1]

    loaded = tick(
        "隔离回放前六日整套分页", BASE, 16, 0, start=FIRST, end=BASE, force=True, catalog=False
    )
    _assert(loaded["completed"] == 12 and loaded["latest"] == BASE, "前一日回放资料缺失。")
    seed = tick("前日收盘后启动", BASE, 16, 1, automatic=True, startup=True, catalog=False)
    _assert(seed["next"] == TARGET + "T15:30:00+08:00", "次日检查时点错误。")
    waiting = tick("次日交易中", TARGET, 14, 55, automatic=True)
    _assert(waiting["state"] == "waiting" and not count, "日内不应抓取日终份额。")

    delayed = True
    initial = tick("取得两市新日并复核满 18 小时的前日，模拟辅助源迟发", TARGET, 15, 30, automatic=True)
    _assert(
        initial["completed"] == 4
        and initial["latest"] == TARGET
        and initial["sessions"] == [BASE, TARGET],
        "辅助源异常阻断交易所份额，或未按计划核查前日。",
    )
    _assert(
        initial["next"] == TARGET + "T15:50:00+08:00"
        and not initial["catalog_days"]
        and not initial["nav_dates"],
        "迟发处理错误。",
    )
    incomplete = analyze(end=TARGET)
    _assert(not incomplete["estimate"]["available"] and not incomplete["catalog"], "未披露仍有估算。")
    backoff = tick("有限退避", TARGET, 15, 45, automatic=True)
    _assert(backoff["state"] == "waiting" and not count, "退避期内触发下载。")

    delayed = False
    catchup = tick("补充产品名录、上市与净值", TARGET, 15, 50, automatic=True)
    _assert(catchup["requested"] == 0 and count == {"metadata": 5, "nav": 1}, "辅助源重试下载了份额。")
    _assert(
        catchup["catalog_days"] == [TARGET] and catchup["nav_dates"] == [BASE, TARGET],
        "收盘后没有补齐名录与可核实净值。",
    )
    ready = analyze(end=TARGET)
    _assert(ready["ok"] and all(r["scope_known"] for r in ready["markets"].values()), "缺少名录校验。")
    _assert(
        ready["estimate"]["available"] and ready["total"]["delta"] == incomplete["total"]["delta"],
        "补录资料修改了验收日可比份额或仍无法估算。",
    )
    _assert(catchup["next"] == "2026-12-28T15:30:00+08:00", "未正确跳过周末。")
    return {
        "steps": steps,
        "total": ready["total"],
        "coverage": ready["markets"],
        "estimate": ready["estimate"],
    }


def main():
    attempts = []

    def audit(event, _args):
        if event.startswith("socket.") and event != "socket.__new__":
            attempts.append(event)
            raise RuntimeError("历史回放禁止外部访问。")

    sys.addaudithook(audit)
    os.environ["STOCK_OFFLINE"] = "1"
    source = database().resolve(strict=True)
    pages, extras = _archived_inputs(source)
    work = ROOT / ".cache" / "etf"
    work.mkdir(parents=True, exist_ok=True)
    with (
        TemporaryDirectory(dir=work, prefix="next-session-") as slot,
        patch.dict(os.environ, {"STOCK_DATA_DIR": str(Path(slot).resolve())}),
    ):
        _assert(database().resolve() != source and not database().exists(), "回放必须使用空库。")
        result = _scenario(pages, extras)
    _assert(not attempts, "回放触发了网络请求。")
    result.update(
        generated=stamp(),
        status="pass",
        socket_events=attempts,
        note="离线集成回放，使用本地交易所原件。只模拟检查时钟和辅助来源迟发，没有实时跨日等候，也没有联网复采。",
        archived_share_pages=len(pages),
        archived_supplements=len(extras),
    )
    EVIDENCE.mkdir(exist_ok=True, parents=True)
    (EVIDENCE / "next-session-replay.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    for s in result["steps"]:
        print(s["label"], s["state"], s["offline_archive_reads"], s["next"])
    print("pass", "offline replay", "socket events", len(attempts))


if __name__ == "__main__":
    main()
