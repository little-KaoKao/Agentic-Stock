"""CSI same-basis comparisons, recent official valuation sheets and fund documents."""

from __future__ import annotations

import itertools
import json
import math
import re
import time
from datetime import date, timedelta
from statistics import mean

from . import index_history
from .base import extra, iso, now, save_extra, today
from .network import fetch
from .quotes import archive, load, metadata, refresh, row, sync_log

PAIRS = {
    "000300": ("H00300", "沪深300", "2005-04-08"),
    "000922": ("H00922", "中证红利", "2008-05-26"),
    "931468": ("921468", "中证红利质量", "2020-05-21"),
    "932315": ("932315CNY010", "中证全指红利质量", "2024-07-08"),
}
NAV = "OF.FUND.460300.A"
CONTRACT = {
    "id": NAV,
    "code": "460300",
    "name": "华泰柏瑞沪深300ETF联接A",
    "share": "A",
    "target": "SH.ETF.510300",
    "index": "CSI.INDEX.000300",
    "date": "2026-11-27",
    "url": "https://www.hongdianfund.com/FundAnnouncement/Detail/460300/0000000000001t25gp",
    "etf_url": "https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-11-24/510300_20261124_2XJH.pdf",
    "scope": "普通开放式。正常情况下，目标 ETF 投资比例不低于基金资产净值的 90%。",
    "fees": "申购标准费率按金额分档，低于 100 万元为 1%，100 万至不足 500 万为 0.6%，其余每笔 1,000 元。渠道折扣另计。",
    "redeem": "赎回持有不足 7 天为 1.5%，7 至不足 30 天为 0.5%，30 至不足 180 天为 0.25%，满 180 天为 0%。",
    "operation": "管理费 0.15% / 年、托管费 0.05% / 年，投资目标 ETF 部分不重复收取。净值已体现运作费用。",
}


def csi_history(uid):
    parts = uid.split(".")
    valid = {k: ("INDEX", k) for k in PAIRS} | {v[0]: ("TRI", k) for k, v in PAIRS.items()}
    if len(parts) != 3 or parts[2] not in valid or valid[parts[2]][0] != parts[1]:
        raise ValueError("当前更新范围为四条指数及其全收益序列。")
    code = parts[2]
    kind, underlying = valid[code]
    until = date.fromisoformat(today())
    if now()[11:16] < "15:10":
        until -= timedelta(days=1)
    while until.weekday() > 4:
        until -= timedelta(days=1)
    url = (
        "https://www.csindex.com.cn/csindex-home/perf/index-perf?"
        f"indexCode={code}&startDate=20240102&endDate={until:%Y%m%d}"
    )
    body = fetch(url, referer="https://www.csindex.com.cn/", timeout=30)
    data = json.loads(body)["data"]
    if not data or any(x["indexCode"] != code for x in data):
        raise ValueError("指数返回空表或代码不符。")
    if (kind == "TRI") != ("全收益" in data[-1]["indexNameCnAll"]):
        raise ValueError("全收益与价格指数口径不符。")
    meta = metadata(
        "CSI",
        kind,
        code,
        data[-1]["indexNameCnAll"],
        "csi",
        "tri" if kind == "TRI" else "price",
        url=url,
        underlying=underlying,
        launched=PAIRS[underlying][2],
        note="以基础指数发布日期为界。发布前回溯值不作为可投资历史。",
    )
    bars = []
    for x in data:
        dt = date.fromisoformat(x["tradeDate"])
        if dt.weekday() > 4 or dt.isoformat() < meta["launched"] or dt > until:
            continue
        if kind == "TRI":
            bars.append(row(dt.isoformat(), None, x["close"], None, None, None))
        elif all(x.get(k) is not None for k in ("open", "high", "low", "close")):
            bars.append(
                row(dt.isoformat(), x["open"], x["close"], x["high"], x["low"], x.get("tradingVol"))
            )
    return meta, bars, body


