"""Portable, script-free market research. Never package notes, account books, or original course materials."""

from __future__ import annotations

import html
import re
import uuid
from zipfile import ZIP_DEFLATED, ZipFile

from .base import ROOT, data_path, db, digest, dumps, now
from .research import LABELS, render

NAMES = {
    "chart": "读图复盘",
    "etf": "每日份额",
    "detail": "单只 ETF 复核",
    "strategy": "同预算实验",
    "weekdays": "定投日对照",
    "dividend": "红利观察",
    "feeder": "联接份额对照",
}
SAFE_FILES = ("index.html", "report.md", "data.json", "chart.svg", "manifest.json", "research.zip")
STYLE = """
*{box-sizing:border-box}body{margin:0;background:#eef3f1;color:#152f37;font:16px/1.75 'Microsoft YaHei UI','PingFang SC',sans-serif}
main{background:#fff;margin:3vw auto;max-width:1080px;padding:4vw;border-top:6px solid #10786b;box-shadow:0 4px 30px #183b3210}
header,footer{color:#567174;font-size:13px;letter-spacing:.04em}h1{font-size:clamp(23px,3vw,34px);line-height:1.4;margin:14px 0}
h2{font-size:19px;margin:30px 0 10px}p{margin:9px 0}svg{display:block;width:100%;height:auto;border:1px solid #dae7e5;border-radius:12px}
td,th{text-align:right;padding:10px 12px;border-bottom:1px solid #e4eceb;font-variant-numeric:tabular-nums;white-space:nowrap}
td:first-child,th:first-child{text-align:left}th{color:#54716f;background:#eff6f5}table{width:100%;border-collapse:collapse;font-size:14px}
div{overflow:auto}aside{border-left:4px solid #168675;background:#f0f7f6;padding:15px 20px;margin:20px 0}
code{display:block;word-break:break-all;background:#f3f6f6;padding:14px;white-space:pre-wrap}
footer{border-top:1px solid #e0e8e6;padding-top:20px;margin-top:30px}a{color:#116d68}p{overflow-wrap:anywhere}
@media print{body{background:white}main{margin:0;padding:0;box-shadow:none}svg,tr{break-inside:avoid}h2{break-after:avoid}}
"""


def esc(value):
    return html.escape(str(value), quote=True)


def md_text(value):
    """Keep imported names and provider fields literal in Markdown viewers."""
    text = " ".join(str(value).splitlines())
    return re.sub(r"([\\\[\]_\x60*|~])", r"\\\1", html.escape(text, quote=False))


def fmt(x, n=2, sign=False):
    return "—" if x is None else (f"{x:+,.{n}f}" if sign else f"{x:,.{n}f}")


def curve_svg(rows, keys, title, unit):
    w, h = 1100, 440
    vals = [r[k] for r in rows for k, _, _ in keys]
    lo, hi = min(vals), max(vals)
    pad = max((hi - lo) * 0.06, abs(lo) * 0.001, 0.01)
    lo -= pad
    hi += pad

    def x(i):
        return 105 + 950 * i / max(1, len(rows) - 1)

    def y(v):
        return 362 - 270 * (v - lo) / (hi - lo)

    chunks = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" font-family="Microsoft YaHei, sans-serif" fill="#28424b"><rect width="100%" height="100%" fill="white"/><text x="36" y="43" font-size="21" font-weight="bold">{esc(title)} · {esc(unit)}</text>'
    ]
    for j in range(5):
        value = lo + j * (hi - lo) / 4
        chunks.append(
            f'<path d="M105 {y(value)}H1055" stroke="#deebe9"/><text x="96" text-anchor="end" y="{y(value) + 5}" font-size="14">{fmt(value, 1)}</text>'
        )
    for i, (key, label, color) in enumerate(keys):
        path = " ".join(f"{x(n):.2f},{y(r[key]):.2f}" for n, r in enumerate(rows))
        dash = "6 3" if i == 1 else "none"
        chunks.append(
            f'<polyline points="{path}" stroke="{color}" stroke-width="2.6" stroke-dasharray="{dash}" fill="none"/><text x="{440 + i * 160}" y="44" font-size="14" fill="{color}">{"┄" if i == 1 else "━"} {esc(label)}</text>'
        )
    for i in sorted({round(j * (len(rows) - 1) / 4) for j in range(5)}):
        chunks.append(
            f'<text x="{x(i)}" y="393" text-anchor="middle" font-size="14">{esc(rows[i]["date"])}</text>'
        )
    return "".join(chunks) + "</svg>"


