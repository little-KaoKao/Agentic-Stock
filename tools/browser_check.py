"""Headless, isolated Edge. Only the loopback project is reachable from the page."""

import argparse
import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
TMP = ROOT / ".cache" / "browser"
TMP.mkdir(parents=True, exist_ok=True)
os.environ.update(
    TEMP=str(TMP),
    TMP=str(TMP),
    TMPDIR=str(TMP),
    PLAYWRIGHT_BROWSERS_PATH=str(TMP),
    PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD="1",
)
from playwright.sync_api import sync_playwright

OUT = ROOT / "evidence" / "ui"
OUT.mkdir(parents=True, exist_ok=True)


@contextmanager
def browser(width=1440, height=900, base_url=None, standalone=None):
    base_url = base_url or json.loads((ROOT / "data" / "service.json").read_text())["url"]
    if urlsplit(base_url).hostname != "127.0.0.1":
        raise ValueError("仅允许工作台回环地址")
    with sync_playwright() as tool:
        b = tool.chromium.launch(
            channel="msedge",
            headless=True,
            downloads_path=str(TMP),
            args=[
                "--disable-background-networking",
                "--disable-component-update",
                "--disable-sync",
                "--disable-extensions",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-domain-reliability",
                "--proxy-server=http://127.0.0.1:1",
                "--proxy-bypass-list=localhost;127.0.0.1",
                "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1",
            ],
        )
        try:
            ctx = b.new_context(
                viewport={"width": width, "height": height},
                locale="zh-CN",
                service_workers="block",
                accept_downloads=True,
            )
            errors = []

            def local(route):
                url = route.request.url
                if (
                    url.startswith(base_url)
                    or standalone
                    and urlsplit(url).scheme == "file"
                    and url == standalone
                ):
                    route.continue_()
                else:
                    errors.append(
                        "external " + urlsplit(url).hostname if urlsplit(url).hostname else "blocked"
                    )
                    route.abort()

            ctx.route("**/*", local)
            page = ctx.new_page()
            page.set_default_timeout(7000)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text[:300]) if m.type == "error" else None)
            page.on(
                "response", lambda r: errors.append(f"{r.status} {r.url}") if r.status >= 400 else None
            )
            yield page, base_url, errors
        finally:
            b.close()


def screenshot(page, name):
    page.screenshot(
        path=OUT / (name + ".png"),
        full_page=not page.locator("dialog[open]").count(),
        animations="disabled",
    )


def inspect(p):
    return p.evaluate("""() => ({
     width: innerWidth, extent:document.documentElement.scrollWidth,
     bodyHeight:document.body.scrollHeight,
     chart:document.querySelector('#mainChart')?.getBoundingClientRect().toJSON(),
     over:[...document.querySelectorAll('main *')].filter(x=>x.clientWidth>0&&x.scrollWidth>x.clientWidth+4&&getComputedStyle(x).overflowX==='visible').map(x=>x.tagName+'.'+x.className).slice(0,15)
    })""")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--pages", nargs="+", default=["chart"])
    parser.add_argument("--sizes", nargs="+", default=["1440x900", "1366x768", "390x844"])
    args = parser.parse_args()
    results = []
    with browser() as (p, url, errors):
        for s in args.sizes:
            width, height = map(int, s.split("x"))
            p.set_viewport_size({"width": width, "height": height})
            for name in args.pages:
                p.goto(url + "#" + name, wait_until="domcontentloaded")
                ready = {
                    "chart": "#mainChart canvas",
                    "desk": "#watchView canvas",
                    "etf": "#flowTrend canvas",
                    "dividend": "#divGraph canvas",
                    "records": "#reports",
                    "sources": "#sourceQ",
                }.get(name)
                if ready:
                    p.locator(ready).first.wait_for(state="visible", timeout=18000)
                p.wait_for_timeout(640)
                p.wait_for_load_state("networkidle")
                stats = inspect(p)
                info = {
                    "name": name,
                    "size": s,
                    "stats": stats,
                    "title": p.locator("main h1").first.inner_text()
                    if p.locator("main h1").count()
                    else p.locator("main").inner_text()[:12],
                }
                assert (
                    info["title"]
                    and len(p.locator("main").inner_text()) > 50
                    and "页面加载失败" not in p.locator("main").inner_text()
                ), info
                results.append(info)
                print(name, s, stats["extent"], stats["over"], info["title"], flush=True)
                screenshot(p, name + "-" + s)
        print("browser errors", errors)
        proof = ROOT / "evidence" / "delivery" / "layout.json"
        proof.parent.mkdir(parents=True, exist_ok=True)
        from stock import base

        proof.write_text(
            base.dumps({"time": base.now(), "results": results, "errors": errors}, True),
            encoding="utf-8",
        )
        assert not errors, errors
        assert all(x["stats"]["extent"] <= x["stats"]["width"] + 1 for x in results)