def update_valuation(code):
    import xlrd

    if code not in PAIRS:
        raise ValueError("未登记的指数代码。")
    url = f"https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/autofile/indicator/{code}indicator.xls"
    raw = fetch(url, referer="https://www.csindex.com.cn/")
    book = xlrd.open_workbook(file_contents=raw)
    sheet = book.sheet_by_index(0)
    headers = sheet.row_values(0)
    if len(headers) < 10 or any(
        name not in h for h, name in zip(headers[6:10], ("P/E1", "P/E2", "D/P1", "D/P2"))
    ):
        raise ValueError("估值口径改变，保留原值。")
    rows = []
    for i in range(1, sheet.nrows):
        fields = sheet.row_values(i)
        if fields[1] != code:
            raise ValueError("估值表代码不符。")
        stamp = date.fromisoformat(fields[0]).isoformat()
        if stamp > today():
            continue
        values = []
        for v in fields[6:10]:
            if v is None or isinstance(v, str) and v.strip() in ("", "-", "--", "N/A"):
                values.append(None)
                continue
            try:
                n = float(v)
            except (TypeError, ValueError):
                raise ValueError("估值单元格类型或量纲改变，保留原值。") from None
            if not math.isfinite(n):
                raise ValueError("估值表出现无效值，保留原值。")
            values.append(n)
        if all(v is None for v in values):
            raise ValueError("估值表出现整行空数据，保留原值。")
        rows.append(
            {"date": stamp, "pe1": values[0], "pe2": values[1], "yield1": values[2], "yield2": values[3]}
        )
    if len(rows) < 2 or len({r["date"] for r in rows}) != len(rows):
        raise ValueError("估值样本不足或日期重复。")
    key = "valuation:" + code
    prev = extra(key)
    prior = {r["date"]: r for r in prev["rows"]} if prev else {}
    if prior and max(prior) > max(x["date"] for x in rows):
        raise ValueError("估值数据截止日倒退。")
    for r in rows:
        existing = prior.get(r["date"], {})
        if any(r[k] is None and existing.get(k) is not None for k in ("pe1", "pe2", "yield1", "yield2")):
            raise ValueError("估值数据缺失原有字段，保留原值。")
    prior.update({r["date"]: r for r in rows})
    save_extra(
        key, {"rows": [prior[d] for d in sorted(prior)], "url": url, "hash": archive(raw, "valuation")}
    )
    return {"code": code, "last": max(prior), "count": len(prior)}


def distributions():
    url = "https://fundf10.eastmoney.com/fhsp_460300.html"
    raw = fetch(url)
    doc = raw.decode("utf-8")
    if "460300" not in doc or "华泰柏瑞沪深300ETF联接A" not in doc:
        raise ValueError("基金分红页身份不符。")
    rows = []
    for reg, ex, amt, pay in re.findall(
        r"<td>([0-9-]{10})</td><td>([0-9-]{10})</td><td>每10份派现金([0-9.]+)元</td><td>([0-9-]{10})</td>",
        doc,
    ):
        rows.append({"record": iso(reg), "date": iso(ex), "per_ten": float(amt), "paid": iso(pay)})
    prev = extra("distribution:" + NAV)
    if len({r["date"] for r in rows}) != len(rows) or any(
        r["paid"] < max(r["record"], r["date"]) or not math.isfinite(r["per_ten"]) or r["per_ten"] <= 0
        for r in rows
    ):
        raise ValueError("派发日期、分红金额或除息日不合要求，保留原值。")
    if not rows or (prev and not {x["date"] for x in prev["rows"]}.issubset({r["date"] for r in rows})):
        raise ValueError("分红历史不完整。")
    save_extra("distribution:" + NAV, {"rows": rows, "url": url, "hash": archive(raw, "dividends")})
    return {"code": "460300", "count": len(rows), "last": max(x["date"] for x in rows)}


