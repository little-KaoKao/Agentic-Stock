"""End-to-end desktop acceptance. Uses disposable data, real CMD launchers, Edge and CLI."""

import hashlib
import json
import shutil
import sys
from pathlib import Path
from zipfile import ZipFile

from browser_check import browser, inspect, screenshot
from chart_check import run as exercise_chart
from check_env import ROOT, base, cli, command, isolated, request, started
from playwright.sync_api import expect

EVIDENCE = ROOT / "evidence" / "delivery"
EVIDENCE.mkdir(parents=True, exist_ok=True)
PROOF = {"started": base.now(), "checks": []}


def record(name, **fields):
    print("OK", name, str(fields)[:200], flush=True)
    PROOF["checks"].append({"name": name, **fields})
    (EVIDENCE / "browser-progress.json").write_text(base.dumps(PROOF, True), encoding="utf8")


def nav(p, key, waiting):
    p.locator('#nav [data-go="' + key + '"]').click()
    p.locator(waiting).first.wait_for()


def chartpoint(p, date):
    xy = p.evaluate(
        """date=>{
        const chart=echarts.getInstanceByDom(document.querySelector('#mainChart'));
        const option=chart.getOption(),i=option.xAxis[0].data.indexOf(date);
        return chart.convertToPixel({gridIndex:0},[i,option.series[0].data[i][2]]);
    }""",
        date,
    )
    loc = p.locator("#mainChart").bounding_box()
    p.mouse.click(loc["x"] + xy[0], loc["y"] + xy[1])
    p.wait_for_timeout(195)


def verify_export(p, folder, expected):
    p.locator("#dialogBody .success").wait_for()
    url = Path(p.locator("#dialogBody .filepath").inner_text())
    assert url.is_relative_to(folder)
    with p.expect_download() as dl:
        p.locator('#dialogBody a[href$=".zip"]').click()
    z = dl.value
    assert z.failure() is None
    data = json.loads((url / "data.json").read_bytes())
    assert data["kind"] == expected
    with ZipFile(z.path()) as archive:
        assert set(archive.namelist()) == {
            "index.html",
            "report.md",
            "data.json",
            "chart.svg",
            "manifest.json",
        }
        for member, hashvalue in json.loads(archive.read("manifest.json"))["sha256"].items():
            content = archive.read(member)
            assert hashlib.sha256(content).hexdigest() == hashvalue
            assert b"PRIVATE-NOTE-ONLY" not in content
        assert (
            archive.read("index.html").count(b"<svg") >= 1
            and b"<script" not in archive.read("index.html").lower()
        )
    p.locator("#dismiss").click()
    record(
        "图文与 ZIP 校验 " + expected,
        date=data["result"].get("asof") or data["result"].get("end"),
        manifest=True,
        download=z.suggested_filename,
    )
    return url, data["result"]