def bars_svg(rows, title):
    h = 124 + 40 * max(1, len(rows))
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1100 {h}" font-family="Microsoft YaHei, sans-serif" fill="#203e46"><rect width="100%" height="100%" fill="white"/><text x="36" y="43" font-size="21" font-weight="bold">{esc(title)}</text><path d="M570 72 V{h - 38}" stroke="#cbd6d4"/>'
    ]
    scale = max([abs(g["delta"]) for g in rows] + [1])
    for i, g in enumerate(rows):
        yy = 82 + i * 40
        value = g["delta"]
        col = "#c04437" if value > 0 else "#097969"
        width = abs(value) / scale * 294
        out.append(
            f'<text x="36" y="{yy + 16}" font-size="16">{esc(g["name"][:14])}</text><rect x="{570 - width if value < 0 else 570}" y="{yy}" width="{width:.2f}" height="20" rx="3" fill="{col}"/><text x="1060" y="{yy + 16}" fill="{col}" text-anchor="end" font-size="17">{fmt(value, 2, True)}</text>'
        )
    if not rows:
        out.append('<text x="40" y="100">没有可比且已分类的产品</text>')
    return "".join(out) + "</svg>"


class Document:
    def __init__(self, title, stamp, figure):
        self.title = title
        self.figure = figure
        self.stamp = stamp
        self.md = [f"# {md_text(title)}", f"Agentic Stock · {stamp} · 规则计算"]
        self.body = [f"<header>AGENTIC STOCK　/　本地研究　·　{stamp}</header><h1>{esc(title)}</h1>"]

    def p(self, text, tag="p"):
        self.md.append(("## " if tag == "h2" else "") + md_text(text))
        self.body.append(f"<{tag}>{esc(text)}</{tag}>")

    def illustration(self):
        self.md.append(f"![{md_text(self.title)}](chart.svg)")
        self.body.append(self.figure)

    def table(self, columns, rows):
        values = [[str(x) for x in r] for r in rows]
        self.body.append(
            "<div><table><thead><tr>"
            + "".join(f"<th>{esc(h)}</th>" for h in columns)
            + "</tr></thead><tbody>"
            + "".join("<tr>" + "".join(f"<td>{esc(x)}</td>" for x in r) + "</tr>" for r in values)
            + "</tbody></table></div>"
        )
        tab = [columns, ["---"] * len(columns)] + values
        self.md.append("\n".join("| " + " | ".join(md_text(x) for x in r) + " |" for r in tab))

    def close(self, command):
        self.p("如何复核", "h2")
        self.p("在项目目录中用下列命令重算。数据版本、参数与明细保存在同包 data.json，图可单独打开。")
        self.body.append(f"<code>{esc(command)}</code>")
        self.md.append("```powershell\n" + command + "\n```")
        self.p(
            "本报告由本机规则计算生成，仅供个人研究与教学。历史观察不代表未来，不构成投资建议。",
            "footer",
        )
        return (
            "<!doctype html><html lang='zh-CN'><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            "<meta http-equiv='Content-Security-Policy' content=\"default-src 'none'; style-src 'unsafe-inline'\">"
            f"<title>{esc(self.title)}</title><style>{STYLE}</style><main>"
            + "".join(self.body)
            + "</main></html>",
            "\n\n".join(self.md) + "\n",
        )


def _instrument(doc, m):
    doc.p(f"来源为{m['provider']}，{m['basis']}，单位为{m['unit']}。{m['disclosure']}")
    if m.get("note"):
        doc.p(m["note"])
    if m.get("url"):
        doc.p(m["url"])
    doc.p("可见数据摘要 SHA-256 · " + m["data_version"])


