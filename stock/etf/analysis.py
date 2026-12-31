"""ETF research using exchange day-close units, comparable cohorts and dated mappings."""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from itertools import pairwise
from pathlib import Path

from . import sh_nav, sz_nav
from .calendar import MIN_DATE, is_open, parse_day, shift, trading_days
from .catalog import MAPPING_DATES, TAG_VERSION, UNKNOWN, mappings
from .nav import LARGE_CHANGE_PCT, estimate, load_nav
from .service import calendar_state, latest_common, markets_for
from .sources import PAGES, SOURCES
from .store import catalog_check, connection
from .turnover import records as trade_records

DISCLAIMER = (
    "比较的是交易所披露的份额，单位万份。份额增减不等于成交量、资产规模或真实现金流，"
    "也不能判断汇金、社保等具体参与者。单日人民币估算另列，缺少已核实的单位净值时留空。"
)
RULES = (
    "同一市场、代码和两端都有份额的产品才参与比较。按期末有效的指数名录回看同一批产品，"
    "行业与主题为本地互斥标签，非交易所行业认定。先求和再计算增幅。"
    "缺失、新上市、已知换组和疑似折算另列。尚未覆盖全部公司行动。"
)
TIME_NOTE = (
    "所属日是交易所统计日。仅知道本地首次观察时间，未获得准确发布时间。"
    "事后回补和历史分组不能当作当时可交易信号。"
)
EVENTS = json.loads(Path(__file__).with_name("events.json").read_text(encoding="utf8"))
NORMAL = "可比"
EX_ZERO = "前值为零"
UNKNOWN_SCOPE = "产品名录不完整，真实应披露总数未知。"
HISTORY_NOTE = "历史分组引用当期可核的公开材料，可能缺少后续换组。深市月报按文件修改日期次日起引用。月报只提供跟踪关系，不提供日份额或应披露数。"


def _units(value):
    return value / 10000 if value is not None else None


def _numbers(previous, current, valid=True):
    delta = current - previous if valid and previous is not None and current is not None else None
    return {
        "previous": _units(previous),
        "current": _units(current),
        "delta": _units(delta),
        "pct": round(delta * 100 / previous, 6) if delta is not None and previous else None,
    }


def _inputs(end, days, scope, market):
    if scope not in ("all", "a"):
        raise ValueError("范围请选 all（全部）或 a（已识别的 A 股股票型）。")
    if end and not is_open(parse_day(end)):
        raise ValueError("所选结束日休市，请选择交易日。")
    if type(days) is not int or days < 1 or days > 250:
        raise ValueError("交易日长度应为 1–250 的整数。")
    return markets_for(market)


def _read_rows(db, start, end, markets):
    table = defaultdict(dict)
    if not start or not end:
        return table
    for row in db.execute(
        "SELECT market,code,day,name,shares,rev,batch,page FROM current_data "
        "WHERE day BETWEEN ? AND ? ORDER BY day,market,code",
        (start, end),
    ):
        if row["market"] in markets:
            table[row["day"]][row["market"], row["code"]] = row
    return table


def _event(key, end):
    if not end:
        return None
    return max(
        (
            e
            for e in EVENTS
            if (e["market"], e["code"]) == key and e["published"] <= end and e["effective"] <= end
        ),
        key=lambda e: e["effective"],
        default=None,
    )


def _mapping_change(before, info):
    if (
        before.get("index_code")
        and info.get("index_code")
        and before["index_code"] != info["index_code"]
    ):
        return "跟踪指数变更"
    if before.get("industry") not in (None, UNKNOWN) and info.get("industry") not in (
        None,
        UNKNOWN,
        before["industry"],
    ):
        return "行业分组变更"
    return None


def _catalog_changes(db, start, end, markets, first=None, last=None):
    """Detect observed switches even when a product later returns to its original group."""
    if not start or not end or start >= end:
        return {}
    dates = sorted(
        {
            row["day"]
            for row in db.execute(
                "SELECT DISTINCT market,day FROM catalogues WHERE day>? AND day<=?", (start, end)
            )
            if row["market"] in markets
        }
        | {day for market, day in MAPPING_DATES if market in markets and start < day <= end}
    )
    if not dates:
        return {}
    prior = first if first is not None else mappings(db, start)[0]
    changes = {}
    for day in dates:
        current = last if day == end and last is not None else mappings(db, day)[0]
        for key in prior.keys() & current.keys():
            if key[0] in markets and (reason := _mapping_change(prior[key], current[key])):
                changes.setdefault(day, {})[key] = reason
        prior = current
    return changes


