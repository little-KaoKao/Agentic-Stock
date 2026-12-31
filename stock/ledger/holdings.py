"""Strict transaction CSV and moving-average book. Never interpolates missing prices."""

from __future__ import annotations

import csv
import io
import re
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date

from .common import ZERO, D, amount, day, decimal_num, money, number, xirr
from .storage import timestamp

HEADER = ["流水号", "日期", "类型", "标的", "名称", "份额", "金额", "费用", "净值"]
FIELDS = ("id", "date", "action", "code", "name", "units", "amount", "fee", "price")
ACTIONS = {"入金", "出金", "申购", "赎回", "分红", "费用", "估值"}
CASH_ACTIONS = {"入金", "出金", "费用"}
ALIASES = {"买入": "申购", "卖出": "赎回", "现金分红": "分红"}
MAX_BYTES = 8 * 1024 * 1024
MAX_ROWS = 20000
SYMBOL = re.compile(
    r"(?:(?:CSV\.)?(?:SH|SZ)\.ETF\.[0-9]{6}|(?:CSV\.)?OF\.FUND\.[0-9]{6}\.[A-Z0-9]{1,10}"
    r"|CSV\.OTHER\.(?:ETF|FUND)\.[A-Z0-9_-]{1,24}(?:\.[A-Z0-9]{1,10})?)"
)


def csv_text(text):
    if isinstance(text, bytes):
        try:
            text = text.decode("utf-8-sig")
        except UnicodeError as exc:
            raise ValueError("CSV 请另存为 UTF-8 编码") from exc
    if not isinstance(text, str):
        raise ValueError("应提交 CSV 文本")  # noqa: TRY004 - public validation error
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise ValueError("CSV 超过 8 MiB，请分批导入")
    return text.removeprefix("\ufeff")


FIELD_LIMIT = D("1000000000")


def _field_number(text, name, digits, *, positive=False, bound=FIELD_LIMIT):
    if not text:
        raise ValueError(f"{name}缺失" + ("，请明确填写 0 或实际费用" if name == "费用" else ""))
    value = number(text, name, minimum=D(1).scaleb(-digits) if positive else ZERO, maximum=bound)
    if value != round(value, digits):
        raise ValueError(f"{name}最多 {digits} 位小数")
    return format(value.normalize(), "f") if value else "0"


def _parse_row(fields, sample, today):
    if len(fields) != len(FIELDS):
        raise ValueError("必须有九列，请检查逗号与空白列")
    r = dict(zip(FIELDS, (v.strip() for v in fields)))
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", r["id"]):
        raise ValueError("流水号请用 1 至 64 个字母、数字或 . _ -，以字母或数字开头")
    if r["id"].upper().startswith("DEMO-") != sample:
        raise ValueError("DEMO- 流水号仅供隔离的虚拟样例使用")
    if day(r["date"], "流水日期") > today:
        raise ValueError("个人确认流水不能晚于今天")
    r["action"] = kind = ALIASES.get(r["action"], r["action"])
    if kind not in ACTIONS:
        raise ValueError("类型应为入金、出金、申购、赎回、分红、费用或估值")
    if kind in CASH_ACTIONS:
        if r["code"] or r["name"]:
            raise ValueError("入金、出金或账户费用不应填写标的和名称")
    else:
        r["code"] = r["code"].upper()
        if not SYMBOL.fullmatch(r["code"]):
            raise ValueError("标的应含市场、类型、代码和场外份额类别，例如 OF.FUND.460300.A")
        if (
            not r["name"]
            or len(r["name"]) > 80
            or r["name"][0] in "=+-@"
            or any(ord(c) < 32 or c in "<>" for c in r["name"])
        ):
            raise ValueError("名称缺失、过长或包含不支持的字符")
    if kind in ("申购", "赎回"):
        r["units"] = _field_number(r["units"], "份额", 8, positive=True)
    elif r["units"]:
        raise ValueError("只有申购和赎回填写份额")
    if kind == "估值":
        r["price"] = _field_number(r["price"], "净值", 8, positive=True, bound=D("1000000"))
        if r["amount"] or r["fee"]:
            raise ValueError("估值只填净值，金额和费用列应留空")
    else:
        if r["price"]:
            raise ValueError("仅估值行填写净值")
        r["amount"] = _field_number(r["amount"], "金额", 2, positive=True)
        if kind in CASH_ACTIONS:
            if r["fee"] and D(_field_number(r["fee"], "费用", 2)):
                raise ValueError("请将账户费用单列为类型“费用”，金额填实际扣款")
            r["fee"] = "0"
        else:
            r["fee"] = _field_number(r["fee"], "费用", 2)
            if kind in ("赎回", "分红") and D(r["fee"]) > D(r["amount"]):
                raise ValueError("费用不能超过赎回额或分红额")
    return r


