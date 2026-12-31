"""Single bounded updater, shared by manual requests, range backfills and scheduled checks."""

from __future__ import annotations

from datetime import datetime, timedelta

from ..network import OfflineError
from .calendar import (
    CALENDAR,
    MIN_DATE,
    due_session,
    is_open,
    next_check,
    parse_day,
    shift,
    trading_days,
)
from .nav import update_nav
from .sources import CN, PAGES, SOURCES, InvalidReport, Transport, Unavailable, now, offline, stamp
from .store import busy, catalog_check, connection, fetch_day, locked, set_value, setting


def markets_for(market=None):
    if not market:
        return list(PAGES)
    m = str(market).upper()
    if m not in PAGES:
        raise ValueError("市场可选 SH（沪）或 SZ（深）。")
    return [m]


def calendar_state(db, upto=None):
    where = " AND day<=?" if upto else ""
    rows = db.execute(
        "SELECT market, day, max(id) id FROM batches WHERE state='ok'"
        + where
        + " GROUP BY market,day ORDER BY day",
        (upto,) if upto else (),
    )
    sets = {m: set() for m in PAGES}
    for row in rows:
        sets[row["market"]].add(row["day"])
    return sets


def latest_common(sets, markets, days=1):
    """Intersection of successful batches, both endpoints required. Never bridge a missing day."""
    common = set.intersection(*(sets[m] for m in markets))
    for end in sorted(common, reverse=True):
        if shift(end, -days) in common:
            return end
    return None


def _available(batch):
    return dict(batch) if batch else None


def _backlog(db, datasets):
    return {(day, m) for day, m in setting(db, "queued", []) if m in datasets and day not in datasets[m]}


def _roster_checks(db, due):
    """One extra check per market/session. A null time means the request was already spent."""
    item = setting(db, "roster_checks", {})
    return item["markets"] if item.get("day") == due else {}


def _refresh_roster(db, owner, due, markets, transport, current):
    from .catalog import update_catalog

    checks = {}
    warnings = update_catalog(db, owner, due, transport, markets=markets, checks=checks)
    schedule = _roster_checks(db, due)
    before = schedule.copy()
    for market, outcome in checks.items():
        if outcome == "mismatch":
            after = current + timedelta(minutes=20)
            planned = schedule.get(market, {}).get("after", after.isoformat(timespec="seconds"))
            schedule[market] = {"after": planned, "pending": True}
            if planned:
                warnings.append(f"{market} 下次到期时将单独复核该日份额，至少间隔 20 分钟。")
            else:
                warnings.append(f"{market} 本日自动定向复核次数已用完，可稍后手动刷新。")
        elif market in schedule and schedule[market]["after"]:
            # The delayed list caught up before the planned recheck; no share requests needed.
            del schedule[market]
        elif market in schedule:
            schedule[market] = {"after": None, "pending": False}
    if schedule != before:
        set_value(db, "roster_checks", {"day": due, "markets": schedule})
    return warnings


def _managed_days(db, datasets, due):
    """Close gaps since last check without auto-filling years after a single manual lookup."""
    if not due:
        return []
    recent_start = shift(due, -5) or MIN_DATE.isoformat()
    last_target = setting(db, "last_target")
    floor = shift(due, -20) or MIN_DATE.isoformat()
    nearest = min(
        (day for days in datasets.values() for day in days if floor <= day <= due), default=due
    )
    return trading_days(min(recent_start, last_target or due, nearest), due)


