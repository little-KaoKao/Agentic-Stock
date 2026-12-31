"""One deposit calendar, five preset weekly purchase dates, no price signals."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from datetime import date, timedelta
from statistics import median

from .ledger.common import CENT, ZERO, D, amount, integer, money, number, percent
from .ledger.model import Account, sessions

VERSION = "weekly-deposit/1.0"
DAYS = ("mon", "tue", "wed", "thu", "fri")
NAMES = ("周一", "周二", "周三", "周四", "周五")
WEEK = timedelta(days=7)


def _monday(stamp):
    d = date.fromisoformat(stamp)
    return d + timedelta(days=(-d.weekday()) % 7)


def _run(rows, first, last, cash, rate, mode, lot, *, complete=False):
    """Calendar events create commitments even in a week with no exchange session."""
    prices = {b.date: b for b in rows}
    plans = [Account(key, name, mode, lot, rate) for key, name in zip(DAYS, NAMES, strict=True)]
    flows, curve = [], []
    added = ZERO
    for n in range((last - first).days + 1):
        weekday = n % 7
        stamp = (first + timedelta(days=n)).isoformat()
        if weekday == 0:
            flows.append((stamp, -cash))
            added += cash
            for plan in plans:
                plan.deposit(stamp, cash, "每个自然周一等额入金，节假日也到账")
        if weekday <= 4:
            plan = plans[weekday]
            plan.place(stamp, plan.free_cash, "weekly", f"预先约定每{plan.name}投入未占用现金", stamp)
        bar = prices.get(stamp)
        if not bar:
            continue
        values = []
        for plan in plans:
            plan.execute(bar)
            if complete:
                plan.mark(bar, added)
                values.append(money(plan.previous))
        if complete:
            avg = sum(values) / 5
            curve.append(
                {
                    "date": stamp,
                    "invested": amount(cash * len(flows)),
                    "close": float(bar.close),
                    **{key: amount(x) for key, x in zip(DAYS, values, strict=True)},
                    **{key + "_gap": amount(x - avg) for key, x in zip(DAYS, values, strict=True)},
                }
            )
        added = ZERO
    invested = cash * len(flows)
    amounts = [money(p.units * rows[-1].close + p.cash) for p in plans]
    top = max(amounts)
    ranks = [1 + sum(x > total for x in amounts) for total in amounts]
    average = sum(amounts) / 5
    summary = {
        "start": first.isoformat(),
        "end": last.isoformat(),
        "valued": rows[-1].date,
        "weeks": len(flows),
        "invested": amount(invested),
        "assets": [amount(x) for x in amounts],
        "highest": [p.name for p, total in zip(plans, amounts, strict=True) if total == top],
        "thu_rank": ranks[3],
        "thu_gap": amount(amounts[3] - average),
        "spread": amount(top - min(amounts)),
    }
    if not complete:
        return summary
    accounts = []
    for i, plan in enumerate(plans):
        snap = plan.snapshot(flows, invested, summary["end"], len(rows))
        entries = [x for x in snap["ledger"] if x["kind"] == "weekly"]
        executed = [x for x in entries if x["status"] == "已成交"]
        snap.update(
            key=plan.key,
            rank=ranks[i],
            gap=amount(amounts[i] - average),
            delayed=sum(x["execution_date"] > x["signal_date"] for x in executed),
            missed=sum(x["status"] == "未成交" for x in entries),
            unscheduled=len(flows) - len(entries),
        )
        if snap["assets"] != summary["assets"][i] or not (0 <= snap["unscheduled"] <= 1):
            raise ArithmeticError("周定投资产或排程不一致")
        accounts.append(snap)
    return {**summary, "accounts": accounts, "curve": curve, "days": len(rows)}


def _checks(rows, first, last, cash, rate, mode, lot, weeks):
    """Reset every run. Keep the Friday cutoff even when Friday is a holiday."""
    stamps = [r.date for r in rows]
    windows, annual, skipped = [], [], []

    def window(a, b):
        i = bisect_left(stamps, a.isoformat())
        j = bisect_right(stamps, b.isoformat())
        if i == j or stamps[j - 1] < (b - timedelta(days=b.weekday())).isoformat():
            return None
        return _run(rows[i:j], a, b, cash, rate, mode, lot)

    for year in range(first.year, last.year + 1):
        start = max(first, _monday(f"{year}-01-01"))
        end = min(last, date(year, 12, 31))
        j = bisect_right(stamps, end.isoformat())
        if j and stamps[j - 1] >= start.isoformat():
            annual.append(window(start, date.fromisoformat(stamps[j - 1])))
    start = first
    while start + weeks * WEEK - timedelta(days=3) <= last:
        end = start + weeks * WEEK - timedelta(days=3)
        row = window(start, end)
        if row:
            windows.append(row)
        else:
            skipped.append(
                {"start": start.isoformat(), "end": end.isoformat(), "reason": "末周没有可见估值"}
            )
        start += 4 * WEEK
    gaps = [x["thu_gap"] for x in windows]
    return annual, {
        "weeks": weeks,
        "stride": 4,
        "count": len(windows),
        "skipped": skipped,
        "sole_top": sum(x["highest"] == ["周四"] for x in windows),
        "shared_top": sum("周四" in x["highest"] and len(x["highest"]) > 1 for x in windows),
        "median_gap": amount(median(D(str(g)) for g in gaps)) if gaps else None,
        "positive": sum(g > 0 for g in gaps),
        "negative": sum(g < 0 for g in gaps),
        "rows": windows,
    }


def compare(bars, start=None, end=None, *, budget=500, fee=0.05, mode="auto", lot=100, weeks=26):
    cash = number(budget, "每周入金", minimum=CENT, maximum=D("100000000"))
    if money(cash) != cash:
        raise ValueError("每周入金最多保留两位小数")
    charge = number(fee, "费率", maximum=D("100"))
    if charge != round(charge, 6):
        raise ValueError("费率最多六位小数")
    rate = charge / 100
    lot = integer(lot, "交易单位", 1, 1000000)
    weeks = integer(weeks, "窗口周数", 4, 104)
    rows, mode = sessions(bars, start, end, mode)
    weekends = [b for b in rows if date.fromisoformat(b.date).weekday() > 4]
    if weekends and (mode != "nav" or any(b.can_buy for b in weekends)):
        raise ValueError("周末只允许明确标记不可申购的场外净值，不能作为可办理的交易日。")
    first = _monday(rows[0].date)
    last = date.fromisoformat(rows[-1].date)
    if first > last:
        raise ValueError("首个样本日后没有到达周一，请扩大区间。")
    if (last - first).days > 366 * 30:
        raise ValueError("为便于逐期复核，请将定投日实验限定在 30 年内。")
    sample_start = rows[0].date
    rows = [b for b in rows if b.date >= first.isoformat()]
    result = _run(rows, first, last, cash, rate, mode, lot, complete=True)
    annual, rolling = _checks(rows, first, last, cash, rate, mode, lot, weeks)
    high = "、".join(result["highest"])
    summary = (
        f"这段历史中，{high}的期末总资产最高。五个计划最多相差 {result['spread']:,.2f} 元。"
        f"周四排第 {result['thu_rank']}，与五日平均相比{_signed(result['thu_gap'])}。"
    )
    if rolling["count"]:
        summary += (
            f"换 {rolling['count']} 个起点，每次投 {weeks} 周，周四单独最高 {rolling['sole_top']} 次，"
            f"并列最高 {rolling['shared_top']} 次。窗口有重叠，不能当成独立胜率。"
            if weeks > 4
            else f"在 {rolling['count']} 个 {weeks} 周窗口中，周四单独最高 {rolling['sole_top']} 次，"
            f"并列最高 {rolling['shared_top']} 次。"
        )
    else:
        summary += f"缺少可核对的完整 {weeks} 周窗口，暂不能检验起点影响。"
    condition = {
        "nav": "按未知的可受理日单位净值申购，份额四舍五入至百分之一份。未核对渠道限购、开放日和确认时差。",
        "raw": f"按开盘价、每手 {lot} 份向下取整。未计分红、折算、最低佣金与滑点。",
        "adjusted": "按复权或归一化开盘价格，允许碎份额。不能据此还原真实交易。",
    }[mode]
    warnings = [
        "教学模拟，只检验所选样本。历史排名不代表未来，不能据此选出固定最优扣款日。",
        condition,
        "以有样本且可买的日期近似办理日。缺少行情、休市和暂停可能都会触发顺延。",
    ]
    if any(not b.known for b in rows):
        warnings.append("缺少部分历史公布日期，按所属日盘后可知作事后重建。")
    if any(date.fromisoformat(b.date).weekday() > 4 for b in rows):
        warnings.append("所属日为周末的净值只用于估值，没有排单或成交。")
    if (last - first).days < 365:
        warnings.append("不足一年的 XIRR 可能放大短期波动。先比较期末金额。")
    if last.weekday() < 4:
        warnings.append("最后一周未结束，未到扣款日的预算保留现金。")
    if rolling["skipped"]:
        warnings.append(f"有 {len(rolling['skipped'])} 个窗口末周没有估值，已单列。")
    return {
        **result,
        "version": VERSION,
        "requested_start": start,
        "requested_end": end,
        "sample_start": sample_start,
        "last_available": rows[-1].available,
        "params": {
            "budget": amount(cash),
            "fee": percent(rate),
            "mode": mode,
            "lot": lot,
            "weeks": weeks,
        },
        "annual": annual,
        "rolling": rolling,
        "summary": summary,
        "warnings": warnings,
        "rules": [
            "以首个可见样本当日或之后的第一个周一为起点，末个可见估值所属日为终点。五个账户每个自然周一盘前等额入金，节假日也计入。",
            "按约定的日历日预先排单，用全部未占用现金。休市或不可买顺延至有记录的首个可办理日。延至下一周的订单逐笔成交，不合并或重复使用预留款。",
            "每笔预算含手续费。整手余款及不足一手而未成交的现金留至下次排单。现金不计息，未成交部分计入总资产，期末按最后收盘或单位净值估值。",
            "XIRR 使用周一实际入金和期末资产。最大回撤按逐日剔除外部入金的组合净值计算，无行情时的入金在下一估值日合并剔除。",
            f"每个自然年单独从区间内首个周一开始，到该年最后一条样本结束，首尾年份可能不完整。另从实验起点每隔四周重新开始，至第 {weeks} 周周五。都从零持仓重算。",
            "滚动窗口使用截止周五所属的最近估值，末周完全无估值则跳过。净值可能随后才公布，为事后核对。名次按分比较，同额并列。五日平均指五个账户期末总资产的算术平均。",
        ],
    }


def _signed(n):
    if n == 0:
        return "持平"
    return ("多 " if n > 0 else "少 ") + f"{abs(n):,.2f} 元"