def parse(text, *, sample=False):
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    errors, valid = [], []
    today = timestamp()[:10]
    try:
        header = next(reader, [])
        if [h.strip() for h in header] != HEADER:
            return [], [{"line": 1, "message": "列名或顺序不符，请使用模板 " + ",".join(HEADER)}]
        while True:
            line = reader.line_num + 1
            fields = next(reader, None)
            if fields is None:
                break
            if not fields or (len(fields) == 1 and not fields[0].strip()):
                continue
            if len(valid) + len(errors) >= MAX_ROWS:
                errors.append({"line": line, "message": f"每批最多 {MAX_ROWS} 行，请拆分"})
                break
            try:
                valid.append((line, _parse_row(fields, sample, today)))
            except ValueError as exc:
                errors.append({"line": line, "message": str(exc)})
                if len(errors) >= 50:
                    break
    except csv.Error:
        errors.append({"line": reader.line_num or 1, "message": "CSV 引号、换行或单列长度错误"})
    if not valid and not errors:
        errors.append({"line": 2, "message": "模板为空，请填写至少一条流水"})
    return valid, errors


@dataclass
class Position:
    name: str
    units: D = ZERO
    cost: D = ZERO
    realized: D = ZERO
    dividends: D = ZERO
    price: D | None = None
    price_date: str | None = None


