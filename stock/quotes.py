"""Immutable market observations. New imports and refreshes are atomic at the series level."""

from __future__ import annotations

import csv
import io
import json
import re
from datetime import date, datetime

from .base import (
    CST,
    MATERIAL,
    SAMPLE,
    clean,
    data_path,
    db,
    digest,
    dumps,
    iso,
    now,
    pack,
    today,
    unpack,
)
from .network import OfflineError, fetch
from .ta.series import number

LOCAL_SERIES = MATERIAL / "专题" / "01-画线" / "练习行情.json"
FIELDS = (
    "market",
    "kind",
    "code",
    "share",
    "name",
    "date",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "adjustment",
    "available_date",
    "can_buy",
)
MARKETS = {"SH", "SZ", "OF", "CSI", "OTHER"}
KINDS = {"ETF", "FUND", "INDEX", "STOCK", "TRI"}
ADJUSTMENTS = {
    "raw": "不复权",
    "qfq": "前复权",
    "hfq": "后复权",
    "nav": "单位净值",
    "price": "价格指数",
    "tri": "全收益指数",
    "sample": "前复权请求 · 教学快照",
}
SOURCES = {
    "tencent": "腾讯证券日线",
    "fund": "天天基金单位净值",
    "csi": "中证指数官网",
    "sample": "本地练习行情 · 腾讯证券",
    "csv": "本地 CSV 导入",
}


def metadata(market, kind, code, name, source, adjustment, *, share="", url="", suffix="", **extra):
    if market not in MARKETS or kind not in KINDS or not re.fullmatch("[0-9A-Z]{1,16}", code):
        raise ValueError("市场或产品类型不支持，代码须为 1–16 位大写字母或数字。")
    if not re.fullmatch("[A-Z0-9]{0,8}", share):
        raise ValueError("份额类别只能包含 0–8 位大写字母或数字。")
    if adjustment not in ADJUSTMENTS or (kind == "FUND") != (adjustment == "nav"):
        raise ValueError("场外基金用 FUND 和 nav，其他类型应填写对应的复权或指数口径。")
    if (kind == "TRI") != (adjustment == "tri") or (kind == "INDEX") != (adjustment == "price"):
        raise ValueError("价格指数应配 price，全收益指数应配 tri。")
    if market in ("SH", "SZ", "OF") and not re.fullmatch("[0-9]{6}", code):
        raise ValueError("沪深和场外代码必须保留六位，包括前导零。")
    if (market == "OF") != (kind == "FUND"):
        raise ValueError("场外产品的市场用 OF，类别用 FUND。")
    if kind == "FUND" and not share:
        raise ValueError("场外产品须明确份额类别，如 A 或 C。确认为未分级的单一份额可填 SINGLE。")
    uid = ".".join(filter(None, ("CSV" if source == "csv" else "", market, kind, code, share, suffix)))
    return dict(
        id=uid,
        market=market,
        kind=kind,
        code=code,
        name=clean(name, "名称", 60),
        share=share,
        source=source,
        provider=SOURCES[source],
        url=url,
        adjustment=adjustment,
        basis=ADJUSTMENTS[adjustment],
        currency="CNY",
        unit="点" if kind in ("INDEX", "TRI") else "元",
        disclosure="历史事后重建，未提供公布时间的记录按所属日收盘后可见处理。",
        **extra,
    )


def row(dt, op, close, high, low, volume, *, known=None, can_buy=True):
    dt = iso(dt, "所属日")
    if dt > today():
        raise ValueError("所属日不能晚于本地上海日期。")
    if known and iso(known, "可知日") < dt:
        raise ValueError("可知日早于所属日。")
    c = number(close, "收盘或净值", 1e-12)
    vals = [
        None if x is None or x == "" else number(x, k, 1e-12)
        for k, x in (("开盘", op), ("最高", high), ("最低", low))
    ]
    op, high, low = vals
    if any(v is not None for v in vals) and (
        None in vals or not (low <= min(op, c) <= max(op, c) <= high)
    ):
        raise ValueError("开高低收不完整或价格超出高低区间。")
    vol = None if volume is None or volume == "" else number(volume, "成交量", 0, 1e24)
    out = {"date": dt, "open": op, "close": c, "high": high, "low": low, "volume": vol}
    if known:
        out["available_date"] = known
    if not can_buy:
        out["can_buy"] = False
    return out


