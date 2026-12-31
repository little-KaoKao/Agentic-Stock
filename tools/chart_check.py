"""Verify the candlestick canvas with mouse coordinates and real button clicks."""

import json
import sys
from datetime import datetime

from browser_check import OUT, browser, inspect, screenshot
from playwright.sync_api import expect


def run(page, url):
    p = page
    result = {}
    p.goto(url + "#chart")
    p.locator("#mainChart canvas").first.wait_for()
    expect(p.locator("#asof")).to_have_value("2025-09-16")
    expect(p.locator(".level-stats strong")).to_have_text("1.0824")
    result["layout"] = inspect(p)
    result["replay_bottom"] = p.locator(".replay").bounding_box()
    screenshot(p, "01-start")

    def click_date(date):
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
        p.wait_for_timeout(170)

    p.locator("#demonstrate").click()
    expect(p.locator("#showDemo")).to_be_visible()
    p.locator('[data-draw="line"]').click()
    click_date("2025-09-04")
    expect(p.locator("#drawTip")).to_contain_text("2025-09-04")
    click_date("2025-09-11")
    expect(p.locator(".legend-manual")).to_be_visible()
    screenshot(p, "02-manual")
    result["drawn"] = p.locator("#chartLegend").inner_text()
    p.locator('[data-draw="zone"]').click()
    click_date("2025-08-28")
    click_date("2025-09-04")
    p.wait_for_timeout(400)
    data = p.evaluate(
        """async ()=>(await fetch('/api/home',{method:'POST',headers:{'Content-Type':'application/json','X-Stock':'local'},body:'{}'})).json()"""
    )
    drawings = data["draft"]["drawings"]
    assert len(drawings) == 2 and drawings[0]["type"] == "line" and drawings[1]["type"] == "zone", (
        drawings
    )
    assert [(x["date"], x["price"]) for x in drawings[0]["points"]] == [
        ("2025-09-04", 0.98),
        ("2025-09-11", 1.044),
    ]
    result["drawings"] = drawings
    p.reload()
    expect(p.locator(".legend-manual")).to_be_visible()
    assert all(d["created_asof"] == "2025-09-16" for d in drawings)
    p.locator("#back").click()
    expect(p.locator("#asof")).to_have_value("2025-09-15")
    expect(p.locator(".legend-manual")).to_have_count(0)
    expect(p.locator("#lock")).to_have_text("回退预览")
    p.locator("#step").click()
    expect(p.locator(".legend-manual")).to_be_visible()
    p.locator("#back5").click()
    expect(p.locator("#asof")).to_have_value("2025-09-09")
    p.locator("#fast5").click()
    expect(p.locator("#asof")).to_have_value("2025-09-16")
    expect(p.locator("#lock")).to_contain_text("09-16")
    result["pin_restored"] = True
    p.locator("#undo").click()
    expect(p.locator(".legend-manual")).to_be_visible()
    p.locator("#clear").click()
    expect(p.locator(".legend-manual")).to_have_count(0)
    p.locator("#showDemo").click()
    expect(p.locator(".level-stats")).to_contain_text("未失效")
    for dt in ("17", "18", "19"):
        p.locator("#step").click()
        expect(p.locator("#asof")).to_have_value("2025-09-" + dt)
        text = p.locator("#guideContent").inner_text()
        assert ("首次收盘跌破" in text) == (dt == "19")
        result["09-" + dt] = text
    expect(p.locator(".level-stats strong")).to_have_text("1.1208")
    expect(p.locator(".status-alert")).to_contain_text("1.106")
    screenshot(p, "03-reveal")
    p.locator("#back").click()
    expect(p.locator("#asof")).to_have_value("2025-09-18")
    assert "09-19" not in p.locator("main").inner_text()
    assert "首次收盘跌破" not in p.locator("main").inner_text()
    p.locator("#fast5").click()
    expect(p.locator("#asof")).to_have_value("2025-09-25")
    p.locator("#back5").click()
    expect(p.locator("#asof")).to_have_value("2025-09-18")
    p.locator("#asof").fill("2025-11-07")
    p.locator("#asof").blur()
    expect(p.locator(".ticker-meta")).to_contain_text("2025-11-07")
    p.locator("#layer [data-key=boll]").click()
    expect(p.locator("#chartLegend")).to_contain_text("上轨")
    result["boll"] = p.locator("#chartLegend").inner_text()
    screenshot(p, "04-boll")
    p.locator("#period [data-key=week]").click()
    expect(p.locator("#period .active")).to_have_text("周线")
    p.locator("#osc").select_option("rsi")
    expect(p.locator("#oscLegend")).to_contain_text("RSI")
    p.locator("#layer [data-key=ema]").click()
    expect(p.locator("#chartLegend")).to_contain_text("EMA")
    result["weekly"] = p.locator("#cross").inner_text()
    p.locator("#practice").click()
    p.locator("#practiceNew").click()
    expect(p.locator("#asof")).to_have_value("2025-09-16")
    p.wait_for_timeout(200)
    return result


if __name__ == "__main__":
    with browser(width=1366, height=768) as (p, url, errors):
        try:
            data = run(p, url)
            print(data)
            assert not errors, errors
            data.update(errors=errors, checked=datetime.now().astimezone().isoformat())
            (OUT / "chart-test.json").write_text(
                json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        finally:
            print("errors", errors)
            if sys.exc_info()[0]:
                p.screenshot(
                    path=str(OUT.parents[1] / ".cache" / "work" / "chart-error.png"), full_page=True
                )
