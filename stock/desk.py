"""Opt-in overview of the latest local records. Never mix this page into a blind chart."""

from __future__ import annotations

import sqlite3
import time

from . import base, dividend, etf, feeder, quotes
from .network import is_offline

DEFAULT_WATCH = ("SZ.ETF.159770", "SH.ETF.510300", "OF.FUND.460300.A")
UPDATABLE = frozenset({"csi", "tencent", "fund"})


def watching():
    return base.preference("watch", list(DEFAULT_WATCH))


def _statuses():
    with base.db() as db:
        latest = db.execute("""
            SELECT s.symbol,s.stamp,s.success,s.message,summary.passed
            FROM (SELECT symbol,MAX(id) AS id,MAX(CASE WHEN success=1 THEN stamp END) AS passed
                  FROM sync_log GROUP BY symbol) AS summary JOIN sync_log s USING(id)
        """).fetchall()
    return {
        x["symbol"]: {
            "time": x["stamp"],
            "ok": bool(x["success"]),
            "message": x["message"],
            "last_success": x["passed"],
        }
        for x in latest
    }


def _watch_rows(cutoff, due, checks):
    instruments = {m["id"]: m for m in quotes.symbols()}
    out = []
    for uid in dict.fromkeys(watching()):
        if uid not in instruments:
            continue
        m = instruments[uid]
        _, rows, rev = quotes.load(uid, m["revision"])
        tail = [r for r in rows if max(r["date"], r.get("available_date") or r["date"]) <= cutoff][-20:]
        end = tail[-1]["date"] if tail else None
        last = tail[-1]["close"] if tail else None
        initial = tail[0]["close"] if tail else None
        prev = tail[-2]["close"] if len(tail) > 1 else None
        cross_event = any(r.get("distribution_event") for r in tail[1:])
        online = m["source"] in UPDATABLE
        out.append(
            {
                "id": uid,
                "name": m["name"],
                "code": m["code"],
                "provider": m["provider"],
                "basis": m["basis"],
                "unit": m["unit"],
                "revision": rev,
                "last": end,
                "close": last,
                "change_pct": (last / prev - 1) * 100
                if prev and not tail[-1].get("distribution_event")
                else None,
                "span_pct": (last / initial - 1) * 100 if len(tail) > 1 and not cross_event else None,
                "series": [{"date": r["date"], "value": r["close"]} for r in tail],
                "distribution": cross_event,
                "updatable": online,
                "behind": bool(online and due and (not end or end < due)),
                "check": checks.get(uid),
            }
        )
    return out


def _connections(watch, daily):
    """Link exact public IDs to dated product evidence. Never infer holdings or sum peers twice."""
    rows = {}
    unknown = []
    if not daily.get("ok"):
        return {"products": [], "unknown": [], "note": "请先补齐最近共同可比日。"}
    prices = {f"{p['market']}.ETF.{p['code']}": p for p in daily["products"]}
    groups = {p["index_code"]: p for p in daily["indices"]}
    for item in watch:
        uid = item["id"]
        product = None
        if uid == dividend.NAV:
            product = dividend.CONTRACT
        elif uid in feeder.CLASSES.values():
            product = feeder.PRODUCT
        if product:
            published = product.get("date") or product["document"]
            if not published or published > daily["end"]:
                unknown.append({"id": uid, "reason": "该日还没有已核实的联接文件。"})
                continue
            target = product["target"]
        else:
            target = uid
        row = prices.get(target)
        if not row or row.get("current") is None:
            unknown.append({"id": uid, "reason": "没有匹配到当日同一场内产品或已核实的联接关系。"})
            continue
        if product and product["index"].split(".")[-1] != row["index_code"]:
            unknown.append({"id": uid, "reason": "当日指数与联接资料未能相互印证，需核对新文件。"})
            continue
        if target not in rows:
            pool = groups.get(row["index_code"])
            peer_delta = None
            if row["comparable"] and row["delta"] is not None and pool and pool["count"] > 1:
                peer_delta = (round(pool["delta"] * 10000) - round(row["delta"] * 10000)) / 10000
            rows[target] = {
                "target": target,
                "related": [],
                **{
                    k: row[k]
                    for k in (
                        "market",
                        "code",
                        "name",
                        "delta",
                        "pct",
                        "status",
                        "comparable",
                        "index_code",
                        "index",
                        "industry",
                        "effective",
                        "mapping_source",
                    )
                },
                "group": {k: pool[k] for k in ("count", "delta", "pct", "name")} if pool else None,
                "other_delta": peer_delta,
            }
        link = {"id": uid, "code": item["code"], "name": item["name"], "direct": not product}
        if product:
            link.update(document=published, url=product["url"], etf_url=product["etf_url"])
        rows[target]["related"].append(link)
    return {
        "products": list(rows.values()),
        "unknown": unknown,
        "note": "仅按关注关系核对，同一目标 ETF 只列一次。同指数合计仅含可比产品。场外联接本身的申赎、个人持仓和资金来源均不能据此推断。",
    }