def _chart(r, stamp, *, original=None):
    m, p, v = r["instrument"], r["params"], r["view"]
    doc = Document(
        f"{m['name']} {m['code']} · {LABELS[r['period']]}复盘 · {r['asof']}",
        stamp,
        original if original is not None else render(r),
    )
    doc.p(
        f"观察至 {r['asof']}，末条 {r['actual']}，共 {len(r['bars'])} 根。锚点观察截止 {r['freeze'] or r['asof']}。"
    )
    doc.p(r["summary"] if v["show_auto"] else r["lessons"]["candle"], "aside")
    if v.get("viewport_end"):
        doc.p(
            f"当前放大区间的最右一根为 {v['viewport_end']}，选点、失效与页首行情仍按观察日 {r['asof']} 计算。"
        )
    doc.illustration()
    for line in r.get("manual_checks", []):
        title = "两点线" if line["type"] == "line" else "水平区"
        doc.p(f"手绘 {line['number']} · {title}", "h2")
        doc.p(
            f"作画观察日 {line['created_asof'] or '未记'}。{line['geometry']} 按{line['basis_label']}左右各 {line['radius']} 根核对。"
        )
        doc.table(
            ["日期", "自选价", "对应位置", "作画时已确认"],
            [
                [
                    a["date"],
                    fmt(a["price"], 5),
                    a["label"],
                    "、".join(x["confirmed"] + " " + x["label"] for x in a["confirmed"]) or "无确认依据",
                ]
                for a in line["anchors"]
            ],
        )
        if line["warning"]:
            doc.p(line["warning"])
        for side, case in line["tests"].items():
            role = "支撑" if side == "support" else "压力"
            doc.p(f"若用作{role}，末条边界 {fmt(case['value'], 5)}。{case['rule']} {case['summary']}")
            if case["first_probe"]:
                probe = case["first_probe"]
                doc.p(
                    f"{probe['date']} 盘中越过 {fmt(probe['value'], 5)}，收盘 {fmt(probe['close'], 5)}，未满足收盘越界。"
                )
    if v["show_auto"]:
        for name, side in (("支撑", "support"), ("压力", "resistance")):
            line = r["lines"][side]
            doc.p(name + "候选", "h2")
            if not line:
                doc.p("尚无足够的已确认点。")
                continue
            doc.p(line["reason"])
            doc.table(
                ["锚点", "价格", "可确认日"],
                [[a["date"], fmt(a["price"], 4), a["confirmed"]] for a in line["anchors"]],
            )
            doc.p(line["rule"])
            lost = line["invalid"]
            doc.p(
                f"{lost['date']} {lost['reason']}，收盘 {fmt(lost['close'], 4)}，边界 {fmt(lost['value'], 4)}。"
                if lost
                else "在可见记录中尚未失效。"
            )
        if v.get("show_zones"):
            for z in r["zones"]:
                doc.p(
                    f"{'支撑' if z['side'] == 'support' else '压力'}区 {z['low']}–{z['high']}。{z['reason']} {z['rule']}"
                )
    doc.p("读图提示与局限", "h2")
    for k in ("candle", "ema", "boll", "macd", "kdj", "rsi"):
        if k in r["lessons"]:
            doc.p(r["lessons"][k])
    for msg in r["warnings"]:
        doc.p(msg)
    _instrument(doc, m)
    command = (
        f".\\stock.cmd chart {m['id']} --asof {r['asof']} --period {r['period']} --revision {r['revision']}"
        + (f" --freeze {r['freeze']}" if r["freeze"] else "")
        + f" --basis {p['basis']} --radius {p['radius']} --boll-n {p['boll_n']} --boll-k {p['boll_k']} --zone-pct {p['zone_pct']}"
        f" --layer {v['layer']} --oscillator {v['oscillator']} --window {v['window']} --side {v.get('side', 'both')}"
        + (f" --viewport-end {v['viewport_end']}" if v.get("viewport_end") else "")
        + (" --no-auto" if not v["show_auto"] else "")
        + (" --zones" if v["show_zones"] else "")
        + " --export"
    )
    if r["drawings"]:
        doc.p(
            "原始坐标保存在 data.json 的 result.drawings 中。作画日期是观察日，不能证明当时有过实际决策。两个方向分别检验，不能事后挑选有利的一项。"
        )
    return doc, command


def _strategy(r, stamp):
    m = r["instrument"]
    doc = Document(
        f"{m['name']} · 同预算实验 · {r['start']} 至 {r['end']}",
        stamp,
        curve_svg(
            r["curve"],
            [("fixed", "定投", "#116e68"), ("timing", "择时", "#c68028")],
            "两账户总资产（含现金）",
            "元",
        ),
    )
    doc.p(
        f"每账户投入 {fmt(r['invested'])} 元，实际样本 {r['days']} 日。区间末次可知日期 {r['last_available']}。"
    )
    doc.p(r["summary"], "aside")
    doc.illustration()
    doc.table(
        ["计划", "总资产 / 元", "市值", "现金", "费用", "成交次数", "投入收益率", "净值回撤"],
        [
            [
                x["name"],
                fmt(x["assets"]),
                fmt(x["market"]),
                fmt(x["cash"]),
                fmt(x["fees"]),
                x["trades"],
                fmt(x["return_pct"]) + "%",
                fmt(x["max_drawdown_pct"]) + "%",
            ]
            for x in (r["fixed"], r["timing"])
        ],
    )
    doc.p("规则与风险", "h2")
    for msg in r["rules"] + r["warnings"]:
        doc.p(msg)
    for x in (r["fixed"], r["timing"]):
        doc.p(x["name"] + " · 逐笔账本", "h2")
        doc.table(
            ["信号日", "办理日", "动作", "状态", "价格", "份额", "金额", "费用", "余款"],
            [
                [
                    b["signal_date"],
                    b.get("execution_date") or "—",
                    b["action"],
                    b["status"],
                    fmt(b["price"], 4),
                    fmt(b["quantity"], 4),
                    fmt(b["amount"]),
                    fmt(b["fee"]),
                    fmt(b["cash"]),
                ]
                for b in x["ledger"]
            ],
        )
    _instrument(doc, m)
    command = (
        f".\\stock.cmd strategy {m['id']} --start {r['requested_start'] or r['start']} --end {r['requested_end'] or r['end']} --revision {r['revision']} "
        + " ".join(f"--{k} {v}" for k, v in r["params"].items() if k != "mode")
        + " --export"
    )
    return doc, command