def pre_restart(p, s, folder):
    p.set_viewport_size({"width": 1366, "height": 768})
    proof = exercise_chart(p, s["url"])
    record("画线、撤销、揭晓、回退和周线", **proof)
    p.locator("#cases").click()
    expect(p.locator("#exampleList")).to_contain_text("45 条")
    expect(p.locator("#exampleList")).to_contain_text("18 条")
    expect(p.locator("#exampleList")).not_to_contain_text("2025-09-19")
    p.locator("#horizon").select_option("10")
    expect(p.locator("#dialogBody .hint")).to_contain_text("10 根")
    p.locator('[data-event="rsi_bull_divergence"] button').click()
    expect(p.locator("#exampleList h3")).to_contain_text("RSI")
    p.locator("[data-replay]").first.click()
    expect(p.locator("#osc")).to_have_value("rsi")
    expect(p.locator("#asof")).not_to_have_value("2025-09-16")
    p.locator("#returnStudy").click()
    expect(p.locator("#asof")).to_have_value("2025-09-16")
    record("案例统计、RSI 背离的确认日回放、返回原图", eligible=45, failed=18)
    p.locator('[data-draw="line"]').click()
    for d in ("2025-09-04", "2025-09-11"):
        chartpoint(p, d)
    expect(p.locator(".legend-manual")).to_be_visible()
    p.locator("#manualAudit").click()
    expect(p.locator("#auditBody")).to_contain_text("2025-09-08 确认低点")
    expect(p.locator("#auditBody")).to_contain_text("2025-09-15 确认低点")
    expect(p.locator("#auditBody")).to_contain_text("1.08240")
    expect(p.locator("#auditBody")).to_contain_text("尚无后续记录")
    expect(p.locator("#auditBody")).not_to_contain_text("2025-09-19")
    screenshot(p, "02-manual-check")
    p.locator('[data-check="resistance"]').click()
    expect(p.locator("#auditBody")).to_contain_text("作画时收盘已经高于压力边界")
    p.locator("#dismiss").click()
    record("复核两点手绘与作画时确认依据", lowA="09-08", lowB="09-15", value=1.0824)
    p.locator("#side [data-key=resistance]").click()
    expect(p.locator("#side .active")).to_contain_text("压力")
    p.locator("#decide").click()
    for name, value in {
        "label": "教学验证 · 保留初始假设",
        "reason": "PRIVATE-NOTE-ONLY 两个已确认低点。",
        "counter": "仅在收盘跌破冻结线后视为失效。",
        "due": "2025-09-19",
    }.items():
        p.locator('#decisionForm [name="' + name + '"]').fill(value)
    p.locator("#decisionForm button").click()
    p.locator("#chartNotes [data-note]").first.wait_for()
    uid = p.locator("#chartNotes [data-note]").first.get_attribute("data-note")
    note = request(s["port"], "note", {"uid": uid})
    assert len(note["result"]["drawings"]) == 1 and note["result"]["view"]["side"] == "resistance"
    assert "2025-09-19" not in json.dumps(note["result"])
    assert "PRIVATE-NOTE-ONLY" in note["reason"]
    p.locator("#exportChart").click()
    path, data = verify_export(p, folder, "chart")
    assert data["view"]["side"] == "resistance" and len(data["drawings"]) == 1
    assert data == note["result"]
    manually = cli(
        "chart",
        "SZ.ETF.159770.CASE",
        "--asof",
        "2025-09-19",
        "--freeze",
        "2025-09-16",
        "--annotations",
        path / "data.json",
        "--brief",
    )
    assert manually["manual_checks"][0]["tests"]["support"]["invalid"]["value"] == 1.1208
    identity = p.request.get(s["url"] + "figures/" + uid).body()
    assert b"<svg" in identity and identity == (path / "chart.svg").read_bytes()
    imagehash = hashlib.sha256(identity).hexdigest()
    record("带反证的判断与标注原图", uid=uid, image=imagehash)
    # Business-layer experiments are available on the first date only through the replay cutoff.
    nav(p, "strategy", "#exp-end")
    expect(p.locator("#exp-end")).to_have_value("2025-09-16")
    p.locator("#fullStudy").click()
    expect(p.locator("#exp-end")).to_have_value("2025-11-07")
    expect(p.locator(".exp-chart")).to_contain_text("447")
    expect(p.locator(".strategy-metrics")).to_contain_text("29,836.89")
    expect(p.locator(".strategy-metrics")).to_contain_text("29,716.67")
    p.locator("#curveBasis [data-basis=nav]").click()
    p.locator("#ledgerTabs [data-ledger=fixed]").click()
    p.locator("#ledger [data-entry]").first.click()
    expect(p.locator("#modal")).to_be_visible()
    p.locator("#dismiss").click()
    p.locator("#testExport").click()
    _, test = verify_export(p, folder, "strategy")
    assert test["delta"] == -120.22 and test["days"] == 447
    p.locator("#openWeekdays").click()
    expect(p.locator("#wkSummary")).to_contain_text("259.88")
    expect(p.locator("#weeklyPlans tbody tr")).to_have_count(5)
    expect(p.locator("#wkPeriodView tbody tr")).to_have_count(18)
    expect(p.locator("#wkGraph canvas")).to_be_visible()
    p.locator("#wkWindows [data-view=annual]").click()
    expect(p.locator("#wkPeriodView tbody tr")).to_have_count(2)
    p.locator("#wkLate").check()
    expect(p.locator("#wkLedger")).to_contain_text("顺延成交")
    p.locator("#wkBasis [data-basis=assets]").click()
    p.locator("#wkBasis [data-basis=gap]").click()
    p.locator("#wk-symbol").select_option("OF.FUND.460300.A")
    expect(p.locator("#wk-start")).to_have_value("2024-01-01")
    expect(p.locator("#wkSummary")).to_be_visible()
    expect(p.locator("#main .warn")).to_contain_text("所属日为周末")
    p.locator("#wk-start").fill("2025-10-09")
    p.locator("#wk-fee").fill("1")
    expect(p.locator("#wkExport")).to_be_disabled()
    p.locator("#wkRun").click()
    expect(p.locator("#wkSummary")).to_contain_text("118.55")
    expect(p.locator("#wkPeriodView tbody tr")).to_have_count(10)
    expect(p.locator("#weeklyPlans")).to_contain_text("27,455.95")
    expect(p.locator("#toasts .toast")).to_have_count(0, timeout=8000)
    screenshot(p, "05-weekdays")
    for width in (390, 1024, 1280, 1366):
        p.set_viewport_size({"width": width, "height": 768})
        p.wait_for_function("""() => {const el=document.querySelector('#wkGraph');
        return Math.abs(el.getBoundingClientRect().width-el.querySelector('canvas').getBoundingClientRect().width)<2}""")
        dimensions = inspect(p)
        assert dimensions["extent"] == width, dimensions
    p.locator("#wkExport").click()
    _, week = verify_export(p, folder, "weekdays")
    assert week == cli(
        "weekdays", "OF.FUND.460300.A", "--start", "2025-10-09", "--end", "2026-12-25", "--fee", "1"
    )
    assert week["rolling"]["sole_top"] == 0 and week["thu_rank"] == 2
    p.locator("#wkBack").click()
    expect(p.locator("#exp-end")).to_have_value("2025-11-07")
    record(
        "五日定投、跨年、26周滚动、净值与顺延",
        rank=week["thu_rank"],
        amount=week["accounts"][3]["assets"],
        windows=10,
    )
    for threshold in ("8", "12"):
        if threshold != "8":
            p.locator("#exp-threshold").fill(threshold)
            expect(p.locator("#staleParams")).to_be_visible()
            expect(p.locator("#testExport")).to_be_disabled()
            expect(p.locator("#testSave")).to_be_disabled()
            p.locator("#calculate").click()
            expect(p.locator("#staleParams")).not_to_be_visible()
            expect(p.locator("#testSave")).to_be_enabled()
        p.locator("#testSave").click()
        p.locator("#testName button").click()
        expect(p.locator("#modal")).not_to_be_visible()
    nav(p, "records", "#notes")
    expect(p.locator("[data-compare]")).to_have_count(2)
    for i in (0, 1):
        p.locator("[data-compare]").nth(i).check()
    p.locator("#pair").click()
    expect(p.locator("#dialogBody .success")).to_be_visible()
    expect(p.locator("#pairGraph canvas")).to_be_visible()
    screenshot(p, "05-compare")
    p.locator("#dismiss").click()
    record("对比实验与交易明细", saved=2, budget=test["invested"], delta=test["delta"])
    nav(p, "etf", "#pauseJob")
    p.locator("#pauseJob").click()
    expect(p.locator("#pauseJob")).to_contain_text("恢复")
    expect(p.locator("#fetchNew")).to_be_enabled()
    expect(p.locator("#fetchRange")).to_be_enabled()
    p.locator("#pauseJob").click()
    expect(p.locator("#pauseJob")).to_contain_text("暂停")
    record("暂停自动检查时仍能手动选择刷新与补采")
    return uid, imagehash