def _flag(key, old, new, previous_maps, current_maps, start, end, change=None):
    info = current_maps.get(key, {})
    before = previous_maps.get(key, {})
    event = _event(key, end)
    if not new:
        if info.get("listed") and info["listed"] > end:
            return "尚未上市"
        if event and event["kind"] == "终止上市":
            return "已终止上市"
        return "本日未见（待披露或退出待核）"
    if event and start and start < event["effective"] <= end and event["kind"] in {"份额折算", "换组"}:
        return event["kind"]
    if info.get("listed") and start and start < info["listed"] <= end:
        return "新上市"
    if info.get("listed") and info["listed"] > end:
        return "上市前披露"
    if not old:
        return "缺少基期（新增或漏报待核）"
    if reason := change or _mapping_change(before, info):
        return reason
    a, b = old["shares"], new["shares"]
    if a and b and a != b:
        high, low = max(a, b), min(a, b)
        if high / low > 15 or any(abs(high - factor * low) <= 100 for factor in (2, 3, 4, 5, 10)):
            return "疑似份额折算（需查公告）"
    return NORMAL if a else EX_ZERO


def _product(key, old, new, previous_maps, current_maps, start, end, change=None):
    m, code = key
    source = new or old
    info = current_maps.get(key) or (previous_maps.get(key) if not new else None) or {}
    status = _flag(key, old, new, previous_maps, current_maps, start, end, change)
    valid = status in (NORMAL, EX_ZERO)
    previous = old["shares"] if old else None
    current = new["shares"] if new else None
    return {
        "market": m,
        "code": code,
        "name": info.get("name") or source["name"],
        "raw_name": source["name"],
        "industry": info.get("industry", UNKNOWN),
        "index": info.get("index", UNKNOWN),
        "index_code": info.get("index_code"),
        "a": info.get("a", False),
        "status": status,
        "comparable": valid,
        "listed": info.get("listed"),
        "event": _event(key, end),
        "effective": info.get("effective"),
        "mapping_source": info.get("source"),
        "mapping_hash": info.get("mapping_hash"),
        "mapping_kind": info.get("kind", "交易所名录") if info else None,
        "index_label_evidence": info.get("index_label_evidence"),
        "base_version": old["rev"] if old else None,
        "base_batch": old["batch"] if old else None,
        "base_page": old["page"] if old else None,
        "version": new["rev"] if new else None,
        "batch": new["batch"] if new else None,
        "page": new["page"] if new else None,
        **_numbers(previous, current, valid),
    }


def _group(label, items, code=None):
    if not items:
        return {"name": label, "count": 0, "index_code": code, **_numbers(None, None)}
    before = sum(round(r["previous"] * 10000) for r in items)
    after = sum(round(r["current"] * 10000) for r in items)
    gross = sum(abs(round(r["delta"] * 10000)) for r in items)
    drivers = []
    if gross and "code" in items[0]:
        ranked = sorted(
            (r for r in items if r["delta"]),
            key=lambda row: (-abs(row["delta"]), row["market"], row["code"]),
        )
        for r in ranked[:3]:
            value = round(r["delta"] * 10000)
            drivers.append(
                {
                    "market": r["market"],
                    "code": r["code"],
                    "name": r["name"],
                    "delta": r["delta"],
                    "gross_pct": round(abs(value) * 100 / gross, 4),
                    "net_without": _units(after - before - value),
                }
            )
    return {
        "name": label,
        "drivers": drivers,
        "gross_change": _units(gross),
        "index_code": code,
        "count": len(items),
        "up": sum(r["delta"] > 0 for r in items),
        "down": sum(r["delta"] < 0 for r in items),
        "unchanged": sum(r["delta"] == 0 for r in items),
        **_numbers(before, after),
    }