def _etf(r, stamp):
    def good(g):
        return g.get("delta") is not None and g.get("name") not in ("未分类", "未核实", "未识别")

    selected = sorted((g for g in r["industries"] if good(g)), key=lambda x: -x["delta"])
    shown = selected if len(selected) <= 12 else selected[:6] + selected[-6:]
    label = "日报" if r["days"] == 1 else "区间观察"
    market = {"SH": "沪市", "SZ": "深市"}.get(r.get("market"), "沪深两市")
    scope = {"a": "A 股股票型", "all": "全部 ETF"}.get(r["scope"], r["scope"])
    doc = Document(
        f"ETF 份额{label} · {r['start']} 至 {r['end']}",
        stamp,
        bars_svg(shown, "可比行业与主题份额增减 · 万份"),
    )
    doc.p(
        f"{market} · {scope} · {r['days']} 个交易日。数值单位万份，百分比以同一批可比产品期初份额为分母。"
    )
    total = r["total"]
    if total["count"]:
        change = fmt(total["pct"], 4, True) + "%" if total["pct"] is not None else "期初为零，增幅留空"
        doc.p(
            f"可比 {total['count']:,} 只，合计 {fmt(total['previous'])} → {fmt(total['current'])} 万份，变化 {fmt(total['delta'], 2, True)} 万份（{change}）。"
            f"其中 {total['up']} 只增加、{total['down']} 只减少、{total['unchanged']} 只持平。",
            "aside",
        )
        if total["drivers"]:
            top = total["drivers"][0]
            doc.p(
                f"绝对变化最大的是 {top['code']} {top['name']}（{fmt(top['delta'], 2, True)} 万份），占全部产品绝对变化之和的 {fmt(top['gross_pct'])}%。"
                f"不计这只产品，其余产品的净变化为 {fmt(top['net_without'], 2, True)} 万份。"
            )
    else:
        doc.p("该区间与筛选范围内没有可比产品。下表仅展示披露进度和资料缺口。", "aside")
    doc.p("份额增减反映存量变化，无法直接得到现金流或确认机构身份。历史补采只供事后研究。")
    doc.p("交易所披露进度 · 每个市场全部 ETF", "h2")
    doc.table(
        ["市场", "披露至", "应有", "实得", "可比", "待披露", "未分行业", "指数待核"],
        [
            [k]
            + [
                v.get(n)
                if v.get(n) is not None and not (n == "expected" and not v.get("scope_known"))
                else "未知"
                for n in (
                    "latest",
                    "expected",
                    "received",
                    "comparable",
                    "pending",
                    "unclassified",
                    "unknown_index",
                )
            ]
            for k, v in r["markets"].items()
        ],
    )
    if r["scope"] == "a":
        doc.p("上表含其他类型产品。A 股股票型筛选仅作用于可比合计、分组及产品明细。")
    for msg in r["warnings"]:
        doc.p(msg)
    doc.illustration()
    if selected:
        doc.p("贡献拆分 · 增减两端最多各三组", "h2")
        extremes = [g for g in selected if g["delta"] > 0][:3] + [
            g for g in reversed(selected) if g["delta"] < 0
        ][:3]
        for g in extremes:
            items = "、".join(
                f"{item['code']} {item['name']} {fmt(item['delta'], 2, True)}" for item in g["drivers"]
            )
            doc.p(
                f"{g['name']}　{fmt(g['delta'], 2, True)} 万份。组内绝对变化较大的产品有 {items} 万份。"
                f"剔除第一只后，组内净变化为 {fmt(g['drivers'][0]['net_without'], 2, True)} 万份。"
            )
        if not extremes:
            doc.p("所选范围内，各已分类组的净变化均为零。")
    doc.p(r["rules"])
    if r.get("as_of_note"):
        doc.p(r["as_of_note"])
    estimate = r.get("estimate", {})
    doc.p("单日估算申赎金额 · 独立口径", "h2")
    if estimate.get("available"):
        doc.p(
            f"{estimate['date']} 已覆盖 {estimate['covered']} / {estimate['eligible']} 只符合条件的产品，"
            f"覆盖 {fmt(estimate['coverage'])}%，合计 {fmt(estimate['amount'], 3, True)} 万元。"
        )
        doc.p(estimate["note"])
        if estimate.get("historical"):
            for market, counts in estimate["by_market"].items():
                label = "沪市单只补样" if market == "SH" else "深交所净值表"
                doc.p(
                    f"{label}覆盖 {counts['covered']} / {counts['eligible']} 只。未覆盖部分不计入合计，金额未知。"
                )
            for item in estimate["provenance"]:
                label = item.get("code") or "深市"
                doc.p(
                    f"{item['day']}　{label}　{item['name']}　{item['source']}　抓取 {item['fetched']}　SHA256 {item['hash']}"
                )
        sensitivity = estimate.get("sensitivity")
        if sensitivity and sensitivity["flagged"]:
            doc.p(
                f"敏感性核对　若剔除当日绝对变动达 {sensitivity['threshold_pct']}% 的 {sensitivity['flagged']} 只产品，"
                f"余下 {sensitivity['remaining']} 只合计估算 {fmt(sensitivity['without_flagged'], 3, True)} 万元。"
                "大幅变化只作核对提示，不足以确认发生折算。"
            )
        doc.p(estimate["source"])
    else:
        doc.p(estimate.get("reason", "缺少同日可核净值，未估算。"))
    for key, title in (("industries", "行业"), ("indices", "跟踪指数")):
        entries = sorted((g for g in r[key] if good(g)), key=lambda g: -g["delta"])
        doc.p(title + "变动 · 按可比组统计", "h2")
        doc.table(
            [title, "只数", "期初", "期末", "差额 / 万份", "增幅"],
            [
                [
                    g["name"],
                    g["count"],
                    fmt(g["previous"]),
                    fmt(g["current"]),
                    fmt(g["delta"], 2, True),
                    fmt(g["pct"], 4, True) + ("%" if g["pct"] is not None else ""),
                ]
                for g in (entries if len(entries) <= 16 else entries[:8] + entries[-8:])
            ],
        )
    products = sorted((x for x in r["products"] if x["delta"] is not None), key=lambda g: -g["delta"])
    doc.p("单只贡献 · 增减两端各列十只，完整明细见 JSON", "h2")
    doc.table(
        ["产品", "名称", "行业", "期初", "期末", "差额 / 万份", "增幅"],
        [
            [
                p["code"],
                p["name"],
                p["industry"],
                fmt(p["previous"]),
                fmt(p["current"]),
                fmt(p["delta"], 2, True),
                fmt(p["pct"], 4, True) + ("%" if p["pct"] is not None else ""),
            ]
            for p in (products if len(products) <= 20 else products[:10] + products[-10:])
        ],
    )
    doc.p("缺口与核对线索", "h2")
    for title, items in (
        ("单列", [p["code"] + " " + p["status"] for p in r["products"] if not p["comparable"]]),
        (
            "行业待核",
            [p["code"] for p in r["products"] if p["current"] is not None and p["industry"] == "未分类"],
        ),
        (
            "指数待核",
            [p["code"] for p in r["products"] if p["current"] is not None and not p["index_code"]],
        ),
    ):
        if items:
            doc.p(
                f"{title} {len(items)} 只　"
                + "、".join(items[:32])
                + (" 等，完整记录见 data.json。" if len(items) > 32 else "。")
            )
    for market, m in r["markets"].items():
        if m.get("batch"):
            doc.p(
                f"{market} 期末批次 {m['batch']}，{m['pages']} 页，取得于 {m['fetched']}。数据摘要 {m['fingerprint']}"
            )
    doc.p("来源为上交所和深交所基金规模报表。换组、新增、缺报及未确认异常请先核对产品明细。")
    doc.p("https://www.sse.com.cn/assortment/fund/list/etfinfo/scale/")
    doc.p("https://www.szse.cn/market/fund/volume/etf/index.html")
    cmd = f".\\stock.cmd etf daily --start {r['start']} --end {r['end']} --scope {r['scope']}"
    if r.get("market") in ("SH", "SZ"):
        cmd += " --market " + r["market"]
    if r.get("retrospective"):
        cmd += " --mapping-day " + r["mapping_day"]
    return doc, cmd + " --export"