def post_restart(p, s, folder, uid, imagehash):
    p.goto(s["url"])
    expect(p.locator("#side .active")).to_contain_text("压力")
    expect(p.locator(".legend-manual")).to_be_visible()
    expect(p.locator("#asof")).to_have_value("2025-09-16")
    nav(p, "records", "#notes")
    expect(p.locator("#notes [data-note]")).to_have_count(3)
    p.locator('#notes [data-note="' + uid + '"]').click()
    expect(p.locator("#dialogBody")).to_contain_text("PRIVATE-NOTE-ONLY")
    expect(p.locator("#dialogBody img")).to_be_visible()
    p.wait_for_function("document.querySelector('#dialogBody img').naturalWidth>0")
    source = p.request.get(s["url"] + "figures/" + uid).body()
    assert hashlib.sha256(source).hexdigest() == imagehash
    p.locator("#revealReview").click()
    expect(p.locator("#reviewArea")).to_contain_text("2025-09-19")
    expect(p.locator("#reviewArea")).to_contain_text("1.106")
    p.locator("#reviewDrawings summary").click()
    expect(p.locator("#reviewDrawings")).to_contain_text("1.1208")
    expect(p.locator("#reviewDrawings")).to_contain_text("2025-09-19 首次收盘越界")
    screenshot(p, "06-review-drawings")
    p.locator("#reviewDrawings summary").click()
    record("按原判断的手绘坐标复查和跨 CLI 重现", first="2025-09-19", value=1.1208)
    p.locator("#reviewArea textarea").fill("演练记录，另查成交量和下一次确认时间。")
    screenshot(p, "06-review")
    p.locator("#reviewArea button").click()
    expect(p.locator("#notes [data-note]")).to_have_count(4)
    p.locator('#notes [data-note="' + uid + '"]').click()
    p.locator("#openFrozen").click()
    expect(p.locator("#asof")).to_have_value("2025-09-16")
    expect(p.locator("#side .active")).to_contain_text("压力")
    expect(p.locator(".legend-manual")).to_be_visible()
    assert hashlib.sha256(p.request.get(s["url"] + "figures/" + uid).body()).hexdigest() == imagehash
    record(
        "脱机重启、原图 SHA-256、复查追加、重开",
        original=imagehash,
        after_restart=hashlib.sha256(source).hexdigest(),
        review_date="2025-09-19",
        close=1.106,
    )
    # Import a real two-phase CSV and try to overwrite it with an invalid row.
    for i in range(2):
        p.locator("#import").click()
        p.locator("#csvFile").set_input_files(ROOT / "templates" / "nav.csv")
        expect(p.locator("#preview")).to_contain_text("新增 4" if i == 0 else "相同跳过 4")
        p.locator("#confirmImport").click()
        expect(p.locator("#modal")).not_to_be_visible()
        expect(p.locator(".ticker-name")).to_contain_text("虚拟净值")
        expect(p.locator("#asof")).to_have_value("2025-01-08")
        assert (
            p.evaluate(
                "echarts.getInstanceByDom(document.querySelector('#mainChart')).getOption().series[0].type"
            )
            == "line"
        )
    p.locator("#import").click()
    invalid = (ROOT / "templates" / "nav.csv").read_bytes().replace(b"1.0300", b"-5")
    p.locator("#csvFile").set_input_files({"name": "bad.csv", "mimeType": "text/csv", "buffer": invalid})
    expect(p.locator("#preview")).to_contain_text("第 3 行")
    expect(p.locator("#confirmImport")).to_have_count(0)
    screenshot(p, "07-import-error")
    p.locator("#dismiss").click()
    rows = cli("symbols", "990001")
    assert len(rows) == 1 and rows[0]["count"] == 4
    nav(p, "strategy", "#exp-end")
    p.locator("#fullStudy").click()
    expect(p.locator("#exp-end")).to_have_value("2025-01-08")
    expect(p.locator(".exp-chart")).to_contain_text("4 个样本日")
    record(
        "CSV 预览提交、幂等、坏行定位及滞后净值折线",
        count=4,
        date="2025-01-07",
        available="2025-01-08",
        type="line",
    )
    p.keyboard.press("Control+k")
    p.locator("#searchQ").fill("华泰柏瑞沪深300ETF联接")
    p.locator('#searchHits [data-symbol="OF.FUND.460300.A"]').click()
    expect(p.locator(".ticker-name")).to_contain_text("华泰柏瑞")
    expect(p.locator(".ticker-meta")).to_contain_text("2026-12-25")
    p.locator("#compareChart").click()
    expect(p.locator(".exp-chart")).to_contain_text("460300")
    record(
        "第二真实产品和场外实验",
        symbol="OF.FUND.460300.A",
        summary=p.locator(".exp-chart .success").inner_text(),
    )
    nav(p, "learning", "#lines .audio-row")
    p.locator("#lessonQ").fill("固定市值")
    expect(p.locator("#lessonCount")).to_contain_text("段匹配")
    line = p.locator("#lines .audio-row:has(mark)").first
    target = float(line.get_attribute("data-time"))
    line.click()
    p.wait_for_function(
        "t=>!document.querySelector('audio').paused && document.querySelector('audio').currentTime>=t+.15",
        arg=target,
    )
    play = p.evaluate(
        "()=>{const a=document.querySelector('audio');a.pause();return [a.currentTime,a.duration]}"
    )
    assert target <= play[0] < target + 4
    result = p.locator("#lessonCount").inner_text()
    p.locator("#showAllLines").click()
    expect(p.locator(".audio-row.playing")).to_be_visible()
    screenshot(p, "08-lessons")
    record(
        "全文命中后原音跳播、前后文",
        query="固定市值",
        hits=result,
        target=target,
        position=play[0],
        duration=play[1],
    )
    nav(p, "sources", "#seriesRows")
    p.locator("#sourceQ").fill("159770")
    expect(p.locator("#seriesRows tr")).to_have_count(2)
    p.locator('[data-watch="SZ.ETF.159770.CASE"]').click()
    expect(p.locator('[data-watch="SZ.ETF.159770.CASE"]')).to_have_attribute("aria-pressed", "true")
    expect(p.locator("#addSymbol")).to_be_disabled()
    p.locator('[data-info="SZ.ETF.159770"]').click()
    expect(p.locator("#dialogBody")).to_contain_text("2026-12-25")
    p.locator("#dismiss").click()
    record("来源和同码不同身份检索、收藏、离线限制", matching=2)
    nav(p, "records", ".recents")
    p.locator('[data-reopen="SZ.ETF.159770.CASE"]').click()
    expect(p.locator("#side .active")).to_contain_text("压力")
    expect(p.locator("#asof")).to_have_value("2025-09-16")
    expect(p.locator(".legend-manual")).to_be_visible()
    record("跨标的恢复手绘与观察日", symbol="159770.CASE", side="压力", date="2025-09-16")