def _merge(old, rows, full):
    if len({r["date"] for r in rows}) != len(rows):
        raise ValueError("同一天出现多条行情，未覆盖原记录。")
    entries = {r["date"]: r for r in old}
    new = {r["date"]: r for r in rows}
    if full and entries:
        first = min(new)
        incomplete = [dt for dt in entries if dt >= first and dt not in new]
        if incomplete or max(new) < max(entries):
            raise ValueError("新响应缺少原有交易日或截止日期倒退，保留上一版。")
    stats = {
        "added": sum(dt not in entries for dt in new),
        "revised": sum(dt in entries and entries[dt] != r for dt, r in new.items()),
        "skipped": sum(entries.get(dt) == r for dt, r in new.items()),
    }
    entries.update(new)
    return [entries[dt] for dt in sorted(entries)], stats


def save(meta, bars, *, preview=False, full=False, expect=None, history=None):
    if not bars:
        raise ValueError("没有可用数据，已保留原版本。")
    with db(not preview) as conn:
        uid = meta["id"]
        prior = conn.execute(
            "SELECT s.* FROM instruments i JOIN series s ON i.revision=s.id WHERE i.id=?", (uid,)
        ).fetchone()
        if prior:
            saved = json.loads(prior["info"])
            if any(
                meta[k] != saved[k] for k in ("source", "adjustment", "kind", "share", "market", "code")
            ):
                raise ValueError("同一身份的复权、类型或来源改变。请另建序列。")
            if meta["source"] == "csv" and meta["name"] != saved["name"]:
                raise ValueError("同一身份的名称不同，请检查代码或份额类别。")
        merged, stats = _merge(unpack(prior["bars"]) if prior else [], bars, full)
        h = digest(merged)
        marker = digest([meta, h, prior["hash"] if prior else None, bars])
        if expect and expect != marker:
            raise ValueError("预览后数据有变，请重新预览。")
        result = dict(
            symbol=uid,
            name=meta["name"],
            first=merged[0]["date"],
            last=merged[-1]["date"],
            count=len(merged),
            hash=h,
            token=marker,
            **stats,
        )
        if preview:
            return result
        if not prior:
            conn.execute(
                "INSERT INTO instruments(id,code,market,kind,share,name,info) VALUES (?,?,?,?,?,?,?)",
                (
                    uid,
                    meta["code"],
                    meta["market"],
                    meta["kind"],
                    meta["share"],
                    meta["name"],
                    dumps(meta),
                ),
            )
        conn.execute(
            "INSERT OR IGNORE INTO series(symbol,hash,first,last,count,created,info,bars) VALUES(?,?,?,?,?,?,?,?)",
            (uid, h, result["first"], result["last"], result["count"], now(), dumps(meta), pack(merged)),
        )
        rev = conn.execute("SELECT id FROM series WHERE symbol=? AND hash=?", (uid, h)).fetchone()[0]
        conn.execute(
            "UPDATE instruments SET revision=?,name=?,info=? WHERE id=?",
            (rev, meta["name"], dumps(meta), uid),
        )
        result["revision"] = rev
        if history is not None:
            from .index_history import commit

            commit(conn, meta, merged, history, rev)
    return result


def seed():
    with db() as conn:
        if conn.execute("SELECT 1 FROM instruments WHERE id=?", (SAMPLE,)).fetchone():
            return
    raw = LOCAL_SERIES.read_bytes()
    data = json.loads(raw.decode("utf-8-sig"))
    if data["fields"] != ["日期", "开", "收", "高", "低", "量"]:
        raise ValueError("原始行情列发生变化，请核对后再导入。")
    meta = metadata(
        "SZ",
        "ETF",
        data["symbol"],
        "机器人ETF天弘",
        "sample",
        "sample",
        suffix="CASE",
        url=data["url"].split("?")[0],
        volume_unit="原源量值",
        file="练习行情.json",
    )
    save(meta, [row(*r[:6]) for r in data["prices"]])


def symbols(q=""):
    with db() as conn:
        entries = conn.execute("""SELECT s.info, s.first,s.last,s.count,s.id AS revision,s.created,
            CASE WHEN i.id LIKE 'CSV.%' THEN s.bars END AS local_bars,
            (SELECT stamp FROM sync_log WHERE symbol=i.id AND success=1 ORDER BY id DESC LIMIT 1) AS last_success,
            (SELECT message FROM sync_log WHERE symbol=i.id ORDER BY id DESC LIMIT 1) AS refresh_status
            FROM instruments i JOIN series s ON s.id=i.revision ORDER BY i.id""").fetchall()
    items = []
    for r in entries:
        x = {
            **json.loads(r["info"]),
            **{k: v for k, v in dict(r).items() if k not in ("info", "local_bars")},
        }
        x["last_available"] = (
            min(today(), max(b.get("available_date") or b["date"] for b in unpack(r["local_bars"])))
            if r["local_bars"]
            else x["last"]
        )
        items.append(x)
    term = q.strip().upper()
    return sorted(
        (x for x in items if any(term in x[k].upper() for k in ("id", "code", "name", "provider"))),
        key=lambda x: (x["id"] != SAMPLE, x["source"] == "csi", x["id"]),
    )