def location():
    return ROOT / "reports" if data_path() == ROOT / "data" else data_path() / "reports"


def saved(uid):
    """Only publish the original market output. No journal fields enter the archive."""
    from .research import note

    n = note(uid)
    if n["kind"] not in ("decision", "experiment"):
        raise ValueError("只有判断和实验含有可导出的市场快照。")
    kind = "chart" if n["kind"] == "decision" else "strategy"
    return export(kind, n["result"], original=n.get("figure"), archived=True)


def export(kind, result, *, original=None, archived=False):
    from .etf.factsheet import render as factsheet

    if kind not in NAMES:
        raise ValueError("报告类型无效。")
    if kind == "etf" and not result.get("ok"):
        raise ValueError("缺乏完整可比日，请先核实披露进度或补采。")
    stamp = now()
    doc, command = {
        "chart": _chart,
        "etf": _etf,
        "detail": factsheet,
        "strategy": _strategy,
        "weekdays": _weekdays,
        "dividend": _dividend,
        "feeder": _feeder,
    }[kind](result, stamp, **({"original": original} if kind == "chart" else {}))
    if archived:
        doc.p(
            f"本报告直接采用存档中的市场结果，原计算规则为 {result['version']}。下方复核命令使用本机当前规则版本。"
        )
    uid = uuid.uuid4().hex
    day = result.get("asof") or result.get("end") or stamp[:10]
    slug = kind + "-" + day + "-" + uid[:10]
    if kind == "chart" and result["drawings"]:
        command = command.removesuffix(" --export") + f" --annotations reports/{slug}/data.json --export"
    path = location() / slug
    path.mkdir(parents=True, exist_ok=False)
    page, md = doc.close(command)
    payload = {"kind": kind, "generated": stamp, "reproduce": command, "result": result}
    files = {
        "index.html": page,
        "report.md": md,
        "data.json": dumps(payload, True),
        "chart.svg": doc.figure,
    }
    hashes = {name: digest(text.encode()) for name, text in files.items()}
    files["manifest.json"] = dumps(
        {"created": stamp, "sha256": hashes, "format": "agentic-stock/1"}, True
    )
    for name, text in files.items():
        (path / name).write_bytes(text.encode())
    with ZipFile(path / "research.zip", "w", ZIP_DEFLATED) as zipfile:
        for name in files:
            zipfile.write(path / name, name)
    with db(True) as conn:
        conn.execute(
            "INSERT INTO exports VALUES(?,?,?,?,?,?)", (uid, kind, stamp, doc.title, slug, dumps(hashes))
        )
    return {
        "id": uid,
        "label": doc.title,
        "path": str(path),
        "url": f"/reports/{uid}/index.html",
        "kind": kind,
        "zip": f"/reports/{uid}/research.zip",
        "stamp": stamp,
    }


