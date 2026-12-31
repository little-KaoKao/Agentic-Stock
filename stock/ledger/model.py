"""No-network accounting model shared by a research run and the paper clock."""

from __future__ import annotations

from dataclasses import dataclass, field

from .common import CENT, ONE, ZERO, D, amount, day, decimal_num, money, number, percent, xirr


@dataclass(frozen=True)
class Session:
    date: str
    available: str
    close: D
    price: D
    can_buy: bool
    known: bool
    signal_allowed: bool = True


def sessions(bars, start, end, mode):
    """Filter the study window before inspecting any price after the cutoff."""
    if start is not None:
        day(start, "起始日")
    if end is not None:
        day(end, "截止日")
    if start and end and start > end:
        raise ValueError("起始日不能晚于截止日")
    if mode not in ("auto", "adjusted", "raw", "nav"):
        raise ValueError("mode 仅支持 auto、adjusted、raw、nav")
    visible = []
    prev_date = prev_available = ""
    for i, row in enumerate(bars, 1):
        if not isinstance(row, dict):
            raise ValueError(f"第 {i} 行行情应为对象")  # noqa: TRY004 - public validation error
        d = day(row.get("date"), f"第 {i} 行所属日")
        if (start and d < start) or (end and d > end):
            continue
        known = row.get("available_date") not in ("", None)
        available = day(row["available_date"], f"{d} 公布日") if known else d
        if available < d:
            raise ValueError(f"{d} 公布日早于所属日")
        if d <= prev_date:
            raise ValueError(f"{d} 行情日期重复或未升序")
        if available < prev_available:
            raise ValueError(f"{d} 公布日倒序，不能确定当时可见的连续行情")
        prev_date, prev_available = d, available
        if end and available > end:
            continue
        if row.get("distribution_event"):
            raise ValueError(f"{d} 可能有分红或份额折算，当前模型未重建该事件，请缩短区间")
        visible.append((d, available, known, row))
    if not visible:
        raise ValueError("区间内没有截至当时可用的行情或净值")
    if mode == "auto":
        mode = (
            "nav"
            if all(row.get(k) is None for *_, row in visible for k in ("open", "high", "low"))
            else "adjusted"
        )
    selected = []
    for d, available, known, row in visible:
        close = number(row.get("close"), f"{d} 收盘或净值", minimum=D("1e-8"), maximum=D("1e8"))
        if mode == "nav":
            if any(row.get(k) is not None for k in ("open", "high", "low")):
                raise ValueError(f"{d} 含场内行情字段，不能作为单一场外净值序列")
            price = close
        else:
            floor = D("0.001") if mode == "raw" else D("1e-8")
            price = number(row.get("open"), f"{d} 开盘价", minimum=floor, maximum=D("1e8"))
        can_buy = row.get("can_buy", True)
        if not isinstance(can_buy, bool):
            raise ValueError(f"{d} 可申购标记 can_buy 只能为 true 或 false")  # noqa: TRY004 - public validation error
        if mode != "nav" and row.get("volume") is not None:
            can_buy &= number(row["volume"], f"{d} 成交量", maximum=D("1e18")) > 0
        enabled = row.get("signal_allowed", True)
        if not isinstance(enabled, bool):
            raise ValueError(f"{d} 信号有效标记应为布尔值")  # noqa: TRY004 - public validation error
        selected.append(Session(d, available, close, price, can_buy, known, enabled))
    return selected, mode


def fill(cap: D, price: D, rate: D, mode: str, lot: int):
    """Return quantity, net purchase and fee, all capped by committed cash."""
    cap = money(cap)
    if mode == "raw":
        size = D(lot)
        # Test the actual booked cents. Rounding the fee only after truncating
        # the number of lots can wrongly reject an affordable last lot.
        low, high = 0, int((cap + CENT) / price / size) + 1
        while low + 1 < high:
            middle = (low + high) // 2
            net = money(middle * size * price)
            if net + money(net * rate) <= cap:
                low = middle
            else:
                high = middle
        net = money(low * size * price)
        return (low * size, net, money(net * rate)) if net > 0 else (ZERO, ZERO, ZERO)
    net = money(cap / (ONE + rate))
    quantity = net / price
    if mode == "nav":
        quantity = money(quantity)
    return (quantity, net, cap - net) if quantity > 0 else (ZERO, ZERO, ZERO)


