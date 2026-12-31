"""JSON-first command line. Run stock.cmd --help from a fresh Windows terminal."""

import argparse
import json
import sys
from pathlib import Path

from . import __version__, base, dividend, lessons, quotes, reports, research


def parser():
    p = argparse.ArgumentParser(prog="stock", description="Agentic Stock · 本地投研工具")
    p.add_argument("--version", action="version", version=__version__)
    subs = p.add_subparsers(dest="command", required=True)

    def add(name, title):
        return subs.add_parser(name, help=title)

    def sym(s):
        s.add_argument("symbol", nargs="?", default=base.SAMPLE, help="完整身份或六位代码")

    def date_range(s):
        s.add_argument("--start")
        s.add_argument("--end")

    def out(s):
        s.add_argument("--export", action="store_true", help="导出独立图文与 JSON 研究包")
        s.add_argument("--brief", action="store_true", help="仅打印关键结果，研究包仍含完整数据")

    def chart_params(s):
        sym(s)
        s.add_argument("--asof")
        s.add_argument("--period", choices=["day", "week"], default="day")
        s.add_argument("--freeze", help="锁定选点的截止日")
        s.add_argument("--revision", type=int)
        s.add_argument("--basis", choices=["wick", "body", "close"], default="wick")
        s.add_argument("--radius", type=int, default=2)
        s.add_argument("--boll-n", type=int, default=21)
        s.add_argument("--boll-k", type=float, default=1.382)
        s.add_argument("--zone-pct", type=float, default=1.5)
        s.add_argument("--layer", choices=["bare", "ema", "long", "boll"], default="bare")
        s.add_argument("--oscillator", choices=["macd", "rsi", "kdj", "none"], default="macd")
        s.add_argument("--window", type=int, default=90)
        s.add_argument("--viewport-end", help="视窗最右一根的日期。分析仍截至 --asof")
        s.add_argument("--annotations", type=Path, help="项目内标注文件或之前图表报告的 data.json")
        s.add_argument("--no-auto", action="store_true")
        s.add_argument("--zones", action="store_true")
        s.add_argument("--side", choices=["support", "resistance", "both"], default="both")

    def strategy_params(s):
        for k in research.PARAMS:
            s.add_argument("--" + k, type=int if k in ("window", "lot") else float)

    s = add("serve", "启动本机工作台")
    s.add_argument("--port", type=int, default=18771)
    for flag in ("offline", "no-open", "no-check"):
        s.add_argument("--" + flag, action="store_true")
    add("stop", "停止本项目服务")
    add("status", "查看版本、数据覆盖与最近刷新")
    s = add("backup", "停服后备份本机资料、校验或恢复到新目录")
    s.add_argument("action", nargs="?", choices=("create", "verify", "restore"), default="create")
    s.add_argument("archive", nargs="?", help="仅填 backups 里的文件名。省略则使用最近一份")
    add("desk", "关注标的、披露概览与数据更新情况")
    s = add("refresh-watch", "顺序更新关注列表中的在线标的")
    s.add_argument("--plan", action="store_true", help="仅列范围，不联网")
    s.add_argument("--stale-only", action="store_true", help="只更新早于最近交易日的在线序列")
    s = add("symbols", "标的检索")
    s.add_argument("q", nargs="?", default="")
    s = add("refresh", "刷新一个市场标的")
    s.add_argument("symbol")
    s = add("import", "校验 CSV，带预览摘要时写入")
    s.add_argument("file", type=Path)
    s.add_argument("--token")
    s = add("chart", "读图、画线与复盘")
    chart_params(s)
    out(s)
    s = add("examples", "按确认日查阅画线、交叉和背离的历史案例")
    sym(s)
    s.add_argument("--asof")
    s.add_argument("--period", choices=["day", "week"], default="day")
    s.add_argument("--revision", type=int)
    s.add_argument("--horizon", type=int, default=5)
    s.add_argument("--limit", type=int, default=3)
    s.add_argument("--basis", choices=["wick", "body", "close"], default="wick")
    s.add_argument("--radius", type=int, default=2)
    s.add_argument("--start")
    s.add_argument("--key", help="指定事件，例如 support、resistance、macd_up")
    s = add("strategy", "同预算实验")
    sym(s)
    date_range(s)
    strategy_params(s)
    s.add_argument("--revision", type=int)
    out(s)
    s = add("weekdays", "周一至周五等额定投及滚动起点对照")
    sym(s)
    date_range(s)
    s.add_argument("--revision", type=int)
    s.add_argument("--budget", type=float, default=500, help="每周共同入金金额，默认 500")
    s.add_argument("--fee", type=float, default=0.05)
    s.add_argument("--lot", type=int, default=100)
    s.add_argument("--weeks", type=int, default=26, help="每个滚动窗口的周数，4 到 104")
    out(s)
    s = add("etf", "两市每日份额")
    ss = s.add_subparsers(dest="action", required=True)
    finder = ss.add_parser("search", help="按基金名称、代码或跟踪指数搜索本地份额名录")
    finder.add_argument("q", nargs="?", default="")
    finder.add_argument("--end")
    finder.add_argument("--market", choices=["SH", "SZ"])
    finder.add_argument("--limit", type=int, default=40)
    finder.add_argument("--offset", type=int, default=0)
    events = ss.add_parser("events", help="单只每日份额变动与后续价格观察")
    notices = ss.add_parser("notices", help="按截止日核对基金公告与可用的申赎清单")
    notices.add_argument("code")
    notices.add_argument("--market", choices=["SH", "SZ"])
    date_range(notices)
    notices.add_argument("--refresh", action="store_true", help="显式联网查相应交易所，默认仅查本地")
    unit = ss.add_parser("sz-nav", help="核对深交所官方单位净值与各日 ETF 交集")
    single = ss.add_parser("sh-nav", help="沪市逐只补查历史单位净值，需要与两个已存净值日交叉核对")
    single.add_argument("code")
    date_range(single)
    single.add_argument("--refresh", action="store_true")
    date_range(unit)
    unit.add_argument(
        "--refresh", action="store_true", help="联网补采深市单位净值，单次最多 25 个交易日"
    )
    trade = ss.add_parser("turnover", help="核对单日场内成交，默认只查本地")
    trade.add_argument("code")
    trade.add_argument("--market", choices=["SH", "SZ"])
    trade.add_argument("--end", help="所属交易日，默认截至今天已知的最近份额日")
    trade.add_argument("--refresh", action="store_true", help="联网重新核实这一只 ETF 的交易所成交")
    events.add_argument("code")
    events.add_argument("--market", choices=["SH", "SZ"])
    events.add_argument("--end")
    events.add_argument("--days", type=int, default=20)
    events.add_argument("--horizon", type=int, default=3)
    events.add_argument("--threshold", type=float, default=0.5)
    events.add_argument("--revision", type=int)
    for action in ("status", "pause", "resume", "check"):
        ss.add_parser(action)
    for action in ("daily", "trend", "refresh", "detail", "weekly"):
        sub = ss.add_parser(action)
        if action != "trend":
            sub.add_argument("--start")
        sub.add_argument("--end")
        if action != "weekly":
            sub.add_argument("--market", choices=["SH", "SZ"])
        if action in ("daily", "trend", "detail"):
            sub.add_argument("--mapping-day")
        if action in ("daily", "trend"):
            sub.add_argument("--scope", choices=["a", "all"], default="all")
            sub.add_argument("--days", type=int, default=1 if action == "daily" else 20)
        if action == "daily":
            out(sub)
        if action == "trend":
            sub.add_argument("--industry")
            sub.add_argument("--index-code")
        if action == "detail":
            sub.add_argument("code")
            out(sub)
        if action == "refresh":
            sub.add_argument("--force", action="store_true")
        if action == "weekly":
            sub.add_argument("--name", default="机器人")
    s = add("lessons", "查找课程原音时间")
    s.add_argument("q")
    s.add_argument("--course", type=int)
    s = add("notes", "列出本地研究记录")
    s.add_argument("--kind")
    s = add("calibration", "只统计有概率的个人判断及主动保存的复查，不读取后续行情")
    s.add_argument("--symbol", help="按完整标的或代码筛选，练习样本请写完整标识")
    s = add("export-note", "仅导出原判断或实验的市场快照，不含私人文字")
    s.add_argument("uid")
    s = add("opinion", "追加独立意见")
    s.add_argument("uid")
    s.add_argument("--author", required=True)
    s.add_argument("--body", required=True)
    s = add("dividend", "同口径红利比较")
    date_range(s)
    s.add_argument("--mode", choices=["tri", "price"], default="tri")
    s.add_argument("--revisions", type=int, nargs=4, help="指定四条序列版本")
    s.add_argument("--aux-versions", type=int, nargs=5, help="指定估值与分红资料版本")
    s.add_argument("--price-revisions", type=int, nargs=4, help="核对估值跳变的价格序列版本")
    s.add_argument(
        "--history-versions", type=int, nargs=4, help="指定中证收盘与历史估值参考的四个快照版本"
    )
    out(s)
    s = add("fundamentals", "场外产品、分红与估值")
    s.add_argument("--end")
    s = add("feeder", "同一红利质量联接基金的 A、C 类费率试算")
    date_range(s)
    s.add_argument("--amount", type=float, default=10000)
    s.add_argument(
        "--discount", type=float, default=100, help="实际申购费占标准比例费的百分比，一折填 10"
    )
    s.add_argument("--revisions", type=int, nargs=2)
    out(s)
    s = add("refresh-research", "刷新指数、估值或场外产品")
    s.add_argument("--scope", choices=["all", "value", "fund", "indices"], default="all")
    s = add("portfolio", "查看持仓或预览交易流水")
    s.add_argument("--sample", action="store_true")
    s.add_argument("--file", type=Path)
    s = add("paper", "历史或真实时钟的本地模拟")
    s.add_argument("action", choices=["run", "status", "stop", "resume"])
    sym(s)
    s.add_argument("--book", choices=["history", "clock"], default="history")
    s.add_argument("--scenario", default="main")
    s.add_argument("--start")
    s.add_argument("--asof")
    s.add_argument("--refresh", action="store_true", default=None)
    strategy_params(s)
    return p