def listing():
    with db() as conn:
        return [
            {
                **dict(r),
                "url": f"/reports/{r['id']}/index.html",
                "zip": f"/reports/{r['id']}/research.zip",
            }
            for r in conn.execute(
                "SELECT id,label,stamp,kind,path FROM exports ORDER BY stamp DESC,rowid DESC"
            )
        ]


def find(uid, name):
    with db() as conn:
        r = conn.execute("SELECT path FROM exports WHERE id=?", (uid,)).fetchone()
    if name not in SAFE_FILES or not r or not re.fullmatch("[a-z0-9-]+", r["path"]):
        raise ValueError("没有此报告。")
    f = (location() / r["path"] / name).resolve()
    if not f.is_relative_to(location().resolve()) or not f.is_file():
        raise ValueError("报告已移走。")
    return f


def _dividend(r, stamp):
    title = "全收益" if r["mode"] == "tri" else "价格"
    keys = [
        (k["code"], k["name"], c)
        for k, c in zip(r["metrics"], ["#334675", "#087a68", "#bc7720", "#9b557d"])
    ]
    doc = Document(
        f"红利观察 · {r['start']} 至 {r['end']}",
        stamp,
        curve_svg(r["curve"], keys, title + "指数", "起点 100"),
    )
    doc.p(r["summary"], "aside")
    doc.illustration()
    doc.table(
        ["指数", "收益率", "最大回撤", "谷底日", "修复日", "少跌月份 / 比较月数"],
        [
            [
                m["name"],
                fmt(m["return_pct"]) + "%",
                fmt(m["drawdown_pct"]) + "%",
                m["trough"],
                m["recovered"] or "未修复",
                str(m["defensive"]) + "/" + str(r["down_months"]) if m["code"] != "000300" else "基准",
            ]
            for m in r["metrics"]
        ],
    )
    for msg in r["warnings"]:
        doc.p(msg)
    doc.p("数据取自中证指数官网。各自口径、版本与代码详见 data.json。")
    extra = r["fundamentals"]
    doc.p("估值与股息率", "h2")
    table = []
    for x in extra["valuations"]:
        v = x["rows"][-1] if x["rows"] else {}
        change = x["jump"]
        table.append(
            [
                x["name"],
                v.get("date", "无可见记录"),
                len(x["rows"]),
                fmt(v.get("pe1")),
                fmt(v.get("pe2")),
                fmt(v.get("yield1")),
                fmt(v.get("yield2")),
                f"{change['date']}　{fmt(change['delta'], 2, True)}%" if change else "—",
            ]
        )
    doc.table(["指数", "末日", "样本", "PE1", "PE2", "DP1 %", "DP2 %", "最大 PE1 日变化"], table)
    doc.p(extra["warning"])
    references = [v["history"] for v in extra["valuations"] if (v.get("history") or {}).get("count")]
    if references:
        doc.p("历史估值参考 · 中证行情 peg 字段", "h2")
        doc.table(
            ["指数", "首日", "末日", "最新值", "样本中位数", "不高于末值 / 有效日", "样本分位"],
            [
                [
                    v["name"],
                    v["first"],
                    v["last"],
                    fmt(v["current"]),
                    fmt(v["median"]),
                    f"{v['le']} / {v['count']}" if v["le"] is not None else "末值缺失",
                    fmt(v["percentile"]) + "%" if v["percentile"] is not None else "—",
                ]
                for v in references
            ],
        )
        doc.p(extra["history_note"])
        for v in references:
            if recent := v.get("since_change"):
                doc.p(
                    f"{v['name']} 若改以 {recent['date']} 调样日为起点，不高于末值的观察有 {recent['le']} / {recent['count']}，样本分位 {fmt(recent['percentile'])}%。仅作分母敏感性检查，短窗口不代表估值结论。"
                )
        doc.p(references[0]["source"])
    marks = [x for x in extra["valuations"] if x.get("diagnostic")]
    if marks:
        doc.p("估值跳变联查", "h2")
        for x in marks:
            d = x["diagnostic"]
            quote = fmt(d["price_pct"], 2, True) + "%" if d["price_pct"] is not None else "缺报"
            second = fmt(d["pe2_pct"], 2, True) + "%" if d["pe2_pct"] is not None else "缺报"
            doc.p(
                f"{x['name']} · {x['jump']['date']} · 当日价格指数 {quote}，PE1 {fmt(x['jump']['delta'], 2, True)}%，PE2 {second}。{d['context']}"
            )
            doc.p(d["method"])
            if w := d.get("weights"):
                doc.p(
                    f"按 {w['before_date']} 和 {w['date']} 表对照，保留 {w['kept']} 只。新出现 {w['added_count']} 只，占后表 {w['added_weight_pct']:.3f}%。退出 {w['removed_count']} 只，占前表 {w['removed_weight_pct']:.3f}%。"
                )
                doc.table(
                    ["两次权重表", "证券代码", "名称", "当期权重"],
                    [
                        [
                            "后表新增" if side == "added" else "前表退出",
                            item["code"],
                            item["name"],
                            fmt(item["weight_pct"], 3) + "%",
                        ]
                        for side in ("added", "removed")
                        for item in w[side][:3]
                    ],
                )
                doc.p(w["note"] + " 表中各列前三只，完整名单和原件摘要见 data.json。")
                doc.p(w["source_before"])
                doc.p(w["source_after"])
        doc.p(marks[0]["diagnostic"]["uncertainty"])
    f = extra["fund"]
    c = f.get("contract")
    if c:
        doc.p(c["name"] + " · 场外联接", "h2")
        doc.p(f"{c['code']} → {c['target']} → {c['index']}。{c['scope']} {c['operation']}")
        doc.p(f"按 {c['date']} 文件记录。{c['fees']} {c['redeem']} 请另核渠道和最新文件。")
        if f["dividends"]:
            last = max(f["dividends"], key=lambda x: x["date"])
            doc.p(
                f"本地可核 {len(f['dividends'])} 次分红。最近一次除息日 {last['date']}，每十份 {last['per_ten']} 元。"
            )
        doc.p(c["url"])
        doc.p(c["etf_url"])
    revisions = " ".join(map(str, r["revisions"]))
    aux = " ".join(map(str, r["aux_versions"]))
    price = " ".join(map(str, r["price_revisions"]))
    hist = " ".join(map(str, r["history_versions"]))
    return doc, (
        f".\\stock.cmd dividend --start {r['requested_start']} --end {r['requested_end']} --mode {r['mode']}"
        f" --revisions {revisions} --aux-versions {aux} --price-revisions {price} --history-versions {hist} --export"
    )