def update(scope="all"):
    jobs = {}
    if scope in ("all", "indices"):
        for code, (tr, _, _) in PAIRS.items():
            for uid in ("CSI.INDEX." + code, "CSI.TRI." + tr):
                jobs[uid] = (refresh, [uid])
    if scope in ("all", "value"):
        for code in PAIRS:
            jobs["PE." + code] = (update_valuation, [code])
    if scope in ("all", "fund"):
        jobs["OF.FUND.016440.A"] = (refresh, ["OF.FUND.016440.A"])
        jobs["OF.FUND.016441.C"] = (refresh, ["OF.FUND.016441.C"])
        jobs[NAV] = (refresh, [NAV])
        jobs["dividend.460300"] = (distributions, [])
    if not jobs:
        raise ValueError("仅支持 all / indices / value / fund。")
    result = []
    for uid, (fn, args) in jobs.items():
        try:
            entry = dict(id=uid, success=True, **fn(*args))
        except Exception as e:  # noqa: BLE001 - isolate each upstream and redact unexpected failures.
            entry = {
                "id": uid,
                "success": False,
                "error": str(e)[:200]
                if isinstance(e, ValueError)
                else "数据源格式异常，已保留本地版本。",
            }
        if fn != refresh:
            sync_log(uid, entry["success"], entry.get("last", entry.get("error")))
        result.append(entry)
        time.sleep(0.25)
    return {"all_ok": all(x["success"] for x in result), "results": result}


def _risk(series, dates):
    peak_idx = valley = high = 0
    worst = 0
    for i, value in enumerate(series):
        if value >= series[high]:
            high = i
        dd = 1 - value / series[high]
        if dd > worst:
            worst, peak_idx, valley = dd, high, i
    recovered = next((i for i in range(valley, len(series)) if series[i] >= series[peak_idx]), None)
    return {
        "drawdown_pct": worst * 100,
        "peak": dates[peak_idx],
        "trough": dates[valley],
        "recovered": dates[recovered] if recovered is not None else None,
        "recovery_sessions": recovered - valley if recovered is not None else None,
        "underwater_sessions": (recovered if recovered is not None else len(series) - 1) - peak_idx,
    }


