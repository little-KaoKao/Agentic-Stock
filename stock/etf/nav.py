"""Optional, separate same-day net-asset-value coverage. This is not an investor flow feed."""

from __future__ import annotations

import gzip
import json
import re
from decimal import ROUND_HALF_UP, Decimal
from html.parser import HTMLParser
from pathlib import Path

from .. import base
from ..network import fetch
from . import sh_nav, sz_nav
from .calendar import is_open, parse_day, shift
from .sources import InvalidReport, digest
from .store import heartbeat, save_supplement, supplement

URL = "https://fund.eastmoney.com/cnjy_dwjz.html"
NAME = "天天基金场内交易基金单位净值"
LARGE_CHANGE_PCT = 50
SH_NAMES = {x["code"]: x for x in json.loads(Path(__file__).with_name("sh_aliases.json").read_bytes())}
NOTE = (
    "仅估算已识别境内 A 股股票型 ETF。分母是所选范围内可比较且已识别的 A 股产品数，"
    "分子同时要求代码、简称、类别、日期和两日净值校验通过。"
    "逐只用日差（万份）× 当日单位净值（元/份）后加总为万元，人民币口径。"
    "排除已知折算、异常倍数和净值跳变，尚未核验全部折算与公司行动。"
    "估算不是实际现金流、成交额或特定机构交易。"
)