def _feeder(r, stamp):
    c = r["product"]
    keys = [("A", "A 类持仓", "#087a68"), ("C", "C 类持仓", "#be7e25")]
    doc = Document(
        f"红利质量联接 A 与 C · {r['start']} 至 {r['end']}",
        stamp,
        curve_svg(r["curve"], keys, "申购后持仓市值", "元，未扣赎回费"),
    )
    doc.p(r["summary"], "aside")
    doc.p(
        f"{c['name']}。每类投入 {fmt(r['amount'])} 元，A 类比例申购费按标准费率的 {fmt(r['discount'])}% 试算。"
        f"持有期按 {r['holding_days']} 天估计。"
    )
    doc.illustration()
    doc.table(
        ["类别", "买入净值", "申购费", "份额", "卖出净值", "赎回费", "到手金额", "净收益率"],
        [
            [
                k,
                fmt(v["entry"], 4),
                fmt(v["front_fee"]),
                fmt(v["shares"]),
                fmt(v["exit"], 4),
                fmt(v["redemption_fee"]),
                fmt(v["cash"]),
                fmt(v["net_pct"], 2, True) + "%",
            ]
            for k, v in r["results"].items()
        ],
    )
    doc.p("产品关系与费用口径", "h2")
    for k in ("relationship", "purchase", "redemption", "accrual"):
        doc.p(c[k])
    for warning in r["warnings"]:
        doc.p(warning)
    for x in r["sources"].values():
        doc.p(f"{x['name']} · {x['symbol']} · {x['provider']} · 版本 {x['revision']} · {x['url']}")
    for k in ("url", "a_url", "c_url", "etf_url"):
        doc.p(c[k])
    revs = " ".join(map(str, r["revisions"]))
    return doc, (
        f".\\stock.cmd feeder --start {r['requested_start']} --end {r['requested_end']}"
        f" --amount {r['amount']} --discount {r['discount']} --revisions {revs} --export"
    )