def status() -> dict:
    current = now()
    alerts = []
    try:
        due = due_session(current)
    except ValueError as e:
        alerts.append(str(e))
        due = None
    with connection() as db:
        db.execute("BEGIN")
        sets = calendar_state(db)
        markets = {}
        dates = sorted(set.union(*sets.values()))
        latest = latest_common(sets, list(PAGES))
        managed = set(_managed_days(db, sets, due))
        waiting = _backlog(db, sets)
        catalogue_days = [r[0] for r in db.execute("SELECT DISTINCT day FROM catalogues ORDER BY day")]
        catalogue_days_by_market = {
            m: [
                r[0]
                for r in db.execute(
                    "SELECT DISTINCT day FROM catalogues WHERE market=? ORDER BY day", (m,)
                )
            ]
            for m in PAGES
        }
        for m, days in sets.items():
            last = max(days, default=None)
            success = db.execute(
                "SELECT * FROM batches WHERE market=? AND state='ok' ORDER BY id DESC LIMIT 1", (m,)
            ).fetchone()
            snapshot = db.execute(
                "SELECT * FROM batches WHERE market=? AND day=? AND state='ok' ORDER BY id DESC LIMIT 1",
                (m, last),
            ).fetchone()
            attempt = db.execute(
                "SELECT * FROM batches WHERE market=? ORDER BY id DESC LIMIT 1", (m,)
            ).fetchone()
            missing = sorted((managed - days) | {day for day, key in waiting if key == m})
            directory = catalog_check(db, m, last)
            pending = None
            if directory["valid"] and snapshot and due == last:
                pending = max(directory["expected"] - snapshot["received"], 0)
            elif directory["present"] and not directory["valid"]:
                alerts.append(f"{m} {last} 产品名录与最新份额不一致，尚待重新核对。")
            markets[m] = {
                "market": m,
                "latest": last,
                "expected": snapshot["expected"] if snapshot else None,
                "received": snapshot["received"] if snapshot else 0,
                "last_success": success["finished"] if success else None,
                "last_attempt": _available(attempt),
                "missing": missing,
                "dates": sorted(days),
                "pending": pending,
                "scope_known": directory["valid"],
                "roster_missing": directory["missing"],
                "roster_extra": directory["extra"],
                "coverage": round(100 * snapshot["received"] / snapshot["expected"], 2)
                if snapshot and snapshot["expected"]
                else None,
            }
            if attempt and attempt["state"] not in {"ok", "running"}:
                alerts.append(f"{m} {attempt['day']} {attempt['message'] or '此次获取未完成'}")
            if missing:
                alerts.append(f"{m} 有 {len(missing)} 个交易日缺口或待披露，最近为 {missing[-1]}。")
        if len({s["latest"] for s in markets.values()}) > 1:
            alerts.append("沪深披露进度不同，跨市场排名只取最近公共可比日。")
        paused = setting(db, "paused", False)
        running = busy(db)
        progress = db.execute(
            "SELECT * FROM batches WHERE state='running' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if progress and not running:
            alerts.append("上次采集已中断，未完成的整日数据没有替换已验证版本。")
        check_at = setting(db, "next_check")
        default_check = next_check(current) if due else None
        supplement = setting(db, "supplements", {})
        if supplement.get("day") == due:
            alerts.extend(supplement.get("warnings", []))
        if offline():
            alerts.insert(0, "当前为离线模式，仅显示已保存的交易所快照。")
        if paused:
            alerts.insert(0, "自动检查已暂停。")
        if not latest:
            alerts.append("尚无沪深公共可比日。请补采连续两个交易日。")
        return {
            "offline": offline(),
            "paused": paused,
            "busy": running,
            "due": due,
            "next_check": None
            if paused or not due
            else check_at or (default_check.isoformat() if default_check else None),
            "last_check": setting(db, "last_check"),
            "last_success": max(
                (m["last_success"] for m in markets.values() if m["last_success"]), default=None
            ),
            "latest": latest,
            "dates": dates,
            "markets": markets,
            "sources": SOURCES,
            "calendar": CALENDAR,
            "catalog_days": catalogue_days,
            "catalog_days_by_market": catalogue_days_by_market,
            "nav_dates": [r[0] for r in db.execute("SELECT DISTINCT day FROM nav_batches ORDER BY day")],
            "queued": len(waiting),
            "warnings": alerts,
            "progress": _available(progress) if running else None,
            "unit": "万份",
        }


def pause(paused=True) -> dict:
    if not isinstance(paused, bool):
        raise ValueError("暂停状态必须为布尔值。")  # noqa: TRY004 - HTTP 400 的参数校验统一为 ValueError
    with connection() as db:
        set_value(db, "paused", paused)
        if not paused:
            set_value(db, "next_check", stamp())
            set_value(db, "attempt", 0)
    return status()


def _plan(db, current, markets, start, end, force, automatic, startup):
    due = due_session(current)
    if end:
        parse_day(end)
        if end > current.date().isoformat():
            raise ValueError("不能请求未来交易日。")
        if end > due and is_open(parse_day(end)):
            raise ValueError("当日尚未收盘，日终份额请在收盘后再查。")
    if start:
        parse_day(start)
    datasets = calendar_state(db)
    jobs = []
    if start or end:
        window = trading_days(start or end, end or due)
        if len(window) > 65:
            raise ValueError("单次最多补采 65 个交易日，请分段继续。已完成的交易日会自动跳过。")
        for d in reversed(window):
            for m in markets:
                if force or d not in datasets[m]:
                    jobs.append((d, m))
    else:
        # A first run establishes a 5-session comparison. Repeated calls close older gaps in batches.
        window = trading_days(shift(due, -5) or MIN_DATE.isoformat(), due)
        planned = _backlog(db, datasets)
        targeted = _roster_checks(db, due)
        for d in _managed_days(db, datasets, due):
            for m in markets:
                known = d in datasets[m]
                retry = (force and d >= window[-min(3, len(window))]) or (not automatic and d == due)
                if automatic and not startup and d >= window[-min(2, len(window))] and known:
                    last = db.execute(
                        "SELECT finished FROM batches WHERE market=? AND day=? AND state='ok'"
                        " ORDER BY id DESC LIMIT 1",
                        (m, d),
                    ).fetchone()
                    retry = bool(
                        last
                        and current - datetime.fromisoformat(last["finished"]) >= timedelta(hours=18)
                    )
                if automatic and d == due and (after := targeted.get(m, {}).get("after")):
                    retry = current >= datetime.fromisoformat(after)
                if not known or retry:
                    planned.add((d, m))
        jobs = sorted(
            ((d, m) for d, m in planned if m in markets and d <= due),
            key=lambda item: (-parse_day(item[0]).toordinal(), item[1]),
        )
    # Keep the outstanding *missing* dates before beginning any network requests. If the process is
    # killed, a new run reads only the unfinished items, ignoring batches already committed.
    queued = _backlog(db, datasets)
    queued.update((d, m) for d, m in jobs if d not in datasets[m])
    set_value(db, "queued", sorted(queued))
    if not (start or end):
        jobs = jobs[:12]
    return due, window, jobs


def _enrich(db, owner, due, markets, results, transport, automatic, current=None):
    """A delayed roster or NAV must never cause another full share scrape."""
    datasets = calendar_state(db)
    markets_with_day = {m for m, d in datasets.items() if due in d and m in markets}
    updated = {b["market"] for b in results if b["state"] == "ok" and b["day"] == due}
    previous = shift(due, -1)
    baseline = any(b["state"] == "ok" and b["day"] == previous for b in results)
    if not markets_with_day or not (automatic or updated or baseline):
        return []
    stored = {m for m in markets_with_day if catalog_check(db, m, due)["valid"]}
    if "SZ" in stored and not db.execute("SELECT 1 FROM securities WHERE day=?", (due,)).fetchone():
        stored.remove("SZ")
    pending = (markets_with_day - stored) | updated
    pending.update(
        m for m, item in _roster_checks(db, due).items() if m in markets_with_day and item["pending"]
    )
    warnings = []
    if pending:
        warnings.extend(_refresh_roster(db, owner, due, pending, transport, current or now()))
    required_dates = {due}
    if previous and any(previous in datasets[m] for m in markets_with_day):
        required_dates.add(previous)
    held_dates = {
        r[0]
        for r in db.execute("SELECT DISTINCT day FROM nav_batches WHERE day IN (?,?)", (due, previous))
    }
    if updated or baseline or required_dates - held_dates:
        try:
            dates = update_nav(db, owner)
            if required_dates - (set(dates) | held_dates):
                warnings.append("单位净值源暂未披露对应日，不进行错日估算。")
        except (OfflineError, InvalidReport, Unavailable) as e:
            warnings.append("可选净值未更新，已保留份额。" + str(e))
    set_value(db, "supplements", {"day": due, "warnings": warnings})
    return warnings


def _schedule(db, current, due, results, supplementary=False):
    # Publication time is not promised. Retry only a finite number of times per Shanghai calendar day.
    local_day = current.date().isoformat()
    count = setting(db, "attempt", 0) if setting(db, "attempt_day") == local_day else 0
    next_at = next_check(current)
    datasets = calendar_state(db)
    waiting = _backlog(db, datasets)
    set_value(db, "queued", sorted(waiting))
    set_value(db, "last_target", due)
    missing = any(due not in days for days in datasets.values())
    if missing or supplementary or any(b["state"] != "ok" for b in results):
        delays = (20, 60, 150)
        if count < len(delays):
            candidate = current + timedelta(minutes=delays[count])
            count += 1
        else:
            candidate = (current + timedelta(days=1)).replace(hour=8, minute=15, second=0, microsecond=0)
        next_at = min(candidate, next_at) if next_at else candidate
    elif waiting:
        count = 0
        candidate = current + timedelta(minutes=10)
        next_at = min(candidate, next_at) if next_at else candidate
    else:
        count = 0
    set_value(db, "attempt_day", local_day)
    set_value(db, "attempt", count)
    set_value(db, "last_check", current.isoformat(timespec="seconds"))
    set_value(db, "next_check", next_at.isoformat(timespec="seconds") if next_at else None)


def _run(
    *,
    start=None,
    end=None,
    force=False,
    market=None,
    automatic=False,
    startup=False,
    transport=None,
    current=None,
    catalog=True,
):
    current = current or now()
    if current.tzinfo is None:
        current = current.replace(tzinfo=CN)
    current = current.astimezone(CN)
    markets = markets_for(market)
    if not isinstance(force, bool):
        raise ValueError("force 需要布尔值。")  # noqa: TRY004 - 与其他参数的错误语义相同
    with connection() as db:
        paused = setting(db, "paused", False)
        if automatic:
            if paused:
                return {"ok": True, "state": "paused", "message": "自动检查已暂停。", "batches": []}
            due_at = setting(db, "next_check")
            if due_at and current < datetime.fromisoformat(due_at):
                waiting = not startup or (
                    any(x["pending"] for x in _roster_checks(db, due_session(current)).values())
                    and not _backlog(db, calendar_state(db))
                )
                if waiting:
                    return {"ok": True, "state": "waiting", "next_check": due_at, "batches": []}
        if offline():
            return {
                "ok": False,
                "state": "offline",
                "message": "离线模式不会发起下载，历史快照仍可查看。",
                "batches": [],
            }
        try:
            with locked(db) as owner:
                due, window, jobs = _plan(db, current, markets, start, end, force, automatic, startup)
                results, warnings = [], []
                failed = set()
                transport = transport or Transport()
                targeted = _roster_checks(db, due)
                for day, m in jobs:
                    if not paused and setting(db, "paused", False):
                        warnings.append("在交易日边界暂停，下次补采自动跳过已完成的日期。")
                        break
                    if m in failed:
                        continue
                    if day == due and targeted.get(m, {}).get("after"):
                        # Reserve before I/O so a restart or repeated timeout cannot cause a loop.
                        targeted[m]["after"] = None
                        set_value(db, "roster_checks", {"day": due, "markets": targeted})
                    # Always paginate the two newest sessions, prefer a smaller official export for history.
                    bulk = m == "SZ" and day < (shift(due, -1) or due) and not force
                    r = fetch_day(db, owner, m, day, transport, cancellable=not paused, bulk=bulk)
                    results.append(r)
                    if r["state"] != "ok":
                        warnings.append(f"{m} {day} {r['message']}")
                        if r["state"] in {"error", "quarantine"}:
                            failed.add(m)
                supplemental = []
                if catalog and (paused or not setting(db, "paused", False)):
                    supplemental = _enrich(
                        db, owner, due, markets, results, transport, automatic, current
                    )
                    warnings.extend(supplemental)
                if automatic or not (start or end or market):
                    _schedule(db, current, due, results, bool(supplemental))
                else:
                    set_value(db, "queued", sorted(_backlog(db, calendar_state(db))))
                    # An explicit same-day backfill can also expose an inconsistent roster.
                    next_at = setting(db, "next_check")
                    for item in _roster_checks(db, due).values():
                        when = item["after"]
                        if when and (not next_at or when < next_at):
                            set_value(db, "next_check", when)
                            next_at = when
                ok = not any(r["state"] != "ok" for r in results) and len(results) == len(jobs)
                done = sum(r["state"] == "ok" for r in results)
                state = "ok" if ok else "partial" if done else "failed"
                if not window:
                    message = "所选区间为休市日，无需获取。"
                elif not jobs:
                    message = "所选份额数据已完整，无需重复下载。" + (
                        " ".join(warnings) if warnings else ""
                    )
                else:
                    message = f"已完成 {done} / {len(jobs)} 批。" + (
                        " " + " ".join(warnings) if warnings else ""
                    )
                return {
                    "ok": ok,
                    "state": state,
                    "message": message,
                    "warnings": warnings,
                    "batches": results,
                    "due": due,
                    "requested": len(jobs),
                    "completed": done,
                    "next_check": setting(db, "next_check"),
                }
        except Unavailable as e:
            return {"ok": False, "state": "busy", "message": str(e), "batches": []}


def refresh(start=None, end=None, force=False, market=None) -> dict:
    return _run(start=start, end=end, force=force, market=market)


def check(startup=False) -> dict:
    return _run(automatic=True, startup=startup)
