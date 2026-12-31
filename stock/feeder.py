"""Cash comparison across two classes of the same feeder, using observed unadjusted unit NAV.

This is a retrospective, single purchase held until the selected date. Nothing is
placed in a user's account, and accrued operating and class fees stay in NAV.
"""

from __future__ import annotations

from datetime import date

from .base import digest, iso, today
from .etf.calendar import is_open, shift
from .ledger.common import D, money, number
from .quotes import load

CLASSES = {"A": "OF.FUND.016440.A", "C": "OF.FUND.016441.C"}
SHEET = "2026-05-29"
PRODUCT = {
    "name": "华夏中证红利质量 ETF 发起式联接",
    "document": SHEET,
    "url": "https://www.chinaamc.com/upload/resources/file/2026/05/29/f0abe5fcb882492e94d6f8c2ae54a5bf.pdf#page=74",
    "etf_url": "https://www.chinaamc.com/upload/resources/file/2026/05/29/c1e4732b0a694e5fa2dce3813f93536a.pdf",
    "a_url": "https://www.chinaamc.com/upload/resources/file/2026/05/29/b20a2033ceb248429065e99dd81e4fad.pdf",
    "c_url": "https://www.chinaamc.com/upload/resources/file/2026/05/29/0103679114654db7aec54c83d2164de7.pdf",
    "target": "SZ.ETF.159758",
    "index": "CSI.INDEX.931468",
    "target_name": "红利质量 ETF 华夏",
    "index_name": "中证红利质量",
    "relationship": "联接基金主要投资目标 ETF，通常至少占净资产 90%。目标 ETF 跟踪 931468，与 932315 是两条指数。",
    "purchase": "A 类按含费申购金额分档。低于 100 万元为 1.20%，100 万至不足 200 万元为 0.90%，200 万至不足 500 万元为 0.60%，500 万元及以上每笔 1,000 元。C 类无申购费。",
    "redemption": "A、C 持有不足 7 天按 1.50%，7 天至不足 30 天按 0.50%，满 30 天按 0%。",
    "accrual": "管理费率 0.15%/年、托管费率 0.05%/年，计费基数扣除目标 ETF 对应部分。C 类销售服务费率 0.30%/年，A 类无此项。运作费和销售服务费已反映在单位净值中。",
}
VERSION = "class-cash/1.0"


def front(amount, discount):
    if amount >= 5_000_000:
        return D("1000.00"), None, None
    standard = D("1.20") if amount < 1_000_000 else D("0.90") if amount < 2_000_000 else D("0.60")
    rate = standard * discount / 100
    fee = amount - money(amount / (1 + rate / 100))
    return fee, standard, rate


def redemption(days):
    return D("1.50") if days < 7 else D("0.50") if days < 30 else D("0")


def compare(start=None, end=None, amount=10000, discount=100, revisions=None):
    start = iso(start or SHEET)
    end = iso(end or today())
    if start < SHEET or end <= start or end > today():
        raise ValueError(f"费率试算从已核对的 {SHEET} 文件开始，请选择有效区间。")
    budget = number(amount, "试算金额", minimum=D(1), maximum=D("100000000"))
    factor = number(discount, "申购费折后比例", maximum=D(100))
    if budget != money(budget) or factor != money(factor):
        raise ValueError("金额与费率比例最多保留两位小数。")
    if revisions is not None and (
        not isinstance(revisions, (tuple, list))
        or len(revisions) != 2
        or any(type(v) is not int or v < 1 for v in revisions)
    ):
        raise ValueError("需要 A 类、C 类各一个净值版本。")
    values, sources = {}, {}
    for i, (k, uid) in enumerate(CLASSES.items()):
        m, bars, rev = load(uid, revisions[i] if revisions else None)
        visible = [
            b
            for b in bars
            if start <= b["date"] <= end and (b.get("available_date") or b["date"]) <= end
        ]
        if any(b.get("distribution_event") for b in visible):
            raise ValueError("所选期间包含分红或拆分，不能直接按单位净值计算。")
        values[k] = {
            b["date"]: D(str(b["close"]))
            for b in visible
            if b.get("can_buy", True) and is_open(date.fromisoformat(b["date"]))
        }
        sources[k] = {
            "symbol": uid,
            "name": m["name"],
            "revision": rev,
            "provider": m["provider"],
            "url": m["url"],
            "digest": digest(visible),
            "count": len(visible),
            "basis": m["basis"],
        }
    common = sorted(values["A"].keys() & values["C"].keys())
    if len(common) < 2:
        raise ValueError("需要两个及以上均有 A、C 类净值的可受理交易日。")
    first, last = common[0], common[-1]
    c1, c2 = shift(first, 1), shift(last, 1)
    if not c1 or not c2:
        raise ValueError("已核实交易日历不足，不能推算确认时间。")
    days = (date.fromisoformat(c2) - date.fromisoformat(c1)).days
    sell_rate = redemption(days)
    results = {}
    shares = {}
    for k, series in values.items():
        fee, standard, rate = front(budget, factor) if k == "A" else (D(0), D(0), D(0))
        qty = money((budget - fee) / series[first])
        if qty < 1:
            raise ValueError("申购后不足一份，无法按普通整笔赎回示例计算。")
        shares[k] = qty
        gross = money(qty * series[last])
        redemption_cost = money(gross * sell_rate / 100)
        final = gross - redemption_cost
        results[k] = {
            "standard_pct": float(standard) if standard is not None else None,
            "actual_pct": float(rate) if rate is not None else None,
            "front_fee": float(fee),
            "shares": float(qty),
            "entry": float(series[first]),
            "exit": float(series[last]),
            "gross": float(gross),
            "redemption_pct": float(sell_rate),
            "redemption_fee": float(redemption_cost),
            "cash": float(final),
            "net_pct": float(100 * (final / budget - 1)),
        }
    curve = [
        {
            "date": d,
            **{k: float(money(shares[k] * v[d])) for k, v in values.items()},
            **{k + "_nav": float(v[d]) for k, v in values.items()},
        }
        for d in common
    ]
    delta = money(D(str(results["A"]["cash"])) - D(str(results["C"]["cash"])))
    sign = "多" if delta > 0 else "少"
    summary = (
        f"相同金额申购、同日全部赎回，A 类试算到手比 C 类{sign} {abs(delta):,.2f} 元。"
        if delta
        else "本区间按所设费率计算，两类的试算赎回到手金额相同。"
    )
    summary += "结果取决于这段净值路径、费率与持有天数。"
    warnings = [
        "用披露的单位净值作事后情景试算。选择的日期若无共同受理样本，起点顺延，终点前移。未核实逐日限额、暂停、优惠和摆动定价。",
        "以申购、赎回各自下一交易日间隔估算持有天数。实际按登记确认及适用费率计算，临近 7、30 天时需特别核对。",
        "曲线是申购后份额乘单位净值，未扣最终赎回费。到手金额另扣估算赎回费。日净值不代表提交申请时已知价格。",
        f"统一使用 {SHEET} 招募说明书的费率表，缺少逐日费率变更证据。折后比例只影响 A 类比例申购费，不改变大额固定费用。",
    ]
    return {
        "version": VERSION,
        "product": PRODUCT,
        "sources": sources,
        "start": first,
        "end": last,
        "requested_start": start,
        "requested_end": end,
        "revisions": [x["revision"] for x in sources.values()],
        "amount": float(budget),
        "discount": float(factor),
        "holding_days": days,
        "results": results,
        "delta": float(delta),
        "summary": summary,
        "curve": curve,
        "warnings": warnings,
    }
