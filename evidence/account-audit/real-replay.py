"""Replay public quote archives into a new temporary workbench and compare reports locally."""
from __future__ import annotations
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from unittest.mock import patch
from xml.etree import ElementTree as XML
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PUBLIC = ROOT / "data" / "sources"
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True
out = {
    "scope": "只读原有公开行情档案，在项目内新建临时隔离库，以本机离线模式逐条解析、复查并重跑报告命令。没有联网刷新，没有接触个人流水。",
    "sha": {name: hashlib.sha256((ROOT / "stock" / (name + ".py")).read_bytes()).hexdigest()[:16]
            for name in ("__main__", "quotes", "research", "dividend", "reports", "technical", "strategy")},
}


def attempt(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except Exception as ex:
        return {"exception": type(ex).__name__, "message": str(ex)[:180]}


def brief(source, *keys):
    return {k: source[k] for k in keys + ("exception", "message") if k in source}


def public_archives(group):
    for f in sorted((PUBLIC / group).iterdir()):
        if not re.fullmatch(r"[0-9a-f]{64}", f.name):
            continue
        raw = f.read_bytes()
        assert hashlib.sha256(raw).hexdigest() == f.name
        yield raw


def audit():
    from stock import __main__ as cli, base, dividend as div, quotes, reports, research as r
    from stock.etf.calendar import trading_days
    from datetime import date
    import xlrd
    assert HERE in base.data_path().parents
    out["ran"] = base.now()
    r.prepare()
    etf, nav = "SZ.ETF.159770", "OF.FUND.460300.A"
    for raw in public_archives("tencent"):
        response = json.loads(raw)
        if "sz159770" in response["data"]:
            with patch.object(quotes, "fetch", return_value=raw):
                quotes.refresh(etf)
    for raw in public_archives("fund"):
        if quotes._js_value(raw.decode("utf-8-sig"), "fS_code") == "460300":
            with patch.object(quotes, "fetch", return_value=raw):
                quotes.refresh(nav)
    raw_series={}
    for raw in public_archives("csi"):
        record = json.loads(raw)["data"][-1]
        code = record["indexCode"]
        uid = "CSI." + ("INDEX" if code in div.PAIRS else "TRI") + "." + code
        with patch.object(div, "fetch", return_value=raw):
            quotes.refresh(uid)
        raw_series[uid]=json.loads(raw)["data"]
    for raw in public_archives("dividends"):
        with patch.object(div, "fetch", return_value=raw):
            div.distributions()
    for raw in public_archives("valuation"):
        sheet = xlrd.open_workbook(file_contents=raw).sheet_by_index(0)
        code = sheet.row_values(1)[1]
        with patch.object(div,"fetch",return_value=raw):
            div.update_valuation(code)
    snapshots={}
    for cutoff in ("2025-09-16", "2026-11-26", "2026-11-27", "2026-12-25"):
        facts=div.fundamentals(cutoff)
        snapshots[cutoff]=dict(
            contract_visible=bool(facts["fund"]["contract"]),
            valuations={v["code"]:{"rows":len(v["rows"]),"last":v["rows"][-1] if v["rows"] else None}
                        for v in facts["valuations"]},
        )
    out["asof_checks"]=snapshots

    out["series"] = [brief(x, "id", "first", "last", "count") for x in quotes.symbols()]
    navs = quotes.load(nav)[1]
    marks = [x["date"] for x in navs if x.get("distribution_event")]
    paid = div.fundamentals("2026-12-25")["fund"]["dividends"]
    latest = sorted(paid, key=lambda x: x["date"])[-1]
    i = next(i for i,b in enumerate(navs) if b["date"] == latest["date"])
    prior, close, cash = (Decimal(str(x)) for x in
                          (navs[i-1]["close"], navs[i]["close"], latest["per_ten"] / 10))
    request = dict(symbol=nav, asof=navs[i-1]["date"])
    note = r.decide(request, "事件核验", "历史净值分红", "交叉核对除息日", marks[-1])
    review = attempt(r.review, note["id"], marks[-1])
    experiment = attempt(r.experiment, nav, navs[i-1]["date"], marks[-1])
    out["corporate_action"] = {
        "events": len(marks), "matched": marks == sorted(x["date"] for x in paid),
        "last": latest, "previous_nav": float(prior), "nav": float(close),
        "nav_delta_pct": round(float((close / prior - 1) * 100), 6),
        "incl_entitlement_pct": round(float(((close + cash) / prior - 1) * 100), 6),
        "scope": "加回每份派息仅作机械影响对照，暂未处理派发时点、再投或税费。",
        "review": brief(review, "change_pct", "warnings"),
        "simulation": brief(experiment, "warnings")
    }

    def rerun(kind, obj):
        pkg = Path(reports.export(kind, obj)["path"])
        assert HERE in pkg.parents
        with ZipFile(pkg / "research.zip") as z:
            metadata = json.loads(z.read("manifest.json"))
            good = all(hashlib.sha256(z.read(k)).hexdigest() == h for k,h in metadata["sha256"].items())
            info = json.loads(z.read("data.json"))
            XML.fromstring(z.read("chart.svg"))
        argv = info["reproduce"].split()[1:]
        args = {k:v for k,v in vars(cli.parser().parse_args(argv)).items() if v is not None}
        response = cli.execute(args)
        again = response["result"]
        image = (Path(response["report"]["path"]) / "chart.svg").read_bytes()
        return {
            "command": info["reproduce"], "archive_ok": good,
            "json_equal": base.digest(info["result"]) == base.digest(again),
            "image_equal": image == (pkg / "chart.svg").read_bytes(),
            "result_sha": base.digest(info["result"])[:16],
            "diff_fields": sorted(k for k in set(info["result"]) | set(again) if info["result"].get(k) != again.get(k)),
        }

    study = dict(symbol=base.SAMPLE, asof="2025-09-19", freeze="2025-09-16",
                 view=dict(layer="boll", oscillator="rsi", show_zones=True, side="support", window=82))
    chart = r.chart(**study)
    right = r.chart(**{**study, "view": {**study["view"], "side":"resistance"}})
    out["chart_side"] = dict(has_support=bool(chart["lines"]["support"]),
        has_resistance=bool(chart["lines"]["resistance"]), equal_svg=r.render(chart)==r.render(right))
    out["reports"] = dict(chart=rerun("chart", chart))
    for symbol in (base.SAMPLE, etf, nav):
        obj = r.experiment(symbol, "2025-02-01", "2025-11-18", window=7, budget=725.65,
                           threshold=3.35, fee=0.035, reserve=20)
        reviewed = rerun("strategy", obj)
        reviewed.update(mode=obj["params"]["mode"], data=brief(obj,"start","end","days","invested","gap"))
        reviewed["assets"] = {}
        for name in ("fixed","timing"):
            account = obj[name]
            reviewed["assets"][name] = dict(assets=account["assets"], trades=account["trades"],
                cash_market_equal=round(account["cash"]+account["market"],2)==account["assets"],
                chronology=all(e["execution_date"] > e["signal_date"] for e in account["ledger"]
                               if e["kind"]=="drop" and e.get("execution_date")))
        out["reports"][symbol] = reviewed

    for mode in ("price", "tri"):
        obj = div.compare("2024-01-02", "2026-12-25", mode=mode)
        data = rerun("dividend", obj)
        data.update(start=obj["start"], end=obj["end"], samples=len(obj["curve"]),
                    monthly=len(obj["monthly"]), down_months=obj["down_months"], holes=len(obj["holes"]),
                    first_gap=min(obj["holes"],default=None),last_gap=max(obj["holes"],default=None))
        data["sessions_match"] = [v["date"] for v in obj["curve"]] == trading_days(obj["start"],obj["end"])
        checks = {}
        months = {}
        for d in trading_days(obj["start"][:7]+"-01", "2026-12-31"):
            months[d[:7]]=d
        month_end = [v for v in months.values() if obj["start"]<=v<=obj["end"]]
        monthly = {}
        for s in obj["metrics"]:
            # This comparison uses exchange sessions and raw authenticated provider files.
            # A price index with a closing observation does not need an open/high/low
            # to participate in a return comparison. No fields are imputed.
            expected=trading_days("2024-07-08","2026-12-25")
            points=raw_series[s["series"]]
            by_day={date.fromisoformat(b["tradeDate"]).isoformat():Decimal(str(b["close"]))
                    for b in points if b["close"] is not None}
            assert [b["date"] for b in obj["curve"]]==expected
            closes=[by_day[day] for day in expected]
            assert all(abs(float(v/closes[0]*100)-b[s["code"]])<1e-9 for v,b in zip(closes,obj["curve"],strict=True))
            checks_candles={b["date"]:Decimal(str(b["close"])) for b in quotes.load(s["series"])[1]
                            if obj["start"]<=b["date"]<=obj["end"]}
            assert all(by_day[day]==v for day,v in checks_candles.items())
            assert len(expected)-len(checks_candles)==obj["sources"][s["code"]]["close_only"]
            data.setdefault("raw_normalized_points",{})[s["code"]]=len(closes)
            monthly[s["code"]] = {b[:7]:(by_day[b]/by_day[a]-1)*100
                                  for a,b in zip(month_end,month_end[1:])}
            total = (closes[-1] / closes[0] - 1)*100
            # Independent O(n²) exhaustive drawdown check, without relying on the running-peak logic.
            dd = max((1 - x/max(closes[:i+1]))*100 for i,x in enumerate(closes))
            checks[s["code"]] = dict(
                return_pct=round(float(total),6), max_drawdown_pct=round(float(dd),6),
                match=abs(s["return_pct"]-float(total))<1e-9 and abs(s["drawdown_pct"]-float(dd))<1e-9)
        data["independent_check"] = checks
        records = {item["month"]:item for item in obj["monthly"]}
        down = [m for m,v in monthly["000300"].items() if v<0]
        data["month_end_match"] = set(records)==set(monthly["000300"]) and all(
            abs(float(val)-records[m][code])<1e-9 for code,tape in monthly.items() for m,val in tape.items())
        data["down_month_match"] = len(down)==obj["down_months"] and all(
            sum(monthly[s["code"]][dt]>monthly["000300"][dt] for dt in down)==s["defensive"]
            for s in obj["metrics"])
        out["reports"][mode] = data


if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv)>1 else "public-replay"
    assert re.fullmatch(r"[A-Za-z0-9_-]+", name)
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        os.environ.update(STOCK_OFFLINE="1", STOCK_DATA_DIR=tmp, TEMP=tmp, TMP=tmp, TMPDIR=tmp)
        tempfile.tempdir = tmp
        audit()
    result = json.dumps(out, ensure_ascii=False, indent=2, allow_nan=False)
    (HERE / (name + ".json")).write_text(result + "\n", encoding="utf8")
    print(result)