def _groups(rows, field):
    grouped = defaultdict(list)
    for r in rows:
        if not r["comparable"]:
            continue
        key = r["index_code"] if field == "index" else r[field]
        if not key or key == UNKNOWN:
            continue
        grouped[key].append(r)
    groups = []
    for key, items in grouped.items():
        code = key if field == "index" else None
        name = key
        if code:
            titles = {x["index"] for x in items} - {UNKNOWN, "拟合指数 " + code}
            name = next(iter(titles)) if len(titles) == 1 else "拟合指数 " + code
        groups.append(_group(name, items, code))
    return sorted(groups, key=lambda item: (-item["delta"], item["name"], item.get("index_code") or ""))


def _coverage(db, markets, sets, start, end, all_rows, subset, catalog):
    result = {}
    for m in markets:
        mr = [p for p in all_rows if p["market"] == m]
        selected = [p for p in subset if p["market"] == m]
        batch = db.execute(
            "SELECT * FROM batches WHERE market=? AND day=? AND state='ok' ORDER BY id DESC LIMIT 1",
            (m, end),
        ).fetchone()
        directory = catalog_check(db, m, end)
        same_day = bool(end and catalog.get(m, {}).get("day") == end and directory["valid"])
        latest_run = db.execute(
            "SELECT state,message,finished,received,expected,id FROM batches "
            "WHERE market=? AND day=? ORDER BY id DESC LIMIT 1",
            (m, end),
        ).fetchone()
        pending_attempt = (
            dict(latest_run) if latest_run and latest_run["state"] not in {"ok", "running"} else None
        )
        received = sum(p["current"] is not None for p in mr)
        report_total = batch["expected"] if batch else None
        expected = catalog[m]["expected"] if same_day else report_total
        flagged = [p["code"] for p in mr if p["current"] is None]
        result[m] = {
            "latest": max(sets[m], default=None),
            "market": m,
            "date": end,
            "received": received,
            "expected": expected,
            "reported_total": report_total,
            "last_issue": pending_attempt,
            "coverage": round(100 * received / expected, 2) if expected else None,
            "scope_known": same_day,
            "roster_missing": directory["missing"],
            "roster_extra": directory["extra"],
            "scope_note": "逐只核对当期名录"
            if same_day
            else "报表总数，仅代表已披露集合。" + UNKNOWN_SCOPE,
            "comparable": sum(p["comparable"] for p in mr),
            "selected": sum(p["current"] is not None for p in selected),
            "selected_comparable": sum(p["comparable"] for p in selected),
            "pending": max(0, expected - received) if same_day else None,
            "unclassified": sum(p["industry"] == UNKNOWN and p["current"] is not None for p in mr),
            "unknown_index": sum(p["index_code"] is None and p["current"] is not None for p in mr),
            "departures": flagged,
            "start_available": start in sets[m],
            "end_available": end in sets[m],
            "batch": batch["id"] if batch else None,
            "pages": batch["pages"] if batch else 0,
            "fetched": batch["finished"] if batch else None,
            "fingerprint": batch["fingerprint"] if batch else None,
        }
    return result


def _mapped(db, end, mapping_day, present, markets):
    if not mapping_day or mapping_day == end:
        return (*present, False)
    if not is_open(parse_day(mapping_day)):
        raise ValueError("分组名录日应为已存档交易日。")
    groups, evidence = mappings(db, mapping_day)
    missing = [m for m in markets if evidence.get(m, {}).get("day") != mapping_day]
    if missing:
        raise ValueError(
            "指定日期没有已存档的产品名录，缺少 "
            + "、".join(missing)
            + "。请切回原日分组或选择已有名录的市场。"
        )
    eligible = {k: v for k, v in groups.items() if not v.get("listed") or not end or v["listed"] <= end}
    return eligible, evidence, True


def _notice(mapping_day):
    return (
        f"事后重建，使用 {mapping_day} 的名录按同代码回看。"
        "这不是当时可知的分组，可能存在存续偏差和历史换组。原日覆盖保持不变。"
    )