def _weekdays(r, stamp):
    m = r["instrument"]
    plans = r["accounts"]
    p = r["params"]
    colors = ["#13766b", "#bd7220", "#3268c7", "#854dad", "#c33b55"]
    keys = [(a["key"] + "_gap", a["name"], color) for a, color in zip(plans, colors, strict=True)]
    doc = Document(
        f"{m['name']} · 定投日对照 · {r['start']} 至 {r['end']}",
        stamp,
        curve_svg(r["curve"], keys, "各计划资产减五日平均", "元"),
    )
    doc.p(
        f"每周一各入金 {fmt(p['budget'])} 元，费率 {p['fee']:g}%。共 {r['weeks']} 周，每个计划入金 {fmt(r['invested'])} 元。期末资产包含现金。"
    )
    doc.p(r["summary"], "aside")
    doc.illustration()
    doc.p("图上高于零表示当日总资产高于五个计划的平均值。全部计划在同一天估值。")
    doc.table(
        [
            "计划",
            "总资产 / 元",
            "较平均",
            "现金",
            "费用",
            "成交",
            "顺延成交",
            "待成交",
            "未到日",
            "净值回撤",
            "XIRR",
        ],
        [
            [
                x["name"],
                fmt(x["assets"]),
                fmt(x["gap"], 2, True),
                fmt(x["cash"]),
                fmt(x["fees"]),
                x["trades"],
                x["delayed"],
                len(x["pending"]),
                x["unscheduled"],
                fmt(x["max_drawdown_pct"]) + "%",
                "—" if x["xirr_pct"] is None else fmt(x["xirr_pct"]) + "%",
            ]
            for x in plans
        ],
    )
    doc.p("分年重新入金", "h2")

    def table(rows):
        doc.table(
            ["共同起点", "末日", "周数", "每组本金", "周一", "周二", "周三", "周四", "周五", "周四名次"],
            [
                [
                    w["start"],
                    w["end"],
                    w["weeks"],
                    fmt(w["invested"]),
                    *[fmt(x) for x in w["assets"]],
                    w["thu_rank"],
                ]
                for w in rows
            ],
        )

    table(r["annual"])
    data = r["rolling"]
    doc.p(f"换起点，每次 {data['weeks']} 周", "h2")
    if data["count"]:
        doc.p(
            f"周四高于平均 {data['positive']} 次，低于平均 {data['negative']} 次，差额中位数为 {fmt(data['median_gap'], 2, True)} 元。重叠窗口会重复使用同一段行情。"
        )
        table(data["rows"])
    else:
        doc.p("样本内没有可用的完整窗口。")
    for item in data["skipped"]:
        doc.p(f"{item['start']} 至 {item['end']} · {item['reason']}")
    doc.p("口径与边界", "h2")
    doc.p(
        f"实验末次可知日期为 {r['last_available']}。按可见样本选择起点，五个完整逐笔账本与未成交项目均在同包 data.json 的 accounts 中。"
    )
    for text in r["rules"] + r["warnings"]:
        doc.p(text)
    _instrument(doc, m)
    command = (
        f".\\stock.cmd weekdays {m['id']} --start {r['requested_start'] or r['sample_start']} --end {r['requested_end'] or r['last_available']} --revision {r['revision']} "
        + " ".join(f"--{k} {v}" for k, v in p.items() if k != "mode")
        + " --export"
    )
    return doc, command
