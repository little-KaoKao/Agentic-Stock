"""Re-run both offline audit scenarios and write an assertion summary. Run Python with -B."""
from __future__ import annotations
import contextlib
import io
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True


def scenario(source, result):
    sys.argv = [source, result]
    with contextlib.redirect_stdout(io.StringIO()):
        runpy.run_path(str(HERE / source), run_name="__main__")
    return json.loads((HERE / (result+".json")).read_text(encoding="utf-8"))


def verified(s, p):
    checks = {}
    checks["CSV 预览与提交的复权类型一致"] = s["csv_basis"].get("exception")=="ValueError"
    checks["CSV 坏表头给出行号"] = s["bad_header"].get("errors", [{}])[0].get("line")==1
    checks["CSV 拦截缺失场外份额类别"] = s["missing_share"].get("valid")==False
    checks["拦截复权混版"] = s["revision_mix"].get("exception")=="ValueError"
    checks["分红期间暂停直接复查与实验"] = all(x.get("exception")=="ValueError"
        for x in (s["nav_ex"]["review"],s["nav_ex"]["experiment"]))
    n=s["latest_nav"]
    checks["净值末日按可知日期"] = n["default"]==n["explicit"] and n["default"]["actual"]==n["expected_actual"]
    t=s["nav_template"]
    checks["模板 4 条净值完整可见"] = t["via_symbol_metadata"]["days"]==4 and t["via_symbol_metadata"]==t["to_asof"]
    t=s["two_on_same_date"]
    checks["同日公布多条净值的实际值与说明一致"] = t["actual"]==t["expected_date"] and t["close"]==t["expected_close"] and t["actual"] in t["observation"]
    checks["迟发净值训练图与实验逐日一致"] = all(s[k]["chart"]==s[k]["simulation"] and s[k]["last_available"]<=s[k]["asof"]
        for k in ("training_before","training_release"))
    checks["周末新值不改写原冻结周"] = s["frozen_weekend"]["unchanged"]
    delayed = s["weekly_delay"]
    checks["迟发净值在未冻结视图中更新且原冻结值保留"] = (
        delayed["fri"]["last"]==delayed["frozen"]["last"] and delayed["fri"]["last"]["close"]==1 and
        delayed["mon"]["last"]["close"]==2 and delayed["mon"]["last"]["available_date"]=="2025-09-22")
    checks["改写未来后图、实验、SVG 稳定"] = all(s["hidden_prices"]["results"].values())
    checks["红利点位可知日一致"] = s["tri_delay"]["chart_actual"]==s["tri_delay"]["compare_actual"] and s["tri_delay"]["compare_return"]==0
    checks["红利末端缺失可见"] = s["tri_short_tail"]["requested"] in s["tri_short_tail"]["missing"]
    checks["红利报告在行情修订后仍可复算"] = s["dividend_report"]["command_json_equal"]
    checks["红利报告在估值修订后仍可复算"] = s["aux_revision"]["default_changed"] and s["aux_revision"]["pinned_stable"]
    checks["文本型估值未覆盖为缺失"] = s["valuation_text"]["saved"]["pe1"]==10.5
    checks["重复与日期错位的分红表不入库"] = s["distribution_dates"]["import_result"].get("exception")=="ValueError" and not s["distribution_dates"]["rows"]
    seq=s["distribution_rollback"]
    for k, title in (("duplicate","重复的分红表"),("wrong_order","时间矛盾的分红表")):
        checks[title+"不会覆盖旧表"] = (seq[k]["result"].get("exception")=="ValueError" and
            seq[k]["after"]==seq["valid"]["after"] and len(seq["valid"]["after"])==1)
    checks["拒绝不匹配的 ETF 名称"] = s["instrument_type"].get("exception")=="ValueError"
    checks["倒序反馈排除未收盘当日行情"] = s["intraday_descending"]["actual_last"]==s["intraday_descending"]["expected_last"]
    checks["异常参数分流为 400"] = all(s[k]["http"]==400 for k in ("impossible_amount","invalid_date","chart_future","future_versions","malformed_draw"))
    checks["极大极小价格不作模拟成交"] = all(s["edge_inputs"][k].get("simulation", {"http":400})["http"]==400
                                            for k in ("tiny","large"))
    checks["实际分红记录与历史净值事件相符"] = p["corporate_action"]["matched"]
    checks["历史日期不见晚出合同与估值"] = not p["asof_checks"]["2026-11-26"]["contract_visible"] and all(
        not v["rows"] for v in p["asof_checks"]["2025-09-16"]["valuations"].values())
    checks["当期合同和四份估值档案可读"] = p["asof_checks"]["2026-11-27"]["contract_visible"] and all(
        v["rows"]>0 and v["last"]["date"]<="2026-12-25" for v in p["asof_checks"]["2026-12-25"]["valuations"].values())
    checks["有候选线时区分支撑和压力图"] = all([p["chart_side"]["has_support"], p["chart_side"]["has_resistance"], not p["chart_side"]["equal_svg"]])
    for key, info in p["reports"].items():
        checks["图文包复算和清单核对 · "+key] = all(info[x] for x in ("json_equal", "image_equal", "archive_ok"))
        if "assets" in info:
            checks["资产恒等式及加仓时序 · "+key] = all(v["cash_market_equal"] and v["chronology"] for v in info["assets"].values())
        if "independent_check" in info:
            checks["共同交易日收益与最大回撤独立核对 · "+key] = info["sessions_match"] and all(v["match"] for v in info["independent_check"].values())
            checks["月末收益与下跌月独立核对 · "+key] = info["month_end_match"] and info["down_month_match"]
    return checks


if __name__=="__main__":
    synthetic = scenario("reproduce.py", "findings-after")
    public = scenario("real-replay.py", "public-replay")
    checks = verified(synthetic,public)
    failed = [name for name,value in checks.items() if not value]
    summary = dict(measured=public["ran"], checks=len(checks), passed=len(checks)-len(failed), failed=failed, details=checks)
    (HERE/"verified.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in summary.items() if k!="details"},ensure_ascii=False))
    if failed:
        raise SystemExit(1)

