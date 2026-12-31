"""On-demand, local-only paper task. No broker, scheduler or order gateway."""

from __future__ import annotations

import re
from datetime import datetime, time

from .etf.calendar import MIN_DATE, due_session, shift, trading_days
from .ledger.common import day
from .ledger.model import sessions
from .ledger.paperbook import (
    fingerprint,
    key,
    lookup,
    open_book,
    publish,
    report,
    set_control,
    weekly,
)
from .ledger.storage import SHANGHAI
from .strategy import VERSION, compare

PAPER_VERSION = "paper/1.0+" + VERSION
MODES = {"raw", "adjusted", "nav", "auto"}
OPTIONS = {"window", "budget", "threshold", "reserve", "fee", "lot", "mode"}


def _now():
    return datetime.now(SHANGHAI)


def _empty(code, book, scenario):
    return {
        "version": PAPER_VERSION,
        "book": book,
        "code": code.upper(),
        "scenario": scenario,
        "asof": None,
        "last_date": None,
        "start": None,
        "params": {},
        "assets": 0.0,
        "cash": 0.0,
        "market": 0.0,
        "units": 0.0,
        "invested": 0.0,
        "fees": 0.0,
        "trades": 0,
        "signals": [],
        "orders": [],
        "ledger": [],
        "pending": [],
        "weekly": [],
        "report": "",
        "warnings": [],
        "rules": [],
        "summary": "",
        "fingerprint": None,
        "scheduled": False,
    }


def _view(code, book, scenario, control, snap, *, added=0, new_orders=0, duplicate=False):
    if control["paused"]:
        state, reason = "paused", "模拟任务已暂停，需主动恢复后才会再次推进。"
    elif control["reason"]:
        state, reason = "frozen", control["reason"]
    elif snap is None:
        state, reason = "ready", "尚未执行模拟，未创建任何委托。"
    else:
        state = "running"
        reason = (
            f"本次已核验。模拟计划从 {snap['start']} 起生效。"
            if snap["scheduled"]
            else "本次已核验，等待下一次手动调用。"
        )
    data = {k: v for k, v in (snap or _empty(code, book, scenario)).items() if not k.startswith("_")}
    return {
        **data,
        "state": state,
        "reason": reason,
        "attempted_asof": control["attempted"],
        "added": added,
        "added_orders": new_orders,
        "duplicate": duplicate,
        "orders_frozen": state in {"frozen", "paused"},
        "automatic": False,
    }


def status(code, *, book="history", base=None, scenario="main", asof=None):
    """For a historical as-of read, return only a previously saved snapshot by that date."""
    ident = key(code, book, scenario)
    if asof is not None:
        day(asof, "模拟截止日")
    with open_book(base, book) as conn:
        control, snap = lookup(conn, ident, asof)
        result = _view(code, book, scenario, control, snap)
        if conn is not None and asof is None:
            result["scenarios"] = [
                row[0].partition("@")[2]
                for row in conn.execute(
                    "SELECT DISTINCT ident FROM controls WHERE instr(ident,?)=1 ORDER BY ident",
                    (code.upper() + "@",),
                )
            ]
        return result


def _toggle(code, book, base, scenario, paused):
    ident = key(code, book, scenario)
    with open_book(base, book, write=True) as conn:
        control, snap = lookup(conn, ident)
        control.update(paused=paused, hold=bool(control["hold"] or paused))
        set_control(
            conn,
            ident,
            paused=paused,
            hold=control["hold"],
            reason=control["reason"],
            attempted=control["attempted"],
        )
        return _view(code, book, scenario, control, snap)


def stop(code, *, book="history", base=None, scenario="main"):
    return _toggle(code, book, base, scenario, True)


def resume(code, *, book="history", base=None, scenario="main"):
    return _toggle(code, book, base, scenario, False)


def _check_grid(rows, begin, due):
    expected = trading_days(begin, due)
    actual = [r.date for r in rows]
    if not actual or actual[-1] != due:
        raise ValueError(f"应有 {due} 的完整价格，现有记录缺失或已过期")
    if actual != expected:
        gap = sorted(set(expected) - set(actual))
        if gap:
            raise ValueError(f"缺少 {gap[0]} 等 {len(gap)} 个沪深交易日价格，待补齐")
        raise ValueError("行情中含有沪深日历以外的日期")


