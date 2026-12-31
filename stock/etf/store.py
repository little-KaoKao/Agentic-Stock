"""Atomic market/day snapshots. Raw downloaded pages and previous revisions remain auditable."""

from __future__ import annotations

import gzip
import json
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from datetime import date
from pathlib import Path

from .sources import InvalidReport, Pending, Unavailable, decode, digest, export_url, page_url, stamp
from .workbooks import sz_export

DEFAULT_ROOT = Path(__file__).resolve().parents[2] / "data"
SCHEMA = """
CREATE TABLE IF NOT EXISTS batches (
  id INTEGER PRIMARY KEY, market TEXT NOT NULL, day TEXT NOT NULL, started TEXT NOT NULL,
  finished TEXT, state TEXT NOT NULL DEFAULT 'running', message TEXT,
  pages INTEGER NOT NULL DEFAULT 0, expected INTEGER, received INTEGER,
  inserted INTEGER, revised INTEGER, removed INTEGER, unchanged INTEGER, fingerprint TEXT
);
CREATE INDEX IF NOT EXISTS batch_idx ON batches(market,day,state,id);
CREATE TABLE IF NOT EXISTS responses (
  hash TEXT PRIMARY KEY, payload BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS turnover (
  market TEXT NOT NULL, code TEXT NOT NULL, day TEXT NOT NULL, rev INTEGER NOT NULL,
  name TEXT NOT NULL, fetched TEXT NOT NULL, source TEXT NOT NULL, locator TEXT NOT NULL,
  hash TEXT NOT NULL REFERENCES responses(hash), metadata_hash TEXT REFERENCES responses(hash),
  raw_volume TEXT NOT NULL, raw_amount TEXT NOT NULL, raw_close TEXT,
  PRIMARY KEY(market,code,day,rev)
);
CREATE TABLE IF NOT EXISTS pages (
  batch INTEGER NOT NULL REFERENCES batches(id), page INTEGER NOT NULL, url TEXT NOT NULL,
  fetched TEXT NOT NULL, hash TEXT NOT NULL REFERENCES responses(hash),
  PRIMARY KEY(batch,page)
);
CREATE TABLE IF NOT EXISTS revisions (
  market TEXT NOT NULL, day TEXT NOT NULL, code TEXT NOT NULL, rev INTEGER NOT NULL,
  name TEXT NOT NULL, shares INTEGER NOT NULL, category TEXT, page INTEGER NOT NULL, raw TEXT NOT NULL,
  first_seen TEXT NOT NULL, observed TEXT NOT NULL, published TEXT, batch INTEGER NOT NULL REFERENCES batches(id),
  removed INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (market,day,code,rev)
);
CREATE INDEX IF NOT EXISTS revision_history ON revisions(market,code,day);
CREATE TABLE IF NOT EXISTS active (
  market TEXT NOT NULL, day TEXT NOT NULL, code TEXT NOT NULL, rev INTEGER NOT NULL,
  PRIMARY KEY (market,day,code),
  FOREIGN KEY (market,day,code,rev) REFERENCES revisions(market,day,code,rev)
);
CREATE INDEX IF NOT EXISTS active_history ON active(market,code,day);
CREATE VIEW IF NOT EXISTS current_data AS
  SELECT r.* FROM active a JOIN revisions r USING (market,day,code,rev) WHERE r.removed=0;
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS lease (slot INTEGER PRIMARY KEY, owner TEXT NOT NULL, heartbeat REAL NOT NULL);
CREATE TABLE IF NOT EXISTS securities (
  id INTEGER PRIMARY KEY, market TEXT NOT NULL, day TEXT NOT NULL, fetched TEXT NOT NULL,
  url TEXT NOT NULL, hash TEXT NOT NULL REFERENCES responses(hash),
  entries TEXT NOT NULL, expected INTEGER NOT NULL, metadata_hash TEXT REFERENCES responses(hash),
  UNIQUE(market,day,hash)
);
CREATE TABLE IF NOT EXISTS nav_batches (
  id INTEGER PRIMARY KEY, day TEXT NOT NULL, fetched TEXT NOT NULL, source TEXT NOT NULL,
  hash TEXT NOT NULL, received INTEGER NOT NULL, entries TEXT NOT NULL,
  UNIQUE(day,hash)
);
CREATE INDEX IF NOT EXISTS nav_by_day ON nav_batches(day,id);
CREATE TABLE IF NOT EXISTS sz_nav (
  id INTEGER PRIMARY KEY, day TEXT NOT NULL, fetched TEXT NOT NULL, source TEXT NOT NULL,
  hash TEXT NOT NULL REFERENCES responses(hash), metadata_hash TEXT NOT NULL REFERENCES responses(hash),
  received INTEGER NOT NULL, entries TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS sz_nav_by_day ON sz_nav(day,id);
CREATE TABLE IF NOT EXISTS sh_fund_nav (
  id INTEGER PRIMARY KEY, day TEXT NOT NULL, code TEXT NOT NULL, name TEXT NOT NULL,
  nav TEXT NOT NULL, event INTEGER NOT NULL, fetched TEXT NOT NULL, hash TEXT NOT NULL REFERENCES responses(hash),
  locator TEXT NOT NULL, verified TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS sh_fund_nav_day ON sh_fund_nav(day,code,id);
CREATE TABLE IF NOT EXISTS catalogues (
  id INTEGER PRIMARY KEY, market TEXT NOT NULL, day TEXT NOT NULL, fetched TEXT NOT NULL,
  source TEXT NOT NULL, url TEXT NOT NULL, hash TEXT NOT NULL REFERENCES responses(hash),
  entries TEXT NOT NULL, expected INTEGER NOT NULL, metadata_hash TEXT REFERENCES responses(hash),
  UNIQUE(market,day,hash)
);
"""


