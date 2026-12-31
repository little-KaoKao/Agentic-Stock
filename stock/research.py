"""The chart, simulation, CLI and export paths call these functions unchanged."""

from __future__ import annotations

import uuid

from . import quotes, strategy, technical
from .base import SAMPLE, clean, db, digest, iso, now, pack, today, unpack
from .ta.manual import inspect as inspect_drawings
from .ta.series import integer, number, release_schedule

TECH = ("boll_n", "boll_k", "basis", "radius", "zone_pct")
PARAMS = ("budget", "threshold", "window", "reserve", "fee", "lot")
VIEWS = {
    "layer": ("bare", "boll", "ema", "long"),
    "oscillator": ("none", "macd", "rsi", "kdj"),
    "side": ("both", "support", "resistance"),
}
LABELS = {"day": "日线", "week": "周线"}


def prepare():
    from .base import initialize

    initialize()
    quotes.seed()


def source(meta, bars):
    # Only serialise a digest of the visible records. A later revision must not leak future values.
    info = {k: v for k, v in meta.items() if k not in ("raw_hash", "url")}
    if meta["source"] in ("tencent", "sample"):
        info["url"] = meta["url"].split("?")[0]
    elif meta["source"] == "csi":
        info["url"] = "https://www.csindex.com.cn/zh-CN/indices/index-detail/" + meta["code"]
    else:
        info["url"] = meta["url"]
    info["data_version"] = digest(bars)
    return info


def _clock(bars, day, period, step, freeze=None):
    if not step:
        return day
    n = integer(abs(step), "步数", 1, 60)
    times = {when for _, _, when in release_schedule(bars, today(), freeze, period)}
    dates = (
        sorted(x for x in times if x > day)
        if step > 0
        else sorted((x for x in times if x < day), reverse=True)
    )
    return dates[min(n, len(dates)) - 1] if dates else day


def normalize_drawings(items, bars, asof=None):
    dates = {r["date"] for r in bars}
    if not isinstance(items, list) or len(items) > 100:
        raise ValueError("最多支持 100 组手绘。")
    result = []
    for d in items:
        if (
            not isinstance(d, dict)
            or d.get("type") not in ("line", "zone")
            or not isinstance(d.get("points"), list)
            or len(d["points"]) != 2
        ):
            raise ValueError("手绘需要类型和两个锚点。")
        created = iso(d["created_asof"], "作画观察日") if "created_asof" in d else None
        if created and asof and created > asof:
            continue
        if not all(isinstance(p, dict) and "date" in p and "price" in p for p in d["points"]):
            raise ValueError("每个锚点需要日期和价格。")
        points = [
            {"date": iso(p["date"]), "price": number(p["price"], "锚点价格", 1e-12)} for p in d["points"]
        ]
        if any(p["date"] not in dates for p in points):
            continue
        if points[0]["date"] == points[1]["date"] and d["type"] == "line":
            raise ValueError("画线时请选两个不同的交易日。")
        normalized = {"type": d["type"], "points": sorted(points, key=lambda p: p["date"])}
        if created:
            if any(p["date"] > created for p in points):
                raise ValueError("手绘的锚点晚于作画观察日。")
            normalized["created_asof"] = created
        result.append(normalized)
    return result


