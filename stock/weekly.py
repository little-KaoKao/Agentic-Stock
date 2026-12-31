"""Optional, offline reconciliation of a third-party snapshot against exchange data.

This module is a consumer of the exchange analyzer. It never refreshes the source or
writes third-party observations to the exchange database.
"""

from __future__ import annotations

import csv
import json
import os
import re
import sqlite3
from bisect import bisect_left, bisect_right
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path

from .base import MATERIAL, ROOT, iso

SNAPSHOT = MATERIAL / "网页" / "01-ETF份额" / "全指数份额.json"
SECTORS = MATERIAL / "网页" / "02-行业资金"
SOURCES = (
    {"name": "生炸瓜 · 全指数份额历史快照", "url": "https://etf-share.pages.dev/"},
    {"name": "生炸瓜 · 行业表历史快照", "url": "https://etf-flow-d0j.pages.dev/"},
)
DISCLAIMER = (
    "第三方周更归档，仅用于事后核对。分组、产品名单和历史修订可能变化，"
    "未取得原始发布时间。份额变化不等于资金净流入，也无法据此确认买方。"
)
UNIT_DIVISOR = Decimal(10000)  # the exchange analyzer returns 万份, the archive 亿份
HALF_STEP = Decimal("0.005")  # archive displays 2 decimals in 亿份


def _decimal(value):
    if value is None:
        return None
    val = Decimal(str(value).strip().replace(",", ""))
    if not val.is_finite():
        raise ValueError("非有限数值")
    return val


def _number(value):
    return None if value is None else float(value)


def _shares(value):
    n = _decimal(value)
    if n is not None and not 0 <= n <= 10**16:
        raise ValueError("快照份额无效")
    return n


def _joined_sum(items, key):
    vals = [_decimal(r[key]) for r in items if r[key] is not None]
    return sum(vals) if vals else None


def _change(before, after, different=True):
    previous, current = _decimal(before), _decimal(after)
    delta = current - previous if different and previous is not None and current is not None else None
    return {
        "previous": _number(previous),
        "current": _number(current),
        "delta": _number(delta),
        "pct": round(float(delta * 100 / previous), 6) if previous and delta is not None else None,
    }


@lru_cache(maxsize=2)
def _load(path, modified_ns, size):
    # Stat on every invocation so removing either archive immediately stops its use.
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    dates = [iso(dt) for dt in data["dates"]]
    if not dates or dates != sorted(set(dates)):
        raise ValueError("归档日期无效")
    groups = {}
    first = {}
    for group in data["indexes"]:
        key, s, values = group["n"], group["s"], group["v"]
        if not isinstance(key, str) or not key or key in groups or type(s) is not int:
            raise ValueError("归档分组无效")
        if not isinstance(values, list) or s < 0 or s + len(values) > len(dates):
            raise ValueError("归档日期偏移越界")
        groups[key] = group
        first[key] = next((s + i for i, value in enumerate(values) if value is not None), len(dates))
    return dates, groups, first, data.get("etfLatest", {})


def _sector_table(end):
    """Keep the official interval printed in the local page excerpt, not the user's date range."""
    excerpt = (SECTORS / "页面摘录.txt").read_text(encoding="utf-8-sig")
    pair = re.search(r"近期区间\s*(\d{4}-\d{2}-\d{2})\s*~\s*(\d{4}-\d{2}-\d{2})", excerpt)
    if not pair or "亿份" not in excerpt:
        raise ValueError("行业表日期或单位不可核")
    first, last = map(iso, pair.groups())
    if last > end or first >= last:
        return []
    with (SECTORS / "表01.tsv").open(encoding="utf-8-sig", newline="") as f:
        result = []
        for row in csv.DictReader(f, delimiter="\t"):
            fields = _change(row["区间首日规模"], row["当前总规模"])
            result.append(
                {
                    "name": re.sub(r"^\d+\.", "", row["大类"]).strip(),
                    "start": first,
                    "end": last,
                    "reported_pct": float(_decimal(row["变动比例"].strip().removesuffix("%"))),
                    **fields,
                }
            )
    return result