def database() -> Path:
    root = Path(os.getenv("STOCK_DATA_DIR") or DEFAULT_ROOT) / "etf"
    root.mkdir(parents=True, exist_ok=True)
    return root / "shares.sqlite3"


@contextmanager
def connection():
    db = sqlite3.connect(database(), timeout=8.0)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        if db.execute("PRAGMA user_version").fetchone()[0] < 6:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
            db.execute("PRAGMA user_version=6")
        yield db
    finally:
        db.close()


def setting(db, key: str, default=None):
    row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return json.loads(row["value"]) if row else default


def set_value(db, key: str, value):
    with db:
        db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, json.dumps(value)))


def _supplement_head(db, table, day, market, earlier):
    if table not in {"nav_batches", "securities", "catalogues"}:
        raise ValueError("未知的补充资料。")
    compare = "<=" if earlier else "="
    where = "" if table == "nav_batches" else "AND market=?"
    args = (day,) if not where else (day, market)
    return db.execute(
        f"SELECT * FROM {table} WHERE day{compare}? {where} ORDER BY day DESC,id DESC LIMIT 1", args
    ).fetchone()


def _selected(db, table, head):
    # A source row is unique by day, market and file hash. A -> B -> A must not
    # choose B merely because its file was *first* observed after A. A new file
    # naturally supersedes all selections associated with the previous head.
    if not head:
        return head
    try:
        event = db.execute(
            "SELECT * FROM supplement_revisions WHERE kind=? AND head=? ORDER BY seq DESC LIMIT 1",
            (table, head["id"]),
        ).fetchone()
    except sqlite3.OperationalError as exc:
        # Older snapshots have no reactivations. Never query schema tables in
        # the read-only market adapter or mask a locked/corrupt database.
        if str(exc) != "no such table: supplement_revisions":
            raise
        return head
    if not event:
        return head
    row = db.execute(f"SELECT * FROM {table} WHERE id=?", (event["record"],)).fetchone()
    if (
        not row
        or row["day"] != head["day"]
        or (table != "nav_batches" and row["market"] != head["market"])
    ):
        raise InvalidReport("补充资料的版本与日期或市场不一致。")
    active = dict(row, fetched=event["fetched"])
    if table != "nav_batches":
        active["metadata_hash"] = event["metadata_hash"]
    if event["entries"] is not None:
        active["entries"] = event["entries"]
        active["received" if table == "nav_batches" else "expected"] = len(json.loads(active["entries"]))
    return active


