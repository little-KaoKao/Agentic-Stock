"""Local acceptance evidence. --live enables official exchange requests and optional daily NAV."""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import os
import re
import sys
import uuid
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from .analysis import analyze, detail, trend
from .nav import parse as parse_nav
from .service import check, pause, refresh, status
from .sources import Transport, decode, digest, export_url, stamp
from .store import connection, database, raw_page
from .workbooks import sz_export

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "evidence" / "etf"
TARGET = "2026-12-25"
BASE = "2026-12-24"
EXPECTED = {
    "510300": (6780288.77, 6814668.77, 34380.0, 0.5071),
    "159770": (583908.77, 587508.77, 3600.0, 0.6165),
}


def _assert(condition, msg):
    if not condition:
        raise RuntimeError(msg)


def _write(filename, result):
    EVIDENCE.mkdir(exist_ok=True, parents=True)
    (EVIDENCE / filename).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")


def _reparse(batch, payloads):
    """Verify a committed snapshot from the preserved responses, including every JSON page."""
    m, day = batch["market"], batch["day"]
    first = decode(m, day, 1, payloads[1])
    if 0 in payloads:
        _assert(m == "SZ" and set(payloads) == {0, 1}, "历史导出表缺少 JSON 交叉校验。")
        rows = sz_export(day, payloads[0], first)
    else:
        _assert(set(payloads) == set(range(1, first.pages + 1)), "缺失已提交原始页面。")
        rows = {}
        for no, body in payloads.items():
            page = decode(m, day, no, body)
            _assert(
                (page.total, page.pages, page.size) == (first.total, first.pages, first.size),
                "分页变化。",
            )
            for r in page.rows:
                _assert(r["code"] not in rows, "重复代码。")
                rows[r["code"]] = r
    _assert(len(rows) == first.total == batch["received"] == batch["expected"], "已提交数量不符。")
    return {code: (r["name"], r["shares"], r["category"]) for code, r in rows.items()}


def _manifest():
    result = []
    checked = 0
    active_checked = 0
    with connection() as db:
        db.execute("BEGIN")
        _assert(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "数据库完整性失败。")
        _assert(not db.execute("PRAGMA foreign_key_check").fetchall(), "外键检查失败。")
        active_batches = {
            r[0] for r in db.execute("SELECT max(id) FROM batches WHERE state='ok' GROUP BY market,day")
        }
        for batch in db.execute("SELECT * FROM batches ORDER BY id"):
            pages = []
            payloads = {}
            for page in db.execute(
                "SELECT p.page,p.url,p.fetched,p.hash,r.payload FROM pages p "
                "JOIN responses r USING(hash) WHERE batch=? ORDER BY page",
                (batch["id"],),
            ):
                body = gzip.decompress(page["payload"])
                _assert(digest(body) == page["hash"], "原始响应校验值不符。")
                payloads[page["page"]] = body
                pages.append(
                    {
                        "page": page["page"],
                        "sha256": page["hash"],
                        "url": page["url"],
                        "fetched": page["fetched"],
                        "bytes": len(body),
                    }
                )
            mode = "xlsx+json" if 0 in payloads else "json"
            if batch["state"] == "ok":
                real = _reparse(batch, payloads)
                checked += len(real)
                if batch["id"] in active_batches:
                    local = {
                        code: (name, shares, category)
                        for code, name, shares, category in db.execute(
                            "SELECT code,name,shares,category FROM current_data WHERE market=? AND day=?",
                            (batch["market"], batch["day"]),
                        )
                    }
                    _assert(real == local, f"原始响应与活跃记录不符，批次 {batch['id']}。")
                    active_checked += len(real)
            result.append({**dict(batch), "responses": pages, "mode": mode})
        count = db.execute("SELECT count(*) FROM current_data").fetchone()[0]
        revisions = db.execute("SELECT count(*) FROM revisions").fetchone()[0]
        unique = db.execute(
            "SELECT count(*) FROM (SELECT DISTINCT market,day,code FROM current_data)"
        ).fetchone()[0]
        _assert(count == unique == active_checked, "存在重复或未核实的日记录。")
        refs = [
            dict(r)
            for r in db.execute("SELECT market,day,fetched,source,url,hash,expected FROM catalogues")
        ]
        navs = []
        nav_pages = {}
        for r in db.execute(
            "SELECT n.day,n.fetched,n.source,n.hash,n.received,n.entries,p.payload "
            "FROM nav_batches n LEFT JOIN responses p USING(hash) ORDER BY n.id"
        ):
            info = {k: r[k] for k in ("day", "fetched", "source", "hash", "received")}
            info["raw_available"] = r["payload"] is not None
            if r["payload"] is not None:
                if r["hash"] not in nav_pages:
                    nav_pages[r["hash"]] = parse_nav(gzip.decompress(r["payload"]))
                dates, values = nav_pages[r["hash"]]
                pos = dates.index(r["day"]) + 2
                entries = json.loads(r["entries"])
                _assert(len(entries) == r["received"], "净值明细数量不符。")
                for code, entry in entries.items():
                    actual = values[code]
                    _assert(entry == [actual[0], actual[1], actual[pos]], "净值明细与原始网页不符。")
                info["verified"] = len(entries)
            navs.append(info)
        for r in db.execute("SELECT hash,payload FROM responses"):
            _assert(digest(gzip.decompress(r["payload"])) == r["hash"], "资料原件校验失败。")
        return {
            "generated": stamp(),
            "active": count,
            "reparsed_including_repeats": checked,
            "verified_active": active_checked,
            "catalogues": refs,
            "nav": navs,
            "unique": unique,
            "revisions": revisions,
            "integrity": "ok",
            "batches": result,
        }