def compare(
    start=None,
    end=None,
    mode="tri",
    revisions=None,
    aux_versions=None,
    price_revisions=None,
    history_versions=None,
):
    from .etf.calendar import trading_days

    if mode not in ("tri", "price"):
        raise ValueError("比较口径必须为 tri 或 price。")
    end = iso(end or today())
    start = iso(start or "2024-01-02")
    if start > end or end > today():
        raise ValueError("请检查比较区间。")
    data = {}
    sources = {}
    history = index_history.read_all(PAIRS, end, history_versions)
    history_versions = [h["version"] if h else 0 for h in history.values()]
    if revisions is not None and (
        not isinstance(revisions, (tuple, list))
        or len(revisions) != len(PAIRS)
        or not all(type(v) is int and v > 0 for v in revisions)
    ):
        raise ValueError(
            "请按沪深 300、中证红利、中证红利质量、中证全指红利质量的顺序提供四个行情版本。"
        )
    for i, (k, (tr, name, launched)) in enumerate(PAIRS.items()):
        uid = "CSI.TRI." + tr if mode == "tri" else "CSI.INDEX." + k
        m, bars, rev = load(uid, revisions[i]) if revisions else load(uid)
        data[k] = {
            b["date"]: b["close"]
            for b in bars
            if max(start, launched) <= b["date"] <= end and (b.get("available_date") or b["date"]) <= end
        }
        close_only = (
            index_history.supplement(data[k], history[k], rev, max(start, launched))
            if mode == "price"
            else 0
        )
        sources[k] = {
            "id": uid,
            "close_only": close_only,
            "revision": rev,
            "source": m["url"].split("?")[0],
            "launched": launched,
            "first": min(data[k], default=None),
            "last": max(data[k], default=None),
        }
    dates = sorted(set.intersection(*(set(d) for d in data.values())))
    if len(dates) < 2:
        raise ValueError("四条指数在所选日期没有足够的共同样本，请调整区间。")
    expected = trading_days(max(start, max(v[2] for v in PAIRS.values())), end)
    holes = sorted(set(expected) - set(dates))
    for k in PAIRS:
        sources[k]["missing"] = sorted(set(expected) - set(data[k]))
    months = {}
    for dt in dates:
        months.setdefault(dt[:7], []).append(dt)
    # Require both calendar endpoints and a complete month, including its previous close.
    from .etf.calendar import shift

    ranges = []
    for key, ds in months.items():
        prev = shift(ds[0], -1)
        after = shift(ds[-1], 1)
        if (
            prev
            and prev in dates
            and after
            and after[:7] != key
            and prev[:7] != key
            and trading_days(ds[0], ds[-1]) == ds
        ):
            ranges.append((key, prev, ds[-1]))
    monthly = [
        dict(month=key, **{k: (d[b] / d[a] - 1) * 100 for k, d in data.items()}) for key, a, b in ranges
    ]
    down = [r for r in monthly if r["000300"] < 0]
    metrics = []
    for k, d in data.items():
        delta = [x[k] - x["000300"] for x in down]
        metrics.append(
            dict(
                code=k,
                name=PAIRS[k][1],
                series=sources[k]["id"],
                return_pct=(d[dates[-1]] / d[dates[0]] - 1) * 100,
                defensive=sum(x > 0 for x in delta),
                average_excess=mean(delta) if delta else None,
                worst_excess=min(delta, default=None),
                **_risk([d[dt] for dt in dates], dates),
            )
        )
    curve = [dict(date=dt, **{k: d[dt] / d[dates[0]] * 100 for k, d in data.items()}) for dt in dates]
    warnings = [
        "同日对齐，各自首个共同收盘归一为 100。指数未扣产品费用与跟踪偏差，不能直接交易。",
        "仅纳入可核完整月，少跌指该月收益严格高于同期沪深 300。修复天数从谷底算到首次收复前高。",
        "回溯数据按基础指数发布日起截取。每条指数使用相同口径。",
    ]
    if mode == "price":
        warnings.append("价格指数未包含现金分红。只用当日收盘点位比较。")
        for code, source in sources.items():
            if source["close_only"]:
                warnings.append(
                    f"{code} 其中 {source['close_only']} 个交易日仅有收盘点位，已用于曲线和收益比较，未补造 K 线。"
                )
    else:
        warnings.append("全收益序列使用中证指数公布的点位，不再重复加入现金分红。")
    if holes:
        warnings.append(
            f"请求区间内有 {len(holes)} 个交易日缺少共同点位（{holes[0]} 至 {holes[-1]} 之间）。仅用四条序列同日均可见的记录，风险可能低估。"
        )
    summary = f"共 {len(monthly)} 个可比完整月，其中沪深 300 下跌 {len(down)} 个月。"
    if down:
        summary += (
            f"中证红利在其中 {metrics[1]['defensive']} 个月相对表现更好。相对占优的月份仍可能亏损。"
        )
    else:
        summary += "没有可比的下跌月，不能评价抗跌表现。"
    if mode == "price":
        price_revisions = [s["revision"] for s in sources.values()]
    aux = fundamentals(end, aux_versions, price_revisions, history_versions)
    return {
        "start": dates[0],
        "end": dates[-1],
        "requested_start": start,
        "requested_end": end,
        "revisions": [s["revision"] for s in sources.values()],
        "aux_versions": aux["versions"],
        "price_revisions": aux["price_versions"],
        "history_versions": history_versions,
        "fundamentals": aux,
        "mode": mode,
        "curve": curve,
        "monthly": monthly,
        "down_months": len(down),
        "metrics": metrics,
        "warnings": warnings,
        "summary": summary,
        "holes": holes,
        "sources": sources,
        "version": "csi-common/1.2",
    }