def resolve(symbol):
    if not symbol:
        return SAMPLE
    with db() as conn:
        if conn.execute("SELECT 1 FROM instruments WHERE id=?", (symbol,)).fetchone():
            return symbol
        rows = conn.execute(
            "SELECT id FROM instruments WHERE code=? OR name=?", (symbol, symbol)
        ).fetchall()
    if len(rows) == 1:
        return rows[0][0]
    if len(rows) > 1:
        if {r[0] for r in rows} == {SAMPLE, "SZ.ETF.159770"}:
            return "SZ.ETF.159770"
        raise ValueError("有多个候选，请用完整标识选择：" + "、".join(r[0] for r in rows))
    raise ValueError("未找到该标的的本地行情。请先下载或导入数据。")


def load(symbol=SAMPLE, revision=None):
    uid = resolve(symbol)
    with db() as conn:
        r = conn.execute(
            """SELECT s.* FROM series s JOIN instruments i ON i.id=s.symbol
                          WHERE i.id=? AND s.id=coalesce(?,i.revision)""",
            (uid, revision),
        ).fetchone()
    if r is None:
        raise ValueError("未找到对应的数据版本。")
    return json.loads(r["info"]), unpack(r["bars"]), r["id"]


def csv_import(text, token=None):
    if not isinstance(text, str) or len(text) > 4_000_000:
        raise ValueError("需要 4 MB 以内的 UTF-8 CSV。")
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff"), newline=""), strict=True)
    try:
        cols = reader.fieldnames
    except csv.Error:
        return {
            "valid": False,
            "errors": [{"line": 1, "error": "表头引号或换行错误。"}],
            "committed": False,
        }
    if not cols or set(cols) != set(FIELDS) or len(cols) != len(FIELDS):
        raise ValueError("表头与模板不一致，请保留所有列名并使用英文逗号。")
    errors, rows, dates, meta = [], [], set(), None
    try:
        for r in reader:
            try:
                if None in r or None in r.values():
                    raise ValueError("列数不一致。")
                v = {k: x.strip() for k, x in r.items()}
                if v["adjustment"] == "sample":
                    raise ValueError("不能导入内置样本类型。")
                m = metadata(
                    v["market"],
                    v["kind"],
                    v["code"],
                    v["name"],
                    "csv",
                    v["adjustment"],
                    share=v["share"],
                )
                if meta and m != meta:
                    raise ValueError("每次只导入一个标的，一种份额和口径。")
                nav = m["kind"] in ("FUND", "TRI")
                if nav and any(v[k] for k in ("open", "high", "low", "volume")):
                    raise ValueError("净值或全收益序列的开高低量列应留空。")
                if not nav and not v["open"]:
                    raise ValueError("价格序列必须提供完整开高低收。")
                if v["date"] in dates:
                    raise ValueError("文件内重复日期。")
                if v["can_buy"] not in ("0", "1", ""):
                    raise ValueError("can_buy 只接受 1、0 或空白。")
                rows.append(
                    row(
                        v["date"],
                        v["open"],
                        v["close"],
                        v["high"],
                        v["low"],
                        v["volume"],
                        known=v["available_date"] or None,
                        can_buy=v["can_buy"] != "0",
                    )
                )
                dates.add(v["date"])
                meta = m
            except (TypeError, ValueError) as e:
                errors.append({"line": reader.line_num, "error": str(e)})
                if len(errors) >= 40:
                    break
    except csv.Error:
        errors.append({"line": reader.line_num, "error": "CSV 引号或换行错误。"})
    if errors:
        return {"valid": False, "errors": errors, "committed": False}
    if not rows:
        raise ValueError("文件没有行情行。")
    if token is not None and not re.fullmatch("[a-f0-9]{64}", str(token)):
        raise ValueError("缺少有效预览摘要。")
    result = save(meta, rows, preview=token is None, expect=token)
    return dict(valid=True, committed=token is not None, meta=meta, sample=rows[:3], **result)


def archive(raw, source):
    path = data_path() / "sources" / source / digest(raw)
    path.parent.mkdir(exist_ok=True, parents=True)
    if not path.exists():
        path.write_bytes(raw)
    return path.name


def sync_log(symbol, ok, message):
    with db(True) as conn:
        conn.execute(
            "INSERT INTO sync_log(symbol,stamp,success,message) VALUES(?,?,?,?)",
            (symbol, now(), int(ok), message),
        )


