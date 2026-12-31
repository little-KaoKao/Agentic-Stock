"""Normalize a visible prefix, including conservative weekly availability."""

from __future__ import annotations

from datetime import date, timedelta
from itertools import groupby
from math import fsum, isfinite


def day(value, field):
    try:
        if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
            raise ValueError
    except ValueError:
        raise ValueError(f"{field}应为有效日期 YYYY-MM-DD") from None
    return value


def number(value, name, minimum=0, maximum=1e15):
    try:
        if isinstance(value, bool):
            raise TypeError
        val = float(value)
        if not (isfinite(val) and minimum <= val <= maximum):
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{name}应为 {minimum:g} 至 {maximum:g} 的有限数值") from None
    return val


def integer(value, name, low, high):
    val = number(value, name, low, high)
    if not val.is_integer():
        raise ValueError(f"{name}应为整数")
    return int(val)


def _row(raw, dt, known):
    fields = ("open", "high", "low")
    out = {"date": dt, "available_date": known}
    if any(raw.get(k) is None for k in fields) and any(raw.get(k) is not None for k in fields):
        raise ValueError(f"{dt} 的开、高、低不全，不能构造 K 线")
    for key in ("close", *fields):
        if raw.get(key) is None and key != "close":
            out[key] = None
        else:
            out[key] = number(raw.get(key), dt + " " + key, 1e-12)
    if out["open"] is not None and (
        out["low"] > min(out["open"], out["close"]) or out["high"] < max(out["open"], out["close"])
    ):
        raise ValueError(f"{dt} 的开盘或收盘超出高低区间")
    volume = raw.get("volume")
    out["volume"] = None if volume is None else number(volume, dt + " 成交量", 0, 1e24)
    return out


def _friday(dt):
    stamp = date.fromisoformat(dt)
    return (stamp + timedelta(days=(4 - stamp.weekday()) % 7)).isoformat()


def _weekly(group, friday):
    head, last = group[0], group[-1]
    row = {
        "date": last["date"],
        "available_date": max(friday, max(b["available_date"] for b in group)),
        "week_start": head["date"],
        "week_end": friday,
        "sessions": len(group),
        "open": head["open"],
        "close": last["close"],
        "volume": (
            fsum(b["volume"] for b in group) if all(b["volume"] is not None for b in group) else None
        ),
        "high": None,
        "low": None,
    }
    if head["high"] is not None:
        for k, func in (("high", max), ("low", min)):
            extreme = func(group, key=lambda b: b[k])
            row[k] = extreme[k]
            row[k + "_date"] = extreme["date"]
    return row


def release_schedule(bars, asof, freeze, period, excluded=None):
    """Compute first visible times without reading prices or later rows.

    Freeze the *observed* prefix, not every belonging date through the cutoff.
    A T+1 NAV normally appends to that prefix. A delayed insertion into an
    already frozen week or earlier bar would change the original drawing.
    """
    planned = []
    first = {}
    for raw in bars:
        dt = day(raw.get("date"), "行情日期")
        if dt > asof:
            break  # Input is ordered. Do not inspect or validate any later observation.
        slot = _friday(dt) if period == "week" else dt
        known = max(slot, day(raw.get("available_date") or dt, "可知日"))
        if known > asof:
            continue
        planned.append((raw, dt, slot, known))
        if freeze:
            first[slot] = min(first.get(slot, known), known)
    # After the pin, append groups only at their first visible release. A
    # report arriving after a later group was drawn cannot be inserted into
    # its history. Simultaneous publications remain a single clock tick.
    latest_allowed = {}
    next_release = asof
    for slot in reversed(first):
        next_release = min(next_release, first[slot])
        latest_allowed[slot] = next_release
    for raw, dt, slot, known in planned:
        if freeze and known > freeze and known > latest_allowed[slot]:
            if excluded is not None:
                excluded.append({"date": dt, "available_date": known})
            continue
        yield raw, dt, known


def visible(bars, asof, freeze, period, excluded=None):
    """Filter once on the same publication clock as single-step replay."""
    out = []
    for raw, dt, known in release_schedule(bars, asof, freeze, period, excluded):
        row = _row(raw, dt, known)
        if out:
            if out[-1]["date"] >= dt:
                raise ValueError("可见行情须严格按日期升序且不重复")
            if (out[-1]["open"] is None) != (row["open"] is None):
                raise ValueError("同一序列不能混用净值与开高低收行情")
        out.append(row)
    if period == "week":
        out = [
            _weekly(list(group), friday)
            for friday, group in groupby(out, key=lambda b: _friday(b["date"]))
            if friday <= asof
        ]
    return out
