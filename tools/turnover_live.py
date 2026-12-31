"""Test the detail view's opt-in refresh on a temporary copy, then read it after an offline restart."""

from __future__ import annotations

import os
import sqlite3

from browser_check import browser, screenshot
from check_env import ROOT, base, cli, isolated, request, started
from playwright.sync_api import expect

DAY = "2026-12-25"
SAMPLES = {
    "510300": ("SH", "93,718.43", 937184300, 3746465800),
    "159770": ("SZ", "17,828.55", 178285500, 167805600),
}


def run():
    output = {
        "started": base.now(),
        "mode": "单日两所各查一只。仅在临时库移除对应成交记录。未改动份额。",
        "samples": {},
    }
    with isolated() as directory:
        local = (directory / "etf/shares.sqlite3").resolve(strict=True)
        assert directory.is_relative_to(ROOT / ".cache/acceptance") and local.is_relative_to(directory)
        db = sqlite3.connect(local)
        try:
            with db:
                db.execute("DELETE FROM turnover WHERE day=? AND code IN ('510300','159770')", (DAY,))
                db.execute("DELETE FROM sz_nav WHERE day='2026-12-23'")
                db.execute("DELETE FROM sh_fund_nav WHERE code='510300' AND day='2026-12-23'")
            assert not db.execute(
                "SELECT 1 FROM turnover WHERE day=? AND code IN ('510300','159770')", (DAY,)
            ).fetchone()
        finally:
            db.close()
        with started(directory) as info, browser(1366, 768, info["url"]) as (p, url, errors):
            before = request(info["port"], "etf", {"end": DAY})
            p.goto(url + "#etf")
            p.locator("#amountEvidence summary").click()
            p.locator("#szHistory").click()
            expect(p.locator("#szFetch")).to_be_enabled()
            p.locator("#navQuery [name=start]").fill("2026-12-23")
            p.locator("#navQuery [name=end]").fill("2026-12-24")
            p.locator("#szFetch").click()
            expect(p.locator("#navStatus .success")).to_contain_text("新增或修订 1 日", timeout=45000)
            screenshot(p, "09-live-sz-nav")
            p.locator("#dismiss").click()

            def nav_result():
                return cli("etf", "sz-nav", "--start", "2026-12-23", "--end", "2026-12-24")

            check = nav_result()
            assert check == request(info["port"], "sz-nav", {"start": "2026-12-23", "end": "2026-12-24"})
            output["sz_nav"] = {k: check[k] for k in ("start", "end", "matched", "etfs", "source")}
            output["sz_nav"]["first"] = check["days"][0]["snapshot"]
            for code, (market, val, vol, amt) in SAMPLES.items():
                p.locator("#findEtf").fill(code)
                p.locator('[data-code="' + code + '"]').click()
                if code == "510300":
                    expect(p.locator("#curveInfo")).to_contain_text("20 日")
                    p.locator("#fundNav").click()
                    expect(p.locator("#curveInfo")).to_contain_text("21 日", timeout=35000)
                    sh = cli("etf", "sh-nav", code)
                    assert sh["days"][-3]["unit_nav"] == "4.0072"
                    output["sh_nav"] = sh["days"][-3]
                expect(p.locator("#tradeInfo")).to_contain_text("暂缺")
                expect(p.locator("[data-trade]")).to_be_enabled()
                p.locator("[data-trade]").click()
                expect(p.locator("#tradeInfo")).to_contain_text(val, timeout=35000)
                expect(p.locator("[data-trade]")).to_contain_text("联网复核成交")
                p.locator("#rawData").evaluate("(el)=>el.scrollIntoView({block:'start'})")
                screenshot(p, "09-live-turnover-" + code)
                expected = cli("etf", "turnover", code, "--end", DAY)
                got = request(info["port"], "detail", {"code": code, "market": market, "end": DAY})[
                    "history"
                ][-1]
                trade = got["turnover"]
                assert (
                    expected["turnover"] == trade and trade["volume"] == vol and trade["amount"] == amt
                )
                assert trade["day"] == DAY and trade["version"] == 1
                output["samples"][code] = {
                    "market": market,
                    "turnover": trade,
                    "scale": got["asset_bridge"],
                    "premium_pct": got["premium_pct"],
                }
                print("OK browser", market, code, trade["fetched"], flush=True)
                p.locator("#dismiss").click()
            assert before == request(info["port"], "etf", {"end": DAY}) and not errors
        os.environ["STOCK_OFFLINE"] = "1"
        with started(directory, offline=True) as info:
            assert nav_result() == check and cli("etf", "sh-nav", "510300") == sh
            for code, result in output["samples"].items():
                d = request(info["port"], "detail", {"code": code, "end": DAY})["history"][-1]
                assert d["turnover"] == result["turnover"]
                assert d["turnover"] == cli("etf", "turnover", code, "--end", DAY)["turnover"]
                assert result["scale"] == d["asset_bridge"]
    output.update(ok=True, offline_restart=True, day_report_unchanged=True, browser_errors=errors)
    (ROOT / "evidence/delivery/turnover-live.json").write_text(base.dumps(output, True), encoding="utf8")
    print("PASS UI downloads, local CLI and offline restart")


if __name__ == "__main__":
    run()
