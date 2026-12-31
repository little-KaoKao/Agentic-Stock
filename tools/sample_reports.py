"""Create the offline, public-data-only examples and compare all four interfaces.

Only official/public identities and the fixed course ticker appear here. Existing
examples are reused on a rerun if the calculated data and file hashes still agree.
"""

from __future__ import annotations

import argparse
import html
import json
import os
from pathlib import Path
from zipfile import ZipFile

from check_env import ROOT, cli

from stock import api, base
from stock.__main__ import brief_summary

OUT = ROOT / "evidence" / "delivery"
SUMMARY = OUT / "samples.json"
SKILLS = ROOT / "evidence" / "release-skills"
DAY = "2026-12-25"
PIN = "2025-09-16"
CASE = base.SAMPLE
CASES = {
    "exercise": ("chart", {"symbol": CASE, "asof": PIN, "freeze": PIN, "side": "support", "window": 65}),
    "reveal": (
        "chart",
        {"symbol": CASE, "asof": "2025-09-19", "freeze": PIN, "side": "support", "window": 65},
    ),
    "daily": ("etf", {"end": DAY}),
    "driver": ("detail", {"code": "588060", "market": "SH", "start": "2026-11-27", "end": DAY}),
    "single": ("detail", {"code": "159770", "market": "SZ", "start": "2026-11-27", "end": DAY}),
    "manual": (
        "chart",
        {
            "symbol": CASE,
            "asof": "2025-09-19",
            "freeze": PIN,
            "side": "support",
            "window": 65,
            "annotations": "templates/annotations-159770.json",
        },
    ),
    "budget": (
        "strategy",
        {
            "symbol": CASE,
            "start": "2024-01-02",
            "end": "2025-11-07",
            "budget": 1000,
            "fee": 0.05,
            "reserve": 30,
            "threshold": 8,
            "window": 20,
        },
    ),
    "nav": (
        "strategy",
        {
            "symbol": "OF.FUND.460300.A",
            "start": "2025-10-09",
            "end": DAY,
            "budget": 1000,
            "fee": 1,
            "reserve": 30,
            "threshold": 8,
            "window": 20,
        },
    ),
    "weekday": (
        "weekdays",
        {
            "symbol": "OF.FUND.460300.A",
            "start": "2025-10-09",
            "end": DAY,
            "budget": 500,
            "fee": 1,
            "weeks": 26,
        },
    ),
    "income": ("dividend", {"mode": "tri", "start": "2024-01-02", "end": DAY}),
    "fees": ("feeder", {"start": "2026-05-29", "end": DAY, "amount": 10000, "discount": 100}),
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def request(client, kind, query):
    response = client.post("/api/" + kind, json=query, headers={"X-Stock": "local"})
    assert response.status_code == 200, response.text[:200]
    return response.json


def args_for(kind, params):
    q = params.copy()
    args = [kind]
    if kind == "etf":
        args.append("daily")
    elif kind == "detail":
        args = ["etf", "detail", q.pop("code")]
    elif "symbol" in q:
        args.append(q.pop("symbol"))
    for k, v in q.items():
        args += ["--" + k.replace("_", "-"), str(v)]
    if kind == "chart":
        if "annotations" in q:
            q["drawings"] = read(ROOT / q.pop("annotations"))["drawings"]
        q["symbol"] = params["symbol"]
        q["view"] = {"window": q.pop("window"), "side": q.pop("side")}
    elif kind == "detail":
        q["code"] = params["code"]
    elif "symbol" in params:
        q["symbol"] = params["symbol"]
    return args, q


def verify_files(path, expected):
    manifest = read(path / "manifest.json")
    assert set(manifest["sha256"]) == {"index.html", "report.md", "chart.svg", "data.json"}
    payload = read(path / "data.json")
    assert payload["result"] == expected
    with ZipFile(path / "research.zip") as z:
        assert set(z.namelist()) == set(manifest["sha256"]) | {"manifest.json"}
        for name, h in manifest["sha256"].items():
            b = z.read(name)
            assert base.digest(b) == h and b == (path / name).read_bytes()
            assert "个人文件背景".encode() not in b and str(ROOT).encode() not in b
        assert z.read("manifest.json") == (path / "manifest.json").read_bytes()
    return manifest


def build(client, fresh):
    old = read(SUMMARY)["examples"] if SUMMARY.exists() and not fresh else {}
    staged = OUT / "sample-progress.json"
    progress = read(staged) if staged.exists() and not fresh else {}
    examples, results = {}, {}
    for name, (kind, p) in CASES.items():
        args, body = args_for(kind, p)
        value = request(client, kind, body)
        oldname = progress.get(name) or old.get(name, {}).get("dir")
        if name == "manual" and (OUT / "manual.json").exists():
            oldname = read(OUT / "manual.json")["dir"]
        if not fresh and name == "daily" and not oldname:
            oldname = "reports/" + Path(read(SKILLS / "etf.json")["report"]["path"]).name
        path = (ROOT / oldname).resolve() if oldname else None
        available = (
            path
            and path.parent == ROOT / "reports"
            and (path / "data.json").is_file()
            and read(path / "data.json")["result"] == value
        )
        if available:
            brief = cli(*args, "--brief")
        else:
            task = cli(*args, "--brief", "--export")
            path = Path(task["report"]["path"])
            brief = task["result"]
        progress[name] = path.relative_to(ROOT).as_posix()
        staged.write_text(base.dumps(progress, True), encoding="utf8")
        assert brief == brief_summary(kind, value), name
        manifest = verify_files(path, value)
        summary = {
            "command": ".\\stock.cmd " + " ".join(args) + " --brief --export",
            "dir": path.relative_to(ROOT).as_posix(),
            "type": kind,
            "version": value["version"],
            "api_cli_equal": True,
            "api_archived_result_equal": True,
            "bundle_files_verified": 5,
            "sha256": manifest["sha256"],
            "generated": manifest["created"],
        }
        if name in ("exercise", "daily", "weekday"):
            entry = read(SKILLS / (("weekday" if kind == "weekdays" else kind) + ".json"))
            skill = entry["result"]
            # UI chart is zoomed to 65 bars, workflow defaults to 90. The workflow
            # asks for the latest comparable session, the gallery pins its actual date.
            allowed = {"exercise": {"view"}, "daily": {"requested_end"}, "weekday": set()}[name]
            assert skill.keys() == value.keys()
            differences = {k for k in skill if skill[k] != value[k]}
            assert differences <= allowed, (name, differences)
            if name == "daily":
                assert skill["end"] == value["end"] == DAY and skill["latest"] == DAY
            report = ROOT / "reports" / Path(entry["report"]["path"]).name
            verify_files(report, skill)
            summary["independent_skill_equal"] = sorted(skill.keys() - differences)
            summary["independent_skill_options"] = sorted(differences)
            summary["skill_version"] = skill["version"]
        results[name] = value
        examples[name] = summary
        print(name, summary["dir"], flush=True)
    return examples, results


def calibrate(client, r):
    s, d = r["exercise"], r["daily"]
    line = s["lines"]["support"]
    assert not line["invalid"] and line["value"] == 1.0824 and len(s["bars"]) == 415
    assert [a["confirmed"] for a in line["anchors"]] == ["2025-09-08", "2025-09-15"]
    after = r["reveal"]["lines"]["support"]["invalid"]
    assert after["date"] == "2025-09-19" and after["value"] == 1.1208 and after["close"] == 1.106
    manual = r["manual"]["manual_checks"][0]["tests"]["support"]
    assert all(manual["invalid"][k] == after[k] for k in ("date", "close", "value"))
    peak = r["driver"]["history"][-1]
    assert r["driver"]["coverage"]["turnover"] == 21 and peak["delta"] == 1020000
    assert peak["turnover"]["volume"] == 11409736300 and peak["turnover"]["amount"] == 8985862100
    assert peak["estimated_amount"] == 799476 and peak["asset_bridge"]["scale_change"] == 779057.2194
    details = r["single"]
    split = details["history"][-1]["asset_bridge"]
    assert details["coverage"]["opposite"] == 14 and details["coverage"]["scale"] == 20
    assert split["share_effect"] == 3348.72 and split["scale_change"] == -11424.171881
    boll = cli("chart", CASE, "--asof", "2025-11-07", "--layer", "boll", "--brief")["latest"]
    levels = [round(boll["boll_" + k], 3) for k in ("upper", "mid", "lower")]
    assert levels == [1.089, 1.057, 1.026]
    assert request(client, "chart", {"symbol": CASE, "asof": "2025-11-07"})["latest"] == boll
    samples = {}
    for k, delta in (("510300", 34380), ("159770", 3600)):
        x = next(p for p in d["products"] if p["code"] == k)
        samples[k] = {
            n: x[n] for n in ("market", "previous", "current", "delta", "pct", "industry", "page")
        }
        assert x["delta"] == delta
    assert d["total"]["count"] == 1737 and d["total"]["delta"] == 1266189.89
    assert r["budget"]["fixed"]["assets"] == 29836.89 and r["budget"]["timing"]["assets"] == 29716.67
    assert len(r["income"]["curve"]) == 601 and len(r["income"]["monthly"]) == 28
    assert r["weekday"]["assets"] == [27433.59, 27443.77, 27399.35, 27455.95, 27517.90]
    assert r["weekday"]["rolling"]["count"] == 10 and r["weekday"]["rolling"]["sole_top"] == 0
    assert r["fees"]["delta"] == -95.43
    other = cli("feeder", "--start", "2026-05-29", "--end", DAY, "--discount", "10", "--brief")
    assert other["delta"] == 4.28 and other["results"]["C"] == r["fees"]["results"]["C"]
    return {
        "support": line,
        "revealed": after,
        "boll_2025_11_07_upper_mid_lower": levels,
        "shares": samples,
        "decomposition": split,
        "shares_total": d["total"],
        "budget": r["budget"]["summary"],
        "nav": r["nav"]["summary"],
        "dividend": r["income"]["summary"],
        "standard_fee": r["fees"]["summary"],
        "discount_10": other["summary"],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--fresh", action="store_true", help="Create new snapshots even when old data is unchanged."
    )
    opts = parser.parse_args()
    if os.getenv("STOCK_DATA_DIR"):
        raise ValueError("请在项目默认工作库中生成演示。")
    os.environ["STOCK_OFFLINE"] = "1"
    OUT.mkdir(exist_ok=True, parents=True)
    client = api.build_app().test_client()
    examples, r = build(client, opts.fresh)
    values = calibrate(client, r)
    page = compose(examples, r, values)
    assert "<script" not in page and page.count("<svg") == len(examples)
    (ROOT / "研究样例.html").write_bytes(page.encode("utf8"))
    summary = {
        "checked": base.now(),
        "ok": True,
        "examples": examples,
        "values": values,
        "page_sha256": base.digest(page.encode("utf8")),
    }
    SUMMARY.write_text(base.dumps(summary, True), encoding="utf8")
    print(
        "PASS",
        len(examples),
        "market snapshots. Every CLI summary and full export agrees with the UI API.",
    )


def compose(examples, r, values):
    """No CDN, scripts, browser storage or network references are required."""

    def links(key):
        folder = html.escape(examples[key]["dir"])
        return (
            "<div class='links'>"
            + "".join(
                f'<a href="{folder}/{file}">{label}</a>'
                for file, label in (
                    ("index.html", "完整图文 ↗"),
                    ("chart.svg", "放大图表"),
                    ("report.md", "Markdown"),
                    ("data.json", "JSON"),
                    ("research.zip", "研究包 ZIP"),
                )
            )
            + "</div>"
        )

    def figure(key):
        svg = (ROOT / examples[key]["dir"] / "chart.svg").read_text(encoding="utf8")
        return (
            "<div class='chart'>"
            + svg.replace("price-view", key + "-price-view")
            + "</div>"
            + links(key)
        )

    def num(v, decimals=2):
        return f"{v:,.{decimals}f}"

    def delta(v, decimals=2):
        return f"{v:+,.{decimals}f}"

    def cards(items):
        return (
            '<div class="metrics">'
            + "".join(
                f"<div><small>{html.escape(k)}</small><strong>{v}</strong></div>" for k, v in items
            )
            + "</div>"
        )

    def summary(key):
        return "<p>" + html.escape(r[key]["summary"]) + "</p>"

    def box(key, number, kicker, title, body):
        return f'<section id="{key}"><div class="eyebrow">{number}　/　{kicker}</div><h2>{title}</h2>{body}</section>'

    x = r["exercise"]
    support = values["support"]
    left, right = support["anchors"]
    lost = values["revealed"]
    q = x["bars"][-1]
    one = box(
        "chart",
        "01",
        "历史练习　/　159770",
        "盘中跌破以后，收盘站回了吗？",
        f"""<p>把时间停在 {PIN} 收盘。先写下你认为这条支撑线何时失效，再展开下面的结果。图上每根 K 线代表一个交易日，虚线是延长部分。</p>
        {cards([("收盘 · 元", num(q["close"], 3)), ("盘中最低 · 元", num(q["low"], 3)), ("候选线 · 元", num(support["value"], 4))])}
        {figure("exercise")}
        <h3>选点依据</h3>
        <p>两个影线低点都严格低于左右各两根 K 线。{left["date"]} 的 {left["price"]:.3f} 元要等到 {left["confirmed"]} 才能确认。
        {right["date"]} 的 {right["price"]:.3f} 元同样要等到 {right["confirmed"]}。两点相隔 {support["intervals"]} 个交易间隔，每根抬高 {support["slope"]:.4f} 元。</p>
        <aside>按“收盘严格低于延长线”来检验，盘中越线又收回仍不算失效。选用实体边缘或不同确认窗口，线的位置可能改变。</aside>
        <details id="answer"><summary>我已写好判断，揭晓后三个交易日</summary>
        <p>{lost["date"]} 首次收盘低于示范线，收盘 {lost["close"]:.3f} 元，延长线 {lost["value"]:.4f} 元。此时已触发原先的反证条件。换一组锚点可以得到新假设，原判断应单独保留。</p>{figure("reveal")}
        <h3>把自己的线交给程序复核</h3>
        <p>这张图用手绘模板复现相同的两个低点，另加一片水平区。打开完整图文，分别检验这条线作支撑和压力时的结果。手绘日期是练习设置，不能证明当日作出过真实判断。</p>
        {figure("manual")}</details>
        <p class="note">来源为本地腾讯证券教学快照。按前复权请求的样本作事后重建，训练时只计算截至观察日已可见的数据。</p>""",
    )
    d = r["daily"]
    t = d["total"]
    leader = t["drivers"][0]
    groups = [g for g in d["industries"] if g["delta"] > 0][:3]
    rows = "".join(
        f"""<tr><td>{html.escape(g["name"])}</td><td>{g["count"]}</td><td>{delta(g["delta"] / 10000, 3)}</td>
        <td>{g["drivers"][0]["code"]}</td><td>{delta(g["drivers"][0]["net_without"] / 10000, 3)}</td></tr>"""
        for g in groups
    )
    check = "".join(
        f"""<p><b>{v["market"]} {k}</b>　{num(v["previous"])} → {num(v["current"])} 万份，日差 {delta(v["delta"])} 万份（{delta(v["pct"], 4)}%）。</p>"""
        for k, v in values["shares"].items()
    )
    gaps = [(k, sum(m[k] for m in d["markets"].values())) for k in ("unclassified", "unknown_index")]
    peak = r["driver"]["history"][-1]
    split = values["decomposition"]
    two = box(
        "flow",
        "02",
        "交易所份额　/　沪深两市",
        "增长集中在哪些产品？",
        f"""<p>{d["start"]} → {d["end"]}。先比较相同代码的两日存量，再按已核实的行业与主题分组。两市份额单位均为万份，图中按原单位展示。</p>
        {cards([("上交所 · 实得 / 应有", f"{d['markets']['SH']['received']} / {d['markets']['SH']['expected']}"), ("深交所 · 实得 / 应有", f"{d['markets']['SZ']['received']} / {d['markets']['SZ']['expected']}"), ("可比合计 · 亿份", delta(t["delta"] / 10000))])}
        <p>{num(t["count"], 0)} 只可比产品中，{t["up"]} 只增加，{t["down"]} 只减少。绝对变动最大的是 {leader["code"]}，增加 {num(leader["delta"] / 10000)} 亿份。剔除后其余产品合计 {delta(leader["net_without"] / 10000)} 亿份。</p>
        <div class="table"><table><thead><tr><th>增量前三组</th><th>可比只数</th><th>净增 · 亿份</th><th>绝对变动最大</th><th>剔除后 · 亿份</th></tr></thead><tbody>{rows}</tbody></table></div>
        {figure("daily")}
        <h3>追溯两只产品</h3>{check}
        <h3>159770 的份额增加，估算规模也增加了吗？</h3>
        <p>单位净值从 {num(split["base_nav"], 4)} 元降至 {num(split["day_nav"], 4)} 元。按当日净值计算份额变化的影响，再计算原有份额的净值变化，两项相加得到规模变化。</p>
        {cards([("份额影响 · 万元", delta(split["share_effect"])), ("净值影响 · 万元", delta(split["nav_effect"])), ("规模变化 · 万元", delta(split["scale_change"]))])}
        {figure("single")}
        <details id="driver"><summary>再看最大贡献者 588060 · 成交、申赎估算和规模相差多少？</summary>
        <p>12 月 25 日，场内成交 {num(peak["turnover"]["volume"] / 1e8)} 亿份，基金份额净增加 {num(peak["delta"] / 1e4)} 亿份。成交额来自上交所。按当日单位净值 {num(peak["nav"], 4)} 元估算，新增份额对应的金额大于规模增量，差额来自原有份额的单位净值下跌。</p>
        {cards([("成交额 · 亿元", num(peak["turnover"]["amount"] / 1e8)), ("估算申赎 · 亿元", delta(peak["estimated_amount"] / 1e4)), ("估算规模变化 · 亿元", delta(peak["asset_bridge"]["scale_change"] / 1e4))])}
        <p>场内买卖由交易双方撮合，申购和赎回会改变份额总数。这些数字不能相加，也无法据此识别交易者。</p>
        {figure("driver")}</details>
        <aside>新上市产品缺基期，另有 {gaps[0][1]} 只行业未分类、{gaps[1][1]} 只没有可核实的唯一指数代码，两者有重叠。基期名录不完整，分组按期末已知关系回看。份额变化不能证明真实现金流、交易方身份或异动原因。</aside>""",
    )

    def account_cards(v):
        return cards(
            [
                ("各自累计入金 · 元", num(v["invested"])),
                ("定投期末资产 · 元", num(v["fixed"]["assets"])),
                ("择时期末资产 · 元", num(v["timing"]["assets"])),
            ]
        )

    b = r["budget"]
    n = r["nav"]
    w = r["weekday"]
    three = box(
        "experiment",
        "03",
        "同预算实验　/　两种资产",
        "多做一次操作，结果会更好吗？",
        f"""<p>每个账户每月首个样本日开盘或受理前入金 1,000 元。甲全投，乙留 30% 现金。相对前 20 条记录高点回落至少 8% 时，乙在下一可用日动用预留金。回落幅度缩至 4% 或以内才允许再次触发。</p>
        <h3>机器人 ETF · 价格教学模拟</h3><p>{b["start"]} 至 {b["end"]} 共 {b["days"]} 日，费率 0.05%。使用前复权请求的历史价格、允许碎份额，不代表场内可执行订单。</p>
        {account_cards(b)}{summary("budget")}{figure("budget")}
        <h3>换成 460300 A · 场外单位净值</h3>
        <p>{n["start"]} 至 {n["end"]}，采用事后可核的单位净值。两条计划买入费率都设为 1%，不假设实际渠道折扣、逐日限购和退出费用。提交申请时净值尚未知。</p>
        {account_cards(n)}{summary("nav")}{figure("nav")}
        <h3>如果只改扣款日，周四更好吗？</h3>
        <p>仍用 460300 A。每周一都给五个账户各存 500 元，各自只在约定的工作日预先排单，遇到休市则顺延。费率假设仍为 1%。下图比较各计划总资产与当日五组平均值的差额。</p>
        {cards([("共同入金 · 元", num(w["invested"])), ("周四计划期末 · 元", num(w["assets"][3])), ("周四较平均 · 元", delta(w["thu_gap"]))])}
        {summary("weekday")}{figure("weekday")}
        <aside>两组实验的标的与时间不同。每组内两账户同日、同额入金，期末资产包含尚未投资的现金。剔除外部入金后比较回撤，不把这段历史外推为今后的胜率。</aside>""",
    )
    i = r["income"]
    f = r["fees"]
    history = next(v["history"] for v in i["fundamentals"]["valuations"] if v["code"] == "932315")
    since = history["since_change"]
    four = box(
        "income",
        "04",
        "红利研究　/　指数与联接",
        "相对少跌时，也可能在亏损",
        f"""<p>{i["start"]} 至 {i["end"]} 的 {len(i["curve"])} 个共同交易日。四条中证全收益指数归一到 100，已包含分红再投资。指数点位未计产品跟踪误差和投资人的费用。</p>
        {summary("income")}{figure("income")}
        <h3>估值分位也要看比较起点</h3>
        <p>932315 在 {history["last"]} 的中证行情估值参考字段 peg 为 {num(history["current"])}。只改变比较区间，末值的样本分位就会改变。</p>
        {cards([("发布后全部样本", str(history["le"]) + " / " + str(history["count"])), ("全部样本内分位", num(history["percentile"]) + "%"), ("调样后样本内分位", num(since["percentile"]) + "%")])}
        <aside>分子是不高于当日值的有效日数，含当日。从 {since["date"]} 调样日开始有 {since["le"]} / {since["count"]} 日符合，样本很短。成分有变化，低分位不能证明便宜。此字段的专属计算方法待核，未与近期工作表的两列市盈率混用。</aside>
        <h3>产品路径与渠道费率</h3>
        <p>016440 A 和 016441 C 为同一联接基金的两个份额类别，主要投资 159758，跟踪 931468 中证红利质量。932315 中证全指红利质量是另一条指数。</p>
        <p>{f["start"]} 至 {f["end"]}，每类投入 {num(f["amount"])} 元，按 2026-05-29 文件中的普通费率估算申赎。图为申购后持仓市值，下方比较扣除赎回费后试算金额。</p>
        {cards([("A 类到手 · 元", num(f["results"]["A"]["cash"])), ("C 类到手 · 元", num(f["results"]["C"]["cash"])), ("A 减 C · 元", delta(f["delta"]))])}
        {figure("fees")}
        <aside>若仅将 A 类比例申购费改为标准费率的一折，{html.escape(values["discount_10"])} C 类销售服务费已体现于净值，不重复扣除。假设折扣仅用于检验敏感性。</aside>""",
    )
    body = one + two + three + four
    css = (ROOT / "tools" / "samples.css").read_text(encoding="utf8")
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<title>Agentic Stock · 四个投研练习</title><style>{css}</style></head>
<body><header><div class="container">
<div class="brand"><b>AGENTIC STOCK</b> <span>本地研究　/　个人版</span></div>
<h1>四个投研练习</h1>
<p>先看图做判断，再对照后续记录。这里用真实历史数据演示一次从观察到验证的过程。</p>
<nav><a href="#chart">01　画线与回放</a><a href="#flow">02　ETF 份额</a><a href="#experiment">03　定投与择时</a><a href="#income">04　红利与费率</a></nav>
</div></header><main class="container">{body}</main>
<footer class="container"><b>AGENTIC STOCK</b>　·　资料截至 {DAY}　·　规则计算，个人研究与教学使用
<p>本页的图表和正文均已内嵌，离线可以打开。完整报告和 ZIP 通过项目中的 reports 相对路径链接。数据可能修订，单次历史观察不构成投资建议。</p></footer></body></html>"""


if __name__ == "__main__":
    main()
