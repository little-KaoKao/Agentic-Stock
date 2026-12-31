"""Small local stores. Data roots are configured by Python callers, never by CSV content."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from .common import account_dir

SHANGHAI = timezone(timedelta(hours=8))


def timestamp():
    return datetime.now(SHANGHAI).isoformat(timespec="seconds")


@contextmanager
def store(base, filename, schema, *, write=False):
    path = account_dir(base) / filename
    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
    elif not path.is_file():
        yield None
        return
    url = path.resolve().as_uri() + ("?mode=rwc" if write else "?mode=ro")
    conn = sqlite3.connect(url, timeout=10, uri=True, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.execute("PRAGMA temp_store=MEMORY")
        if write:
            conn.executescript(schema)
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()