def _daily(start, end, warnings):
    """Do not allow analyze's normal fallback to inject another day's observations."""
    root = Path(os.getenv("STOCK_DATA_DIR") or ROOT / "data")
    if not (root / "etf" / "shares.sqlite3").is_file():
        warnings.append("独立交易所数据库尚不可用，保留快照，未执行实采核对。")
        return {}
    from .etf import analyze

    try:
        try:
            daily = analyze(start=start if start != end else None, end=end)
        except ValueError:
            # The archive may cover a much longer period than the daily analyzer's limit.
            daily = analyze(end=end)
        if daily.get("end") != end:
            # A missing disclosure in one market normally makes the shared analyzer
            # fall back. Keep the other market's exact-day endpoint, never a stale one.
            warnings.append("沪深实采末日不齐，仅核对同日有值的市场。未用较早的公共日代替。")
            available = [analyze(end=end, market=m) for m in ("SH", "SZ")]
            exact = [a for a in available if a.get("end") == end and a.get("unit") == "万份"]
            daily = {
                "end": end,
                "ok": False,
                "unit": "万份",
                "products": [r for a in exact for r in a.get("products", [])],
                "sources": [s for a in exact for s in a.get("sources", [])],
            }
        if daily.get("unit") != "万份":
            warnings.append("交易所实采单位与目标不符，末值留空。")
            return {}
        if daily.get("start") != start or not daily.get("ok"):
            warnings.append("所选区间缺少完整沪深实采数据，仅核对同日可取得的末值。")
        return daily
    except (OSError, sqlite3.Error, ValueError) as exc:
        warnings.append(f"独立日库读取未完成（{type(exc).__name__}），快照仍可查询。")
        return {}


def _entry(info, code, market, snap, actual, can_compare):
    snapshot = _shares(snap)
    current = _decimal(actual.get("current"))
    exchange = current / UNIT_DIVISOR if current is not None else None
    matched = snapshot is not None and exchange is not None
    gap = exchange - snapshot if matched else None
    valid = bool(
        matched and can_compare and actual.get("comparable") and actual.get("previous") is not None
    )
    before = _decimal(actual["previous"]) / UNIT_DIVISOR if valid else None
    if not market:
        status = "非沪深 ETF 代码，排除"
    elif snapshot is None:
        status = "快照未给逐只末值"
    elif exchange is None:
        status = "缺交易所同日末值"
    elif not can_compare:
        status = "仅同日末值可比"
    elif not valid:
        status = actual.get("status") or "区间不可比"
    else:
        status = "可比"
    return {
        "code": code,
        "market": market,
        "name": info.get("n") or actual.get("name", ""),
        "exchange_name": actual.get("name"),
        "snapshot": _number(snapshot),
        "exchange": _number(exchange),
        "gap": _number(gap),
        "within_rounding": abs(gap) <= HALF_STEP if gap is not None else None,
        "matched": matched,
        "comparable": valid,
        "previous": _number(before),
        "delta": _number(exchange - before) if valid else None,
        "status": status,
        "index": actual.get("index"),
        "index_code": actual.get("index_code"),
        "batch": actual.get("batch"),
        "version": actual.get("version"),
        "page": actual.get("page"),
    }