def supplement(db, table, day, market=None, *, earlier=False):
    return _selected(db, table, _supplement_head(db, table, day, market, earlier))


def save_supplement(db, table, day, body, entries, *, market=None, metadata=None, url=None, source=None):
    """Caller holds the writer lease and has archived the validated bytes in this transaction."""
    fetched = stamp()
    content_hash = digest(body)
    metadata_hash = digest(metadata) if metadata else None
    encoded = json.dumps(entries, ensure_ascii=False, separators=(",", ":"))
    if table == "nav_batches":
        cur = db.execute(
            "INSERT INTO nav_batches(day,fetched,source,hash,received,entries)"
            " VALUES(?,?,?,?,?,?) ON CONFLICT(day,hash) DO NOTHING",
            (day, fetched, source, content_hash, len(entries), encoded),
        )
    elif table in {"securities", "catalogues"}:
        fields = "market,day,fetched,url,hash,entries,expected,metadata_hash"
        args = (market, day, fetched, url, content_hash, encoded, len(entries), metadata_hash)
        if table == "catalogues":
            fields += ",source"
            args += (source,)
        cur = db.execute(
            f"INSERT INTO {table}({fields}) VALUES({','.join('?' for _ in args)})"
            " ON CONFLICT(market,day,hash) DO NOTHING",
            args,
        )
    else:
        raise ValueError("未知的补充资料。")
    if cur.rowcount:
        return
    head = _supplement_head(db, table, day, market, False)
    current = _selected(db, table, head)
    if current["hash"] == content_hash and current["entries"] == encoded:
        return
    where = "" if table == "nav_batches" else " AND market=?"
    args = (day, content_hash) if not where else (day, content_hash, market)
    original = db.execute(
        f"SELECT id,entries FROM {table} WHERE day=? AND hash=?{where}", args
    ).fetchone()
    # Only the first actual reactivation needs this append-only log. Old stores
    # remain readable without migrations. Do not use executescript (implicit COMMIT).
    db.execute(
        "CREATE TABLE IF NOT EXISTS supplement_revisions ("
        "seq INTEGER PRIMARY KEY, kind TEXT NOT NULL, head INTEGER NOT NULL, record INTEGER NOT NULL,"
        "fetched TEXT NOT NULL, metadata_hash TEXT REFERENCES responses(hash), entries TEXT)"
    )
    db.execute("CREATE INDEX IF NOT EXISTS supplement_latest ON supplement_revisions(kind,head,seq)")
    db.execute(
        "INSERT INTO supplement_revisions(kind,head,record,fetched,metadata_hash,entries)"
        " VALUES(?,?,?,?,?,?)",
        (
            table,
            head["id"],
            original["id"],
            fetched,
            metadata_hash,
            # The same two-day NAV file may be re-read after a roster correction.
            encoded if encoded != original["entries"] else None,
        ),
    )


def catalog_check(db, market, day):
    """A once-valid roster may be stale after the exchange restates a day."""
    row = supplement(db, "catalogues", day, market)
    if not row:
        return {"valid": False, "present": False, "missing": [], "extra": [], "expected": None}
    roster = set(json.loads(row["entries"]))
    actual = {
        r[0] for r in db.execute("SELECT code FROM current_data WHERE market=? AND day=?", (market, day))
    }
    return {
        "valid": roster == actual and len(roster) == row["expected"],
        "present": True,
        "expected": row["expected"],
        "missing": sorted(roster - actual),
        "extra": sorted(actual - roster),
    }


def busy(db) -> bool:
    return (
        db.execute("SELECT 1 FROM lease WHERE heartbeat>?", (time.time() - 180,)).fetchone() is not None
    )