class Holdings:
    def __init__(self):
        self.cash = ZERO
        self.net = ZERO
        self.fees = ZERO
        self.dividends = ZERO
        self.realized = ZERO
        self.flows = []
        self.ledger = []
        self.positions = OrderedDict()
        self.latest = None

    def apply(self, row):
        """Apply one validated event. Callers discard the book upon any error."""
        d, kind, code = row["date"], row["action"], row["code"]
        if self.latest and d < self.latest:
            raise ValueError(f"请按日期顺序追加。现有流水已到 {self.latest}，可先撤销最近一批")
        self.latest = d
        gross, qty, fees = (D(row[k] or 0) for k in ("amount", "units", "fee"))
        realized = ZERO
        pos = None
        if kind in ("入金", "出金"):
            external = gross if kind == "入金" else -gross
            self.cash += external
            self.net += external
            self.flows.append((d, -external))
        elif kind == "费用":
            self.cash -= gross
            self.fees += gross
            realized = -gross
        else:
            pos = self.positions.setdefault(code, Position(row["name"]))
            if pos.name != row["name"]:
                raise ValueError("同一标的名称不一致，请核对代码、类别及名称")
            if kind != "申购" and pos.units <= 0:
                raise ValueError("尚无对应持仓，请补足买入流水、成本和费用")
            if kind == "申购":
                self.cash -= gross + fees
                pos.units += qty
                pos.cost += gross + fees
            elif kind == "赎回":
                if qty > pos.units:
                    raise ValueError("赎回超过可用份额，请检查历史持仓")
                released = pos.cost if qty == pos.units else money(pos.cost * qty / pos.units)
                realized = gross - fees - released
                self.cash += gross - fees
                pos.units -= qty
                pos.cost -= released
            elif kind == "分红":
                self.cash += gross - fees
                self.dividends += gross
                pos.dividends += gross
                realized = gross - fees
            elif kind == "估值":
                if pos.price_date == d:
                    raise ValueError("该标的当日已有估值，不能覆盖")
                pos.price, pos.price_date = D(row["price"]), d
            pos.realized += realized
        if self.cash < 0:
            raise ValueError("可用现金不足，请先补入金流水并核对费用")
        self.realized += realized
        self.fees += fees
        self.ledger.append(
            {
                **row,
                "units": decimal_num(qty),
                "amount": amount(gross),
                "fee": amount(fees),
                "price": float(row["price"]) if row["price"] else None,
                "cash": amount(self.cash),
                "holding_units": decimal_num(pos.units) if pos else None,
                "realized": amount(realized),
            }
        )

    def snapshot(self, *, sample, asof=None, batches=None):
        stamp = asof or self.latest
        positions, warnings, missing = [], [], []
        total_market = total_cost = ZERO
        for code, pos in self.positions.items():
            quoted = pos.price_date == stamp and pos.price is not None
            market = ZERO
            if pos.units and not quoted:
                missing.append(code)
                market = None
            elif pos.units:
                market = money(pos.price * pos.units)
                total_market += market
            total_cost += pos.cost
            positions.append(
                {
                    "code": code,
                    "name": pos.name,
                    "units": decimal_num(pos.units),
                    "cost": amount(pos.cost),
                    "avg_cost": decimal_num(pos.cost / pos.units) if pos.units else None,
                    "price": decimal_num(pos.price) if quoted else None,
                    "price_date": pos.price_date,
                    "market": amount(market) if market is not None else None,
                    "realized": amount(pos.realized),
                    "unrealized": amount(market - pos.cost) if market is not None else None,
                    "dividends": amount(pos.dividends),
                    "closed": not pos.units,
                }
            )
        valued = bool(self.ledger) and not missing
        assets = total_market + self.cash
        if not self.ledger:
            warnings.append("暂无已确认流水。请先录入入金、带费用的申赎和估值。")
        if missing:
            warnings.append(f"{stamp} 缺少 {len(missing)} 个在持标的的当日估值，暂不计算总资产和 XIRR。")
        if valued:
            if assets - self.net != self.realized + total_market - total_cost:
                raise ArithmeticError("账本盈亏核对未通过，未写入")
            irr, why = xirr([*self.flows, (stamp, assets)])
        else:
            irr, why = None, "缺少完整流水或估值。"
        if why and valued:
            warnings.append(why)
        if (
            irr is not None
            and (date.fromisoformat(stamp) - date.fromisoformat(self.flows[0][0])).days < 365
        ):
            warnings.append("首笔入金距估值不足一年，年化会放大短期波动，请先核对实际盈亏。")
        if sample:
            warnings.insert(0, "虚拟样例用于演示记账，独立于个人账本。")
        return {
            "sample": sample,
            "label": "虚拟样例" if sample else "个人账本",
            "asof": stamp,
            "count": len(self.ledger),
            "cash": amount(self.cash) if self.ledger else None,
            "assets": amount(assets) if valued else None,
            "market": amount(total_market) if valued else None,
            "realized": amount(self.realized) if self.ledger else None,
            "unrealized": amount(total_market - total_cost) if valued else None,
            "profit": amount(assets - self.net) if valued else None,
            "fees": amount(self.fees) if self.ledger else None,
            "dividends": amount(self.dividends) if self.ledger else None,
            "net_deposits": amount(self.net) if self.ledger else None,
            "xirr_pct": irr,
            "xirr_note": why,
            "positions": positions,
            "external_flows": [{"date": d, "amount": amount(v)} for d, v in self.flows],
            "ledger": self.ledger,
            "batches": batches or [],
            "warnings": warnings,
            "missing": missing,
            "currency": "CNY",
            "method": "移动加权平均成本，申购费入成本，赎回费扣收益",
        }