def parse_tencent(code, market, body, url):
    key = market.lower() + code
    payload = json.loads(body)
    d = payload["data"][key]
    qt = d["qt"][key]
    if payload["code"] != 0 or qt[2] != code or not d.get("day") or "ETF" not in qt[1].upper():
        raise ValueError("行情代码、类型或返回记录不匹配。")
    current = now()
    bars = [
        row(*r[:6])
        for r in d["day"]
        if r[0] < current[:10] or r[0] == current[:10] and current[11:16] >= "15:10"
    ]
    meta = metadata(
        market,
        "ETF",
        code,
        qt[1],
        "tencent",
        "raw",
        url=url,
        volume_unit="接口原始量",
        note="未复权日线。选择真实手数时仅模拟交易单位，未自动处理分红或折算。",
    )
    return meta, bars


def _js_value(text, key):
    # JSON literals only: do not execute remote JavaScript.
    match = re.search(r"\bvar\s+" + re.escape(key) + r"\s*=\s*", text)
    if not match:
        raise ValueError("净值响应缺少 " + key)
    return json.JSONDecoder().raw_decode(text, match.end())[0]


def parse_nav(code, share, body, url):
    from .etf.calendar import MAX_DATE, MIN_DATE, is_open

    text = body.decode("utf-8-sig")
    name = _js_value(text, "fS_name")
    if _js_value(text, "fS_code") != code or not name.endswith(share):
        raise ValueError("场外基金代码或份额类别不符。")
    bars = []
    for n in _js_value(text, "Data_netWorthTrend"):
        dt = datetime.fromtimestamp(n["x"] / 1000, CST).date().isoformat()
        if n["y"] is not None and dt <= today():
            accept = True
            if code in ("460300", "016440", "016441"):
                stamp = date.fromisoformat(dt)
                accept = is_open(stamp) if MIN_DATE <= stamp <= MAX_DATE else stamp.weekday() < 5
                if code in ("016440", "016441") and dt < "2022-10-12":
                    accept = False
            b = row(dt, None, n["y"], None, None, None, can_buy=accept)
            if n.get("unitMoney"):
                b["distribution_event"] = True
            bars.append(b)
    assumed = (
        "已排除周末及已核日历中的休市日，历史限购与逐日开放状态仍需核实。"
        if code in ("460300", "016440", "016441")
        else "缺少开放记录，按有净值的样本日模拟受理。"
    )
    meta = metadata(
        "OF",
        "FUND",
        code,
        name,
        "fund",
        "nav",
        share=share,
        url=url,
        note="单位净值未含现金分红。" + assumed,
    )
    return meta, bars


def refresh(symbol):
    uid = symbol.upper()
    if uid == SAMPLE:
        raise ValueError("教学样本已锁定，请选择同代码的市场日线进行更新。")
    try:
        if re.fullmatch(r"(?:SH|SZ)\.ETF\.\d{6}", uid):
            market, _, code = uid.split(".")
            if (market == "SH" and not code.startswith("5")) or (
                market == "SZ" and not code.startswith("1")
            ):
                raise ValueError("请核实 ETF 代码与市场。")
            url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={market.lower()}{code},day,2024-01-01,{today()},800,"
            body = fetch(url)
            meta, bars = parse_tencent(code, market, body, url)
        elif re.fullmatch(r"OF\.FUND\.\d{6}\.[A-Z0-9]{1,8}", uid):
            _, _, code, share = uid.split(".")
            url = f"https://fund.eastmoney.com/pingzhongdata/{code}.js"
            body = fetch(url)
            meta, bars = parse_nav(code, share, body, url)
        elif uid.startswith("CSI."):
            from .dividend import csi_history

            meta, bars, body = csi_history(uid)
        else:
            raise ValueError("不支持在线更新此身份。自定义序列请按模板导入。")
        if meta["id"] != uid:
            raise ValueError("上游标的身份不符，已放弃更新。")
        meta["raw_hash"] = archive(body, meta["source"])
        history = None
        if meta["source"] == "csi" and meta["kind"] == "INDEX":
            from .index_history import parse

            history = parse(meta, body, bars[-1]["date"])
        result = save(meta, bars, full=True, history=history)
    except (OfflineError, ValueError, IndexError, KeyError, TypeError, OSError, OverflowError) as e:
        error = (
            str(e)
            if isinstance(e, ValueError) and not isinstance(e, json.JSONDecodeError)
            else "来源格式变动或读写失败。"
        )
        sync_log(uid, False, error[:220])
        raise ValueError(error[:220]) from None
    sync_log(
        uid, True, f"已核对至 {result['last']} · 新增 {result['added']} 条，修订 {result['revised']} 条"
    )
    return result