def brief_summary(kind, r):
    if kind == "weekdays":
        return {
            **{k: v for k, v in r.items() if k not in ("inputs", "curve", "accounts", "rolling")},
            "accounts": [
                {k: v for k, v in p.items() if k not in ("ledger", "pending")} for p in r["accounts"]
            ],
            "rolling": {k: v for k, v in r["rolling"].items() if k != "rows"},
        }
    if kind == "chart":
        return {
            k: r[k]
            for k in (
                "instrument",
                "revision",
                "version",
                "asof",
                "actual",
                "period",
                "freeze",
                "params",
                "lines",
                "zones",
                "latest",
                "summary",
                "lessons",
                "warnings",
            )
        } | {k: r[k] for k in ("manual_checks",) if k in r}
    if kind == "strategy":
        res = {
            k: r[k]
            for k in (
                "instrument",
                "revision",
                "version",
                "start",
                "end",
                "params",
                "summary",
                "delta",
                "invested",
                "warnings",
            )
        }
        for key in ("fixed", "timing"):
            res[key] = {k: v for k, v in r[key].items() if k != "ledger"}
        return res
    if kind == "detail":
        return {k: v for k, v in r.items() if k != "history"}
    if kind == "etf":
        out = {
            k: v
            for k, v in r.items()
            if k
            in (
                "version",
                "ok",
                "market",
                "missing",
                "large_changes",
                "driver_note",
                "start",
                "end",
                "days",
                "markets",
                "warnings",
                "sources",
                "scope",
                "unit",
                "rules",
                "estimate",
                "total",
                "mapping_day",
                "retrospective",
                "exceptions",
                "as_of_note",
            )
        }
        groups = sorted(
            (g for g in r["industries"] if g["delta"] is not None and g["name"] != "未分类"),
            key=lambda g: -g["delta"],
        )
        out["leaders"] = [g for g in groups if g["delta"] > 0][:10]
        out["decliners"] = sorted([g for g in groups if g["delta"] < 0], key=lambda g: g["delta"])[:5]
        out["contributors"] = {}
        for g in out["leaders"] + out["decliners"]:
            ps = [p for p in r["products"] if p["industry"] == g["name"] and p.get("delta") is not None]
            out["contributors"][g["name"]] = {
                "increase": sorted((p for p in ps if p["delta"] > 0), key=lambda p: -p["delta"])[:5],
                "decrease": sorted((p for p in ps if p["delta"] < 0), key=lambda p: p["delta"])[:5],
                "positive_sum": round(sum(p["delta"] for p in ps if p["delta"] > 0), 2),
                "negative_sum": round(sum(p["delta"] for p in ps if p["delta"] < 0), 2),
            }
        out["unpaired"] = [
            {k: x.get(k) for k in ("code", "market", "name", "status")}
            for x in r["products"]
            if x["delta"] is None
        ]
        for field, predicate in (
            ("unknown_industry", lambda p: p["industry"] == "未分类"),
            ("unknown_index", lambda p: not p["index_code"]),
        ):
            codes = [
                p["market"] + "." + p["code"]
                for p in r["products"]
                if p["current"] is not None and predicate(p)
            ]
            out[field] = {"count": len(codes), "codes": codes[:50], "truncated": len(codes) > 50}
        return out
    return {k: v for k, v in r.items() if k not in ("curve", "monthly")}


