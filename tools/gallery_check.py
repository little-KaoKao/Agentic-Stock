"""Validate the local study guide after the workbench service has been closed."""

from __future__ import annotations

import json

from browser_check import OUT, ROOT, browser, inspect
from playwright.sync_api import expect

from stock import base


def main():
    path = ROOT / "研究样例.html"
    uri = path.as_uri()
    info = {"checked": base.now(), "sha256": base.digest(path.read_bytes()), "views": []}
    with browser(1366, 768, base_url="http://127.0.0.1:1/", standalone=uri) as (page, _, errors):
        page.goto(uri, wait_until="load")
        assert page.locator("script").count() == 0
        assert page.locator("svg").count() == 11
        assert page.locator("svg[viewBox]").count() == 11
        expect(page.locator("#experiment")).to_contain_text("27,455.95")
        expect(page.locator("#answer svg").first).not_to_be_visible()
        expect(page.locator("#chart")).to_contain_text("1.0824")
        expect(page.locator("#flow")).to_contain_text("1,737")
        assert "1.1208" not in page.locator("body").inner_text()
        for href in page.locator("a").evaluate_all("all=>all.map(a=>a.getAttribute('href'))"):
            if href.startswith("#"):
                assert page.locator(href).count() == 1
            else:
                target = (ROOT / href).resolve()
                assert target.is_relative_to(ROOT / "reports") and target.is_file()
        page.screenshot(path=OUT / "16-sample-start.png")
        page.locator("#answer summary").click()
        expect(page.locator("#answer svg").last).to_be_visible()
        expect(page.locator("#flow")).to_contain_text("11,424.17")
        assert "1.1208" in page.locator("body").inner_text()
        page.locator("#driver summary").click()
        expect(page.locator("#driver svg").last).to_be_visible()
        expect(page.locator("#driver")).to_contain_text("114.10")
        page.locator("#driver").evaluate("el=>el.scrollIntoView()")
        page.screenshot(path=OUT / "16-sample-driver.png")
        for key in ("chart", "flow", "experiment", "income"):
            page.locator("#" + key).evaluate("el=>el.scrollIntoView()")
            page.screenshot(path=OUT / ("16-sample-" + key + ".png"))
        for w, h in [(1366, 768), (1024, 768), (390, 844)]:
            page.set_viewport_size({"width": w, "height": h})
            layout = inspect(page)
            assert layout["extent"] == w
            info["views"].append(layout)
            assert page.evaluate(
                "()=>[...document.querySelectorAll('svg')].every(e=>e.getBoundingClientRect().height>100)"
            )
        assert not errors, errors
        info.update(ok=True, links=page.locator("a").count(), errors=errors, charts=11)
    (ROOT / "evidence" / "delivery" / "gallery.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("PASS", info)


if __name__ == "__main__":
    main()
