"""Read-only adapters to the workbench's analysis functions. No initialization or updates."""

import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from stock import base, quotes, research
from stock.__main__ import brief_summary
from stock.etf import analysis

# Full identities keep the 159770 exercise separate from raw market prices, even if
# someone imports another instrument with the same six digits via CSV.
SOURCES = {
    "sample": (base.SAMPLE,),
    "tencent": (
        "SZ.ETF.159770",
        "SH.ETF.510300",
        "SZ.ETF.159758",
        "SH.ETF.561630",
        "SH.ETF.515180",
        "SH.ETF.510880",
        "SZ.ETF.159915",
        "SH.ETF.510500",
        "SH.ETF.588000",
    ),
    "fund": ("OF.FUND.460300.A", "OF.FUND.016440.A", "OF.FUND.016441.C"),
    "csi": (
        "CSI.INDEX.000300",
        "CSI.TRI.H00300",
        "CSI.INDEX.000922",
        "CSI.TRI.H00922",
        "CSI.INDEX.931468",
        "CSI.TRI.921468",
        "CSI.INDEX.932315",
        "CSI.TRI.932315CNY010",
    ),
}
SYMBOLS = {uid: source for source, symbols in SOURCES.items() for uid in symbols}
DATA = Path(__file__).resolve().parents[2] / "data"
PRICES = DATA / "research.sqlite3"
SHARES = DATA / "etf" / "shares.sqlite3"
TABLES = {
    PRICES: {"instruments", "series"},
    SHARES: {
        "batches",
        "catalogues",
        "current_data",
        "active",
        "revisions",
        "nav_batches",
        "sz_nav",
        "sh_fund_nav",
        "supplement_revisions",
        "securities",
    },
}
PUBLIC_INFO = (
    "id",
    "market",
    "kind",
    "code",
    "share",
    "name",
    "source",
    "provider",
    "adjustment",
    "basis",
    "currency",
    "unit",
    "volume_unit",
    "disclosure",
    "data_version",
)


def pick(data, keys):
    return {key: data[key] for key in keys if key in data}


def _stable(path):
    # A read-only SQLite connection can still create WAL sidecars. An immutable
    # connection cannot, but must never ignore uncheckpointed or changing pages.
    if path.resolve(strict=True) != path:
        raise OSError
    for suffix in ("-wal", "-journal"):
        sibling = path.with_name(path.name + suffix)
        if sibling.exists() and sibling.stat().st_size:
            raise OSError
    state = path.stat()
    return state.st_ino, state.st_size, state.st_mtime_ns


@contextmanager
def read_only(path):
    tables = TABLES[path]

    def authorize(action, table, column, _db, _source):
        if action == sqlite3.SQLITE_READ and table in tables:
            if (table, column) in {("batches", "message"), ("revisions", "raw")}:
                return sqlite3.SQLITE_IGNORE
            return sqlite3.SQLITE_OK
        if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_TRANSACTION):
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_FUNCTION and column in {"coalesce", "max", "count", "min"}:
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    stamp = _stable(path)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA temp_store=MEMORY")
        db.set_authorizer(authorize)
        yield db
    if stamp != _stable(path):
        raise OSError


def install_readers():
    """Only in this adapter's separate process. Do not run CLI prepare() or stock's writable DB setup."""

    def exact_symbol(uid):
        # Do not search names or other instruments if a whitelisted snapshot is absent.
        if uid not in SYMBOLS:
            raise ValueError
        return uid

    quotes.resolve = exact_symbol
    quotes.db = lambda: read_only(PRICES)
    analysis.connection = lambda: read_only(SHARES)


def _public(meta, uid):
    if uid not in SYMBOLS or meta.get("id") != uid or meta.get("source") != SYMBOLS[uid]:
        raise ValueError
    return pick(meta, PUBLIC_INFO)


def symbols():
    # quotes.symbols() would also read user imports and refresh logs.
    result = []
    with read_only(PRICES) as db:
        for uid in SYMBOLS:
            row = db.execute(
                "SELECT s.info FROM instruments i JOIN series s ON i.revision=s.id AND i.id=s.symbol "
                "WHERE i.id=?",
                (uid,),
            ).fetchone()
            if row:
                result.append(_public(json.loads(row[0]), uid))
    return {"symbols": result, "note": "只列本地白名单。图表请提供明确的截至日，样本与市场日线分开。"}


def _project(kind, result, uid):
    data = brief_summary(kind, result)
    data["instrument"] = _public(result["instrument"], uid)
    return data


def chart(symbol, with_svg, **params):
    result = research.chart(symbol=symbol, **params)
    out = _project("chart", result, symbol)
    out["last_bar"] = result["bars"][-1]
    out["indicator_notes"] = out.pop("lessons")  # Rule-based explanations, no private course material.
    return out, research.render(result) if with_svg else None


def strategy(symbol, **params):
    result = research.experiment(symbol=symbol, **params)
    out = _project("strategy", result, symbol)
    out.update(
        pick(
            result, ("requested_start", "requested_end", "last_available", "days", "rules", "worst_gap")
        )
    )
    return out


def shares(code, limit, **params):
    result = analysis.analyze(**params)
    brief = brief_summary("etf", result)
    data = pick(
        result,
        (
            "ok",
            "requested_end",
            "latest",
            "start",
            "end",
            "days",
            "scope",
            "market",
            "unit",
            "total",
            "driver_note",
            "exceptions",
            "missing",
            "warnings",
            "sources",
            "version",
            "rules",
            "disclaimer",
            "mapping_day",
            "retrospective",
            "as_of_note",
            "reconstructed",
        ),
    )
    data["markets"] = {}
    for market, coverage in result["markets"].items():
        data["markets"][market] = pick(
            coverage,
            (
                "latest",
                "date",
                "received",
                "expected",
                "coverage",
                "scope_known",
                "scope_note",
                "comparable",
                "selected",
                "selected_comparable",
                "pending",
                "unclassified",
                "unknown_index",
                "start_available",
                "end_available",
                "batch",
                "pages",
                "fetched",
                "fingerprint",
            ),
        )
    data["warnings"] = [msg.replace("未通过。None ", "未通过。") for msg in data["warnings"]]
    data["leaders"] = brief["leaders"][:limit]
    data["decliners"] = brief["decliners"][:limit]
    data["unpaired_count"] = len(brief["unpaired"])
    data["unpaired_examples"] = brief["unpaired"][:10]
    if code:
        data["requested_code"] = code
        data["products"] = [
            pick(
                item,
                (
                    "market",
                    "code",
                    "name",
                    "index",
                    "index_code",
                    "industry",
                    "status",
                    "comparable",
                    "previous",
                    "current",
                    "delta",
                    "pct",
                    "version",
                    "batch",
                    "page",
                    "effective",
                ),
            )
            for item in result["products"]
            if item["code"] == code
        ]
        if not data["products"]:
            data["warnings"].append("所选日期与范围内没有该代码的记录，不能将其变化记作零。")
    return data