def chart(
    symbol=SAMPLE,
    asof=None,
    period="day",
    freeze=None,
    step=0,
    revision=None,
    drawings=None,
    view=None,
    **options,
):
    meta, bars, rev = quotes.load(symbol, revision)
    day = iso(asof or min(today(), max(b.get("available_date") or b["date"] for b in bars)), "截止日")
    if day > today():
        raise ValueError("截止日不能晚于今天。")
    if freeze is not None:
        iso(freeze, "冻结日")
    day = _clock(bars, day, period, step, freeze)
    labels = {"price_only": True, "price_label": "全收益点位"} if meta["kind"] == "TRI" else {}
    result = technical.analyze(
        bars, day, period, freeze, **labels, **{k: options[k] for k in TECH if k in options}
    )
    if not result["bars"]:
        raise ValueError("该日期之前没有已可见的完整记录。可选择较晚日期或日线。")
    result["instrument"] = source(meta, result["bars"])
    if period == "week":
        result["warnings"].append(
            "周线以周五为界，只合并当时可见的记录。冻结后每周仅取首次可见的一组，迟报可能使该周不齐。解除冻结可按现有披露重算。"
        )
    elif freeze and any(b.get("available_date", b["date"]) != b["date"] for b in result["bars"]):
        result["warnings"].append(
            "按可知日回放。冻结后仅追加新记录，迟报若会改动已显示的历史则跳过。解除冻结可按现有披露重算。"
        )
    result["revision"] = rev
    result["drawings"] = normalize_drawings(drawings or [], result["bars"], day)
    if result["drawings"]:
        result["manual_checks"] = inspect_drawings(result, result["drawings"])
    vis = {
        "layer": "bare",
        "oscillator": "macd",
        "show_auto": True,
        "show_zones": False,
        "window": 90,
        "side": "both",
    }
    if view:
        for k, choices in VIEWS.items():
            if k in view:
                if view[k] not in choices:
                    raise ValueError("图层配置无效。")
                vis[k] = view[k]
        for k in ("show_auto", "show_zones"):
            if k in view:
                if not isinstance(view[k], bool):
                    raise ValueError("图层状态必须为布尔值。")
                vis[k] = view[k]
        if "window" in view:
            vis["window"] = integer(view["window"], "显示根数", 20, 360)
        if "viewport_end" in view:
            last = iso(view["viewport_end"], "视窗末日")
            if not any(b["date"] == last for b in result["bars"]):
                raise ValueError("视窗末日必须是截止日内已可见的记录。")
            if last != result["actual"]:
                vis["viewport_end"] = last
    result["view"] = vis
    return result


def render(result):
    m = result["instrument"]
    return technical.svg(
        result,
        title=m["code"] + " · " + m["name"],
        source=m["provider"],
        adjustment=m["basis"] + " · 事后重建",
        drawings=result["drawings"],
        unit=m["unit"],
        **{k: v for k, v in result["view"].items() if k not in {"side", "viewport_end"}},
    )


def _study(symbol, start, end, revision, engine, options):
    m, bars, rev = quotes.load(symbol, revision)
    if m["kind"] in ("INDEX", "TRI"):
        raise ValueError("指数无法直接成交。请使用 ETF 或场外基金。")
    if start is not None:
        iso(start, "实验起始日")
    if end is not None and iso(end) > today():
        raise ValueError("实验截止日不得晚于今天。")
    mode = {"raw": "raw", "nav": "nav"}.get(m["adjustment"], "adjusted")
    end = end or today()
    valid = [
        b
        for b in bars
        if (not start or b["date"] >= start)
        and b["date"] <= end
        and (b.get("available_date") or b["date"]) <= end
    ]
    if any(b.get("distribution_event") for b in valid):
        raise ValueError("该区间有分红或折算事件，当前净值模型未处理。请缩短区间以免误算。")
    result = engine(valid, start, end, mode=mode, **options)
    result["instrument"] = source(m, valid)
    result["revision"] = rev
    result["inputs"] = valid
    if m["source"] == "fund":
        result["warnings"].append(
            m.get("note", "") + " 实验按输入的统一费率模拟，未核实临时限购、暂停申赎或平台折扣。"
        )
    return result


def experiment(symbol=SAMPLE, start=None, end=None, revision=None, **options):
    return _study(
        symbol, start, end, revision, strategy.compare, {k: options[k] for k in PARAMS if k in options}
    )


def weekdays(
    symbol=SAMPLE, start=None, end=None, revision=None, *, budget=500, fee=0.05, lot=100, weeks=26
):
    from .weekdays import compare

    return _study(
        symbol, start, end, revision, compare, {"budget": budget, "fee": fee, "lot": lot, "weeks": weeks}
    )


def _insert(kind, symbol, day, label, payload, due=None, parent=None):
    uid = uuid.uuid4().hex
    stamp = now()
    with db(True) as conn:
        conn.execute(
            "INSERT INTO notes VALUES(?,?,?,?,?,?,?,?,?)",
            (uid, kind, symbol, stamp, day, due, label, pack(payload), parent),
        )
        if kind == "decision" and "up_probability" in payload:
            visible = payload["result"]
            conn.execute(
                "INSERT INTO forecasts(decision,observed,period,probability) VALUES(?,?,?,?)",
                (uid, visible["actual"], visible["period"], payload["up_probability"]),
            )
    return {
        "id": uid,
        "kind": kind,
        "symbol": symbol,
        "stamp": stamp,
        "day": day,
        "label": label,
        "due": due,
        "parent": parent,
    }