@dataclass
class Order:
    signal_date: str
    reason: str
    budget: D
    kind: str
    source_date: str

    def entry(
        self, account, status, *, date=None, price=None, quantity=ZERO, net=ZERO, fee=ZERO, note=None
    ):
        after = self.kind == "drop"
        is_nav = account.mode == "nav"
        when = "净值公布后" if is_nav else "收盘后"
        if not after:
            when = "受理前" if is_nav else "开盘前"
        executed = "按受理日净值" if is_nav else "开盘"
        return {
            "id": f"{account.key}-{self.kind}-{self.source_date}",
            "kind": self.kind,
            "date": date or self.signal_date,
            "signal_date": self.signal_date,
            "signal_time": when,
            "observation_date": self.source_date if after else None,
            "execution_time": executed if status == "已成交" else None,
            "execution_date": date if status == "已成交" else None,
            "action": ("加仓" if after else "定投") if self.kind != "deposit" else "入金",
            "reason": self.reason if not note else f"{self.reason}。{note}",
            "price": float(price) if price is not None else None,
            "quantity": decimal_num(quantity, 12),
            "amount": amount(net),
            "planned": amount(self.budget),
            "fee": amount(fee),
            "cash": amount(account.cash),
            "units": decimal_num(account.units, 12),
            "status": status,
        }


@dataclass
class Account:
    key: str
    name: str
    mode: str
    lot: int
    rate: D
    cash: D = ZERO
    units: D = ZERO
    fees: D = ZERO
    nav: D = ONE
    previous: D = ZERO
    max_dd: D = ZERO
    peak: D = ONE
    trades: int = 0
    market: D = ZERO
    queue: list = field(default_factory=list)
    ledger: list = field(default_factory=list)
    exposure: D = ZERO
    peak_date: str | None = None
    dd_start: str | None = None
    trough_date: str | None = None
    recovery_date: str | None = None
    recovery_target: D = ONE

    @property
    def free_cash(self):
        return self.cash - sum((o.budget for o in self.queue), ZERO)

    def deposit(self, d, budget, reason="每月首个样本日等额入金"):
        self.cash += budget
        order = Order(d, reason, budget, "deposit", d)
        row = order.entry(self, "已入账", date=d, net=budget)
        row.update(execution_time=row["signal_time"], execution_date=d)
        self.ledger.append(row)

    def place(self, when, limit, kind, reason, observed):
        if limit < 0 or limit > self.free_cash:
            raise ArithmeticError("模拟订单超出可用现金")
        order = Order(when, reason, limit, kind, observed)
        if limit < CENT:
            self.ledger.append(order.entry(self, "未成交", note="没有可用预留金"))
        else:
            self.queue.append(order)

    def execute(self, bar):
        if not bar.can_buy:
            return
        for order in self.queue:
            if order.kind == "drop" and order.signal_date >= bar.date:
                raise ArithmeticError("收盘后信号不能按当日价格执行")
            quantity, net, fee = fill(order.budget, bar.price, self.rate, self.mode, self.lot)
            if not quantity:
                self.ledger.append(
                    order.entry(
                        self,
                        "未成交",
                        date=bar.date,
                        price=bar.price,
                        note="预算不足最小申购单位，本笔现金保留",
                    )
                )
                continue
            self.cash -= net + fee
            self.units += quantity
            self.fees += fee
            self.trades += 1
            if self.cash < 0 or net + fee > order.budget:
                raise ArithmeticError("模拟账本现金守恒失败")
            self.ledger.append(
                order.entry(
                    self, "已成交", date=bar.date, price=bar.price, quantity=quantity, net=net, fee=fee
                )
            )
        self.queue.clear()

    def mark(self, bar, inflow):
        self.market = self.units * bar.close
        assets = self.cash + self.market
        # External deposits arrive before the session, including day one.
        self.nav *= assets / (self.previous + inflow)
        self.previous = assets
        self.exposure += self.market / assets
        if self.peak_date is None:
            self.peak_date = bar.date
        if self.nav >= self.peak:
            self.peak, self.peak_date = self.nav, bar.date
        dd = ONE - self.nav / self.peak
        if dd > self.max_dd:
            self.max_dd, self.dd_start, self.trough_date = dd, self.peak_date, bar.date
            self.recovery_target, self.recovery_date = self.peak, None
        elif self.trough_date and not self.recovery_date and self.nav >= self.recovery_target:
            self.recovery_date = bar.date

    def snapshot(self, flows, invested, end, n):
        equity = amount(self.previous)
        irr, why = xirr([*flows, (end, money(self.previous))])
        pending = [
            order.entry(self, "待成交", note="截至期末没有后续可受理日，仍计现金")
            for order in self.queue
        ]
        return {
            "name": self.name,
            "assets": equity,
            "market": amount(self.market),
            "cash": amount(self.cash),
            "units": decimal_num(self.units, 12),
            "fees": amount(self.fees),
            "trades": self.trades,
            "profit": amount(self.previous - invested),
            "return_pct": percent((self.previous - invested) / invested),
            "twr_pct": percent(self.nav - ONE),
            "max_drawdown_pct": percent(self.max_dd),
            "drawdown_start": self.dd_start,
            "drawdown_trough": self.trough_date,
            "recovery_date": self.recovery_date,
            "xirr_pct": irr,
            "xirr_note": why,
            "avg_exposure_pct": percent(self.exposure / n),
            "ledger": self.ledger + pending,
            "pending": pending,
        }