def etf_view(p, s, folder):
    p.keyboard.press("Control+k")
    p.locator("#shareList").click()
    p.locator("#searchQ").fill("机器人")
    expect(p.locator("#searchScopeHint")).to_contain_text("37 只")
    p.locator(".search-next button").last.click()
    expect(p.locator("#searchHits .hit")).to_have_count(2)
    p.locator("#searchQ").fill("天弘 机器人")
    expect(p.locator('#searchHits [data-universe="159770"]')).to_be_visible()
    screenshot(p, "09-etf-search")
    p.locator("#searchQ").press("Enter")
    expect(p.locator("#rawData")).to_contain_text("159770")
    p.locator("#dismiss").click()
    p.locator("#allGroups").click()
    expect(p.locator("#findEtf")).to_have_value("")
    assert cli("etf", "search", "天弘 机器人") == request(s["port"], "etf-search", {"q": "天弘 机器人"})
    record("全市场名称、指数、分页与一键核对", industry=37, keyword="天弘 机器人", id="SZ.ETF.159770")
    expect(p.locator(".coverage-card").first).to_contain_text("952")
    expect(p.locator(".coverage-card").last).to_contain_text("786")
    expect(p.locator("#fetchNew")).to_be_disabled()
    p.locator("#amountEvidence summary").click()
    p.locator("#szHistory").click()
    expect(p.locator("#navStatus")).to_contain_text("15,623 / 16,430")
    expect(p.locator("#szFetch")).to_be_disabled()
    assert p.locator("#navStatus tbody tr").count() == 21
    expect(p.locator("#navStatus tbody tr").first).to_contain_text("无本地净值表")
    p.locator("#navQuery [name=end]").fill("2026-12-24")
    p.locator("#navQuery button").first.click()
    expect(p.locator("#navStatus")).to_contain_text("15,623 / 15,644")
    p.locator("#navStatus summary").first.click()
    expect(p.locator("#navStatus tbody tr").first).to_contain_text("159822")
    screenshot(p, "09-sz-nav")
    p.locator("#dismiss").click()
    p.locator("#amountEvidence summary").click()
    record("深交所历史净值日表、迟发与缺口", matched=15623, total=15644, missing=21)
    expect(p.locator("#driverInfo")).to_contain_text("588060")
    expect(p.locator("#driverNote")).to_contain_text("+24.619 亿份")
    p.locator("#driverInfo").click()
    p.locator("#checkNotices").click()
    expect(p.locator("#unitMultiple")).to_contain_text("1,700.00")
    expect(p.locator("#noticeResult")).to_contain_text("4 条")
    expect(p.locator("#noticeRefresh")).to_be_disabled()
    expect(p.locator("#noticeResult")).to_contain_text("0.8017")
    screenshot(p, "09-notices")
    p.locator("#noticeForm [name=end]").fill("2026-12-24")
    p.locator("#noticeQuery").click()
    expect(p.locator("#noticeResult")).to_contain_text("标题命中")
    expect(p.locator("#noticeResult")).not_to_contain_text("2026-12-25")
    p.locator("#noticeReturn").click()
    expect(p.locator("#rawData")).to_contain_text("588060")
    p.locator("#dismiss").click()
    record(
        "沪市公告与当日申赎清单",
        code="588060",
        count=4,
        unit=6000000,
        unit_equivalent=1700,
        rewound=True,
    )
    p.locator("#groupSearch").fill("机器人")
    p.locator("[data-group]").first.click()
    expect(p.locator("#groupTitle")).to_contain_text("机器人")
    expect(p.locator("#driverInfo")).to_contain_text("159530")
    p.locator("#driverInfo").click()
    expect(p.locator("#rawData")).to_contain_text("159530")
    p.locator("#dismiss").click()
    expect(p.locator("#productTable")).to_contain_text("159770")
    p.locator("#rankTabs [data-tab=indices]").click()
    p.locator("#groupSearch").fill("沪深300")
    p.locator("[data-group]").filter(has_text="000300").first.click()
    expect(p.locator("#groupTitle")).to_contain_text("沪深300")
    p.locator("#allGroups").click()
    for code, delta, pct, raw, market in [
        ("510300", "+34,380.00", "+0.5071%", "TOT_VOL", "SH"),
        ("159770", "+3,600.00", "+0.6165%", "current_size", "SZ"),
    ]:
        p.locator("#findEtf").fill(code)
        tr = p.locator('[data-code="' + code + '"]')
        expect(tr).to_contain_text(delta)
        expect(tr).to_contain_text(pct)
        tr.click()
        expect(p.locator("#rawData")).to_contain_text(raw)
        expect(p.locator("#rawData")).to_contain_text("2026-12-25")
        v, old, st, impact, diff = (
            ("93,718.43", "208,217.54", "27,123,744.64", "-183,745.83", "-46,906.55")
            if market == "SH"
            else ("17,828.55", "26,910.58", "546,500.66", "-14,772.89", "-11,424.17")
        )
        expect(p.locator("[data-trade]")).to_be_disabled()
        expect(p.locator("#tradeInfo")).to_contain_text(v)
        expect(p.locator("#assetBridge")).to_contain_text(impact)
        expect(p.locator("#assetBridge")).to_contain_text(diff)
        expect(p.locator("#assetBridge")).to_contain_text(st)
        expect(p.locator("#tradeHistory")).to_contain_text(st)
        assert (
            cli("etf", "turnover", code, "--end", "2026-12-25")["turnover"]
            == request(
                s["port"],
                "detail",
                {"market": market, "code": code, "start": "2026-12-25", "end": "2026-12-25"},
            )["history"][-1]["turnover"]
        )
        p.locator("[data-raw]").nth(1).click()
        expect(p.locator("#rawData")).to_contain_text("2026-12-24")
        expect(p.locator("#tradeInfo")).to_contain_text(old)
        expect(p.locator("#assetBridge")).to_contain_text(
            "294,606.15" if market == "SH" else "18,841.64"
        )
        expect(p.locator("#tradeSources")).to_contain_text(
            "Data_netWorthTrend" if market == "SH" else "开放式基金净值!D622"
        )
        expect(p.locator("#tradeSources")).to_contain_text("天天基金场内净值日表")
        if market == "SH":
            expect(p.locator("#fundNav")).to_be_disabled()
            expect(p.locator("#curveInfo")).to_contain_text("21 日")
        p.locator("[data-raw]").last.click()
        expect(p.locator("#rawData")).to_contain_text("2026-11-27")
        expect(p.locator("#assetBridge")).to_have_count(0)
        p.locator("[data-raw]").first.click()
        expect(p.locator("#rawData")).to_contain_text("2026-12-25")
        expect(p.locator("#tradeInfo")).to_contain_text(v)
        screenshot(p, "09-scale-" + code)
        p.locator("#rawData pre").last.scroll_into_view_if_needed()
        screenshot(p, "09-etf-" + code)
        record(
            "场内成交和规模分解 " + code,
            volume=v,
            prior=old,
            scale=st,
            nav_effect=impact,
            scale_change=diff,
        )
        if market == "SZ":
            p.locator("#checkNotices").click()
            expect(p.locator("#noticeResult")).to_contain_text("3 条")
            expect(p.locator(".notices-table")).to_contain_text("机器人ETF天弘")
            assert p.locator(".notices-table tbody tr").count() == 3
            expect(p.locator("#noticeResult")).to_contain_text("没有同期清单")
            screenshot(p, "09-notices-sz")
            record("深市公告独立复核", code=code, titles=3, pcf=None)
            p.locator("#noticeReturn").click()
            expect(p.locator("#rawData")).to_contain_text("159770")
        expect(p.locator("#coverageDetail")).to_contain_text("20 日可分解规模")
        p.locator("#exportDetail").click()
        single, saved = verify_export(p, folder, "detail")
        result = cli("etf", "detail", code, "--market", market, "--end", "2026-12-25")
        assert saved == result and result["coverage"]["opposite"] == (14 if market == "SZ" else 5)
        assert result["history"][-1] == result["last_session"]
        record(
            "交易所样本与原始行 " + code,
            market=market,
            field=raw,
            change=delta,
            pct=pct,
            split=result["coverage"],
        )
    p.locator("#dailyExport").click()
    report, result = verify_export(p, folder, "etf")
    brief = cli("etf", "daily", "--end", "2026-12-25", "--brief")
    for key in ("total", "start", "end", "estimate", "markets"):
        assert brief[key] == result[key], key
    assert result["total"]["count"] == 1737
    assert result["estimate"]["sensitivity"]["flagged"] == 1
    assert result["estimate"]["sensitivity"]["without_flagged"] == 1183109.766
    assert brief["leaders"][0]["name"] == "宽基"
    assert sum(r["unclassified"] for r in result["markets"].values()) == 18
    p.locator("#etfTo").select_option("2026-12-24")
    expect(p.locator("#amountEvidence summary")).to_contain_text("历史补样")
    p.locator("#amountEvidence summary").click()
    expect(p.locator("#historyCoverage")).to_contain_text("深交所净值表 603 / 603")
    expect(p.locator("#historyCoverage")).to_contain_text("沪市单只补样")
    screenshot(p, "09-historical-nav")
    p.locator("#dailyExport").click()
    _, history_report = verify_export(p, folder, "etf")
    assert (
        history_report["estimate"] == cli("etf", "daily", "--end", "2026-12-24", "--brief")["estimate"]
    )
    record("历史补样分市场说明、界面与 CLI 同值", markets=history_report["estimate"]["by_market"])
    p.locator("#etfTo").select_option("2026-12-25")
    expect(p.locator(".filter-bar")).to_contain_text("2026-12-24 → 2026-12-25")
    p.locator("#weekly").click()
    expect(p.locator("#dialogBody")).to_contain_text("354")
    expect(p.locator("#dialogBody")).to_contain_text("379.9")
    p.locator('[data-week="红利质量"]').click()
    expect(p.locator("#dialogBody h3").first).to_contain_text("红利质量")
    p.locator('[data-week="中证红利质量"]').click()
    expect(p.locator("#dialogBody h3").first).to_contain_text("中证红利质量")
    p.locator("#dismiss").click()
    p.locator('[data-days="5"]').click()
    expect(p.locator(".filter-bar")).to_contain_text("2026-12-18")
    p.locator('[data-days="0"]').click()
    p.locator("#etfFrom").select_option("2026-12-22")
    expect(p.locator(".filter-bar")).to_contain_text("2026-12-22")
    p.locator("#etfTo").select_option("2026-12-24")
    expect(p.locator("#retro")).to_be_visible()
    p.locator("#retro").check()
    expect(p.locator(".data-warning")).to_contain_text("事后")
    p.locator("#etfTo").select_option("2026-12-25")
    expect(p.locator("#retro")).to_have_count(0)
    p.locator('[data-days="1"]').click()
    expect(p.locator(".filter-bar")).to_contain_text("2026-12-24 → 2026-12-25")
    p.locator("#scope").select_option("a")
    expect(p.locator(".etf-stats")).to_contain_text("1,346")
    p.locator("#scope").select_option("all")
    expect(p.locator(".etf-stats")).to_contain_text("1,737")
    p.locator("#seeMissing").click()
    expect(p.locator("#productTable")).to_contain_text("562730")
    p.locator("#groupMode").select_option("unknown")
    expect(p.locator("#productTable .pagination")).to_contain_text("18 只")
    p.locator("#groupMode").select_option("noIndex")
    expect(p.locator("#productTable .pagination")).to_contain_text("30 只")
    record("最大贡献剔除、行业拆分与待核代码", top="588060", without=246189.89, industry=18, index=30)
    p.locator("#allGroups").click()
    p.locator("#findEtf").fill("159770")
    p.locator('[data-code="159770"]').click()
    p.locator("#shareEvents").click()
    expect(p.locator("#dialogBody")).to_contain_text("事后可纳入 2 次")
    expect(p.locator("#dialogBody")).to_contain_text("可纳入 0 次")
    p.locator("#eventParams [name=horizon]").fill("5")
    p.locator("#eventParams button").click()
    expect(p.locator("#dialogBody code")).to_contain_text("--horizon 5")
    screenshot(p, "13-share-events")
    events = cli("etf", "events", "159770", "--horizon", "5", "--end", "2026-12-25")
    assert events == request(s["port"], "events", {"code": "159770", "horizon": 5, "end": "2026-12-25"})
    record(
        "份额事件检验两种观察时间",
        retrospective=events["summary"]["all"],
        trackable=events["trackable"]["all"],
    )
    p.locator("#backEtf").click()
    p.locator("#toChart").click()
    expect(p.locator("#asof")).to_have_value("2026-12-25")
    expect(p.locator(".ticker-meta")).to_contain_text("不复权")
    record(
        "行业和指数下钻、周期、周更、历史分组、筛选、转入图表",
        driver=brief["leaders"][0]["drivers"][0]["code"],
        total=brief["total"]["delta"],
        estimated=result["estimate"]["amount"],
    )
    return report, single