def _clocked(rows, old, asof, hold):
    # If a day was missed, there was no confirmation then. Never turn a
    # missed/paused session into a retroactive fill in the real-time paper book.
    observed = old.get("_clock", {}) if old else {}
    effective = []
    for r in rows:
        if r.date not in observed:
            # Late arrivals can restore a lookback window, but a superseded dip
            # cannot create a fresh order just because it was discovered today.
            observed[r.date] = {
                "available_date": asof,
                "can_buy": r.can_buy and r.date == asof and not hold,
                "signal_allowed": r.date == asof and not hold,
            }
        effective.append(
            {"date": r.date, "open": float(r.price), "close": float(r.close), **observed[r.date]}
        )
    return effective, observed


def _candidate(rows, data, options, *, old, code, book, scenario, asof, first, due, hold, scheduled):
    if old and not old["scheduled"]:
        previous = [r for r in rows if r.date <= old["last_date"]]
        if fingerprint(previous) != old["fingerprint"]:
            raise ValueError("已记账区间的原始价格、可知日或可买状态有变，请另建情景保留原账")
    clock = {}
    if book == "clock" and not scheduled:
        data, clock = _clocked(rows, old, asof, hold)
    computed = compare(data, due if scheduled else first, asof, **options)
    if old and computed["params"] != old["params"]:
        raise ValueError("账本参数已固定，修改规则请使用新情景")
    snap = _empty(code, book, scenario)
    snap.update(
        {
            "start": first,
            "asof": asof,
            "last_date": due,
            "params": computed["params"],
            "next_date": shift(due, 1),
            "scheduled": scheduled,
            "rules": computed["rules"],
            "_clock": clock,
            "fingerprint": fingerprint(rows),
        }
    )
    if scheduled:
        snap.update(
            summary=f"计划已登记，最早从 {first} 开始。启动前的行情不会生成交易。",
            warnings=["当前仅核对了最新行情，尚未入金。"],
        )
    else:
        account = computed["timing"]
        snap.update(
            {
                k: account[k]
                for k in (
                    "assets",
                    "cash",
                    "market",
                    "units",
                    "fees",
                    "trades",
                    "ledger",
                    "pending",
                    "max_drawdown_pct",
                    "profit",
                )
            }
        )
        snap.update(
            {
                "orders": [r for r in account["ledger"] if r["kind"] != "deposit"],
                "signals": computed["signals"],
                "weekly": weekly(computed),
                "invested": computed["invested"],
                "summary": computed["summary"],
                "warnings": computed["warnings"],
                "delta": computed["delta"],
            }
        )
    if book == "clock":
        snap["warnings"].append(
            "实时时钟仅模拟原始 ETF 报价。首次观察按当晚可知，"
            "缺检、暂停或冻结期间不追补成交或昔日回撤信号。未启动系统后台服务。"
        )
    else:
        snap["warnings"].append("历史时钟按当时可见的样本重建。补齐缺口后可恢复区间模拟。")
    return snap