class _Table(HTMLParser):
    """Read cells only. External scripts, URLs in the page and inline instructions are ignored."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.row = None
        self.field = None
        self.code = None
        self.data = {}
        self.days = []
        self.layout = False

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
            row_id = str(dict(attrs).get("id", ""))
            self.code = row_id[2:] if re.fullmatch(r"tr[0-9]{6}", row_id) else None
        elif self.row is not None and tag in ("td", "th"):
            self.field = []

    def handle_data(self, text):
        if self.field is not None:
            self.field.append(text)

    def handle_endtag(self, tag):
        if self.row is None:
            return
        if tag in ("td", "th") and self.field is not None:
            self.row.append("".join(self.field).strip())
            self.field = None
        elif tag == "tr":
            cells = self.row
            if len(cells) > 7 and cells[3:6] == ["基金代码", "基金简称", "类型"]:
                if self.days and self.days != cells[6:8]:
                    raise InvalidReport("同一净值原件含有冲突日期。")
                self.days = cells[6:8]
                self.layout = False
            if self.days and cells == ["单位净值", "累计净值", "单位净值", "累计净值"]:
                self.layout = True
            if self.code:
                if (
                    not self.layout
                    or len(cells) != 14
                    or self.code != cells[3]
                    or self.code in self.data
                ):
                    raise InvalidReport("净值行布局、代码或唯一性异常。")
                self.data[self.code] = (
                    cells[4].removesuffix("行情吧档案").strip(),
                    cells[5],
                    cells[6],
                    cells[8],
                )
            self.row = None
            self.field = None


def parse(body):
    table = _Table()
    try:
        table.feed(body.decode("gb18030"))
        table.close()
        if (
            not table.layout
            or len(table.days) != 2
            or not table.data
            or any(not is_open(parse_day(d)) for d in table.days)
            or shift(table.days[0], -1) != table.days[1]
        ):
            raise InvalidReport("净值表日期、表头或内容异常。")
    except (UnicodeError, ValueError, IndexError) as e:
        raise InvalidReport("无法核实单位净值表头和日期，未替代历史估算。") from e
    return table.days, table.data


def update_nav(db, owner, *, body=None):
    body = (
        body if body is not None else fetch(URL, referer="https://fund.eastmoney.com/", limit=5_000_000)
    )
    dates, rows = parse(body)
    if dates[0] > base.today():
        raise InvalidReport("净值表含未来日期，保留已有快照。")
    latest = db.execute("SELECT MAX(day) FROM nav_batches").fetchone()[0]
    if latest and dates[0] < latest:
        raise InvalidReport("滚动净值日表发生日期回退，保留已有快照。")
    stored = {}
    for j, day in enumerate(dates):
        roster = {
            r["code"]: r["market"]
            for r in db.execute("SELECT code,market FROM current_data WHERE day=?", (day,))
        }
        active = set(roster)
        if not active:
            continue
        result = {}
        for code, (name, category, a, b) in rows.items():
            raw = (a, b)[j]
            if code not in active or not name or not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,8})?", raw):
                continue
            if Decimal(raw) > 0:
                result[code] = [name, category, raw]
        if any(
            sum(k in result for k in active if roster[k] == m)
            < 0.65 * sum(v == m for v in roster.values())
            for m in set(roster.values())
        ):
            raise InvalidReport("单位净值表与份额产品交集不足，已保留前版。")
        previous, _ = load_nav(db, day)
        retained = active.intersection(previous)
        if retained - result.keys():
            raise InvalidReport(
                f"{day} 有 {len(retained - result.keys())} 只已核对净值缺失，保留已有快照。"
            )
        if len(retained) >= 20:
            changed = sum(Decimal(result[k][2]) != Decimal(previous[k][2]) for k in retained)
            if changed > len(retained) * 0.2:
                raise InvalidReport(f"{day} 大量同日单位净值被改写，可能列错位。保留已有快照。")
        stored[day] = result
    if not stored:
        raise InvalidReport("单位净值表的日期与本地份额区间不重叠。")
    with db:
        heartbeat(db, owner)
        db.execute(
            "INSERT OR IGNORE INTO responses VALUES(?,?)",
            (digest(body), gzip.compress(body, mtime=0)),
        )
        for day, entries in stored.items():
            save_supplement(db, "nav_batches", day, body, entries, source=URL)
    return {day: len(entries) for day, entries in stored.items()}


def load_nav(db, day):
    r = supplement(db, "nav_batches", day)
    if not r:
        return {}, None
    return json.loads(r["entries"]), {k: r[k] for k in ("day", "fetched", "source", "hash", "received")}


def archived_nav(db, day, eligible):
    values = {}
    sources = []
    if any(row["market"] == "SZ" for row in eligible):
        official, evidence = sz_nav.read(db, day)
        if evidence:
            values.update({code: [item[0], sz_nav.TYPE, item[1]] for code, item in official.items()})
            sources.append(evidence)
    sh = {row["code"] for row in eligible if row["market"] == "SH"}
    if sh:
        focus, proof = sh_nav.read(db, day, next(iter(sh)) if len(sh) == 1 else None)
        values.update({code: item for code, item in focus.items() if code in sh})
        sources.extend(x for x in proof if x["code"] in sh)
    return values, sources


def _alias(row, name, start):
    x = SH_NAMES.get(row["code"])
    if not x or not start or start < x["effective"] or name != x["nav_name"]:
        return None
    if not all(row.get(k) == x[k] for k in ("market", "name", "raw_name", "index_code")):
        return None
    return {
        k: x[k]
        for k in (
            "market",
            "code",
            "name",
            "raw_name",
            "nav_name",
            "index_code",
            "effective",
            "source",
            "sha256",
            "locator",
        )
    }


def _validate(row, day, prior, *, start=None):
    code = row["code"]
    if code not in day:
        return None, "缺当日单位净值"
    if code not in prior:
        return None, "缺基期净值，无法检查异常"
    name, category, raw = day[code]
    old, old_category, old_raw = prior[code]
    alias = None
    if sh_nav.EVENT in (category, old_category):
        return None, "历史净值含分红或折算标记"
    if category == sh_nav.TYPE:
        alias = _alias(row, name, start)
        if (
            row["market"] != "SH"
            or old_category != category
            or (name != row["name"] and not alias)
            or not row.get("index_code")
            or not row.get("mapping_source")
        ):
            return None, "当期名称或跟踪关系未核实"
    elif category == sz_nav.TYPE:
        if (
            row["market"] != "SZ"
            or old_category != category
            or row["raw_name"] != name
            or not row.get("index_code")
            or not row.get("mapping_source")
        ):
            return None, "当期跟踪关系或产品身份未核实"
    elif category != "指数型-股票" or old_category != category:
        return None, "产品类型未核实"
    if (
        not name
        or old != name
        or (not alias and not any(str(row[k]).startswith(name) for k in ("name", "raw_name")))
    ):
        return None, "简称未核实"
    nav, prev = Decimal(raw), Decimal(old_raw)
    if nav <= 0 or prev <= 0 or not Decimal("0.70") <= nav / prev <= Decimal("1.30"):
        return None, "净值异常跳变，需复核折算"
    if alias:
        row["nav_identity"] = alias
    return nav, None


def _asset_bridge(row, start, end, n0, n1, share_effect):
    """Value both end points in CNY 10k at published NAVs, keeping the rounding residual explicit."""
    s0, s1 = Decimal(str(row["previous"])), Decimal(str(row["current"]))

    def money(value):
        return value.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)

    opening, closing = money(s0 * n0), money(s1 * n1)
    change = closing - opening
    nav_effect = money(s0 * (n1 - n0))
    return {
        "start": start,
        "end": end,
        "unit": "万元",
        "nav_unit": "元/份",
        "base_nav": float(n0),
        "day_nav": float(n1),
        "scale_start": float(opening),
        "scale_end": float(closing),
        "scale_change": float(change),
        "share_effect": float(share_effect),
        "nav_effect": float(nav_effect),
        "residual": float(change - share_effect - nav_effect),
        "note": "用两日披露的份额和单位净值估算。份额项按当日净值，净值项按原份额。"
        "披露精度和除权分红等会影响解读，不能替代基金资产净值公告，也不能确认真实现金流。",
    }


def estimate(db, end, start, days, rows, *, available=True, include_assets=False):
    eligible = [r for r in rows if r["a"] and r["comparable"]]
    data = {
        "date": end,
        "currency": "CNY",
        "unit": "万元",
        "nav_unit": "元/份",
        "name": NAME,
        "source": URL,
        "eligible": len(eligible),
        "covered": 0,
        "missing": len(eligible),
        "amount": None,
        "coverage": None,
        "note": NOTE,
        "errors": {},
        "available": False,
        "sensitivity": None,
    }
    for row in rows:
        row["nav"] = row["estimated_amount"] = None
        if include_assets:
            row["asset_bridge"] = None
    if not available or not start or not end:
        data["reason"] = "份额区间不完整。"
        return data
    if days != 1:
        data["reason"] = "区间变化不能乘期末净值，申赎金额仅在单日视图估算。"
        return data
    if not eligible:
        data["reason"] = "没有可识别的境内 A 股可比样本。"
        return data
    day, source = load_nav(db, end)
    prior, baseline = load_nav(db, start)
    historic = False
    provenance = [x for x in (baseline, source) if x]
    archived, report = archived_nav(db, end, eligible)
    before, reference = archived_nav(db, start, eligible)
    comparison = ((day, archived), (prior, before))
    if (not day or not prior) and archived and before:
        day, prior = archived, before
        provenance = reference + report
        historic = True
        markets = {x["market"] for x in provenance}
        detail = ("深市采用交易所净值表。" if "SZ" in markets else "") + (
            "沪市仅按单只历史净值补充，未取得全表。" if "SH" in markets else ""
        )
        data.update(
            source=sz_nav.PAGE if "SZ" in markets else "https://fund.eastmoney.com/",
            name=sz_nav.NAME if "SZ" in markets else sh_nav.NAME,
            note=detail + "历史金额只覆盖有连续两日净值、同名且有指数关系依据的境内 A 股可比产品。"
            "类型按研究日映射或指定的事后名录及本地分类核对。未覆盖产品金额未知。" + NOTE,
        )
    data["provenance"] = provenance
    if not day or not prior:
        data.update(coverage=0, reason="缺少匹配的当日或基期净值，未使用其他日期代替。")
        return data
    total = Decimal(0)
    flagged = []
    flagged_amount = Decimal(0)
    for row in eligible:
        code = row["code"]
        conflicts = [
            {"day": d, "daily": table[code][2], "additional": extra[code][2], "unit": "元/份"}
            for d, (table, extra) in zip((end, start), comparison)
            if code in table and code in extra and Decimal(table[code][2]) != Decimal(extra[code][2])
        ]
        if any(code in extra and extra[code][1] == sh_nav.EVENT for _, extra in comparison):
            nav, reason = None, "历史净值含分红或折算标记"
        elif conflicts:
            row["nav_conflicts"] = conflicts
            nav, reason = None, "同日单位净值来源冲突，待复核"
        else:
            nav, reason = _validate(row, day, prior, start=start)
        if reason:
            row["estimate_note"] = reason
            data["errors"][reason] = data["errors"].get(reason, 0) + 1
            continue
        amount = (nav * Decimal(str(row["delta"]))).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        row.update(nav=float(nav), estimated_amount=float(amount))
        if include_assets:
            row["asset_bridge"] = _asset_bridge(
                row, start, end, Decimal(prior[row["code"]][2]), nav, amount
            )
        total += amount
        if row["pct"] is not None and abs(row["pct"]) >= LARGE_CHANGE_PCT:
            flagged_amount += amount
            flagged.append(
                {
                    "market": row["market"],
                    "code": row["code"],
                    "name": row["name"],
                    "pct": row["pct"],
                    "estimated_amount": float(amount),
                }
            )
        data["covered"] += 1
    data["coverage"] = round(100 * data["covered"] / len(eligible), 4)
    data["missing"] = len(eligible) - data["covered"]
    if historic:
        data["historical"] = True
        data["by_market"] = {
            m: {
                "covered": sum(1 for r in eligible if r["market"] == m and r["nav"] is not None),
                "eligible": sum(1 for r in eligible if r["market"] == m),
            }
            for m in ("SH", "SZ")
            if any(r["market"] == m for r in rows)
        }
    if data["covered"]:
        data.update(amount=float(total), available=True)
        remaining = data["covered"] - len(flagged)
        data["sensitivity"] = {
            "threshold_pct": LARGE_CHANGE_PCT,
            "flagged": len(flagged),
            "flagged_amount": float(flagged_amount),
            "remaining": remaining,
            "without_flagged": float(total - flagged_amount) if remaining else None,
            "products": flagged,
            "note": "剔除已估算样本中单日份额变化幅度达到阈值的产品，再看其余样本合计。"
            "这是敏感性核对，无法判定异动成因。",
        }
    else:
        data["reason"] = "净值和产品身份均未通过校验。"
    return data