def snapshot():
    cutoff = base.today()
    from datetime import datetime

    from .etf.calendar import due_session

    try:
        due = due_session(datetime.fromisoformat(base.now()))
    except ValueError:
        due = None
    checks = _statuses()
    watch = _watch_rows(cutoff, due, checks)
    values = []
    for code, (_, name, _) in dividend.PAIRS.items():
        v = base.extra("valuation:" + code)
        rows = (
            [x for x in v["rows"] if max(x["date"], x.get("available_date") or x["date"]) <= cutoff]
            if v
            else []
        )
        values.append(
            {
                "code": code,
                "name": name,
                "check": checks.get("PE." + code),
                "version": v["version"] if v else None,
                "latest": rows[-1] if rows else None,
                "count": len(rows),
            }
        )
    divs = base.extra("distribution:" + dividend.NAV)
    history = (
        [r for r in divs["rows"] if max(r["record"], r["date"], r["paid"]) <= cutoff] if divs else []
    )
    latest = max(history, key=lambda item: item["date"], default=None)
    try:
        d = etf.analyze()
        detail = {
            "start": d["start"],
            "end": d["end"],
            "total": d["total"],
            "markets": d["markets"],
            "warnings": d["warnings"],
            "ok": d["ok"],
            "unit": d["unit"],
            "connections": _connections(watch, d),
        }
    except (ValueError, RuntimeError, OSError, sqlite3.Error) as error:
        detail = {
            "ok": False,
            "warnings": [str(error)[:200] if isinstance(error, ValueError) else "份额暂不可用。"],
        }
    return {
        "today": cutoff,
        "session": due,
        "watch": watch,
        "behind": sum(x["behind"] for x in watch),
        "valuations": values,
        "shares": detail,
        "distribution": {
            "code": "460300",
            "check": checks.get("dividend.460300"),
            "count": len(history),
            "latest": latest,
        },
        "note": "行情以本机已可见样本为准。最近交易日仅作日期核对，部分品种净值可能稍晚披露。区间价格变化没有另行加回分红，不能作为个人收益。",
    }


def refresh_watch(stale_only=False, plan=False):
    if type(stale_only) is not bool or type(plan) is not bool:
        raise ValueError("更新选项只能为布尔值。")
    previous = snapshot()
    requested = [x for x in previous["watch"] if x["updatable"] and (not stale_only or x["behind"])]
    result = {
        "session": previous["session"],
        "requested": [x["id"] for x in requested],
        "plan": plan,
        "skipped": [x["id"] for x in previous["watch"] if x not in requested],
        "results": [],
    }
    if plan:
        return result
    if requested and is_offline():
        raise ValueError("当前处于离线模式，未发起关注更新。可通过 --plan 核对预计更新范围。")
    for i, item in enumerate(requested):
        if i:
            time.sleep(0.35)
        record = {
            "id": item["id"],
            "previous": item["last"],
            "last": item["last"],
            "revision": item["revision"],
        }
        try:
            updated = quotes.refresh(item["id"])
            record.update(
                success=True, **{k: updated[k] for k in ("added", "revised", "last", "revision")}
            )
        except ValueError as e:
            record.update(success=False, message=str(e)[:240])
        result["results"].append(record)
    result["all_ok"] = all(x["success"] for x in result["results"])
    return result