def decide(request, label, reason, counter, due, up_probability=None):
    label = clean(label, "判断", 160)
    reason = clean(reason, "理由", 2000)
    counter = clean(counter, "反证或失效条件", 2000)
    result = chart(**request)
    if iso(due, "复查日") <= result["asof"]:
        raise ValueError("复查日应晚于当前观察日。")
    payload = {"result": result, "figure": render(result), "reason": reason, "counter": counter}
    if up_probability is not None and up_probability != "":
        p = integer(up_probability, "上涨概率", 10, 90)
        if p % 10:
            raise ValueError("上涨概率按 10 个百分点选择。")
        payload["up_probability"] = p
    return _insert("decision", result["instrument"]["id"], result["asof"], label, payload, due)


def save_experiment(request, label):
    result = experiment(**request)
    return _insert(
        "experiment",
        result["instrument"]["id"],
        result["end"],
        clean(label, "实验名称"),
        {"result": result},
    )


def notes(kind=None):
    with db() as conn:
        return [
            dict(r)
            for r in conn.execute(
                """SELECT id,kind,symbol,stamp,day,due,label,parent,
                    EXISTS(SELECT 1 FROM notes c WHERE c.parent=n.id AND c.kind='review') reviewed
                    FROM notes n WHERE (? IS NULL OR kind=?) ORDER BY stamp DESC,rowid DESC""",
                (kind, kind),
            )
        ]


def note(uid):
    with db() as conn:
        x = conn.execute("SELECT * FROM notes WHERE id=?", (uid,)).fetchone()
    if not x:
        raise ValueError("没有该条研究记录。")
    row = dict(x)
    row.update(unpack(row.pop("payload")))
    return row


def review(uid, asof, next_step=""):
    x = note(uid)
    if x["kind"] != "decision":
        raise ValueError("只能复查判断。")
    if iso(asof) < x["due"]:
        raise ValueError("尚未到复查日期。")
    old = x["result"]
    # Prefer the fixed data version and explicitly identify a later share-price revision.
    _, bars, revision = quotes.load(x["symbol"], old["revision"])
    if bars[-1]["date"] < x["due"] or old["period"] == "week" and bars[-1]["date"] < asof:
        _, new, new_revision = quotes.load(x["symbol"])
        if new[-1]["date"] > bars[-1]["date"]:
            earlier = {b["date"]: b for b in new if b["date"] <= bars[-1]["date"]}
            if any(earlier.get(b["date"]) != b for b in bars) or len(earlier) != len(bars):
                raise ValueError(
                    "旧版行情已被修订或复权口径改变。为避免拼接出虚假涨跌，请保留原判断，另用新版本复盘。"
                )
            bars = new
            revision = new_revision
    if asof > today():
        raise ValueError("复查不能晚于今天。")
    later = technical.analyze(
        bars, asof, old["period"], freeze=old["freeze"] or old["asof"], **old["params"]
    )
    target = next(
        (r for r in later["bars"] if r["date"] >= x["due"] and r["date"] > old["actual"]), None
    )
    if not target:
        raise ValueError("还没有复查日之后可用的完整行情。可更新后再查。")
    if any(b.get("distribution_event") and old["actual"] < b["date"] <= target["date"] for b in bars):
        raise ValueError("复查区间有分红或折算，不能直接用单位净值计算变化。原判断保持不变。")
    start = old["bars"][-1]
    observed = technical.analyze(
        [b for b in bars if b["date"] <= target["date"]],
        target["available_date"],
        old["period"],
        freeze=old["freeze"] or old["asof"],
        **old["params"],
    )
    payload = {
        "expected": x["label"],
        "counter": x["counter"],
        "reason": x["reason"],
        "actual": target["date"],
        "close": target["close"],
        "initial": start["close"],
        "change_pct": (target["close"] / start["close"] - 1) * 100,
        "observation": observed["summary"],
        "revision": revision,
        "original_revision": old["revision"],
    }
    if old.get("drawings"):
        payload["manual_checks"] = inspect_drawings(observed, old["drawings"])
    if "up_probability" in x:
        from .calibration import score

        payload.update(score(x["up_probability"], start["close"], target["close"]))
    if next_step:
        payload["next_step"] = clean(next_step, "下次观察", 2000)
        payload["saved"] = _insert(
            "review", x["symbol"], target["date"], "复查 · " + x["label"], payload, parent=uid
        )
    return payload


def opinion(uid, author, body):
    original = note(uid)
    return _insert(
        "opinion",
        original["symbol"],
        original["day"],
        clean(author, "署名", 80),
        {"body": clean(body, "补充意见", 4000)},
        parent=uid,
    )