@contextmanager
def locked(db):
    """Single writer across GUI/CLI processes, with a recoverable lease if terminated."""
    owner = uuid.uuid4().hex
    with db:
        db.execute("BEGIN IMMEDIATE")
        if busy(db):
            raise Unavailable("另一份额任务正在执行，请在进度页查看。")
        db.execute("INSERT OR REPLACE INTO lease VALUES(1,?,?)", (owner, time.time()))
        db.execute(
            "UPDATE batches SET state='interrupted',finished=?,message='上次采集意外终止，保留旧版。' "
            "WHERE state='running'",
            (stamp(),),
        )
    try:
        yield owner
    finally:
        with db:
            db.execute("DELETE FROM lease WHERE owner=?", (owner,))


def heartbeat(db, owner):
    if db.execute("UPDATE lease SET heartbeat=? WHERE owner=?", (time.time(), owner)).rowcount != 1:
        raise Unavailable("任务已失去更新锁，保留已有数据。")


def _guard_changes(db, market: str, day: str, proposed: dict) -> None:
    """Trading units must never jump for a large share of products at once."""
    adjacent = db.execute(
        "SELECT day FROM batches WHERE market=? AND state='ok' AND day<=? ORDER BY day DESC LIMIT 1",
        (market, day),
    ).fetchone()
    if not adjacent:
        adjacent = db.execute(
            "SELECT day FROM batches WHERE market=? AND state='ok' AND day>? ORDER BY day LIMIT 1",
            (market, day),
        ).fetchone()
    if not adjacent:
        return
    existing = {
        r["code"]: r["shares"]
        for r in db.execute(
            "SELECT code,shares FROM current_data WHERE market=? AND day=?", (market, adjacent[0])
        )
    }
    common = set(existing).intersection(proposed)
    age = abs((date.fromisoformat(day) - date.fromisoformat(adjacent[0])).days)
    if len(existing) >= 30 and age <= 10 and len(common) < 0.9 * len(existing):
        raise InvalidReport("产品覆盖突然下降，疑似缺页或报表口径变化，已隔离。")
    jumps = sum(
        existing[c] > 0
        and (proposed[c]["shares"] > existing[c] * 500 or proposed[c]["shares"] * 500 < existing[c])
        for c in common
    )
    if jumps >= 3 and jumps > len(common) * 0.2:
        raise InvalidReport("多只产品份额跳变超过 500 倍，疑似单位变化，已隔离。")