def search(q="", end=None, market=None, limit=40, offset=0):
    """Search exchange observations by identity without disclosing returns or future names."""
    if not isinstance(q, str) or len(q) > 100:
        raise ValueError("搜索词应为不超过 100 字的名称或代码。")
    if type(limit) is not int or not 1 <= limit <= 200 or type(offset) is not int or offset < 0:
        raise ValueError("每页应为 1 至 200 个结果，起点不能为负数。")
    if end is not None and not is_open(parse_day(end)):
        raise ValueError("请选择有效的交易日。")
    markets = markets_for(market)
    words = q.casefold().split()
    with connection() as db:
        db.execute("BEGIN")
        sets = calendar_state(db, end)
        dt = (
            end
            or latest_common(sets, markets)
            or max(set.intersection(*(sets[m] for m in markets)), default=None)
        )
        if not dt or any(dt not in sets[m] for m in markets):
            return {
                "end": dt,
                "offset": offset,
                "count": 0,
                "available": False,
                "items": [],
                "warning": "所选日期没有相应市场的完整份额表。请先补采，或单独选择一市。",
            }
        names, roster = mappings(db, dt)
        collection = []
        for row in db.execute(
            "SELECT market,code,name FROM current_data WHERE day=? ORDER BY market,code", (dt,)
        ):
            m, code = row["market"], row["code"]
            if m not in markets:
                continue
            info = names.get((m, code), {})
            ident = f"{m}.ETF.{code}"
            name = info.get("name") or row["name"] or code
            cols = [
                ident,
                name,
                row["name"],
                info.get("industry"),
                info.get("index"),
                info.get("index_code"),
                info.get("raw_index"),
            ]
            target = " ".join(str(x) for x in cols if x).casefold()
            if any(word not in target for word in words):
                continue
            item = {
                "id": ident,
                "market": m,
                "code": code,
                "name": name,
                "industry": info.get("industry", UNKNOWN),
                "index": info.get("index", UNKNOWN),
                "index_code": info.get("index_code"),
                "effective": info.get("effective"),
            }
            priority = (
                0 if len(words) == 1 and words[0] in (code, ident.casefold(), name.casefold()) else 1
            )
            collection.append((priority, code, m, item))
        items = [x[-1] for x in sorted(collection)]
        recent = all(roster.get(m, {}).get("day") == dt for m in markets)
        return {
            "end": dt,
            "offset": offset,
            "count": len(items),
            "available": True,
            "items": items[offset : offset + limit],
            "warning": None if recent else "历史名录未覆盖全部产品，按当日报表和可核资料检索。",
        }


