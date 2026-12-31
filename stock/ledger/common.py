"""Monetary and dated cash-flow helpers. Only explicit external flows enter XIRR."""

from __future__ import annotations

import itertools
import math
import os
import re
from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

D = Decimal
ZERO = D(0)
ONE = D(1)
CENT = D("0.01")
MAX_VALUE = D("1000000000000")
ROOT = Path(__file__).resolve().parents[2]


def account_dir(base=None) -> Path:
    target = (
        Path(base)
        if base is not None
        else Path(os.environ.get("STOCK_DATA_DIR") or ROOT / "data") / "accounts"
    ).resolve()
    if not target.is_relative_to(ROOT) or target == ROOT or target.is_relative_to(ROOT / "个人文件背景"):
        raise ValueError("账本目录应在工作台内，并与原始资料分开")
    return target


def day(value, field="日期") -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError(f"{field}请按 YYYY-MM-DD 填写")
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise ValueError(f"{field}不是有效日期") from exc


def number(value, label, *, minimum=ZERO, maximum=MAX_VALUE) -> Decimal:
    if value is None or isinstance(value, bool):
        raise ValueError(f"{label}缺失或非数字")
    text = str(value).strip()
    if len(text) > 40 or not re.fullmatch(
        r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,3})?", text
    ):
        raise ValueError(f"{label}应为有限数字")
    try:
        n = D(text)
    except InvalidOperation as exc:
        raise ValueError(f"{label}应为有限数字") from exc
    if not n.is_finite() or n < minimum or n > maximum:
        raise ValueError(f"{label}应介于 {minimum} 和 {maximum} 之间")
    return n


def integer(value, label, low, high) -> int:
    n = number(value, label, minimum=D(low), maximum=D(high))
    if n != int(n):
        raise ValueError(f"{label}应为整数")
    return int(n)


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def amount(value: Decimal) -> float:
    return float(money(value))


def decimal_num(value: Decimal, places=8) -> float:
    return round(float(value), places)


def percent(value: Decimal) -> float:
    return decimal_num(value * 100, 6)


def xirr(flows) -> tuple[float | None, str | None]:
    """Return annualized percent ACT/365, suppressing non-conventional cash flows.

    Same-day amounts are netted before counting sign changes. With one change
    there is a unique positive discount factor. Other patterns are left
    unresolved rather than using an arbitrary starting guess to select a root.
    """
    by_day = defaultdict(Decimal)
    for when, flow in flows:
        by_day[day(when, "现金流日期")] += D(str(flow))
    rows = [(date.fromisoformat(d), float(v)) for d, v in sorted(by_day.items()) if v]
    if len(rows) < 2:
        return None, "同日合并后少于两个有效现金流日期，无法年化。"
    signs = [value > 0 for _, value in rows]
    changes = sum(a != b for a, b in itertools.pairwise(signs))
    if not changes:
        return None, "现金流需同时包含投入和回收。"
    if changes > 1:
        return None, "现金流多次变号，无法确认 XIRR 有唯一解，未选择任意一个根。"
    if signs[0]:
        rows = [(d, -v) for d, v in rows]
    offsets = [((d - rows[0][0]).days / 365, v) for d, v in rows]

    def npv(y):
        # y = log(1 + r). A common scale keeps the exponential non-positive.
        base = 0 if y >= 0 else offsets[-1][0]
        return math.fsum(value * math.exp((base - offset) * y) for offset, value in offsets)

    left, right = -18.0, 18.0
    if npv(left) < 0 or npv(right) > 0:
        return None, "年化结果超出可稳定显示的范围，宜看实际盈亏。"
    for _ in range(90):
        mid = (left + right) / 2
        val = npv(mid)
        if val == 0:
            left = right = mid
            break
        if val > 0:
            left = mid
        else:
            right = mid
    return round(math.expm1((left + right) / 2) * 100, 6), None