def _write_counts(manifest):
    # All columns have controlled values. No untrusted HTML, report text, names or formula cells.
    with (EVIDENCE / "每日采集核对.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        rows = csv.writer(handle)
        rows.writerow(
            (
                "所属日",
                "市场",
                "批次",
                "状态",
                "报表总数",
                "实得",
                "JSON页数",
                "模式",
                "新增",
                "修订",
                "移除",
                "未变",
                "开始时间",
                "完成时间",
                "归一化明细SHA256",
            )
        )
        for batch in sorted(manifest["batches"], key=lambda r: (r["day"], r["market"], r["id"])):
            rows.writerow(
                batch[k]
                for k in (
                    "day",
                    "market",
                    "id",
                    "state",
                    "expected",
                    "received",
                    "pages",
                    "mode",
                    "inserted",
                    "revised",
                    "removed",
                    "unchanged",
                    "started",
                    "finished",
                    "fingerprint",
                )
            )


def _intersection():
    """Independent SQL over exchange units. Does not rely on research grouping or report calculations."""
    with connection() as db:
        r = db.execute(
            "SELECT count(*) n, SUM(a.shares) prev, SUM(b.shares) curr,"
            " SUM(b.shares - a.shares) delta, SUM(b.shares>a.shares) up,"
            " SUM(b.shares<a.shares) down, SUM(b.shares=a.shares) unchanged"
            " FROM current_data a JOIN current_data b USING(market,code)"
            " WHERE a.day=? AND b.day=?",
            (BASE, TARGET),
        ).fetchone()
        return {
            "unit": "份",
            "scope": "两端均存在的交易所代码交集，独立 SQL 求和，未剔除折算和换组。",
            **dict(r),
        }


def proof():
    view = analyze(end=TARGET)
    _assert(view["ok"] and view["start"] == BASE and view["end"] == TARGET, "B1 没有取得指定的两日。")
    samples = {}
    for code, expected in EXPECTED.items():
        row = next(p for p in view["products"] if p["code"] == code)
        actual = row["previous"], row["current"], row["delta"], round(row["pct"], 4)
        hist = detail(code, end=TARGET, start=BASE)["history"]
        _assert(len(hist) == 2 and hist[-1]["delta"] == row["delta"], "明细与分析不一致。")
        samples[code] = {
            "actual": actual,
            "blueprint": expected,
            "matches": actual == expected,
            "product": row,
            "history": hist,
        }
    raw = _intersection()
    total = view["total"]
    raw["matches_comparable"] = (
        raw["n"] == total["count"]
        and raw["delta"] == round(total["delta"] * 10000)
        and all(raw[k] == total[k] for k in ("up", "down", "unchanged"))
    )
    return {
        "generated": stamp(),
        "sql_cross_check": raw,
        "end": TARGET,
        "start": BASE,
        "unit": "万份",
        "pct_unit": "%",
        "status": "pass" if all(s["matches"] for s in samples.values()) else "review_revision",
        "sources": view["sources"],
        "catalog": view["catalog"],
        "coverage": view["markets"],
        "total": view["total"],
        "industries": view["industries"][:3],
        "estimate": view["estimate"],
        "warnings": view["warnings"],
        "samples": samples,
        "independent": True,
        "sources_used": ["上交所基金规模", "深交所 ETF 规模"],
        "supplemental_sources": [m["source"] for m in view["catalog"].values()]
        + ([view["estimate"]["source"]] if view["estimate"].get("available") else []),
        "weekly_inputs": [],
    }


def compare_export(transport):
    """Check *every* SZSE product against two official representations of the same session."""
    with connection() as db:
        batch = db.execute(
            "SELECT id FROM batches WHERE market='SZ' AND day=? AND state='ok'"
            " AND pages>1 ORDER BY id DESC LIMIT 1",
            (TARGET,),
        ).fetchone()
        _assert(batch is not None, "没有已分页验证的深市批次。")
        first = decode("SZ", TARGET, 1, raw_page(batch[0], 1))
        actual = {}
        for number in range(1, first.pages + 1):
            for row in decode("SZ", TARGET, number, raw_page(batch[0], number)).rows:
                actual[row["code"]] = row["shares"]
    url = export_url(TARGET)
    data = transport("SZ", url)
    xlsx = sz_export(TARGET, data, first)
    _assert(set(actual) == set(xlsx), "Excel 与 JSON 产品集合不一致。")
    _assert(all(v["shares"] == actual[k] for k, v in xlsx.items()), "Excel 与 JSON 单位换算不符。")
    original = {k: int(Decimal(json.loads(v["raw"])["基金规模(份)"])) for k, v in xlsx.items()}
    diffs = {k: v - actual[k] for k, v in original.items()}
    rounded_errors = sum(
        Decimal(v).quantize(Decimal("1E2"), rounding=ROUND_HALF_UP) != actual[k]
        for k, v in original.items()
    )
    EVIDENCE.mkdir(exist_ok=True, parents=True)
    (EVIDENCE / "2026-12-25-深市对照原表.xlsx").write_bytes(data)
    return {
        "day": TARGET,
        "fetched": stamp(),
        "url": url,
        "sha256": digest(data),
        "json_batch": batch[0],
        "json_pages": first.pages,
        "verified": len(xlsx),
        "truncation_mismatches": 0,
        "round_half_up_mismatches": rounded_errors,
        "remainder_shares": [min(diffs.values()), max(diffs.values())],
        "sample": {
            "code": "159770",
            "xlsx_shares": original["159770"],
            "json_wan": actual["159770"] / 10000,
        },
        "method": "Excel 原数为份，按百份向下截断后与 JSON 网页的万份口径逐只核实。",
    }


def cold_live():
    slot = ROOT / ".cache" / "etf" / ("accept-" + uuid.uuid4().hex[:12])
    os.environ["STOCK_DATA_DIR"] = str(slot)
    _assert(not database().exists(), "验证目录非空。")
    result = {
        "generated": stamp(),
        "database": database().relative_to(ROOT).as_posix(),
        "before": _manifest(),
        "events": [],
    }

    def run_step(label, **kw):
        run = refresh(**kw)
        result["events"].append({"label": label, **run})
        (slot / "progress.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8"
        )
        print(label, run["state"], run["message"], flush=True)
        _assert(run["ok"], f"{label} 失败，请检查最新证据。")

    run_step("补首日", start="2026-12-23", end="2026-12-23")
    run_step("跳过中间交易日", start=TARGET, end=TARGET, force=True)
    gap = analyze(end=TARGET)
    result["gap"] = {
        "ok": gap["ok"],
        "start": gap["start"],
        "end": gap["end"],
        "missing": gap["missing"],
        "warnings": gap["warnings"],
        "total": gap["total"],
    }
    _assert(not gap["ok"] and gap["total"]["delta"] is None, "缺前日仍展示单日变化。")
    run_step("查缺补中间日", start="2026-12-23", end=TARGET)
    _assert(result["events"][-1]["requested"] == 2, "没有精确补采缺失日。")
    run_step("完整区间幂等", start="2026-12-23", end=TARGET)
    _assert(result["events"][-1]["requested"] == 0, "完整区间仍重复获取。")
    before = _manifest()
    run_step("再次实取同日", start=TARGET, end=TARGET, force=True)
    after = _manifest()
    result["dedup"] = {
        "before": before["active"],
        "after": after["active"],
        "versions_before": before["revisions"],
        "versions_after": after["revisions"],
    }
    _assert(before["active"] == after["active"], "再次实取后活跃行数不符。")
    result["export"] = compare_export(Transport())
    result["samples"] = proof()
    result["after"] = after
    first_auto = check(startup=True)
    _assert(first_auto["ok"], "启动查缺未完成。")
    pause(True)
    paused = check(startup=True)
    _assert(paused["state"] == "paused", "暂停后仍触发。")
    pause(False)
    resumed = check(startup=True)
    _assert(resumed["ok"], "恢复检查失败。")
    result["automatic"] = {
        "startup": first_auto,
        "paused": paused,
        "resumed": resumed,
        "after": status(),
        "note": "真实上海时钟的启动查缺，跨日和迟发另由离线测试覆盖。",
    }
    print(
        "自动启动查缺",
        first_auto["completed"],
        "暂停与恢复",
        paused["state"],
        resumed["state"],
        flush=True,
    )
    os.environ["STOCK_OFFLINE"] = "1"
    result["offline"] = {
        "attempt": refresh(start=TARGET, end=TARGET, force=True),
        "read": proof()["status"],
        "still_latest": status()["latest"],
    }
    _assert(result["offline"]["attempt"]["state"] == "offline", "离线保护失效。")
    result["status"] = "pass" if result["samples"]["status"] == "pass" else "review_revision"
    result["finished"] = stamp()
    _write("live-recovery.json", result)
    print(result["status"], result["dedup"], flush=True)


def verify_trends():
    """Each group series is checked against twenty independently recomputed daily reports."""
    os.environ["STOCK_OFFLINE"] = "1"
    target = TARGET
    queries = {
        "全部": {},
        "A股": {"scope": "a"},
        "宽基": {"industry": "宽基"},
        "机器人与智能制造": {"industry": "机器人与智能制造"},
        "000300": {"index_code": "000300"},
        "H30590": {"index_code": "H30590"},
    }
    views = {name: trend(end=target, days=20, **args) for name, args in queries.items()}
    fields = ("count", "previous", "current", "delta", "pct")
    mismatches = []
    rows = []
    dates = views["全部"]["dates"]
    _assert(len(dates) == 20, "核对用的 20 日趋势不完整。")
    for i, day in enumerate(dates):
        overall = analyze(end=day, mapping_day=target)
        domestic = analyze(end=day, mapping_day=target, scope="a")
        _assert(
            overall["ok"] and domestic["ok"] and overall["end"] == domestic["end"] == day,
            "缺少相同截止日的日报。",
        )
        daily = {
            "全部": overall["total"],
            "A股": domestic["total"],
            **{v["name"]: v for v in overall["industries"]},
            **{v["index_code"]: v for v in overall["indices"]},
        }
        for name, view in views.items():
            point = view["series"][i]
            _assert(
                name in daily and point["date"] == day and point["available"] and point["count"],
                f"{day} {name} 没有可比样本。",
            )
            rows.append({"day": day, "group": name, **{k: point[k] for k in fields}})
            for k in fields:
                if point[k] != daily[name][k]:
                    mismatches.append(
                        {
                            "day": day,
                            "group": name,
                            "field": k,
                            "trend": point[k],
                            "daily": daily[name][k],
                        }
                    )
    result = {
        "generated": stamp(),
        "mapping_day": target,
        "unit": "万份",
        "pct_unit": "%",
        "note": "以相同期末名录做事后重建，仅核对程序计算一致性，不代表原日已拥有完整分类。",
        "queries": queries,
        "days": len(dates),
        "fields": fields,
        "checked": len(rows) * len(fields),
        "mismatches": mismatches,
        "status": "review" if mismatches else "pass",
        "items": rows,
    }
    _write("trend-check.json", result)
    print(result["status"], "trend fields", result["checked"], "mismatches", len(mismatches))
    _assert(not mismatches, "趋势和单日计算存在差异。")


def offline_restart():
    """Rerun separately after --live. Reject outbound socket and resolver calls as well as updates."""
    path = EVIDENCE / "live-recovery.json"
    record = json.loads(path.read_text(encoding="utf8"))
    rel = record["database"]
    _assert(
        re.fullmatch(r"\.cache/etf/accept-[0-9a-f]{12}/etf/shares\.sqlite3", rel), "无效的验收目录。"
    )
    target = (ROOT / rel).resolve(strict=True)
    _assert(target.is_relative_to((ROOT / ".cache" / "etf").resolve()), "数据库应保存在项目的验收目录。")
    os.environ["STOCK_DATA_DIR"] = str(target.parent.parent)
    os.environ["STOCK_OFFLINE"] = "1"
    attempts = []

    def audit(event, _args):
        if event.startswith("socket.") and event not in {"socket.__new__"}:
            attempts.append(event)
            raise RuntimeError("断网重启测试检测到网络操作。")

    sys.addaudithook(audit)
    _assert(database().resolve() == target, "重启没有指向隔离库。")
    previous = record["automatic"]["after"]
    current = status()
    _assert(current["offline"] and not current["paused"], "离线或暂停状态不符。")
    _assert(current["dates"] == previous["dates"], "重启后交易日列表变化。")
    attempt = refresh(start=TARGET, end=TARGET, force=True)
    _assert(attempt["state"] == "offline", "离线模式仍执行刷新。")
    result = proof()
    for code, old in record["samples"]["samples"].items():
        _assert(result["samples"][code]["actual"] == tuple(old["actual"]), "重启后产品数值不一致。")
    series = trend(end=TARGET, days=2)
    _assert(series["series"][-1]["delta"] == result["total"]["delta"], "趋势与日报不一致。")
    manifest = _manifest()
    _assert(not attempts, "重启测试触发网络。")
    _write(
        "offline-restart.json",
        {
            "generated": stamp(),
            "database": rel,
            "prior_finished": record["finished"],
            "offline": True,
            "socket_events": attempts,
            "forced_refresh": attempt,
            "persisted_dates": current["dates"],
            "paused": current["paused"],
            "latest": current["latest"],
            "active": manifest["active"],
            "verified": manifest["verified_active"],
            "integrity": manifest["integrity"],
            "sql_cross_check": result["sql_cross_check"],
            "samples": {k: v["actual"] for k, v in result["samples"].items()},
            "trend": series,
            "status": result["status"],
        },
    )
    print(result["status"], "offline", manifest["verified_active"], "socket events", len(attempts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="复核本地交易所快照，联网须显式指定 --live。")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--live", action="store_true", help="使用隔离空库重取两市验收区间，会产生外部请求。"
    )
    mode.add_argument(
        "--restart", action="store_true", help="禁用外部连接，在新进程中重新打开上次实采验收库。"
    )
    mode.add_argument("--trends", action="store_true", help="离线对照 20 日趋势和同名录下的逐日日报。")
    args = parser.parse_args()
    if args.live:
        cold_live()
    elif args.restart:
        offline_restart()
    elif args.trends:
        verify_trends()
    else:
        result = proof()
        _write("B1.json", result)
        manifest = _manifest()
        _write("manifest.json", manifest)
        _write_counts(manifest)
        print(result["status"], "active", manifest["active"], "batches", len(manifest["batches"]))
