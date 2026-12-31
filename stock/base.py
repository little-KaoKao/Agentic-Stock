"""Shared paths, transactional research storage, and input checks."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import zlib
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MATERIAL = ROOT / "个人文件背景" / "链接资料"
CST = timezone(timedelta(hours=8))
SAMPLE = "SZ.ETF.159770.CASE"


def now():
    return datetime.now(CST).isoformat(timespec="seconds")


def today():
    return now()[:10]


def data_path():
    path = Path(os.getenv("STOCK_DATA_DIR") or ROOT / "data").resolve()
    if not path.is_relative_to(ROOT) or path == ROOT or path.is_relative_to(MATERIAL.parent):
        raise ValueError("本地数据目录应位于工作台内，且与个人原始资料分开。")
    path.mkdir(parents=True, exist_ok=True)
    return path


def dumps(obj, pretty=False):
    return json.dumps(
        obj,
        ensure_ascii=False,
        sort_keys=True,
        indent=2 if pretty else None,
        allow_nan=False,
        separators=None if pretty else (",", ":"),
    )


def digest(obj):
    contents = obj if isinstance(obj, bytes) else dumps(obj).encode()
    return hashlib.sha256(contents).hexdigest()


def pack(obj):
    return zlib.compress(dumps(obj).encode(), level=5)


def unpack(blob):
    return json.loads(zlib.decompress(blob))


def iso(s, field="日期"):
    try:
        if not isinstance(s, str) or date.fromisoformat(s).isoformat() != s:
            raise ValueError
        return s
    except ValueError:
        raise ValueError(f"{field}必须是有效的 YYYY-MM-DD 日期。") from None


def clean(value, field, limit=160, required=True):
    if not isinstance(value, str):
        raise ValueError(f"{field}应为文字。")  # noqa: TRY004 - public validation error
    value = value.strip()
    if (
        (required and not value)
        or len(value) > limit
        or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", value)
    ):
        raise ValueError(f"请检查{field}，长度上限 {limit} 字。")
    return value


@contextmanager
def db(write=False):
    conn = sqlite3.connect(data_path() / "research.sqlite3", timeout=12)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        if write:
            conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def initialize():
    with db() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS instruments(
           id TEXT PRIMARY KEY, code TEXT NOT NULL, market TEXT NOT NULL, kind TEXT NOT NULL,
           share TEXT NOT NULL, name TEXT NOT NULL, info TEXT NOT NULL, revision INTEGER);
        CREATE TABLE IF NOT EXISTS series(
           id INTEGER PRIMARY KEY, symbol TEXT NOT NULL REFERENCES instruments(id),
           hash TEXT NOT NULL, first TEXT NOT NULL, last TEXT NOT NULL, count INTEGER NOT NULL,
           created TEXT NOT NULL, info TEXT NOT NULL, bars BLOB NOT NULL, UNIQUE(symbol,hash));
        CREATE TABLE IF NOT EXISTS sync_log(
           id INTEGER PRIMARY KEY, symbol TEXT NOT NULL, stamp TEXT NOT NULL,
           success INTEGER NOT NULL, message TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS extras(
           key TEXT PRIMARY KEY, stamp TEXT NOT NULL, value BLOB NOT NULL);
        CREATE TABLE IF NOT EXISTS extra_versions(
           id INTEGER PRIMARY KEY, key TEXT NOT NULL, stamp TEXT NOT NULL, value BLOB NOT NULL,
           UNIQUE(key,value));
        INSERT OR IGNORE INTO extra_versions(key,stamp,value) SELECT key,stamp,value FROM extras;
        CREATE TABLE IF NOT EXISTS notes(
           id TEXT PRIMARY KEY, kind TEXT NOT NULL, symbol TEXT NOT NULL, stamp TEXT NOT NULL,
           day TEXT NOT NULL, due TEXT, label TEXT NOT NULL, payload BLOB NOT NULL,
           parent TEXT REFERENCES notes(id));
        CREATE INDEX IF NOT EXISTS notes_recent ON notes(stamp DESC);
        CREATE INDEX IF NOT EXISTS notes_parent ON notes(parent,kind);
        CREATE TABLE IF NOT EXISTS forecasts(
           decision TEXT PRIMARY KEY REFERENCES notes(id), observed TEXT NOT NULL,
           period TEXT NOT NULL CHECK(period IN ('day','week')),
           probability INTEGER NOT NULL CHECK(probability BETWEEN 10 AND 90 AND probability%10=0));
        CREATE TABLE IF NOT EXISTS exports(
           id TEXT PRIMARY KEY, kind TEXT NOT NULL, stamp TEXT NOT NULL, label TEXT NOT NULL,
           path TEXT NOT NULL, metadata TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS prefs(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """)


def preference(key, default=None):
    with db() as conn:
        row = conn.execute("SELECT value FROM prefs WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def set_pref(key, value):
    with db(True) as conn:
        conn.execute("INSERT OR REPLACE INTO prefs VALUES (?,?)", (key, dumps(value)))


def extra(key, version=None):
    if version == 0:
        return None
    with db() as conn:
        if version is None:
            x = conn.execute(
                """SELECT v.id,e.stamp,e.value FROM extras e
                JOIN extra_versions v ON e.key=v.key AND e.value=v.value WHERE e.key=?""",
                (key,),
            ).fetchone()
        else:
            x = conn.execute(
                "SELECT * FROM extra_versions WHERE key=? AND id=?", (key, version)
            ).fetchone()
            if x is None:
                raise ValueError("未找到估值或分红资料对应的版本。")
    return dict(stamp=x["stamp"], version=x["id"], **unpack(x["value"])) if x else None


def save_extra(key, value):
    with db(True) as conn:
        store_extra(conn, key, value)


def store_extra(conn, key, value):
    """Immutable auxiliary version, optionally committed with primary series."""
    stamp, blob = now(), pack(value)
    conn.execute(
        "INSERT OR IGNORE INTO extra_versions(key,stamp,value) VALUES(?,?,?)", (key, stamp, blob)
    )
    conn.execute("INSERT OR REPLACE INTO extras VALUES (?,?,?)", (key, stamp, blob))