def _comparison(group, latest, daily, ref):
    warnings = ref["warnings"]
    can_compare = bool(
        daily.get("ok")
        and ref["start"] == daily.get("start")
        and ref["end"] == daily.get("end")
        and ref["start"] < ref["end"]
    )
    archive = group.get("e") or []
    live = {(r["market"], r["code"]): r for r in daily.get("products", [])}
    entries = []
    seen = set()
    for info in archive:
        code = str(info["c"]).strip()
        if code in seen:
            warnings.append(f"快照代码 {code} 重复，只计一次。")
            continue
        seen.add(code)
        market = None
        if re.fullmatch(r"[15][0-9]{5}", code):
            market = "SH" if code.startswith("5") else "SZ"
        actual = live.get((market, code), {})
        entries.append(
            _entry(info, code, market, latest.get(code) if market else None, actual, can_compare)
        )
    domestic = [p for p in entries if p["market"]]
    matched = [p for p in domestic if p["matched"]]
    comparable = [p for p in matched if p["comparable"]]
    snapshot_sum = _joined_sum(matched, "snapshot")
    exchange_sum = _joined_sum(matched, "exchange")
    exchange_delta = _joined_sum(comparable, "delta")
    aggregate = _decimal(ref["current"])
    full = bool(domestic and len(comparable) == len(domestic))
    all_end = bool(domestic and len(matched) == len(domestic))
    group_gap = exchange_sum - aggregate if all_end and aggregate is not None else None
    group_compatible = bool(
        all_end
        and aggregate is not None
        and abs(snapshot_sum - aggregate) <= (len(matched) + 1) * HALF_STEP
    )
    delta_gap = (
        exchange_delta - _decimal(ref["delta"])
        if full and group_compatible and ref["delta"] is not None
        else None
    )
    excluded = len(entries) - len(domestic)
    if excluded:
        warnings.append(f"名单另有 {excluded} 个非沪深代码，未进入沪深样本与差值计算。")
    if not all_end:
        warnings.append("末日名单未全部匹配，合计仅限双方末值都有记录的产品，无匹配时留空。")
    elif aggregate is not None and not group_compatible:
        warnings.append("逐只快照和与分组总值无法仅用显示精度解释，不计算整组变化差。")
    if not full:
        warnings.append("可比样本不全，实采区间变化仅代表有效子集，整体变化差留空。")
    if any(p["within_rounding"] is False for p in matched):
        warnings.append("存在逐只末值差超过 0.005 亿份的产品，需核对快照日期、版本和代码。")
    index_map = {p["index_code"]: p["index"] for p in matched if p["index_code"]}
    extras = [
        {
            "market": p["market"],
            "code": p["code"],
            "name": p["name"],
            "index": p.get("index"),
            "index_code": p["index_code"],
        }
        for p in live.values()
        if p.get("index_code") in index_map and p["code"] not in seen and p.get("current") is not None
    ]
    if len(index_map) > 1 or extras:
        warnings.append("快照分组与独立指数名录存在范围差异。按快照列出的代码回看，未并入额外产品。")
    return {
        "date": ref["end"],
        "start": ref["start"],
        "expected": len(domestic),
        "outside": excluded,
        "matched": len(matched),
        "comparable": len(comparable),
        "snapshot_sum": _number(snapshot_sum),
        "exchange_sum": _number(exchange_sum),
        "gap": _number(exchange_sum - snapshot_sum) if matched else None,
        "group_gap": _number(group_gap),
        "exchange_delta": _number(exchange_delta),
        "full_match": full,
        "full_end_match": all_end,
        "delta_gap": _number(delta_gap),
        "products": entries,
        "indices": [{"code": k, "name": v} for k, v in sorted(index_map.items())],
        "other_members": extras,
        "unit": "亿份",
        "note": (
            "按快照末日 e 名单回看同代码产品，基期名单及换组无法完全验证。"
            "逐只差为实采减逐只快照，整组差为实采减分组公布值。"
            "周更额外舍入到 0.01 亿份，显示误差不代表交易所修订。"
        ),
    }


def _empty(name, start, end):
    return {
        "ok": False,
        "name": name,
        "group_count": None,
        "matches": [],
        "unit": "亿份",
        "requested_start": start,
        "requested_end": end,
        "start": None,
        "end": None,
        "previous": None,
        "current": None,
        "delta": None,
        "pct": None,
        "trend": [],
        "industries": [],
        "broad": None,
        "comparison": None,
        "category": None,
        "warnings": [],
        "sources": [dict(SOURCES[0])],
        "disclaimer": DISCLAIMER,
    }


