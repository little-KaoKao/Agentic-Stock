"""Read-only offline QA. Run with project Python -B and an optional result file stem."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from unittest.mock import patch
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True
out = {"scope": "全为合成边界用例。隔离库、无联网、不改项目程序与个人数据。"}
out["source_sha256"] = {
    str(p.relative_to(ROOT)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest()[:16]
    for p in (ROOT / "stock" / (m + ".py") for m in
              ("quotes", "research", "dividend", "reports", "ta/series", "api", "strategy", "paper"))
}


def attempt(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except Exception as ex:
        return {"exception": type(ex).__name__, "message": str(ex)[:240]}


def subset(value, *keys):
    return {k: value[k] for k in keys + ("exception", "message") if k in value}


def trials():
    from stock import __main__ as cli, api, base, dividend as div, quotes as q, reports, research as r
    out["ran"] = base.now()
    assert HERE in base.data_path().parents
    base.initialize()
    days = ["2025-01-02", "2025-01-03", "2025-01-06", "2025-01-07", "2025-01-08"]
    def price(dt, value):
        return q.row(dt, value, value, value, value, 1000)

    def nav(dt, value, known=None):
        return q.row(dt, None, value, None, None, None, known=known)

    header = ",".join(q.FIELDS)
    txt = header + "\nOTHER,ETF,PREVIEW,,预览样本,2025-01-02,1,1,1,1,200,raw,,\n"
    preview = q.csv_import(txt)
    switched = attempt(q.csv_import, txt.replace(",raw,", ",qfq,"), preview["token"])
    out["csv_basis"] = dict(expected="拒绝提交", preview=preview["meta"]["adjustment"],
                            commit=switched.get("meta", {}).get("adjustment"),
                            **subset(switched, "committed", "valid"))
    app = api.build_app()
    app.logger.disabled = True
    client = app.test_client()
    def post(name, params):
        resp = client.post("/api/" + name, json=params, headers={"X-Stock": "local"})
        return {"http": resp.status_code, **subset(resp.json, "valid", "errors", "error", "actual")}

    out["bad_header"] = post("import", {"text": chr(34) + "bad"})
    m = q.metadata("OTHER", "ETF", "CHANGED", "复权修订样本", "csv", "qfq")
    q.save(m, [price(d, 10) for d in days[:4]])
    decision = r.decide({"symbol": m["id"], "asof": days[3]}, "持平", "样本", "价格不平", days[4])
    q.save(m, [price(d, 5) for d in days], full=True)
    review = attempt(r.review, decision["id"], days[4])
    out["revision_mix"] = dict(old=[10, 10, 10, 10], new=[5, 5, 5, 5, 5],
        expected="口径冲突应拦截，或收益使用同版且提示修订，复权后同版区间持平",
        **subset(review, "actual", "initial", "close", "change_pct", "warnings", "revision", "original_revision"))
    m = q.metadata("OF", "FUND", "990001", "单位净值样本A", "fund", "nav", share="A")
    bars = [nav(d, 1) for d in days[:4]] + [{**nav(days[4], 0.9), "distribution_event": True}]
    q.save(m, bars)
    request = dict(symbol=m["id"], asof=days[3])
    decision = r.decide(request, "持平", "样本", "确认分红", days[4])
    review = attempt(r.review, decision["id"], days[4])
    experiment = attempt(r.experiment, m["id"], days[0], days[4])
    out["nav_ex"] = dict(distribution=True, review=subset(review, "actual", "initial", "close",
        "change_pct", "observation", "warnings"), experiment=subset(experiment))
    late = q.metadata("OF", "FUND", "990002", "迟发净值样本A", "csv", "nav", share="A")
    q.save(late, [nav(d, 1, t) for d,t in zip(days, days[1:])])
    symbol = late["id"]
    out["latest_nav"] = dict(expected_actual=days[3],
        default=subset(attempt(r.chart, symbol), "asof", "actual"),
        explicit=subset(attempt(r.chart, symbol, days[4]), "asof", "actual"))

    week = q.metadata("OF", "FUND", "990003", "迟发周线样本A", "csv", "nav", share="A")
    weekly = [nav("2025-09-" + str(d), 1) for d in (12, 15, 16, 17, 18)]
    weekly += [nav("2025-09-19", 2, "2025-09-22")]
    q.save(week, weekly)
    viewed = {}
    for key, dt, freeze in (("fri", "2025-09-19", None), ("mon", "2025-09-22", None),
                            ("frozen", "2025-09-22", "2025-09-19")):
        ch = attempt(r.chart, week["id"], dt, "week", freeze)
        viewed[key] = dict(last=ch.get("bars", [{}])[-1], **subset(ch, "actual", "warnings"))
    out["weekly_delay"] = viewed
    # Imported NAVs can have a Saturday value; it must not replace the prior frozen week's close.
    end_week = q.metadata("OF","FUND","990007","周末估值样本A","csv","nav",share="A")
    q.save(end_week,[nav("2025-09-"+str(d),1 if d<20 else 2) for d in (12,15,16,17,18,19,20)])
    friday=r.chart(end_week["id"],"2025-09-19","week","2025-09-19")
    saturday=r.chart(end_week["id"],"2025-09-20","week","2025-09-19")
    out["frozen_weekend"] = dict(freeze="2025-09-19", original=friday["bars"][-1],
        next_last=saturday["bars"][-1], unchanged=saturday["bars"][:len(friday["bars"])]==friday["bars"])

    def set_tri(k, tr, name, prices, delay=False):
        meta = q.metadata("CSI", "TRI", tr, name + "全收益", "csi", "tri", url="https://example.invalid/")
        q.save(meta, [nav(d, v, days[3] if delay and d == days[2] else None)
                      for d, v in zip(days, prices)], full=True)
        return meta["id"]
    for k, (tr, name, _) in div.PAIRS.items():
        set_tri(k, tr, name, [100, 100, 200], k == "000300")
    c = div.compare(days[0], days[2])
    chart = r.chart("CSI.TRI.H00300", days[2])
    out["tri_delay"] = dict(known=days[3], cutoff=days[2], chart_actual=chart["actual"],
        compare_actual=c["end"], compare_return=c["metrics"][0]["return_pct"],
        missing=c["holes"], warnings=c["warnings"])
    set_tri("000300", "H00300", "沪深300", [100, 100, 200])
    c = div.compare(days[0], days[2])
    artifact = Path(reports.export("dividend", c)["path"])
    assert HERE in artifact.parents
    original = json.loads((artifact / "data.json").read_text("utf-8"))
    with ZipFile(artifact / "research.zip") as z:
        manifest = json.loads(z.read("manifest.json"))
        files_ok = all(hashlib.sha256(z.read(k)).hexdigest()==v for k,v in manifest["sha256"].items())
    set_tri("000300", "H00300", "沪深300", [100, 100, 100, 120])
    current = div.compare(days[0], days[2])
    later = div.compare(days[0], days[3])
    argv = original["reproduce"].split()[1:]
    args = {k:v for k,v in vars(cli.parser().parse_args(argv)).items() if v is not None}
    replay = cli.execute(args)["result"]
    out["dividend_report"] = dict(reproduce=original["reproduce"], archive_matches=files_ok,
        command_return=replay["metrics"][0]["return_pct"], command_json_equal=base.digest(replay)==base.digest(c),
        saved_return=c["metrics"][0]["return_pct"], rerun_default_return=current["metrics"][0]["return_pct"])
    out["tri_short_tail"] = dict(requested=days[3], last=later["end"], missing=later["holes"], warnings=later["warnings"])

    code = "000300"
    key = "valuation:" + code
    base.save_extra(key, dict(rows=[{"date": d, "pe1": 10.5, "pe2": 10.4,
                                   "yield1": 2.4, "yield2": 2.3} for d in days[:2]], url=""))
    class TextTable:
        nrows = 3
        def sheet_by_index(self, i):
            return self
        def row_values(self, i):
            if i == 0:
                return [""] * 6 + ["P/E1", "P/E2", "D/P1", "D/P2"]
            return [days[i - 1], code, "", "", "", ""] + ["10.5", "10.4", "2.4", "2.3"]
    with patch.object(div, "fetch", return_value=b"synthetic"), patch("xlrd.open_workbook", return_value=TextTable()):
        effect = attempt(div.update_valuation, code)
    out["valuation_text"] = dict(prior=10.5, input="10.5", result=effect, saved=base.extra(key)["rows"][0])
    quote = {"qt": {"sz161725": ["1", "类别样本LOF", "161725"]}, "day": [[days[0], 1, 1, 1, 1, 100]]}
    body = json.dumps(dict(code=0, data={"sz161725": quote})).encode()
    with patch.object(q, "fetch", return_value=body):
        item = attempt(q.refresh, "SZ.ETF.161725")
    out["instrument_type"] = subset(item, "symbol", "name")
    # Late disclosure must not enter a training response before release.
    for label, dt in (("before", days[1]), ("release", days[2])):
        ch = r.chart(symbol, dt)
        sim = r.experiment(symbol, end=dt, window=1)
        out["training_"+label] = dict(asof=dt, chart=ch["actual"], simulation=sim["end"],
            last_available=sim["last_available"], source_rows=len(sim["inputs"]))
    # An omitted class would form a symbol that is incompatible with the portfolio ledger.
    txt = header + "\nOF,FUND,990004,,缺失份额样本,2025-01-02,,,,1,,nav,,\n"
    out["missing_share"] = subset(attempt(q.csv_import, txt), "symbol", "valid", "errors")
    out["impossible_amount"] = post("strategy", {"symbol": symbol, "budget": 1e30})
    out["invalid_date"] = post("strategy", {"symbol": symbol, "start":"全部"})
    out["chart_future"] = post("chart", {"symbol": symbol, "asof":"9999-12-31"})
    out["future_versions"] = post("fundamentals", {"end":"9999-12-31"})
    # One-way simulation should not accept future hidden marks or bad data.
    out["malformed_draw"] = post("chart", {"symbol": symbol, "drawings":[{"type":"line","points":[{},{}]}]})
    # When an upstream feed returns descending trading sessions, avoid marking today's intraday value.
    quote = {"qt": {"sz159770": ["1", "样本ETF", "159770"]},
             "day": [[d, 1, 1, 1, 1, 100] for d in reversed(days)]}
    body = json.dumps(dict(code=0, data={"sz159770": quote})).encode()
    with patch.object(q, "today", return_value=days[4]), patch.object(q, "now", return_value=days[4]+"T10:00:00+08:00"):
        parsed = attempt(q.parse_tencent, "159770","SZ",body,"")
    out["intraday_descending"] = dict(clock=days[4]+" 10:00", expected_last=days[3],
        actual_last=max(b["date"] for b in parsed[1]) if isinstance(parsed,tuple) else parsed)
    # Extreme synthetic marks may be chartable while remaining ineligible for fills.
    out["edge_inputs"] = {}
    for name, value in (("tiny",1e-12), ("large",1e15), ("regular",1.0)):
        text = header + "\n" + "".join(f"OTHER,ETF,{name.upper()},,价格边界样本,{d},{value},{value},{value},{value},500,raw,,\n" for d in days)
        p = q.csv_import(text)
        if not p["valid"]:
            out["edge_inputs"][name] = subset(p,"valid","errors")
            continue
        p = q.csv_import(text, p["token"])
        sym = p["symbol"]
        out["edge_inputs"][name] = dict(preview=p["valid"], chart=post("chart",{"symbol":sym}),
            simulation=post("strategy",{"symbol":sym}), export=post("export",{"kind":"chart","params":{"symbol":sym}}))
    co = q.metadata("OF", "FUND", "990006", "同日披露样本A", "csv", "nav", share="A")
    q.save(co,[nav(days[0],1,days[0]),nav(days[1],1.05,days[2]),nav(days[2],0.5,days[2])])
    decision = r.decide(dict(symbol=co["id"], asof=days[0]), "持平", "同日两次披露","较前变化",days[1])
    review = attempt(r.review, decision["id"], days[2])
    out["two_on_same_date"] = dict(known=days[2], expected_date=days[1], expected_close=1.05,
        **subset(review,"actual","initial","close","change_pct","observation"))
    # Synthetic table duplicates the same ex-date and includes a payment before the ex-date.
    def table_row(rec,ex,paid):
        return f"<td>{rec}</td><td>{ex}</td><td>每10份派现金0.2000元</td><td>{paid}</td>"
    normal = table_row(days[0], days[0], days[1])
    bad = table_row(days[4], days[4], days[1])
    sample = ("460300 华泰柏瑞沪深300ETF联接A " + normal * 2 + bad).encode()
    with patch.object(div, "fetch", return_value=sample):
        imported = attempt(div.distributions)
    out["distribution_dates"] = dict(cutoff=days[1], import_result=imported,
        rows=div.fundamentals(days[1])["fund"]["dividends"])
    sequences={}
    for name, rows in (("valid",normal),("duplicate",normal*2),("wrong_order",normal+bad)):
        sample=("460300 华泰柏瑞沪深300ETF联接A "+rows).encode()
        with patch.object(div,"fetch",return_value=sample):
            result=attempt(div.distributions)
        sequences[name] = dict(result=result, after=div.fundamentals(days[1])["fund"]["dividends"])
    out["distribution_rollback"] = sequences
    text = (ROOT / "templates" / "nav.csv").read_text("utf-8-sig")
    p = q.csv_import(text)
    stored = q.csv_import(text, p["token"])
    sym = stored["symbol"]
    meta = next(s for s in q.symbols() if s["id"]==sym)
    chart = r.chart(sym)
    manual = r.experiment(sym,start=meta["first"],end=meta["last"])
    full = r.experiment(sym,start=meta["first"],end=chart["asof"])
    through_visible = r.experiment(sym,start=meta["first"],end=meta.get("last_available") or meta["last"])
    out["nav_template"] = dict(identity=sym, last=meta["last"],
        last_available=meta.get("last_available"), chart_asof=chart["asof"], chart_actual=chart["actual"],
        via_symbol_metadata=subset(through_visible,"days","end","last_available"),
        to_last=subset(manual,"days","end","last_available"), to_asof=subset(full,"days","end","last_available"))
    # Revisions generated by changes beyond a cutoff must not change any visible result, explanation, or drawing.
    later_bars = [price(d, float(i+1)) for i,d in enumerate(days)]
    test = q.metadata("OTHER", "ETF", "HIDDEN", "可见性样本", "csv", "raw")
    def visibility(bars):
        q.save(test, bars, full=True)
        ch = r.chart(test["id"], days[2], freeze=days[1])
        ex = r.experiment(test["id"], days[0], days[2], window=1)
        fig = r.render(ch)
        for x in (ch, ex):
            x.pop("revision", None)
        return {"visible_chart":base.digest(ch), "visible_simulation":base.digest(ex),
                "visible_svg":base.digest(fig.encode())}
    a=visibility(later_bars)
    b=visibility(later_bars[:3]+[price(days[3], 50000),price(days[4], 0.01)])
    out["hidden_prices"] = dict(cutoff=days[2], altered=days[3:], results={key:a[key]==b[key] for key in a})
    # Revisions should be selectable with both price and auxiliary versions after changes in unrelated holdings.
    old = div.compare(days[0],days[2])
    revisions=old.get("revisions")
    versions=old.get("aux_versions")
    if revisions and versions:
        orig=base.extra(key)
        base.save_extra(key, dict(url=orig["url"], rows=[{**row,"pe1":30.0} for row in orig["rows"]]))
        changed=div.compare(days[0],days[2])
        pinned=div.compare(days[0],days[2],revisions=revisions,aux_versions=versions)
        out["aux_revision"] = dict(old=versions, new=changed["aux_versions"],
            default_changed=base.digest(old)!=base.digest(changed), pinned_stable=base.digest(old)==base.digest(pinned))


if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else "findings"
    assert re.fullmatch(r"[A-Za-z0-9_-]+", name)
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        os.environ.update(STOCK_OFFLINE="1", STOCK_DATA_DIR=tmp, TEMP=tmp, TMP=tmp, TMPDIR=tmp)
        tempfile.tempdir = tmp
        trials()
    result = json.dumps(out, ensure_ascii=False, indent=2, allow_nan=False)
    (HERE / (name + ".json")).write_text(result + "\n", encoding="utf8")
    print(result)