def dividend_view(p, s, folder):
    nav(p, "dividend", "#divGraph canvas")
    expect(p.locator("#main")).to_contain_text("601 日")
    expect(p.locator("#main")).to_contain_text("28 个可比完整月")
    p.locator("#valueField").select_option("yield1")
    p.locator('[data-jump="932315"]').click()
    expect(p.locator("#dialogBody")).to_contain_text("-22.88%")
    expect(p.locator("#dialogBody")).to_contain_text("+0.65%")
    expect(p.locator("#dialogBody")).to_contain_text("定期调样")
    expect(p.locator("#dialogBody")).to_contain_text("43.520%")
    p.locator("#weightChanges summary").click()
    expect(p.locator("#weightChanges")).to_contain_text("美的集团")
    assert p.locator("#weightChanges tbody tr").count() == 48
    screenshot(p, "14-valuation")
    p.locator("#dismiss").click()
    p.locator('[data-history="932315"]').click()
    expect(p.locator("#historySummary")).to_contain_text("9 / 601")
    expect(p.locator("#historySummary")).to_contain_text("1.50%")
    expect(p.locator("#valuationHistory canvas")).to_be_visible()
    screenshot(p, "14-history")
    p.locator("#dismiss").click()
    record("历史估值与权重表", code="932315", observations=601, less_or_equal=9, changed=48)
    p.locator("#classCost").click()
    expect(p.locator("#dialogBody .success")).to_contain_text("少 95.43 元")
    p.locator("#oneDiscount").click()
    expect(p.locator("#dialogBody .success")).to_contain_text("多 4.28 元")
    screenshot(p, "15-fees")
    p.locator("#saveFee").click()
    _, cost = verify_export(p, folder, "feeder")
    assert (
        cost["discount"] == 10 and cost["delta"] == 4.28 and cost["results"]["A"]["front_fee"] == 11.99
    )
    assert cli("feeder", "--discount", "10", "--end", "2026-12-25") == cost
    record("估值联查与红利质量联接费率", discount=10, A=cost["results"]["A"], C=cost["results"]["C"])
    p.locator("#divBasis [data-mode=price]").click()
    expect(p.locator("#main")).to_contain_text("166 个交易日仅有收盘点位")
    expect(p.locator("#main")).to_contain_text("601 日")
    p.locator("#divBasis [data-mode=tri]").click()
    expect(p.locator("#main")).not_to_contain_text("166 个交易日仅有收盘点位")
    expect(p.locator("#main")).to_contain_text("601 日")
    p.locator("#exportDiv").click()
    path, result = verify_export(p, folder, "dividend")
    assert len(result["fundamentals"]["fund"]["dividends"]) == 14
    assert result["metrics"][1]["defensive"] == 8 and result["down_months"] == 10
    p.locator("#divForm [name=end]").fill("2025-10-20")
    p.locator("#divForm .ghost").click()
    expect(p.locator("#main")).to_contain_text("没有已归档的产品文件")
    expect(p.locator("#main")).not_to_contain_text("2026-12-14")
    p.locator('[data-history="932315"]').click()
    expect(p.locator("#historySummary")).to_contain_text("2025-10-20")
    expect(p.locator("#historySummary")).not_to_contain_text("2026-12-25")
    p.locator("#dismiss").click()
    record(
        "全收益和价格口径、末日缺口、回看隐藏后续估值与合同",
        sessions=len(result["curve"]),
        months=len(result["monthly"]),
        down_months=10,
    )
    return path