def output(kind, r, opts):
    report = reports.export(kind, r) if opts.get("export") else None
    result = brief_summary(kind, r) if opts.get("brief") else r
    return {"report": report, "result": result} if report else result


def execute(args):
    command = args.pop("command")
    if command in ("serve", "stop"):
        from . import server

        return getattr(server, command)(**args)
    if command == "backup":
        from .backup import run

        return run(**args)
    research.prepare()
    opts = {k: args.pop(k, False) for k in ("export", "brief")}
    from .api import compute, etf_module, simulate

    if command in ("desk", "refresh-watch"):
        from . import desk

        return desk.snapshot() if command == "desk" else desk.refresh_watch(**args)

    if command == "symbols":
        return quotes.symbols(**args)
    if command == "calibration":
        from .calibration import summarize

        return summarize(**args)
    if command == "export-note":
        return reports.saved(**args)
    if command == "status":
        return {
            "version": __version__,
            "today": base.today(),
            "symbols": quotes.symbols(),
            "etf": etf_module().status(),
            "reports": len(reports.listing()),
        }
    if command == "import":
        return quotes.csv_import(_read(args.pop("file")), **args)
    if command == "refresh":
        return quotes.refresh(**args)
    if command == "examples":
        from .teaching import examples

        return examples(**args)
    if command == "chart":
        args["view"] = {k: args.pop(k) for k in ("layer", "oscillator", "window", "side")}
        if "viewport_end" in args:
            args["view"]["viewport_end"] = args.pop("viewport_end")
        if "annotations" in args:
            args["drawings"] = _annotations(args.pop("annotations"), args)
        args["view"].update(show_auto=not args.pop("no_auto"), show_zones=args.pop("zones"))
    if command in ("chart", "strategy", "weekdays", "dividend", "feeder"):
        return output(command, compute(command, args), opts)
    if command == "lessons":
        result = lessons.search(**args)
        active = result.get("active")
        if active:
            lines = active.pop("lines")
            active["matches"] = [lines[i] for i in active.pop("hits")[:30]]
            active["audio_path"] = str(lessons.audio_path(active["id"]).relative_to(base.ROOT))
        return result
    if command == "etf":
        action = args.pop("action")
        if action == "turnover":
            from .etf.turnover import lookup

            return lookup(**args)
        if action == "sz-nav":
            from .etf.sz_nav import status

            return status(**args)
        if action == "sh-nav":
            from .etf.sh_nav import status

            return status(**args)
        if action == "daily":
            return output("etf", compute("etf", args), opts)
        if action == "detail":
            return output("detail", compute("detail", args), opts)
        if action == "notices":
            from .etf.disclosures import lookup

            if not args.get("market"):
                args["market"] = "SZ" if str(args["code"]).startswith("15") else "SH"
            return lookup(**args)
        if action == "weekly":
            from .weekly import reference

            return reference(**args)
        if action == "events":
            from .etf.events import study

            return study(**args)
        if action in ("pause", "resume"):
            return etf_module().pause(action == "pause")
        return getattr(etf_module(), action)(**args)
    if command == "fundamentals":
        return dividend.fundamentals(**args)
    if command == "refresh-research":
        return dividend.update(**args)
    if command == "portfolio":
        from . import portfolio

        if "file" in args:
            return portfolio.preview(_read(args.pop("file")), **args)
        return portfolio.status(**args)
    if command == "paper":
        return simulate(**args)
    return getattr(research, command)(**args)