def diagnose(code, rows, jump, price_version=None):
    """Context, never causal attribution. Only use closes for the two visible valuation dates."""
    from .etf.calendar import shift

    if not jump:
        return None
    dt = date.fromisoformat(jump["date"])
    start = dt.replace(day=1)
    friday = start + timedelta(days=7 + (4 - start.weekday()) % 7)
    months = (12,) if code == "000922" else (6, 12)
    scheduled = dt.month in months and shift(friday.isoformat(), 1) == dt.isoformat()
    method = f"https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/indices/detail/files/zh_CN/{code}_Index_Methodology_cn.pdf"
    if code == "931468":
        method = "https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/indices/detail/files/zh_CN/20231208180546-931468_Index_Methodology_cn.pdf"
    i = next(i for i, r in enumerate(rows) if r["date"] == jump["date"])
    before, after = rows[i - 1], rows[i]
    p0 = p1 = revision = None
    if price_version != 0:
        try:
            _, bars, revision = load("CSI.INDEX." + code, price_version)
        except ValueError:
            if price_version is not None:
                raise
        else:
            prices = {
                b["date"]: b["close"]
                for b in bars
                if (b.get("available_date") or b["date"]) <= after["date"]
            }
            p0, p1 = prices.get(before["date"]), prices.get(after["date"])
    pe2 = (after["pe2"] / before["pe2"] - 1) * 100 if before["pe2"] and after["pe2"] else None
    price_delta = (p1 / p0 - 1) * 100 if p0 and p1 else None
    return {
        "before": before,
        "after": after,
        "price_before": p0,
        "price_after": p1,
        "price_pct": price_delta,
        "price_revision": revision,
        "pe2_pct": pe2,
        "scheduled": scheduled,
        "method": method,
        "context": "与编制方案的定期调样实施日重合。" if scheduled else "不在已核定期调样日。",
        "uncertainty": "日期对齐无法证明因果。需核对成分、股本、盈利与财报更新，尚不能分解各项贡献。",
        "weights": index_history.weight_evidence(code, jump["date"]),
    }


def fundamentals(end=None, aux_versions=None, price_revisions=None, history_versions=None):
    end = iso(end or today())
    if end > today():
        raise ValueError("截止日不能晚于今天。")
    if aux_versions is not None and (
        not isinstance(aux_versions, (list, tuple))
        or len(aux_versions) != 5
        or not all(type(v) is int and v >= 0 for v in aux_versions)
    ):
        raise ValueError("需要四个估值版本与一个分红版本。")
    versions = []
    if price_revisions is not None and (
        not isinstance(price_revisions, (list, tuple))
        or len(price_revisions) != 4
        or not all(type(v) is int and v >= 0 for v in price_revisions)
    ):
        raise ValueError("需要四个价格指数版本。")
    price_versions = []
    valuations = []
    history = index_history.read_all(PAIRS, end, history_versions)
    from .etf.calendar import shift

    for i, (code, (_, name, _)) in enumerate(PAIRS.items()):
        data = extra("valuation:" + code, aux_versions[i] if aux_versions else None)
        versions.append(data["version"] if data else 0)
        rows = (
            [
                r
                for r in data["rows"]
                if r["date"] <= end and (r.get("available_date") or r["date"]) <= end
            ]
            if data
            else []
        )
        changes = [
            {"date": b["date"], "delta": (b["pe1"] / a["pe1"] - 1) * 100}
            for a, b in itertools.pairwise(rows)
            if a["pe1"] and b["pe1"] and shift(a["date"], 1) == b["date"]
        ]
        jump = max(changes, key=lambda x: abs(x["delta"]), default=None)
        context = diagnose(code, rows, jump, price_revisions[i] if price_revisions else None)
        price_versions.append((context or {}).get("price_revision") or 0)
        valuations.append(
            {
                "code": code,
                "name": name,
                "rows": rows,
                "url": data["url"] if data and rows else None,
                "jump": jump,
                "diagnostic": context,
                "history": index_history.reference(code, name, history[code]),
            }
        )
    cash = extra("distribution:" + NAV, aux_versions[-1] if aux_versions else None)
    versions.append(cash["version"] if cash else 0)
    info = {
        "contract": CONTRACT if end >= CONTRACT["date"] else None,
        "dividends": [r for r in cash["rows"] if max(r["record"], r["date"], r["paid"]) <= end]
        if cash
        else [],
        "source": cash["url"] if cash else None,
    }
    return {
        "valuations": valuations,
        "fund": info,
        "end": end,
        "versions": versions,
        "price_versions": price_versions,
        "history_versions": [h["version"] if h else 0 for h in history.values()],
        "history_note": index_history.EXPLANATION,
        "warning": "估值来自中证指数近期表。P/E1 和 D/P1 按总股本，第二组按计算用股本。样本短，不估长期分位。跳变仅比较连续交易日。",
    }