def analyze(end=None, start=None, days=1, scope="all", market=None, mapping_day=None):
    markets = _inputs(end, days, scope, market)
    if start and not is_open(parse_day(start)):
        raise ValueError("所选基期休市，请选择交易日。")
    requested = end
    warnings = []
    with connection() as db:
        db.execute("BEGIN")
        sets = calendar_state(db, end)
        dates = sorted(set.union(*(sets[m] for m in markets)))
        common = set.intersection(*(sets[m] for m in markets))
        latest = (
            max((d for d in common if d > start), default=None)
            if start and start in common
            else latest_common(sets, markets, days=days if not start else 1)
        )
        if not end:
            end = latest or (dates[-1] if dates else None)
            if dates and end and end < dates[-1]:
                warnings.append(f"最新已见 {dates[-1]}，缺少同日两端可比样本，展示最近可比日 {end}。")
        elif len(markets) > 1 and any(end not in sets[m] for m in markets):
            if latest and (not start or latest > start):
                warnings.append(f"请求日 {end} 沪深尚未同时披露，跨市排名退至最近公共可比日 {latest}。")
                end = latest
            else:
                warnings.append(f"{end} 无沪深完整可比数据。")
        if not start and end:
            start = shift(end, -days)
        if start and end and start >= end:
            raise ValueError("基期必须早于结束日。")
        if start and end:
            period = trading_days(start, end)
            days = len(period) - 1
            if days > 250:
                raise ValueError("单次比较最多 250 个交易日。")
        else:
            period = []
        if not end or not start:
            warnings.append("没有可比区间，请先补采相邻交易日。")
        ready = bool(start and end and all(start in sets[m] and end in sets[m] for m in markets))
        if not ready:
            warnings.append("基期或结束日缺报，暂停跨市场聚合。缺失值不会记零或跨日代替。")
        missing = {m: [d for d in period if d not in sets[m]] for m in markets}
        if ready and any(missing.values()):
            warnings.append("区间内存在缺日，结果只比较两端，不代表逐日变化。")
        prior, prior_catalog = mappings(db, start) if start else ({}, {})
        actual, catalog = mappings(db, end) if end else ({}, {})
        current, used_catalog, retrospective = _mapped(db, end, mapping_day, (actual, catalog), markets)
        changes = _catalog_changes(db, start, end, markets, prior, actual)
        switched = {key: reason for records in changes.values() for key, reason in records.items()}
        if retrospective:
            warnings.insert(0, _notice(mapping_day))
        old = _read_rows(db, start, start, markets).get(start, {})
        new = _read_rows(db, end, end, markets).get(end, {})
        all_rows = [
            _product(key, old.get(key), new.get(key), prior, current, start, end, switched.get(key))
            for key in sorted(old.keys() | new.keys())
        ]
        products = [p for p in all_rows if scope == "all" or p["a"]]
        products.sort(key=lambda p: (not p["comparable"], -(p["delta"] or 0), p["market"], p["code"]))
        raw_rows = (
            [
                _product(key, old.get(key), new.get(key), prior, actual, start, end, switched.get(key))
                for key in sorted(old.keys() | new.keys())
            ]
            if retrospective
            else all_rows
        )
        coverage = _coverage(db, markets, sets, start, end, raw_rows, products, catalog)
        for m, progress in coverage.items():
            if progress["roster_missing"] or progress["roster_extra"]:
                warnings.append(f"{m} {end} 存档名录与最新份额代码不一致，实际应披露范围待复核。")
            issue = progress["last_issue"]
            if issue:
                fallback = (
                    "本页仍使用前次校验成功的快照。" if progress["batch"] else "当前没有可用批次。"
                )
                warnings.append(f"{m} {end} 最近一次更新未通过。{issue['message']} {fallback}")
        if len({c["latest"] for c in coverage.values()}) > 1:
            warnings.append("两市最新日不齐，采用最近公共可比日。")
        if not retrospective and any(not c["scope_known"] for c in coverage.values()):
            warnings.append(
                "部分日期没有当期独立名录。仍展示交易所报表覆盖，未核实的历史关系归入未分类。"
            )
        if any(p.get("mapping_kind") in {"深交所统计月报", "上交所 ETF 行业发展报告"} for p in products):
            warnings.append(HISTORY_NOTE)
        for m, roster in catalog.items():
            if m in markets and not retrospective and roster["day"] != end:
                warnings.append(f"{m} 最近已核实的产品名录为 {roster['day']}，期间变更仍需核对。")
        if (
            ready
            and not retrospective
            and any(prior_catalog.get(m, {}).get("day") != start for m in markets)
        ):
            warnings.append("基期名录不完整，按期末已知分组回看同代码产品，无法排除期间换组。")
        unknown = sum(p["industry"] == UNKNOWN and p["current"] is not None for p in products)
        if unknown:
            warnings.append(f"{unknown} 只缺乏可核实的行业或主题，未进入行业排名。")
        exceptions = Counter(p["status"] for p in products if p["status"] != NORMAL)
        if exceptions:
            warnings.append(
                "单列项目包括 " + "、".join(f"{k} {v} 只" for k, v in exceptions.items()) + "。"
            )
        selected = [p for p in products if p["comparable"]] if ready else []
        alerts = [
            {
                "code": p["code"],
                "market": p["market"],
                "name": p["name"],
                "pct": p["pct"],
                "delta": p["delta"],
            }
            for p in selected
            if days == 1 and p["pct"] is not None and abs(p["pct"]) >= LARGE_CHANGE_PCT
        ]
        if alerts:
            warnings.append(
                f"{len(alerts)} 只产品单日变动幅度达到 {LARGE_CHANGE_PCT}%，需核对公告和大额申赎情形，不能判断交易方。"
            )
        estimate_data = estimate(db, end, start, days, products, available=ready)
        if retrospective:
            estimate_data["note"] = _notice(mapping_day) + estimate_data["note"]
        return {
            "ok": ready,
            "start": start,
            "end": end,
            "requested_end": requested,
            "latest": latest,
            "estimate": estimate_data,
            "large_changes": alerts,
            "driver_note": "按份额变化绝对值排序。gross_pct 为该产品绝对变化除以组内绝对变化之和，net_without 为不计该产品的组内净变化（万份）。",
            "days": days,
            "scope": scope,
            "market": markets[0] if market else None,
            "unit": "万份",
            "markets": coverage,
            "products": products,
            "indices": _groups(selected, "index"),
            "industries": _groups(selected, "industry"),
            "total": _group("可比合计", selected),
            "exceptions": dict(exceptions),
            "missing": missing,
            "dates": dates,
            "catalog": catalog,
            "sources": [s for s in SOURCES if s["market"] in markets],
            "warnings": warnings,
            "version": TAG_VERSION,
            "rules": RULES,
            "disclaimer": DISCLAIMER,
            "mapping_day": mapping_day or end,
            "retrospective": retrospective,
            "mapping_catalog": used_catalog,
            "as_of_note": TIME_NOTE,
            "reconstructed": True,
        }


