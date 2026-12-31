"""Local-only smoke test. Run via .venv/Scripts/python.exe evidence/accounts/check-ui.py."""

import json
import logging
import os
import sys
import tempfile
import threading
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
CACHE = ROOT / ".cache" / "accounts"
CACHE.mkdir(parents=True, exist_ok=True)


def run():
    from playwright.sync_api import expect, sync_playwright
    from werkzeug.serving import make_server

    from stock.api import build_app

    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    report = {"checked": [], "errors": [], "external": [], "date": datetime.now().astimezone().isoformat()}
    with tempfile.TemporaryDirectory(dir=CACHE) as test_dir:
        os.environ.update(
            STOCK_OFFLINE="1", STOCK_DATA_DIR=str(Path(test_dir) / "money-test"),
            TMP=test_dir, TEMP=test_dir, TMPDIR=test_dir,
            PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD="1", PLAYWRIGHT_BROWSERS_PATH=test_dir,
            NODE_OPTIONS="--preserve-symlinks --preserve-symlinks-main",
        )
        tempfile.tempdir = test_dir
        app = build_app()
        from stock import quotes
        # Isolated fixture for exact-day marks. No online price is fetched by this test.
        info = quotes.metadata("OF", "FUND", "990001", "隔离测试A", "csv", "nav", share="A")
        quotes.save(info, [quotes.row("2025-01-03", None, 7.60, None, None, None)])
        service = make_server("127.0.0.1", 0, app, threaded=True)
        origin = f"http://127.0.0.1:{service.server_port}"
        thread = threading.Thread(target=service.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as tool:
                browser = tool.chromium.launch(
                    channel="msedge", headless=True, downloads_path=test_dir,
                    args=["--disable-background-networking", "--disable-sync", "--disable-component-update",
                          "--no-first-run", "--disable-extensions",
                          "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"],
                )
                report["engine"] = "Edge " + browser.version
                context = browser.new_context(viewport={"width": 1366, "height": 820},
                                              locale="zh-CN", accept_downloads=True, service_workers="block")

                def local_only(route):
                    if route.request.url.startswith(origin + "/"):
                        route.continue_()
                    else:
                        report["external"].append(route.request.resource_type)
                        route.abort()

                context.route("**/*", local_only)
                page = context.new_page()
                page.set_default_timeout(6000)
                expect.set_options(timeout=6000)
                page.on("pageerror", lambda exc: report["errors"].append(str(exc)))
                page.on("console", lambda msg: report["errors"].append(msg.text) if msg.type == "error" else None)
                report["mode"] = "workbench"
                loc = page.locator

                def ok(label):
                    report["checked"].append(label)
                    print("PASS", label)

                def navigate(path):
                    page.goto(origin + "/?exercise=" + path + "#" + path)
                    expect(loc("#main .money")).to_be_visible()
                    page.evaluate("document.documentElement.style.scrollBehavior='auto'")

                def shot(name):
                    loc("#toasts").evaluate("el=>el.replaceChildren()")
                    page.screenshot(path=str(HERE / (name + ".png")), animations="disabled")

                def no_overflow():
                    page.wait_for_function("document.documentElement.scrollWidth<=window.innerWidth", timeout=1400)

                try:
                    navigate("portfolio")
                    expect(loc("[data-demo]")).to_be_visible()
                    assert not (Path(test_dir) / "money-test" / "accounts" / "portfolio.sqlite3").exists()
                    loc("[data-demo]").click()
                    expect(loc("[data-book]")).to_contain_text("9,890.00")
                    expect(loc("[data-book]")).to_contain_text("9.33%")
                    expect(loc("[data-undo]")).to_have_count(0)
                    no_overflow()
                    shot("portfolio-demo")
                    ok("Explicit, read-only demonstration, assets and XIRR")
                    loc("[data-asof]").fill("2024-06-14")
                    loc("[data-look]").click()
                    expect(loc("[data-book]")).to_contain_text("暂不计算总资产")
                    loc("[data-current]").click()
                    expect(loc("[data-book]")).to_contain_text("9,890.00")
                    ok("Missing historical quotes suppress totals")
                    page.set_viewport_size({"width": 390, "height": 844})
                    no_overflow()
                    shot("portfolio-narrow")
                    page.set_viewport_size({"width": 1366, "height": 820})
                    loc("[data-exit]").click()
                    loc("[data-personal]").click()
                    expect(loc("[data-book]")).to_contain_text("暂无已确认流水")
                    loc("[data-csv]").set_input_files(str(ROOT / "templates" / "portfolio-sample.csv"))
                    expect(loc("#dialogBody")).to_contain_text("隔离的虚拟样例")
                    expect(loc("[data-agree]")).to_have_count(0)
                    loc("[data-cancel]").click()
                    ok("Demo import blocked in private ledger")
                    fixture = ("流水号,日期,类型,标的,名称,份额,金额,费用,净值\n"
                               "X1,2024-01-02,入金,,,,5000,,\n"
                               "X2,2024-01-03,申购,CSV.OF.FUND.990001.A,隔离测试A,500,3500,4,\n"
                               "X3,2025-01-02,估值,CSV.OF.FUND.990001.A,隔离测试A,,,,7.5\n")

                    def upload(text):
                        loc("[data-csv]").set_input_files(dict(name="isolated-test.csv", mimeType="text/csv",
                                                                buffer=text.encode("utf-8")))
                        expect(loc("[data-approval]")).to_be_visible()

                    upload(fixture)
                    expect(loc("#dialogBody")).to_contain_text("5,246.00")
                    expect(loc("[data-book]")).to_contain_text("暂无已确认流水")
                    loc("[data-agree]").click()
                    expect(loc("[data-book]")).to_contain_text("5,246.00")
                    ok("Preview then commit in isolated personal ledger")
                    loc("[data-mark]").click()
                    loc("[data-mark-date]").fill("2025-01-06")
                    loc("[data-check-prices]").click()
                    expect(loc("[data-mark-preview]")).to_contain_text("没有记录")
                    expect(loc("[data-post-prices]")).to_have_count(0)
                    loc("[data-mark-date]").fill("2025-01-03")
                    loc("[data-check-prices]").click()
                    expect(loc("[data-mark-preview]")).to_contain_text("5,296.00")
                    expect(loc("[data-book]")).to_contain_text("5,246.00")
                    loc("[data-post-prices]").click()
                    expect(loc("[data-book]")).to_contain_text("5,296.00")
                    loc("[data-undo]").click()
                    loc("[data-agree]").click()
                    expect(loc("[data-book]")).to_contain_text("5,246.00")
                    ok("Exact-date local valuation preview, missing quote and undo")
                    upload(fixture)
                    expect(loc("#dialogBody")).to_contain_text("不需要再次导入")
                    expect(loc("[data-agree]")).to_have_count(0)
                    loc("[data-cancel]").click()
                    upload(fixture.replace("3500,4", "3500,"))
                    expect(loc("#dialogBody")).to_contain_text("费用缺失")
                    loc("[data-cancel]").click()
                    expect(loc("[data-book]")).to_contain_text("5,246.00")
                    loc("[data-undo]").click()
                    loc("[data-agree]").click()
                    expect(loc("[data-book]")).to_contain_text("暂无已确认流水")
                    ok("Duplicate, bad fee and reversible undo")
                    navigate("paper")
                    expect(loc("[data-first]")).to_be_visible()
                    shot("paper-preview")
                    loc("[data-first]").click()
                    expect(loc("[data-current-paper]")).to_contain_text("待成交计划")
                    expect(loc("[data-current-paper]")).to_contain_text("2024-01-30")
                    no_overflow()
                    shot("paper-signal")
                    loc("[data-step]").click()
                    expect(loc(".money-order")).to_contain_text("0.624")
                    ok("Real historical signal and next-session fill")
                    loc("[data-toggle]").click()
                    expect(loc("[data-run]")).to_be_disabled()
                    loc("[data-toggle]").click()
                    expect(loc("[data-run]")).to_be_enabled()
                    loc("[data-run]").click()
                    expect(loc("[data-current-paper]")).to_contain_text("29,716.67")
                    expect(loc("[data-week-plot] canvas").first).to_be_visible()
                    loc("[data-pnl]").click()
                    expect(loc("[data-pnl]")).to_have_class("active")
                    loc("[data-assets]").click()
                    expect(loc("[data-assets]")).to_have_class("active")
                    no_overflow()
                    shot("paper-results")
                    ok("Pause, resume, finish and switch weekly plot")
                    with page.expect_download() as download:
                        loc("[data-download]").click()
                    text = download.value.path().read_text("utf-8-sig")
                    assert "29,716.67" in text and "2025-W45" in text
                    ok("Standalone weekly Markdown download")
                    page.set_viewport_size({"width": 390, "height": 844})
                    no_overflow()
                    shot("paper-narrow")
                    loc("[data-weeks] [data-next]").click()
                    expect(loc("[data-weeks] [data-pager]")).to_contain_text("第 2")
                    ok("Narrow screen, scroll-safe ledgers and pagination")
                    page.set_viewport_size({"width": 1366, "height": 820})
                    loc("[data-new]").click()
                    loc("[data-new-name]").fill("separate")
                    loc("[data-agree]").click()
                    expect(loc("[data-first]")).to_be_visible()
                    loc("[data-settings] summary").click()
                    loc('[data-param="budget"]').fill("1500")
                    loc("[data-till]").fill("2024-01-30")
                    loc("[data-run]").click()
                    expect(loc("[data-current-paper]")).to_contain_text("1,500.00")
                    loc("[data-scenario]").select_option("main")
                    expect(loc("[data-current-paper]")).to_contain_text("29,716.67")
                    ok("Independent scenarios persist separate budgets")
                    page.reload()
                    expect(loc("[data-current-paper]")).to_contain_text("29,716.67")
                    ok("Simulation survives browser reload")
                    page.goto(origin + "/?exercise=history#chart")
                    expect(loc("#asof")).to_have_value("2025-09-16")
                    loc("#nav button[data-go=paper]").click()
                    expect(loc("[data-till]")).to_have_value("2025-09-16")
                    expect(loc("[data-current-paper]")).not_to_contain_text("29,716.67")
                    loc("[data-run]").click()
                    expect(loc(".money-metrics")).to_contain_text("2025-09-16")
                    expect(loc("[data-current-paper]")).not_to_contain_text("2025-11-07")
                    ok("Frozen chart cutoff hides any later saved simulation results")
                    assert not report["errors"], report["errors"]
                    assert not report["external"], report["external"]
                    ok("No browser exceptions or external requests")
                except Exception:
                    print(page.locator("body").inner_text()[:400], report)
                    page.screenshot(path=str(CACHE / "ui-failed.png"))
                    raise
                finally:
                    context.close()
                    browser.close()
        finally:
            service.shutdown()
            service.server_close()
            thread.join(3)
        (HERE / "ui.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")


if __name__ == "__main__":
    run()