def _promote(db, owner, batch: int, market: str, day: str, proposed: dict, expected: int):
    if len(proposed) != expected:
        raise InvalidReport("去重后的代码数量与报表总数不符。")
    with db:
        db.execute("BEGIN IMMEDIATE")
        heartbeat(db, owner)
        _guard_changes(db, market, day, proposed)
        previous = {
            r["code"]: r
            for r in db.execute(
                "SELECT r.* FROM revisions r JOIN active a USING(market,day,code,rev) WHERE r.market=? AND r.day=?",
                (market, day),
            )
        }
        seen = {
            r["page"]: r["fetched"]
            for r in db.execute("SELECT page,fetched FROM pages WHERE batch=?", (batch,))
        }
        changes = []
        added = revised = removed = unchanged = 0
        finished = stamp()
        for code in sorted(set(proposed).union(previous)):
            before, after = previous.get(code), proposed.get(code)
            tombstone = after is None
            if before is not None and tombstone and before["removed"]:
                continue
            if before is None:
                added += 1
            elif tombstone:
                removed += 1
            elif not before["removed"] and all(
                before[k] == after[k] for k in ("shares", "name", "category")
            ):
                unchanged += 1
                continue
            else:
                revised += 1
            row = before if tombstone else after
            observed = finished if tombstone else seen[after["page"]]
            changes.append(
                (
                    market,
                    day,
                    code,
                    before["rev"] + 1 if before else 1,
                    row["name"],
                    row["shares"],
                    row["category"],
                    row["page"],
                    "{}" if tombstone else row["raw"],
                    before["first_seen"] if before else observed,
                    observed,
                    None,
                    batch,
                    int(tombstone),
                )
            )
        db.executemany("INSERT INTO revisions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", changes)
        db.executemany("INSERT OR REPLACE INTO active VALUES(?,?,?,?)", (r[:4] for r in changes))
        fingerprint = digest(
            json.dumps(
                sorted((c, v["shares"], v["name"], v["category"]) for c, v in proposed.items()),
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode()
        )
        db.execute(
            "UPDATE batches SET state='ok',finished=?,received=?,inserted=?,revised=?,removed=?,"
            "unchanged=?,fingerprint=? WHERE id=?",
            (finished, len(proposed), added, revised, removed, unchanged, fingerprint, batch),
        )


def _download(db, owner, batch, number, market, url, transport):
    body = transport(market, url)
    fetched = stamp()
    content_hash = digest(body)
    with db:
        heartbeat(db, owner)
        db.execute(
            "INSERT OR IGNORE INTO responses VALUES(?,?)", (content_hash, gzip.compress(body, mtime=0))
        )
        db.execute("INSERT INTO pages VALUES(?,?,?,?,?)", (batch, number, url, fetched, content_hash))
    return body


def fetch_day(db, owner, market: str, day: str, transport, *, cancellable=False, bulk=False) -> dict:
    """Only a complete and internally consistent report can change the active version."""
    with db:
        heartbeat(db, owner)
        batch = db.execute(
            "INSERT INTO batches(market,day,started) VALUES(?,?,?)", (market, day, stamp())
        ).lastrowid
    first = None
    proposed = {}
    try:
        number = 1
        while first is None or number <= first.pages:
            if cancellable and setting(db, "paused", False):
                raise Unavailable("任务已暂停，本交易日未入库，恢复后可继续补采。")
            url = page_url(market, day, number)
            body = _download(db, owner, batch, number, market, url, transport)
            page = decode(market, day, number, body)
            if first is None:
                first = page
            if (page.total, page.pages, page.size) != (first.total, first.pages, first.size):
                raise InvalidReport(f"第 {number} 页总数或分页发生变化。")
            for item in page.rows:
                if item["code"] in proposed:
                    raise InvalidReport(f"第 {number} 页出现重复代码 {item['code']}，拒绝整批。")
                proposed[item["code"]] = item
            with db:
                db.execute(
                    "UPDATE batches SET pages=?,expected=?,received=? WHERE id=?",
                    (number, first.total, len(proposed), batch),
                )
            if bulk and market == "SZ" and number == 1 and first.pages > 1:
                body = _download(db, owner, batch, 0, market, export_url(day), transport)
                proposed = sz_export(day, body, first)
                break
            number += 1
        _promote(db, owner, batch, market, day, proposed, first.total)
    except (InvalidReport, Unavailable) as exc:
        state = (
            "pending"
            if isinstance(exc, Pending)
            else "quarantine"
            if isinstance(exc, InvalidReport)
            else "error"
        )
        with db:
            db.execute(
                "UPDATE batches SET state=?,message=?,finished=? WHERE id=?",
                (state, str(exc), stamp(), batch),
            )
    report = dict(db.execute("SELECT * FROM batches WHERE id=?", (batch,)).fetchone())
    report["mode"] = "xlsx+json" if bulk and market == "SZ" and first and first.pages > 1 else "json"
    return report


def raw_page(batch: int, page: int = 1) -> bytes:
    """Retrieve the exact exchange response bytes locally, including quarantined pages."""
    with connection() as db:
        row = db.execute(
            "SELECT hash,payload FROM pages JOIN responses USING(hash) WHERE batch=? AND page=?",
            (batch, page),
        ).fetchone()
        if not row:
            raise ValueError("此批次没有保存该页。")
        body = gzip.decompress(row["payload"])
        if digest(body) != row["hash"]:
            raise InvalidReport("本地原始页校验值不符。")
        return body