def detail(code, market=None, end=None, start=None, mapping_day=None):
    if not re.fullmatch(r"[0-9]{6}", str(code).strip()):
        raise ValueError("ETF 代码须为六位数字。")
    code = str(code).strip()
    markets = markets_for(market)
    if end:
        parse_day(end)
    if start:
        parse_day(start)
    with connection() as db:
        db.execute("BEGIN")
        options = [
            r[0]
            for r in db.execute(
                "SELECT DISTINCT market FROM active WHERE code=? AND day<=?", (code, end or "9999-12-31")
            )
            if r[0] in markets
        ]
        if not options:
            raise ValueError("所选市场和日期范围内没有此 ETF 的份额记录。")
        if len(options) > 1:
            raise ValueError("代码对应多个市场，请指定 SH 或 SZ。")
        m = options[0]
        bounds = db.execute(
            "SELECT min(day),max(day) FROM active WHERE market=? AND day<=?", (m, end or "9999-12-31")
        ).fetchone()
        start, end = start or bounds[0], end or bounds[1]
        if not start or not end or start > end:
            raise ValueError("此区间没有可用记录。")
        days = trading_days(start, end)
        prior_day = shift(start, -1) or start
        rows = db.execute(
            "SELECT r.*,p.url,p.hash,p.fetched FROM current_data r JOIN pages p ON "
            "p.batch=r.batch AND p.page=r.page WHERE r.market=? AND r.code=? AND r.day BETWEEN ? AND ?",
            (m, code, prior_day, end),
        )
        by_date = {r["day"]: r for r in rows}
        if not any(d in by_date for d in days):
            raise ValueError("此区间没有该 ETF 的可用份额记录。")
        versions = defaultdict(list)
        for r in db.execute(
            "SELECT day,rev,observed,shares,removed,batch FROM revisions "
            "WHERE market=? AND code=? AND day BETWEEN ? AND ? ORDER BY day,rev",
            (m, code, start, end),
        ):
            versions[r["day"]].append(
                {
                    "version": r["rev"],
                    "observed": r["observed"],
                    "value": None if r["removed"] else _units(r["shares"]),
                    "removed": bool(r["removed"]),
                    "batch": r["batch"],
                }
            )
        at_end = mappings(db, end)
        curr_map, _, retrospective = _mapped(db, end, mapping_day, at_end, [m])
        info = curr_map.get((m, code), {})
        switches = _catalog_changes(db, prior_day, end, [m], last=at_end[0])
        affected = {d: records[m, code] for d, records in switches.items() if (m, code) in records}
        latest_switch = max(affected, default=None)
        warnings = [_notice(mapping_day)] if retrospective else []
        if info.get("kind"):
            warnings.append(HISTORY_NOTE)
        if affected:
            warnings.append(
                "所选区间内有名录变更。观察到变更的当日不算日差，最新变更日前不沿用期末身份估算。"
            )
        trades = trade_records(db, m, code, start, end)
        history_maps = {}

        def dated(day):
            if day == end or retrospective:
                return curr_map
            if day not in history_maps:
                history_maps[day] = mappings(db, day)[0].get((m, code))
            return {(m, code): history_maps[day]} if history_maps[day] else {}

        history = []
        for day in days:
            row = by_date.get(day)
            prev_date = shift(day, -1)
            before = by_date.get(prev_date)
            change = affected.get(day)
            product_map = dated(day)
            previous_map = dated(prev_date) if prev_date and before else {}
            tag = _flag((m, code), before, row, previous_map, product_map, prev_date, day, change)
            data = {
                "date": day,
                "previous_date": prev_date,
                "status": tag,
                "versions": versions[day],
                "turnover": trades.get(day),
                **_numbers(
                    before["shares"] if before else None,
                    row["shares"] if row else None,
                    tag in (NORMAL, EX_ZERO),
                ),
            }
            data["nav"] = data["estimated_amount"] = data["asset_bridge"] = None
            if row:
                values, nav_info = load_nav(db, day)
                if code in values:
                    n, kind, value = values[code]
                    data["daily_nav"] = {
                        "name": n,
                        "category": kind,
                        "unit_nav": value,
                        "source": nav_info,
                    }
                if m == "SH":
                    focus, proofs = sh_nav.read(db, day, code)
                    if code in focus:
                        n, kind, value = focus[code]
                        data["focus_nav"] = {
                            "name": n,
                            "category": kind,
                            "unit_nav": value,
                            "locator": proofs[0]["locator"],
                            "source": proofs[0],
                        }
                        if code not in values:
                            values[code] = (n, kind, value)
                            nav_info = proofs[0]
                if m == "SZ":
                    records, proof = sz_nav.read(db, day)
                    if code in records and records[code][0] == row["name"]:
                        n, value, line = records[code]
                        data["official_nav"] = {
                            "name": n,
                            "category": sz_nav.TYPE,
                            "unit_nav": value,
                            "locator": f"开放式基金净值!D{line}",
                            "source": proof,
                        }
                        if code not in values:
                            values[code] = (n, sz_nav.TYPE, value)
                            nav_info = proof
                if code in values:
                    data["nav_raw"] = (
                        data.get("daily_nav") or data.get("official_nav") or data.get("focus_nav")
                    )
                    product = _product(
                        (m, code), before, row, previous_map, product_map, prev_date, day, change
                    )
                    if latest_switch and day < latest_switch:
                        product["a"] = False
                    estimated = estimate(db, day, prev_date, 1, [product], include_assets=True)
                    if estimated.get("historical") and data.get("official_nav"):
                        data["nav_raw"] = data["official_nav"]
                    if estimated.get("historical") and data.get("focus_nav"):
                        data["nav_raw"] = data["focus_nav"]
                    data.update(
                        nav=product["nav"],
                        estimated_amount=product["estimated_amount"],
                        nav_identity=product.get("nav_identity"),
                        nav_conflicts=product.get("nav_conflicts", []),
                        asset_bridge=product["asset_bridge"],
                        nav_sources=estimated.get("provenance", []),
                        estimate_note=product.get("estimate_note")
                        or estimated.get("reason")
                        or estimated["note"],
                    )
                if data["asset_bridge"] and data["turnover"] and data["turnover"]["close"]:
                    data["premium_pct"] = round((data["turnover"]["close"] / data["nav"] - 1) * 100, 6)
                raw = json.loads(row["raw"])
                xlsx = row["page"] == 0
                data.update(
                    {
                        "raw": raw,
                        "field": "基金规模(份)" if xlsx else "TOT_VOL" if m == "SH" else "current_size",
                        "raw_unit": "份" if xlsx else "万份",
                        "normalization": "按深交所网页口径向下截断至百份，再除以一万"
                        if xlsx
                        else "原始万份 × 10000 存为整数份，展示时还原万份",
                        "mode": "xlsx+json" if xlsx else "json",
                        "shares": row["shares"],
                        "name": row["name"],
                        "url": row["url"],
                        "source": PAGES[m],
                        "page": row["page"],
                        "batch": row["batch"],
                        "sha256": row["hash"],
                        "fetched": row["fetched"],
                        "first_seen": row["first_seen"],
                        "published": row["published"],
                        "version": row["rev"],
                    }
                )
            else:
                data.update({"raw": None, "source": PAGES[m], "version": None})
            history.append(data)
        latest = max(d for d in days if d in by_date)
        from .factsheet import summary

        return {
            "version": "etf-detail-1.1",
            **summary({"history": history}),
            "market": m,
            "code": code,
            "name": info.get("name") or by_date[latest]["name"],
            "industry": info.get("industry", UNKNOWN),
            "index": info.get("index", UNKNOWN),
            "index_code": info.get("index_code"),
            "mapping": info,
            "unit": "万份",
            "start": start,
            "event": _event((m, code), end),
            "end": end,
            "latest": latest,
            "history": history,
            "as_of_note": TIME_NOTE,
            "mapping_day": mapping_day or end,
            "retrospective": retrospective,
            "mapping_changes": affected,
            "warnings": warnings,
            "sources": [s for s in SOURCES if s["market"] == m],
            "disclaimer": DISCLAIMER,
        }


