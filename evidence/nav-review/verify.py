"""Offline regression probes for paired NAVs. Only the disposable copy is ever writable."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import sqlite3
import sys
from contextlib import closing
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SOURCE = (ROOT / "data" / "etf" / "shares.sqlite3").as_uri() + "?mode=ro&immutable=1"
STAMP = "2026-12-27T05:17:00+08:00"
LATER = "2026-12-27T05:18:00+08:00"
FUTURE = "2099-01-01T00:00:00+08:00"
D23, D24, D25 = "2026-12-23", "2026-12-24", "2026-12-25"
EAST = "951dd5edd89f6ce48399bfbcd417517dd9d4c8fbfaec9650cad1cb54af184a93"
FIELDS = ("market", "code", "current", "previous", "delta", "status", "index_code", "a", "industry")
REPORT = {"clock_day": "2026-12-27", "offline": True, "daily_source_sha256": EAST, "cases": {}}


def secure(event, args):
    if event.startswith("socket."):
        raise RuntimeError("No network in this replay")
    if event == "sqlite3.connect":
        name = str(args[0])
        if name != SOURCE and not Path(name).resolve().is_relative_to(HERE):
            raise RuntimeError("Database outside the isolated directory")


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def record(label, **facts):
    REPORT["cases"][label] = facts


def raw(db, sha):
    body = gzip.decompress(
        db.execute("SELECT payload FROM responses WHERE hash=?", (sha,)).fetchone()[0]
    )
    assert hashlib.sha256(body).hexdigest() == sha
    return body


def snap(db):
    # Ignore the transient writer lease. Detect changed metadata, rows, and raw archives.
    return fingerprint(
        {
            t: [tuple(x) for x in db.execute("SELECT " + fields + " FROM " + t + " ORDER BY 1")]
            for t, fields in (
                ("nav_batches", "*"),
                ("sz_nav", "*"),
                ("sh_fund_nav", "*"),
                ("responses", "hash"),
                ("catalogues", "*"),
            )
        }
        | {"heads": [nav.load_nav(db, d)[0] for d in (D23, D24, D25)]}
    )


def reject(db, label, action, exceptions=None):
    before = snap(db)
    try:
        action()
    except exceptions or nav.InvalidReport as exc:
        reason = str(exc)
    else:
        raise AssertionError(f"accepted invalid test case {label}")
    assert snap(db) == before, label
    record(label, rejected=reason, retained=True)


def summary(day=D24, market=None, mapping=None):
    a = analysis.analyze(end=day, market=market, mapping_day=mapping)
    assert a["ok"] and a["end"] == day
    e = a["estimate"]
    assert e["covered"] + e["missing"] == e["eligible"]
    rows = a["products"]
    matched = [p for p in rows if p["estimated_amount"] is not None]
    assert len(matched) == e["covered"]
    if matched:
        total = sum(Decimal(str(p["estimated_amount"])) for p in matched)
        assert total == Decimal(str(e["amount"]))
    else:
        assert e["amount"] is None
    return dict(
        day=day,
        market=market,
        covered=e["covered"],
        eligible=e["eligible"],
        amount=e["amount"],
        by_market=e.get("by_market"),
        retrospective=a["retrospective"],
        product_sha256=fingerprint([tuple(p[k] for k in FIELDS) for p in rows]),
        estimates_sha256=fingerprint([(p["code"], p["nav"], p["estimated_amount"]) for p in rows]),
    )


def product(code, day):
    return analysis.detail(code=code, end=day, start=day)["history"][0]


def paired(label, code, reason):
    rows = analysis.detail(code=code, start=D24, end=D25)["history"]
    assert [r["date"] for r in rows] == [D24, D25]
    results = []
    for x in rows:
        assert reason in x["estimate_note"] and x["status"] == "可比", x
        assert x["nav"] is None and x["estimated_amount"] is None and x["asset_bridge"] is None
        selected = analysis.analyze(end=x["date"])["products"]
        p = next(p for p in selected if p["code"] == code)
        assert reason in p["estimate_note"] and p["estimated_amount"] is None
        assert p["delta"] == x["delta"]
        conflicts = x.get("nav_conflicts", [])
        if reason == "冲突":
            assert len(conflicts) == 1 and conflicts == p["nav_conflicts"]
            conflict = conflicts[0]
            assert conflict["day"] == D24 and {conflict["daily"], conflict["additional"]} == {
                "0.9555",
                "0.9666",
            }
        results.append(
            dict(
                day=x["date"],
                delta=x["delta"],
                reason=x["estimate_note"],
                daily=x.get("daily_nav", {}).get("unit_nav"),
                other=(x.get("official_nav") or x.get("focus_nav") or {}).get("unit_nav"),
                conflicts=conflicts,
            )
        )
    record(label, code=code, days=results, estimates_and_assets_suspended=True)


def histories(db):
    # Remove only the new tables' rows in this disposable copy. Rebuild directly
    # from each archived JSON/XLSX pair and from seven archived individual NAVs.
    with db:
        db.execute("DELETE FROM sz_nav")
        db.execute("DELETE FROM sh_fund_nav")
    baseline = summary(D25)
    no_history = summary()
    assert baseline["covered"] == 1314 and baseline["amount"] == 1982585.766
    assert no_history["covered"] == 0
    record("no_archive", latest=baseline, prior=no_history)
    path = ROOT / "evidence" / "old-nav-sz"
    manifest = json.loads((path / "manifest.json").read_bytes())
    checks = json.loads((path / "verified.json").read_bytes())
    for b in checks["batches"]:
        xlsx = manifest[b["xlsx"]]
        r = sz_nav.ingest(
            db, b["start"], b["end"], raw(db, b["meta_sha256"]), raw(db, b["sha256"]), xlsx["fetched"]
        )
        assert not r["missing"] and not r["unchanged"]
    count = db.execute("SELECT COUNT(*),SUM(received) FROM sz_nav").fetchone()
    assert tuple(count) == (20, 15623)
    sz_only = summary()
    assert sz_only["covered"] == 603 and sz_only["by_market"]["SH"]["covered"] == 0
    assert summary(market="SH")["amount"] is None
    assert summary(D25) == baseline
    record("sz_only", snapshot=sz_only, latest_unchanged=True, days=count[0], navs=count[1])
    f = ROOT / "evidence" / "old-nav-focus" / "manifest.json"
    focus = json.loads(f.read_bytes())
    for code, item in focus.items():
        r = sh_nav.ingest(db, code, "2026-11-27", D25, raw(db, item["sha256"]), item["fetched"])
        assert r["updates"] == 21 and r["checked"] == [D24, D25]
    assert len(focus) == 7
    db.execute("ALTER TABLE sz_nav RENAME TO sz_hold")
    sh_only = summary()
    assert sh_only["covered"] == 7 and sh_only["by_market"]["SZ"]["covered"] == 0
    assert summary(market="SZ")["amount"] is None
    assert summary(D25) == baseline
    record("sh_only", snapshot=sh_only, latest_unchanged=True, products=len(focus))
    db.execute("ALTER TABLE sz_hold RENAME TO sz_nav")
    both = summary()
    retrospective = summary(mapping=D25)
    assert both["covered"] == 610 and both["amount"] == 213754.127 and both["retrospective"] is False
    for code in ("510500", "510880"):
        alias = product(code, D24)["nav_identity"]
        assert alias and alias["code"] == code and alias["effective"] <= D23
        assert nav._alias(alias, alias["nav_name"], D23)
        assert not nav._alias(alias, alias["nav_name"], "2026-01-04")
        assert not nav._alias(dict(alias, index_code="999999"), alias["nav_name"], D23)
        record(
            "alias_" + code,
            as_of=alias["effective"],
            original=alias["name"],
            nav_name=alias["nav_name"],
            earlier_and_wrong_index_rejected=True,
        )
    assert retrospective["covered"] == 613 and retrospective["retrospective"] is True
    assert both["product_sha256"] == no_history["product_sha256"]
    assert summary(D25) == baseline and summary() == both
    record(
        "both",
        snapshot=both,
        retrospective=retrospective,
        latest_unchanged=True,
        shares_and_groups_unchanged=True,
    )
    # Deliberately disjoint endpoint sets: SZ only on day 23, SH only on day 24.
    for table, day in (("sz_nav", D24), ("sh_fund_nav", D23)):
        with db:
            db.execute(f"CREATE TEMP TABLE {table}_hold AS SELECT * FROM {table} WHERE day=?", (day,))
            db.execute(f"DELETE FROM {table} WHERE day=?", (day,))
    disjoint = summary()
    assert disjoint["amount"] is None and disjoint["covered"] == 0
    assert summary(D25) == baseline
    record("disjoint_days", snapshot=disjoint, latest_unchanged=True)
    with db:
        for table in ("sz_nav", "sh_fund_nav"):
            db.execute(f"INSERT INTO {table} SELECT * FROM {table}_hold")
    assert summary() == both
    return baseline, both


def daily(db):
    body = raw(db, EAST)
    future = body.replace(D25.encode(), b"2026-12-28").replace(D24.encode(), D25.encode())
    stale = body.replace(D24.encode(), D23.encode()).replace(D25.encode(), D24.encode())
    omitted = re.sub(rb'<tr\b[^>]* id="tr159770"[^>]*>.*?</tr>', b"", body, flags=re.S)
    assert omitted != body
    changed = re.sub(rb"(?<=>)[0-9]+\.[0-9]{4}(?=</span>)", b"1.2345", body)
    index = body.index(b"0.9555", body.index(b'id="tr159770"'))
    conflict = body[:index] + b"0.9666" + body[index + 6 :]
    with store.locked(db) as owner:
        for tag, data in [
            ("future_dates", future),
            ("stale_dates", stale),
            ("missing_code", omitted),
            ("changed_columns", changed),
            ("cut_off", body[: len(body) // 3]),
        ]:
            reject(db, "daily_" + tag, lambda: nav.update_nav(db, owner, body=data))
        reject(db, "daily_offline", lambda: nav.update_nav(db, owner), OfflineError)
        nav.update_nav(db, owner, body=conflict)
        paired("daily_conflict", "159770", "冲突")
        nav.update_nav(db, owner, body=body)
        assert nav.load_nav(db, D24)[1]["hash"] == EAST
        assert product("159770", D24)["estimated_amount"] == -7739.55
        assert product("159770", D25)["estimated_amount"] == 3348.72
        record("daily_reactivation", restored=True, sha256=EAST)


def edit_xlsx(body, lines):
    edited = BytesIO()
    count = 0

    def repl(m):
        nonlocal count
        n = int(m[2])
        if n not in lines:
            return m[0]
        count += 1
        return m[1] + lines[n].encode() + m[4]

    with ZipFile(BytesIO(body)) as z, ZipFile(edited, "w") as new:
        for f in z.infolist():
            data = z.read(f)
            if f.filename == "xl/worksheets/sheet1.xml":
                data = re.sub(
                    rb'(<c r="D([0-9]+)" s="2" t="inlineStr"><is><t>)([0-9]+\.[0-9]{4})(</t>)',
                    repl,
                    data,
                )
            new.writestr(f, data)
    assert count == len(lines)
    return edited.getvalue()


def sz_cases(db):
    d24, e = sz_nav.read(db, D24)
    d23, _ = sz_nav.read(db, D23)
    body, meta = raw(db, e["hash"]), raw(db, e["metadata_hash"])
    assert d24["159770"][1:] == ["0.9555", 622] and d23["159770"][1:] == ["0.9106", 1673]

    def ingest(b, m=meta, stamp=STAMP):
        return sz_nav.ingest(db, D23, D24, m, b, stamp)

    conflict = edit_xlsx(body, {622: "0.9666"})
    invalid = edit_xlsx(body, {622: "0.0000"})
    dates = json.loads(meta)
    conditions = dates[0]["metadata"]["conditions"]
    next(c for c in conditions if c["name"] == "txtKsrq")["defaultValue"] = "2026-12-21"
    many = {v[2]: f"{Decimal(v[1]) * Decimal('1.02'):.4f}" for v in d23.values()}
    # The first day of the file has one valid revision and the second day has
    # hundreds of changes. A rollback must include the earlier accepted row.
    many[622] = "0.9666"
    reject(db, "sz_older", lambda: ingest(conflict, stamp="2026-12-27T05:02:39+08:00"))
    reject(db, "sz_invalid_zero", lambda: ingest(invalid))
    reject(db, "sz_wrong_window", lambda: ingest(conflict, json.dumps(dates).encode()))
    reject(db, "sz_bad_timestamp", lambda: ingest(conflict, stamp=FUTURE))
    reject(db, "sz_large_revision_atomic", lambda: ingest(edit_xlsx(body, many)))
    rejected = sz_nav.status(D23, D24, refresh=True)
    assert not rejected["ok"] and rejected["matched"] == 1551
    record("sz_offline", retained=True, reason=rejected["downloads"][0]["error"])
    assert ingest(conflict)["updated"] == [D24]
    paired("sz_conflict", "159770", "冲突")
    assert ingest(body, stamp=LATER)["updated"] == [D24]
    assert sz_nav.read(db, D24)[1]["hash"] == e["hash"]
    assert product("159770", D24)["estimated_amount"] == -7739.55
    assert product("159770", D25)["estimated_amount"] == 3348.72
    record("sz_reactivation", restored=True, sha256=e["hash"])


def sh_cases(db):
    original = sh_nav.read(db, D24, "510300")[1][0]
    body = raw(db, original["hash"])
    token = b'{"x":1798041600000,"y":4.0073,"equityReturn":0.0,"unitMoney":""}'
    assert body.count(token) == 1
    event = body.replace(token, token[:-2] + b'fixture"}')
    wrong = body.replace(token, token.replace(b"4.0073", b"4.0100"))

    def ingest(b, stamp=STAMP):
        return sh_nav.ingest(db, "510300", D24, D25, b, stamp)

    reject(db, "sh_bad_timestamp", lambda: ingest(event, FUTURE))
    reject(db, "sh_mismatch", lambda: ingest(wrong))
    reject(db, "sh_offline", lambda: sh_nav.status("510300", D24, D25, refresh=True), OfflineError)
    assert ingest(event)["updates"] == 1
    paired("sh_event", "510300", "分红")
    assert ingest(body, LATER)["updates"] == 1
    assert product("510300", D25)["estimated_amount"] == 136839.276
    record("sh_reactivation", restored=True, sha256=original["hash"])


def absence(db):
    # Run last, since the temporary market roster and its active rows are removed here.
    with db:
        db.execute("DELETE FROM catalogues WHERE market='SH' AND day=?", (D25,))
    for label, func in (
        ("analyze", lambda: analysis.analyze(end=D24, market="SH", mapping_day=D25)),
        ("cross_market", lambda: analysis.analyze(end=D24, mapping_day=D25)),
        ("trend", lambda: analysis.trend(end=D24, days=2, market="SH", mapping_day=D25)),
        ("detail", lambda: analysis.detail("510880", market="SH", start=D24, end=D24, mapping_day=D25)),
    ):
        try:
            func()
        except ValueError as exc:
            assert "SH" in str(exc) and "名录" in str(exc)
            record("roster_missing_" + label, rejected=str(exc))
        else:
            raise AssertionError(f"Accepted absent market roster in {label}")
    assert summary(D24, "SZ", D25)["retrospective"]
    assert analysis.trend(end=D24, days=2, market="SZ", mapping_day=D25)["retrospective"]
    assert analysis.detail("159770", start=D24, end=D24, mapping_day=D25)["retrospective"]
    record("available_roster", market="SZ", analyze=True, trend=True, detail=True)
    with db:
        db.execute("DELETE FROM active WHERE market='SH' AND day=?", (D25,))
        db.execute("UPDATE batches SET state='absent' WHERE market='SH' AND day=?", (D25,))
    cross = analysis.analyze(end=D25)
    assert cross["end"] == D24 and cross["requested_end"] == D25
    assert not analysis.analyze(end=D25, market="SH")["estimate"]["available"]
    assert summary(D25, "SZ")["covered"] == 579
    assert product("510300", D24)["nav"] == 4.0073
    record(
        "late_shares",
        requested=D25,
        displayed=cross["end"],
        warning=cross["warnings"][0],
        missing_market_estimate=None,
        sz_covered=579,
    )


def run():
    global analysis, nav, store, sz_nav, sh_nav, OfflineError
    sys.path.insert(0, str(ROOT))
    sys.dont_write_bytecode = True
    os.environ.update(STOCK_OFFLINE="1", TEMP=str(HERE), TMP=str(HERE), TMPDIR=str(HERE))
    sys.addaudithook(secure)
    with TemporaryDirectory(dir=HERE) as temp:
        os.environ["STOCK_DATA_DIR"] = temp
        from stock import base
        from stock.etf import analysis, nav, sh_nav, store, sz_nav
        from stock.network import OfflineError

        target = store.database().resolve()
        assert target.is_relative_to(Path(temp).resolve())
        with closing(sqlite3.connect(SOURCE, uri=True)) as src, closing(sqlite3.connect(target)) as copy:
            src.backup(copy)
        with store.connection() as db, patch.object(base, "today", return_value="2026-12-27"):
            with db:
                db.execute("DELETE FROM lease")
                db.execute("DELETE FROM nav_batches WHERE hash!=?", (EAST,))
                if db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='supplement_revisions'"
                ).fetchone():
                    db.execute("DELETE FROM supplement_revisions WHERE kind='nav_batches'")
            assert nav.load_nav(db, D24)[1]["hash"] == EAST and nav.load_nav(db, D25)[1]["hash"] == EAST
            baseline, both = histories(db)
            daily(db)
            sz_cases(db)
            sh_cases(db)
            assert summary(D25) == baseline and summary() == both
            record("final_equality", latest_identical=True, prior_identical=True)
            absence(db)
    REPORT["passed"] = True
    REPORT["count"] = len(REPORT["cases"])
    out = HERE / "results.json"
    content = (json.dumps(REPORT, ensure_ascii=False, indent=2) + "\n").encode()
    if "--write" in sys.argv:
        out.write_bytes(content)
    assert out.read_bytes() == content, "Recomputed evidence does not match results.json."
    print("PASS", REPORT["count"], "checks", "SHA256", hashlib.sha256(content).hexdigest())


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in ([], ["--write"]):
        raise SystemExit("python verify.py [--write], without -O")
    run()