def run(
    bars,
    code,
    asof,
    *,
    start=None,
    book="history",
    source_ok=None,
    expected_date=None,
    base=None,
    scenario="main",
    _source=None,
    **params,
):
    """Advance once. A failed source never authorizes trading the cached last price.

    A clock run requires an explicitly successful fresh update and uses the actual
    Shanghai day. Historical studies use calendar-checked local data by default.
    """
    ident = key(code, book, scenario)
    day(asof, "模拟截止日")
    if start is not None:
        day(start, "模拟起始日")
    if expected_date is not None:
        day(expected_date, "预期行情日")
    if set(params) - OPTIONS:
        raise ValueError("模拟规则包含未支持的参数")
    now = _now()
    if book == "clock" and asof != now.date().isoformat():
        raise ValueError("实时时钟只能按当前上海日期执行")
    if source_ok is not None and not isinstance(source_ok, bool):
        raise ValueError("更新结果需为布尔值")
    with open_book(base, book, write=True) as conn:
        control, old = lookup(conn, ident)
        if old and asof < old["asof"]:
            raise ValueError("旧账不可倒写。历史回看请查询当时的快照，或用另一情景模拟")
        if control["paused"]:
            return _view(code, book, scenario, control, old)

        def freeze(reason):
            reason = f"{reason}。已冻结模拟委托，沿用上次成功快照。"
            if old is None:
                reason = reason.replace("沿用上次成功快照", "尚无成功快照")
            set_control(conn, ident, paused=False, hold=True, reason=reason, attempted=asof)
            return _view(
                code, book, scenario, {"paused": False, "reason": reason, "attempted": asof}, old
            )

        if source_ok is False or (book == "clock" and source_ok is not True):
            return freeze("数据源本次未成功更新")
        if old and old["version"] != PAPER_VERSION:
            return freeze("模拟账本版本变化，请另建情景")
        if old and start and start != old["start"]:
            return freeze("起始日已固定，修改请另建情景")
        options = {**(old["params"] if old else {}), **params}
        if not isinstance(options.get("mode", "auto"), str) or options.get("mode", "auto") not in MODES:
            raise ValueError("模拟价格模式不支持")
        clock = book == "clock"
        if clock:
            if (
                not re.fullmatch(r"(?:SH|SZ)\.ETF\.[0-9]{6}", code.upper())
                or options.get("mode") != "raw"
            ):
                return freeze("实时时钟需使用明确标注 raw 的沪深 ETF 交易行情")
            if start and not old:
                raise ValueError("实时时钟首次启动从下一交易日生效，不能回填起始日")
        if not isinstance(bars, (list, tuple)) or not bars:
            return freeze("数据为空或不是完整日序列")
        try:
            at = (
                now
                if clock
                else datetime.combine(datetime.fromisoformat(asof).date(), time(18), SHANGHAI)
            )
            due = due_session(at)
            if expected_date and expected_date != due:
                return freeze(f"预期日期与沪深日历不符，应为 {due}")
            first = old["start"] if old else (shift(asof, 1) if clock else start)
            if clock and not first:
                return freeze("尚无下一交易日的可靠日历")
            scheduled = bool(clock and first > due)
            if first and first > due and not scheduled:
                return freeze("起始日之后没有可用交易日")
            grid_start = due if scheduled else first
            rows, mode = sessions(bars, grid_start, asof, options.get("mode", "auto"))
            options["mode"] = mode
            _check_grid(rows, grid_start or rows[0].date, due)
            snap = _candidate(
                rows,
                bars,
                options,
                old=old,
                code=code,
                book=book,
                scenario=scenario,
                asof=asof,
                first=first or rows[0].date,
                due=due,
                hold=control["hold"],
                scheduled=scheduled,
            )
            if _source is not None:
                snap["source"] = _source
            snap["report"] = report(snap)
            duplicate = bool(old and due == old["last_date"])
            if duplicate:
                if old["fingerprint"] != snap["fingerprint"]:
                    return freeze("同日来源修订，原始账本保持不变，请另建情景")
                added = added_orders = 0
                snap = old
            else:
                added, added_orders = publish(conn, ident, snap)
        except ValueError as exc:
            return freeze(str(exc).rstrip("。"))
        set_control(conn, ident, paused=False, hold=False, reason="", attempted=asof)
        return _view(
            code,
            book,
            scenario,
            {"paused": False, "reason": "", "attempted": asof},
            snap,
            added=added,
            new_orders=added_orders,
            duplicate=duplicate,
        )


def task(
    symbol="SZ.ETF.159770.CASE",
    asof=None,
    *,
    start=None,
    book="history",
    refresh=False,
    base=None,
    scenario="main",
    **params,
):
    """Refresh/load via the workbench's existing quote provider, then verify and post."""
    from . import quotes

    key(symbol, book, scenario)
    now = _now().date().isoformat()
    if book == "clock" and asof is not None and asof != now:
        raise ValueError("实时时钟不能指定过去或未来日期")
    if asof is not None:
        day(asof, "模拟截止日")
    current = status(symbol, book=book, scenario=scenario, base=base)
    if current["state"] == "paused":
        return current
    try:
        if refresh or book == "clock":
            quotes.refresh(symbol)
        info, bars, _ = quotes.load(symbol)
    except (ValueError, KeyError, TypeError, OSError):
        # Never persist an external exception text: it may contain URLs or credentials.
        return run(
            [],
            symbol,
            asof or now,
            source_ok=False,
            start=start,
            book=book,
            base=base,
            scenario=scenario,
            **params,
        )
    if info["kind"] not in ("ETF", "FUND"):
        raise ValueError("模拟盘只支持 ETF 或场外基金，不以指数点位成交")
    mode = {"raw": "raw", "nav": "nav"}.get(info["adjustment"], "adjusted")
    if params.get("mode", "auto") not in ("auto", mode):
        raise ValueError("模拟价格模式与本地来源不匹配")
    params["mode"] = mode
    if not asof:
        asof = now if book == "clock" or not bars else bars[-1]["date"]
    if (
        start is None
        and not current["start"]
        and book == "history"
        and bars
        and bars[0]["date"] < MIN_DATE.isoformat()
    ):
        start = MIN_DATE.isoformat()
    origin = {
        "symbol": info["id"],
        "provider": info["provider"],
        "basis": info["basis"],
        "refresh": bool(refresh or book == "clock"),
    }
    return run(
        bars,
        symbol,
        asof,
        source_ok=True,
        start=start,
        book=book,
        base=base,
        scenario=scenario,
        _source=origin,
        **params,
    )
