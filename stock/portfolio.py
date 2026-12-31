"""Offline transaction import. The read-only demonstration never opens a personal DB."""

from __future__ import annotations

import csv
import io
import json
import uuid
from hashlib import sha256

from .ledger.common import ROOT, D, day, number
from .ledger.holdings import FIELDS, HEADER, Holdings, csv_text, parse
from .ledger.storage import store, timestamp

FILENAME = "portfolio.sqlite3"
TEMPLATE = ROOT / "templates" / "portfolio.csv"
SAMPLE = ROOT / "templates" / "portfolio-sample.csv"
SCHEMA = """
CREATE TABLE IF NOT EXISTS imports (
  id TEXT PRIMARY KEY, created TEXT NOT NULL, count INTEGER NOT NULL,
  digest TEXT NOT NULL, undone TEXT
);
CREATE TABLE IF NOT EXISTS events (
  batch_id TEXT REFERENCES imports(id), ordinal INTEGER NOT NULL, payload TEXT NOT NULL,
  PRIMARY KEY(batch_id, ordinal)
);
"""


def _history(conn):
    if conn is None:
        return [], [], []
    journal = conn.execute(
        "SELECT id, created, count, undone FROM imports ORDER BY rowid DESC"
    ).fetchall()
    batches, revision = [], []
    for item in journal:
        revision.append((item["id"], item["undone"]))
        if not item["undone"]:
            batches.append(
                {
                    "id": item["id"],
                    "created": item["created"],
                    "count": item["count"],
                    "can_undo": not batches,
                }
            )
    rows = [
        json.loads(row["payload"])
        for row in conn.execute(
            "SELECT e.payload FROM events e JOIN imports i ON i.id=e.batch_id "
            "WHERE i.undone IS NULL ORDER BY i.rowid, e.ordinal"
        )
    ]
    return rows, batches, revision


def _review(text, prior, batches, revision, *, sample=False):
    incoming, errors = parse(text, sample=sample)
    count = len(incoming) + len(errors)
    seen = {row["id"]: {k: row[k] for k in FIELDS} for row in prior}
    added, duplicates = [], 0
    for line, row in incoming:
        existing = seen.get(row["id"])
        if existing is not None:
            if row != existing:
                errors.append({"line": line, "message": "相同流水号对应不同内容，请检查原始流水"})
            else:
                duplicates += 1
            continue
        seen[row["id"]] = row
        added.append((line, row))
    projected = None
    if not errors:
        state = Holdings()
        for row in prior:
            state.apply(row)
        for line, row in added:
            try:
                state.apply(row)
            except ValueError as exc:
                errors.append({"line": line, "message": str(exc)})
                break
        if not errors:
            projected = state.snapshot(sample=sample, batches=batches)
    stamp = json.dumps(["preview-1", revision, sample, text], ensure_ascii=False, separators=(",", ":"))
    digest = sha256(stamp.encode("utf-8")).hexdigest() if not errors else None
    output = {
        "ok": not errors,
        "digest": digest,
        "count": count,
        "added": len(added) if not errors else 0,
        "duplicates": duplicates,
        "errors": errors[:50],
        "rows": [{"line": n, **row} for n, row in added[:100]],
        "truncated": len(added) > 100,
        "projected": projected,
        "sample": sample,
        "read_only": sample,
    }
    return output, added


def _snapshot(rows, batches, *, sample=False, asof=None):
    ledger = Holdings()
    for row in rows:
        if not asof or row["date"] <= asof:
            ledger.apply(row)
    return ledger.snapshot(sample=sample, asof=asof, batches=[] if asof else batches)


def _personal(sample):
    if sample is not False:
        raise ValueError("虚拟样例只读，不能写入或撤销")


def status(*, sample=False, base=None, asof=None):
    if asof is not None:
        day(asof, "持仓截止日")
    if sample is True:
        incoming, errors = parse(csv_text(SAMPLE.read_bytes()), sample=True)
        if errors:
            raise ValueError("虚拟样例校验失败，请恢复原始样例文件")
        return _snapshot((row for _, row in incoming), [], sample=True, asof=asof)
    _personal(sample)
    with store(base, FILENAME, SCHEMA) as conn:
        rows, batches, _ = _history(conn)
        return _snapshot(rows, batches, asof=asof)


def preview(text, *, sample=False, base=None):
    if not isinstance(sample, bool):
        raise ValueError("sample 应为布尔值")  # noqa: TRY004 - public validation error
    text = csv_text(text)
    if sample:
        return _review(text, [], [], [], sample=True)[0]
    with store(base, FILENAME, SCHEMA) as conn:
        review, added = _review(text, *_history(conn))
        if any(row["id"].upper().startswith("MARK-") for _, row in added):
            raise ValueError("MARK- 为本地估值保留的流水号前缀，请改为普通个人流水号")
        return review


