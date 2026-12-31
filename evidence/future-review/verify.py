"""Reproduce archive reversions, partial publication and a killed updater offline.

Production is opened with mode=ro&immutable=1 only. All other SQLite activity,
including the intentionally interrupted writer, is under .cache/future-review.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import time
from collections import Counter
from contextlib import closing
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
WORK = ROOT / ".cache" / "future-review"
WORK.mkdir(parents=True, exist_ok=True)
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
os.environ.update(STOCK_OFFLINE="1", TMP=str(WORK), TEMP=str(WORK), TMPDIR=str(WORK), PYTHONUTF8="1")
NETWORK = []


def no_network(event, args):
    if event.startswith("socket.") and event != "socket.__new__":
        NETWORK.append(event)
        raise RuntimeError("Offline audit disallows sockets")


sys.addaudithook(no_network)
# Install the network guard before importing any of the application.
from stock.etf import analysis, catalog, nav, replay, service, sources, store  # noqa: E402
from stock.etf.sources import CN, Unavailable, digest, page_url  # noqa: E402

DAY = "2026-12-25"
PREV = "2026-12-24"
CODE = "588060"
LIST_CODE = "510300"


def copy_public():
    archive = ROOT / "data" / "etf" / "shares.sqlite3"
    assert store.database().resolve().is_relative_to(WORK.resolve())
    assert archive.is_file() and archive.resolve().is_relative_to((ROOT / "data").resolve())
    # The acceptance archive is in the main file. Refuse an actively changing
    # snapshot instead of trying to checkpoint the production database.
    wal = archive.with_name(archive.name + "-wal")
    if wal.exists() and wal.stat().st_size:
        raise RuntimeError("份额数据库有尚未收束的写入。请待更新结束后重试离线核验。")
    before = digest(archive.read_bytes())
    with closing(sqlite3.connect(archive.as_uri() + "?mode=ro&immutable=1", uri=True)) as src:
        with store.connection() as target:
            src.backup(target)
    assert digest(archive.read_bytes()) == before
    return replay._archived_inputs(store.database())


def reactivation(extras, *, conflict=False):
    original = extras[nav.URL]
    pos = original.index(b"tr588060")
    test = original[:pos] + original[pos:].replace(b"0.7838", b"0.7848", 1)
    sh = extras[catalog.SH_LIST]
    data = json.loads(sh)
    # Keep the NAV subject separate. An index switch excludes its product from day comparisons.
    row = next(r for r in data["result"] if r["fundCode"] == LIST_CODE)
    assert row["INDEX_CODE"] == "000300"
    row["INDEX_CODE"] = "ZZTEST"
    masked = json.dumps(data).encode()
    results = []
    for phase, body, roster in (
        ("original", original, sh),
        ("injected-test", test, masked),
        ("original-again", original, sh),
        ("identical-repeat", original, sh),
    ):
        with store.connection() as db, store.locked(db) as owner:
            nav.update_nav(db, owner, body=body)
            assert not catalog.update_catalog(db, owner, DAY, lambda m, url: roster, markets=["SH"])
        with store.connection() as db:
            values, proof = nav.load_nav(db, DAY)
            mapped, reference = catalog.mappings(db, DAY)
            assert proof["hash"] == digest(body) and reference["SH"]["hash"] == digest(roster)
            nav_value = values[CODE][2]
            index = mapped["SH", LIST_CODE]["index_code"]
            assert (nav_value, index) == (
                ("0.7848", "ZZTEST") if phase == "injected-test" else ("0.7838", "000300")
            )
            # Query the pre-fix equivalent separately to make the failure reproducible.
            old = db.execute(
                "SELECT entries FROM nav_batches WHERE day=? ORDER BY id DESC LIMIT 1", (DAY,)
            ).fetchone()
            legacy = json.loads(old[0])[CODE][2]
        record = analysis.analyze(end=DAY)
        fund = next(p for p in record["products"] if p["code"] == CODE)
        if conflict and phase == "injected-test":
            assert fund["estimated_amount"] is None and "冲突" in fund["estimate_note"]
            assert fund["nav_conflicts"]==[{"day":DAY,"daily":"0.7848","additional":"0.7838","unit":"元/份"}]
        else:
            assert abs(fund["estimated_amount"] - float(nav_value) * fund["delta"]) < 1e-6
        results.append(
            dict(
                phase=phase,
                nav_code=CODE,
                unit_nav=nav_value,
                roster_code=LIST_CODE,
                target=index,
                estimate_wan_cny=fund["estimated_amount"],
                day_delta_wan_units=fund["delta"],
                legacy_by_greatest_id=legacy,
                nav_sha256=digest(body),
                catalogue_sha256=digest(roster),
            )
        )
    assert (
        results[0]["estimate_wan_cny"]
        == results[2]["estimate_wan_cny"]
        == results[3]["estimate_wan_cny"]
    )
    if conflict:
        assert results[1]["estimate_wan_cny"] is None
    else:
        assert Decimal(str(results[1]["estimate_wan_cny"])) - Decimal(str(results[0]["estimate_wan_cny"])) == 1020
    assert results[2]["legacy_by_greatest_id"] == "0.7848"
    with store.connection() as db:
        log = [
            dict(row)
            for row in db.execute(
                "SELECT seq,kind,head,record,fetched FROM supplement_revisions ORDER BY seq DESC LIMIT 3"
            )
        ]
        assert len(log) == 3
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert db.execute("PRAGMA foreign_key_check").fetchone() is None
    return {"states": results, "last_three_reactivations": list(reversed(log))}


def staged(pages, extras):
    calls = Counter()
    original = page_url("SH", DAY, 1)
    partial = json.loads(pages[original])
    partial["result"] = [x for x in partial["result"] if x["SEC_CODE"] != "510300"]
    assert len(partial["result"]) == 951
    for i, r in enumerate(partial["result"], 1):
        r["NUM"] = str(i)
    partial["pageHelp"]["total"] = 951
    if "data" in partial["pageHelp"]:
        partial["pageHelp"]["data"] = partial["result"]
    steps = []
    delay = False

    def exchange(m, url):
        if url in pages:
            calls[m + "_pages"] += 1
            if delay and url == original:
                return json.dumps(partial).encode()
            return pages[url]
        calls[m + "_aux"] += 1
        return extras[url]

    def values(url, **kwargs):
        calls["NAV"] += 1
        assert url == nav.URL
        return extras[url]

    def tick(label, hm, **params):
        calls.clear()
        when = datetime.fromisoformat(DAY + "T" + hm).replace(tzinfo=CN)
        with (
            patch.object(service, "offline", return_value=False),
            patch.object(service, "now", return_value=when),
            patch.object(sources, "now", return_value=when),
            patch.object(nav, "fetch", values),
        ):
            response = service._run(transport=exchange, current=when, **params)
            status = service.status()
        sh = status["markets"]["SH"]
        steps.append(
            dict(
                step=label,
                clock=when.isoformat(),
                archive_reads=dict(calls),
                state=response["state"],
                warnings=response.get("warnings", []),
                next_check=response.get("next_check"),
                sh_rows=sh["received"],
                sh_verified=sh["scope_known"],
                sz_rows=status["markets"]["SZ"]["received"],
            )
        )
        return response

    prep = tick("导入前六日归档分页", "09:00", start=replay.FIRST, end=PREV, force=True, catalog=False)
    assert prep["completed"] == 12
    tick("盘中时钟", "09:01", automatic=True, startup=True, catalog=False)
    delay = True
    first = tick("模拟一次自报总数相符、名录多一只的规模表", "15:30", automatic=True)
    assert first["requested"] == 2 and first["next_check"] == DAY + "T15:50:00+08:00"
    assert not steps[-1]["sh_verified"] and steps[-1]["sh_rows"] == 951
    delay = False
    wait = tick("提前重启，不穿透退避", "15:39", automatic=True, startup=True)
    assert wait["state"] == "waiting" and not calls
    corrected = tick("还原正式原件，只补沪市", "15:50", automatic=True)
    assert corrected["requested"] == 1 and not corrected["warnings"]
    assert calls["SH_pages"] == 1 and not calls["SZ_pages"] and not calls["SZ_aux"]
    assert steps[-1]["sh_verified"] and steps[-1]["sh_rows"] == 952
    assert corrected["next_check"] == "2026-12-28T15:30:00+08:00"
    assert analysis.analyze(end=DAY)["total"]["delta"] == 1266189.89
    return steps


def crash_child():
    """Exit abruptly in our own new disposable DB only, after the first 11 pages."""
    assert Path(os.environ["STOCK_DATA_DIR"]).resolve().is_relative_to(WORK.resolve())
    assert store.database().resolve().is_relative_to(WORK.resolve())
    with store.connection() as db, store.locked(db) as owner:
        batch = db.execute(
            "SELECT id FROM batches WHERE market='SZ' AND day=? AND state='ok' ORDER BY id DESC LIMIT 1",
            (DAY,),
        ).fetchone()[0]
        page = 0

        def exchange(m, url):
            nonlocal page
            page += 1
            assert m == "SZ" and url == page_url("SZ", DAY, page)
            if page == 12:
                assert not NETWORK
                os._exit(73)
            return store.raw_page(batch, page)

        store.fetch_day(db, owner, "SZ", DAY, exchange)
        raise AssertionError("interruption probe failed to trigger")


def interruption(pages):
    def snapshot():
        with store.connection() as db:
            rows = [
                tuple(r)
                for r in db.execute(
                    "SELECT code,rev,shares,batch FROM current_data WHERE market='SZ' AND day=? ORDER BY code",
                    (DAY,),
                )
            ]
            assert len(rows) == 786
            return digest(json.dumps(rows).encode())

    def missing(m, url):
        if url == page_url("SZ", DAY, 40):
            raise Unavailable("模拟末页缺失")
        return pages[url]

    base = snapshot()
    with store.connection() as db, store.locked(db) as owner:
        loss = store.fetch_day(db, owner, "SZ", DAY, missing)
    assert loss["state"] == "error" and loss["pages"] == 39 and snapshot() == base
    child = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()), "--crash-child"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert child.returncode == 73, child.stderr.decode("utf-8", "replace")[-300:]
    assert snapshot() == base
    with store.connection() as db:
        item = db.execute(
            "SELECT id,state,pages,received FROM batches ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert item["state"] == "running" and item["pages"] == 11 and store.busy(db)
        try:
            with store.locked(db):
                raise AssertionError("lease stolen too early")
        except Unavailable:
            pass
    # Simulate elapsed heartbeat time locally, without changing any OS clock.
    shifted = time.time() + 181
    with (
        patch.object(store, "time", SimpleNamespace(time=lambda: shifted)),
        store.connection() as db,
        store.locked(db) as owner,
    ):
        state = db.execute("SELECT state FROM batches WHERE id=?", (item["id"],)).fetchone()[0]
        assert state == "interrupted"
        fixed = store.fetch_day(db, owner, "SZ", DAY, lambda m, url: pages[url])
        assert fixed["state"] == "ok" and fixed["pages"] == 40 and fixed["unchanged"] == 786
    assert snapshot() == base
    return dict(
        initial_active_sha256=base,
        missing_tail={"pages": loss["pages"], "state": loss["state"]},
        stopped_child_exit=child.returncode,
        completed_pages_before_exit=item["pages"],
        blocked_while_lease_active=True,
        simulated_elapsed_seconds=181,
        old_batch=state,
        recovered_pages=fixed["pages"],
        unchanged=fixed["unchanged"],
        final_active_sha256=snapshot(),
    )


def main():
    with (
        TemporaryDirectory(dir=WORK, prefix="snapshot-") as folder,
        patch.dict(os.environ, STOCK_DATA_DIR=folder),
    ):
        pages, extras = copy_public()
        with store.connection() as db, db:
            assert store.database().resolve().is_relative_to(Path(folder).resolve())
            db.execute("DELETE FROM sh_fund_nav WHERE code=?",(CODE,))
        reversions = reactivation(extras)
    with (
        TemporaryDirectory(dir=WORK, prefix="conflict-") as folder,
        patch.dict(os.environ, STOCK_DATA_DIR=folder),
    ):
        _, extras = copy_public()
        supplemental=reactivation(extras,conflict=True)
    with (
        TemporaryDirectory(dir=WORK, prefix="timeline-") as folder,
        patch.dict(os.environ, STOCK_DATA_DIR=folder),
    ):
        steps = staged(pages, extras)
        crash = interruption(pages)
    assert not NETWORK
    result = {
        "generated": sources.stamp(),
        "passed": True,
        "socket_events": NETWORK,
        "scope": "离线故障注入。只在临时库用 2026-12-25 归档原件及少量标注改动核对更新逻辑，不能代表未来真实采集结果。",
        "source_pages": len(pages),
        "source_auxiliary": len(extras),
        "rollback": reversions,
        "conflicting_curve": supplemental,
        "cases": "旧条件在副本移除 588060 单只补样后复演；另取完整副本，跨源冲突须暂停估算。恢复原件后两者均复原。",
        "clock": steps,
        "crash": crash,
    }
    (HERE / "with-supplements.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    print("PASS", len(pages), "archived pages", len(steps), "clock steps", "0 socket events")


if __name__ == "__main__":
    if sys.argv[1:] == ["--crash-child"]:
        crash_child()
    else:
        main()