def trend(end=None, days=20, scope="all", market=None, industry=None, index_code=None, mapping_day=None):
    """Retrospective bars. Hold the end-date grouping fixed, recompute each adjacent pair."""
    markets = _inputs(end, days, scope, market)
    if industry and index_code:
        raise ValueError("请选择行业或指数中的一种分组。")
    label = industry or index_code or "全部"
    with connection() as db:
        db.execute("BEGIN")
        sets = calendar_state(db, end)
        end = end or latest_common(sets, markets)
        if not end:
            return {"dates": [], "series": [], "unit": "万份", "warnings": ["尚无公共可比日。"]}
        start = shift(end, -days) or MIN_DATE.isoformat()
        dates = trading_days(start, end)
        table = _read_rows(db, start, end, markets)
        at_end = mappings(db, end)
        groups, _, retrospective = _mapped(db, end, mapping_day, at_end, markets)
        switches = _catalog_changes(db, start, end, markets, last=at_end[0])
        latest_switch = {key: d for d, records in switches.items() for key in records}
        series = []
        seen = False
        for prior, day in pairwise(dates):
            eligible = all(day in sets[m] and prior in sets[m] for m in markets)
            items = []
            excluded = []
            if eligible:
                left, right = table[prior], table[day]
                for key in left.keys() & right.keys():
                    info = groups.get(key, {})
                    if scope == "a" and not info.get("a"):
                        continue
                    if industry and info.get("industry", UNKNOWN) != industry:
                        continue
                    if index_code and info.get("index_code") != index_code:
                        continue
                    change = switches.get(day, {}).get(key)
                    if change or (
                        (industry or index_code) and key in latest_switch and day < latest_switch[key]
                    ):
                        excluded.append(
                            {"market": key[0], "code": key[1], "reason": change or "期末分组生效前"}
                        )
                        continue
                    if _flag(key, left[key], right[key], {}, groups, prior, day) not in (
                        NORMAL,
                        EX_ZERO,
                    ):
                        continue
                    seen = True
                    items.append(_numbers(left[key]["shares"], right[key]["shares"]))
            series.append(
                {
                    "date": day,
                    "previous_date": prior,
                    "available": eligible,
                    "excluded_changes": sorted(excluded, key=lambda row: (row["market"], row["code"])),
                    **_group(label, items, index_code),
                }
            )
        warnings = [
            "按区间末日已知分组回看，每日比较相邻两日可比产品。样本会变动，不能累加为固定组合收益。"
        ]
        if retrospective:
            warnings.insert(0, _notice(mapping_day))
        if any(r["excluded_changes"] for r in series):
            warnings.append("观察到换组的当日不计入可比，分组趋势也不纳入已知换组前的变化。")
        if not seen:
            warnings.append("该分组未找到可比产品。")
        if any(not r["available"] for r in series):
            warnings.append("部分交易日缺报，保留空值。")
        return {
            "name": label,
            "start": start,
            "end": end,
            "days": days,
            "market": market,
            "scope": scope,
            "dates": [r["date"] for r in series],
            "series": series,
            "unit": "万份",
            "mapping_day": mapping_day or end,
            "retrospective": retrospective,
            "warnings": warnings,
            "version": TAG_VERSION,
            "disclaimer": DISCLAIMER,
        }