def _annotations(path, args):
    from .quotes import resolve

    file = path.resolve()
    if not file.is_file() and not path.is_absolute() and path.parts[:1] == ("reports",):
        file = (reports.location() / Path(*path.parts[1:])).resolve()
    if (
        not file.is_relative_to(base.ROOT)
        or file.suffix.lower() != ".json"
        or not file.is_file()
        or file.stat().st_size > 12_000_000
    ):
        raise ValueError("标注文件须为项目内 12 MB 以内的 JSON。")
    data = json.loads(file.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("标注需要完整标的、周期及两点坐标列表。")  # noqa: TRY004 - input validation
    if data.get("kind") == "chart" and isinstance(data.get("result"), dict):
        data = data["result"]
        symbol = (
            data.get("instrument", {}).get("id") if isinstance(data.get("instrument"), dict) else None
        )
        if args.get("revision") and data.get("revision") != args["revision"]:
            raise ValueError("标注来自其他行情版本。")
        if data.get("revision") is not None:
            args["revision"] = data["revision"]
    else:
        symbol = data.get("symbol")
    if resolve(args["symbol"]) != symbol or data.get("period") != args["period"]:
        raise ValueError("标注的标的身份或周期与命令不一致。")
    if not isinstance(data.get("drawings"), list):
        raise ValueError("缺少 drawings 标注列表。")  # noqa: TRY004 - input validation
    return data["drawings"]


def _read(path):
    file = path.resolve()
    if (
        not file.is_relative_to(base.ROOT)
        or file.suffix.lower() != ".csv"
        or not file.is_file()
        or file.stat().st_size > 4_000_000
    ):
        raise ValueError("请选择项目目录内小于 4 MB 的 CSV 文件。")
    return file.read_text(encoding="utf-8-sig")


def main():
    args = {k: v for k, v in vars(parser().parse_args()).items() if v is not None}
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf8")
        sys.stderr.reconfigure(encoding="utf8")
    try:
        result = execute(args)
        if result is not None:
            print(base.dumps(result, True))
            if isinstance(result, dict) and (
                result.get("valid") is False
                or result.get("all_ok") is False
                or result.get("ok") is False
            ):
                return 2
        return 0
    except Exception as e:  # noqa: BLE001 - redact unexpected exceptions at the command boundary.
        message = (
            str(e)
            if isinstance(e, (ValueError, RuntimeError))
            else "操作未完成，请检查数据状态和输入格式。"
        )
        print(base.dumps({"error": message[:400], "kind": type(e).__name__}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