def check_all():
    with isolated() as folder:
        with started(folder, conflict=True) as first:
            log = command("启动 Agentic Stock", "--no-open", "--no-check")
            assert first["url"] in log and "复用" in log
            record("冷启动、端口被占、复用进程", **first, duplicate=log)
            with browser(1366, 768, first["url"]) as (p, _, errors):
                try:
                    uid, imghash = pre_restart(p, first, folder)
                    assert not errors, errors
                finally:
                    if sys.exc_info()[0]:
                        screenshot(p, "failed-browser")
                    print("first browser errors", errors, flush=True)
        with started(folder, offline=True) as second:
            assert first["pid"] != second["pid"]
            record("正式离线入口重启", **second)
            with browser(1366, 768, second["url"]) as (p, _, errors):
                try:
                    post_restart(p, second, folder, uid, imghash)
                    rep, single = etf_view(p, second, folder)
                    div = dividend_view(p, second, folder)
                    nav(p, "desk", "#watchView canvas")
                    expect(p.locator("#refreshWatch")).to_be_disabled()
                    expect(p.locator(".desk-counts")).to_contain_text("952")
                    p.locator('[data-overview="OF.FUND.460300.A"]').click()
                    expect(p.locator("#watchTitle")).to_contain_text("净值")
                    expect(p.locator("#continueDesk")).to_be_visible()
                    screenshot(p, "12-overview")
                    record(
                        "离线关注、档案与估值概览",
                        focus="OF.FUND.460300.A",
                        watch=p.locator("#overviewWatch [data-overview]").count(),
                    )
                    links = cli("desk")["shares"]["connections"]
                    assert links == request(second["port"], "desk")["shares"]["connections"]
                    assert len(links["products"]) == 2
                    target = next(x for x in links["products"] if x["code"] == "510300")
                    assert target["other_delta"] == 174910 and len(target["related"]) == 2
                    expect(p.locator("#relatedShares [data-target-etf]")).to_have_count(2)
                    expect(p.locator("#relatedShares")).to_contain_text("460300 联接")
                    expect(p.locator("#relatedShares")).to_contain_text("+174,910.00")
                    expect(p.locator("#relatedShares")).to_contain_text("+49,950.00")
                    p.locator('[data-target-etf="510300"]').click()
                    expect(p.locator("#rawData")).to_contain_text("TOT_VOL")
                    expect(p.locator("#rawData")).to_contain_text("510300")
                    record(
                        "关注与目标 ETF 同指数去重、跨页核对",
                        target=target["target"],
                        others=target["other_delta"],
                    )
                    assert not errors, errors
                finally:
                    if sys.exc_info()[0]:
                        screenshot(p, "failed-browser")
                    print("second browser errors", errors, flush=True)
        for source in (rep, div, single):
            copy = folder / (source.name + ".html")
            shutil.copyfile(source / "index.html", copy)
            with browser(1366, 768, second["url"], standalone=copy.as_uri()) as (p, _, errors):
                p.goto(copy.as_uri())
                expect(p.locator("svg").first).to_be_visible()
                assert p.locator("svg").first.bounding_box()["width"] > 750
                assert len(p.locator("body").inner_text()) > 350
                assert not errors, errors
                screenshot(p, "10-" + source.name.split("-")[0] + "-standalone")
                if source == single:
                    assert p.evaluate("""()=>{
                      const boxes=Array.from(document.querySelectorAll('svg text'),t=>t.getBBox());
                      return boxes.every((a,i)=>boxes.slice(i+1).every(b=>
                        a.x+a.width+1<=b.x || b.x+b.width+1<=a.x ||
                        a.y+a.height+1<=b.y || b.y+b.height+1<=a.y));
                    }""")
                    expect(p.locator("main")).to_contain_text("11,424.17")
                    assert not p.evaluate(
                        "()=>Array.from(document.querySelectorAll('svg text')).some(t=>{const b=t.getBBox();return b.x<0||b.x+b.width>1100||b.y<0||b.y+b.height>678})"
                    )
                    p.set_viewport_size({"width": 390, "height": 844})
                    assert inspect(p)["extent"] == 390
                    screenshot(p, "10-detail-mobile")
                record("关停后独立图文 HTML", title=p.title(), layout=inspect(p))
    PROOF.update(ended=base.now(), result="pass", browser_errors=[], external_requests=[])
    (EVIDENCE / "acceptance.json").write_text(base.dumps(PROOF, True), encoding="utf8")
    print("PASS", len(PROOF["checks"]), flush=True)


if __name__ == "__main__":
    check_all()