def _quote(code, stamp, today):
    """Resolve only exact local instrument identities. No source refresh is attempted."""
    from . import quotes

    try:
        meta, bars, revision = quotes.load(code)
    except ValueError:
        raise ValueError("本机没有匹配的完整标的身份") from None
    if meta["id"] != code or meta["currency"] != "CNY":
        raise ValueError("标的身份或币种不同")
    expected = {"ETF": "raw", "FUND": "nav"}.get(meta["kind"])
    if not expected or meta["adjustment"] != expected:
        raise ValueError("仅可使用不复权 ETF 收盘价或场外单位净值")
    bar = next((b for b in bars if b["date"] == stamp), None)
    if not bar:
        raise ValueError("所选日没有记录，未沿用其他日期的价格")
    known = bar.get("available_date")
    if known and day(known, "可知日") > stamp:
        raise ValueError("该日尚未披露，不能提前用于估值")
    if stamp == today and timestamp()[11:16] < "15:00":
        raise ValueError("上海时间当日尚未收盘")
    if expected == "raw" and bar.get("volume") == 0:
        raise ValueError("当日成交量为零，请手动核对估值")
    value = number(bar.get("close"), "本地价格", minimum=D("1e-8"), maximum=D("1000000"))
    if value != round(value, 8):
        raise ValueError("价格精度超过账本的八位小数限制")
    return {
        "code": code,
        "date": stamp,
        "price": format(value, "f"),
        "name": meta["name"],
        "basis": meta["basis"],
        "provider": meta["provider"],
        "revision": revision,
        "available_date": known,
        "distribution_event": bool(bar.get("distribution_event")),
    }


def _mark_review(stamp, rows, batches, revision):
    today = timestamp()[:10]
    day(stamp, "估值日期")
    if stamp > today:
        raise ValueError("不能使用未来日期估值")
    latest = _snapshot(rows, batches)
    if latest["asof"] and stamp < latest["asof"]:
        raise ValueError("只能在当前流水日或之后追加估值，过去账本请用历史截止日查看")
    positions = [p for p in latest["positions"] if not p["closed"]]
    if not positions:
        raise ValueError("没有在持产品，请先按确认单导入申购流水")
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(HEADER)
    sources, missing, existing = [], [], []
    for position in positions:
        code = position["code"]
        if position["price_date"] == stamp:
            existing.append(code)
            continue
        try:
            source = _quote(code, stamp, today)
        except ValueError as exc:
            missing.append({"code": code, "message": str(exc)})
            continue
        # Include the local revision so a source replacement between preview and
        # confirmation forces a new preview even if the account itself is unchanged.
        blob = json.dumps(source, sort_keys=True, ensure_ascii=False).encode()
        uid = "MARK-" + stamp.replace("-", "") + "-" + sha256(blob).hexdigest()[:20]
        writer.writerow([uid, stamp, "估值", code, position["name"], "", "", "", source["price"]])
        sources.append({**source, "id": uid})
    text = out.getvalue()
    if sources:
        review = _review(text, rows, batches, revision)[0]
    else:
        review = {
            "ok": False,
            "added": 0,
            "count": 0,
            "duplicates": 0,
            "digest": None,
            "errors": [],
            "rows": [],
            "truncated": False,
            "projected": None,
            "sample": False,
            "read_only": False,
        }
    return {
        **review,
        "asof": stamp,
        "text": text if sources else "",
        "sources": sources,
        "missing": missing,
        "existing": existing,
    }


def marks(*, asof=None, sample=False, base=None):
    """Build an exact-date valuation preview from matching local quotes, without posting."""
    _personal(sample)
    with store(base, FILENAME, SCHEMA) as conn:
        return _mark_review(asof if asof is not None else timestamp()[:10], *_history(conn))


def commit(text, digest, *, sample=False, base=None):
    """Revalidate under a write lock. A stale preview can never append new rows."""
    _personal(sample)
    text = csv_text(text)
    if not isinstance(digest, str) or len(digest) != 64:
        raise ValueError("请先预览本批 CSV")
    with store(base, FILENAME, SCHEMA, write=True) as conn:
        existing, batches, revision = _history(conn)
        review, added = _review(text, existing, batches, revision)
        if review["errors"]:
            first = review["errors"][0]
            raise ValueError(f"第 {first['line']} 行，{first['message']}")
        batch_id = None
        if added:
            if digest != review["digest"]:
                raise ValueError("预览后 CSV 或现有账本发生变化，请重新预览")
            generated = [r for _, r in added if r["id"].upper().startswith("MARK-")]
            if generated:
                synced = _mark_review(generated[0]["date"], existing, batches, revision)
                if not synced["ok"] or synced["text"] != text or synced["digest"] != digest:
                    raise ValueError("本地价格或数据版本发生变化，请重新预览估值")
                sources = {s["id"]: s for s in synced["sources"]}
                for _, row in added:
                    row["source"] = sources[row["id"]]
            batch_id = uuid.uuid4().hex
            conn.execute(
                "INSERT INTO imports(id,created,count,digest) VALUES(?,?,?,?)",
                (batch_id, timestamp(), len(added), digest),
            )
            conn.executemany(
                "INSERT INTO events(batch_id,ordinal,payload) VALUES(?,?,?)",
                ((batch_id, n, json.dumps(row, ensure_ascii=False, sort_keys=True)) for n, row in added),
            )
        rows, batches, _ = _history(conn)
        result = _snapshot(rows, batches)
        return {**result, "batch_id": batch_id, "added": len(added), "duplicates": review["duplicates"]}


def undo(batch_id, *, sample=False, base=None):
    """Deactivate only the most recent active import. Its original rows stay auditable."""
    _personal(sample)
    if not isinstance(batch_id, str) or not batch_id:
        raise ValueError("请指定需要撤销的批次")
    with store(base, FILENAME, SCHEMA, write=True) as conn:
        _, batches, _ = _history(conn)
        if not batches or batch_id != batches[0]["id"]:
            raise ValueError("仅能撤销最近一批有效导入，请先检查当前账本")
        conn.execute(
            "UPDATE imports SET undone=? WHERE id=? AND undone IS NULL", (timestamp(), batch_id)
        )
        rows, batches, _ = _history(conn)
        return {
            **_snapshot(rows, batches),
            "batch_id": batch_id,
            "added": 0,
            "duplicates": 0,
            "undone": True,
        }