def reference(name="机器人", start=None, end=None):
    """Look up a group. Only the archive's final session may reveal terminal membership."""
    if not isinstance(name, str) or not name.strip() or len(name) > 80:
        raise ValueError("请输入 1 至 80 字的指数短名。")
    name = name.strip()
    if start is not None:
        iso(start, "周度起日")
    if end is not None:
        iso(end, "周度末日")
    if start and end and start > end:
        raise ValueError("周度起日不能晚于末日。")
    out = _empty(name, start, end)
    warnings = out["warnings"]
    try:
        st = SNAPSHOT.stat()
        dates, groups, first, latest = _load(SNAPSHOT, st.st_mtime_ns, st.st_size)
    except (OSError, AttributeError, KeyError, TypeError, ValueError):
        warnings.append("未找到可读的全指数份额归档。每日份额研究不依赖这份文件。")
        return out
    last = bisect_right(dates, end or dates[-1]) - 1
    begin = bisect_left(dates, start) if start else max(0, last - 5)
    if last < 0 or begin > last:
        warnings.append("所选区间没有归档交易日。")
        return out
    terminal = last == len(dates) - 1
    out.update(start=dates[begin], end=dates[last])
    if (start and dates[begin] != start) or (end and dates[last] != end):
        warnings.append("日期按所选闭区间内的首末归档交易日对齐，没有延用区间外记录。")
    # A historical query must not leak the terminal count, names or issuer list.
    candidates = [n for n in groups if terminal or first[n] <= last]
    matches = sorted(
        (n for n in candidates if name.casefold() in n.casefold()), key=lambda n: (n != name, len(n), n)
    )
    out.update(group_count=len(candidates), matches=matches)
    if not matches or (matches[0] != name and len(matches) > 1):
        warnings.append("未找到当期可见分组。" if not matches else "有多个相近分组，请使用完整分组名。")
        return out
    selected = groups[matches[0]]
    offset = selected["s"]
    values = selected["v"]
    try:
        trend = [
            {
                "date": dates[i],
                "value": _number(_shares(values[i - offset])) if 0 <= i - offset < len(values) else None,
            }
            for i in range(begin, last + 1)
        ]
    except (ValueError, InvalidOperation):
        warnings.append("所选区间的份额无效，未计算变化。")
        return out
    missing = sum(p["value"] is None for p in trend)
    out.update(
        ok=missing < len(trend),
        name=matches[0],
        trend=trend,
        missing=missing,
        **_change(trend[0]["value"], trend[-1]["value"], begin != last),
    )
    if missing:
        warnings.append(f"区间内 {missing} 个交易日缺少该分组数值，缺失不补零，端点缺失不计算变化。")
    if not terminal:
        warnings.append(
            "仅显示截至所选日的事后历史序列。已隐藏末期产品名单与行业表，不能视为当时已发布。"
        )
        return out
    out["category"] = selected.get("cat")
    try:
        out["industries"] = _sector_table(out["end"])
        out["broad"] = next((s for s in out["industries"] if s["name"] == "宽基市场"), None)
        if out["industries"]:
            out["sources"].append(dict(SOURCES[1]))
    except (OSError, AttributeError, KeyError, ValueError, TypeError, InvalidOperation, csv.Error):
        warnings.append("行业表或原页面区间说明不可核，未展示行业快照。")
    broad = out["broad"]
    if broad and (broad["start"], broad["end"]) != (out["start"], out["end"]):
        warnings.append("行业表为单独的固定周区间，请按表中日期核对。")
    daily = _daily(out["start"], out["end"], warnings)
    out["sources"].extend({"name": s["name"], "url": s["url"]} for s in daily.get("sources", []))
    if (
        broad
        and daily.get("ok")
        and daily.get("start") == broad["start"]
        and daily.get("end") == broad["end"]
    ):
        alternative = next((row for row in daily.get("industries", []) if row["name"] == "宽基"), None)
        if alternative:
            broad["local"] = {
                "name": "本地标签 · 宽基",
                "count": alternative["count"],
                "delta": _number(_decimal(alternative["delta"]) / UNIT_DIVISOR),
                "note": "两边行业标签、范围和可比样本可能不同，不计算同口径差值。",
            }
    try:
        out["comparison"] = _comparison(selected, latest, daily, out)
    except (AttributeError, ValueError, TypeError, KeyError, InvalidOperation):
        warnings.append("逐只快照结构或单位异常，未计算产品对照。")
    return out
