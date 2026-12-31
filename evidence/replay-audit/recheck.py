"""Offline acceptance probe for chart replay.

Run with .venv\\Scripts\\python.exe -B evidence\\replay-audit\\recheck.py [--ui].
Only the public sample bars are read from an immutable view of the main DB.
Every write to the app database occurs in a fresh project-local cache directory.
"""

from __future__ import annotations

import argparse
import copy
import json
import logging
import os
import sqlite3
import sys
import tempfile
import threading
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

sys.dont_write_bytecode = True
root = Path(__file__).resolve().parents[2]
out = root / "evidence" / "replay-audit"
tmp = root / ".cache" / "replay-audit"
if not tmp.resolve().is_relative_to(root / ".cache") or out.resolve() != Path(__file__).resolve().parent:
    raise RuntimeError("Unexpected test paths")
tmp.mkdir(exist_ok=True, parents=True)
os.environ.update(
    TEMP=str(tmp),
    TMP=str(tmp),
    TMPDIR=str(tmp),
    STOCK_OFFLINE="1",
    STOCK_DATA_DIR=str(tmp / "data"),
    PLAYWRIGHT_BROWSERS_PATH=str(tmp),
    PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD="1",
)
run = tempfile.TemporaryDirectory(dir=tmp, prefix="probe-")
os.environ["STOCK_DATA_DIR"] = run.name
sys.path.insert(0, str(root))
from stock import api, base, quotes, research, technical

if base.data_path() != Path(run.name).resolve():
    raise RuntimeError("Test database was not isolated")
base.initialize()
src = sqlite3.connect((root / "data" / "research.sqlite3").as_uri() + "?mode=ro&immutable=1", uri=True)
public = src.execute(
    "SELECT bars FROM series WHERE symbol=? ORDER BY id DESC LIMIT 1", (base.SAMPLE,)
).fetchone()
src.close()
assert public
sample = base.unpack(public[0])
assert len(sample) == 447
sam = quotes.metadata("SZ", "ETF", "159770", "机器人ETF天弘", "sample", "sample", suffix="CASE")
quotes.save(sam, sample)
NAV = "CSV.OF.FUND.990078.A"
nav = quotes.metadata("OF", "FUND", "990078", "隔离净值T1", "csv", "nav", share="A")
days = [date.fromisoformat("2025-07-01") + timedelta(days=i) for i in range(100)]
days = [d for d in days if d.weekday() < 5 and d < date.fromisoformat("2025-09-30")]
navrows = [
    quotes.row(
        d.isoformat(), None, round(1 + i / 100, 2), None, None, None, known=days[i + 1].isoformat()
    )
    for i, d in enumerate(days[:-1])
]
quotes.save(nav, navrows)

results = {}


def check(name, ok, **details):
    results[name] = {"pass": bool(ok), **details}
    print("PASS" if ok else "FAIL", name)


def same_prefix(prev, nxt):
    total = len(prev["bars"])
    return (
        prev["bars"] == nxt["bars"][:total]
        and prev["pivots"] == nxt["pivots"]
        and all(v == nxt["indicators"][k][:total] for k, v in prev["indicators"].items())
    )


def core():
    start = "2025-09-16"

    def chart(d):
        return research.chart(asof=d, freeze=start)

    early = chart("2025-09-11")
    frozen = chart(start)
    back = chart("2025-09-18")
    fail = chart("2025-09-19")
    pts = frozen["lines"]["support"]["anchors"]
    names = [(x["date"], x["confirmed"], x["price"]) for x in pts]
    expected = [("2025-09-04", "2025-09-08", 0.98), ("2025-09-11", "2025-09-15", 1.044)]
    check(
        "strict_confirmation",
        names == expected
        and not any(p["date"] == "2025-09-11" for p in early["pivots"]["low"])
        and "2025-09-16" not in json.dumps(early),
        anchor_evidence=names,
    )
    inv = fail["lines"]["support"]["invalid"]
    check(
        "invalid_then_rewind",
        inv
        and inv["close"] == 1.106
        and inv["value"] == 1.1208
        and inv["date"] == "2025-09-19"
        and not back["lines"]["support"]["invalid"]
        and "2025-09-19" not in research.render(back)
        and same_prefix(frozen, fail),
        invalid=inv,
    )
    boll = research.chart(asof="2025-11-07")["latest"]
    levels = [round(boll[k], 3) for k in ("boll_mid", "boll_upper", "boll_lower")]
    check("boll_reference", levels == [1.057, 1.089, 1.026], bands=levels)
    poison = copy.deepcopy(sample)
    for bar in poison:
        if bar["date"] > start:
            bar.update(close=1e9, high=1e9, volume=1e20)
    for period in ("day", "week"):
        for basis in ("wick", "body", "close"):
            x, y = [
                technical.analyze(series, start, period, freeze=start, basis=basis)
                for series in (sample, poison)
            ]
            check(
                f"invisible_tail_{period}_{basis}",
                x == y and technical.svg(x) == technical.svg(y),
                visible=len(x["bars"]),
            )
    manual = [
        {
            "type": k,
            "created_asof": "2025-09-19",
            "points": [{"date": "2025-09-04", "price": 0.98}, {"date": "2025-09-11", "price": 1.044}],
        }
        for k in ("line", "zone")
    ]
    hidden = research.chart(asof="2025-09-18", freeze=start, drawings=manual)
    revealed = research.chart(asof="2025-09-19", freeze=start, drawings=manual)
    check(
        "hidden_drawings_not_exported",
        hidden == back
        and research.render(hidden) == research.render(back)
        and "手绘" not in technical.svg(back, drawings=manual)
        and len(revealed["drawings"]) == 2
        and "手绘" in research.render(revealed),
    )
    a, b, c = [research.chart(NAV, start, freeze=start, step=k) for k in (0, 1, 2)]
    firsts = [x["actual"] for x in (a, b, c)]
    check(
        "nav_daily_clock",
        firsts == ["2025-09-15", "2025-09-16", "2025-09-17"]
        and same_prefix(a, b)
        and same_prefix(b, c)
        and c["bars"] == research.chart(NAV, "2025-09-18")["bars"],
        actual=firsts,
        asof=[x["asof"] for x in (a, b, c)],
    )
    req = {
        "symbol": NAV,
        "asof": "2025-09-19",
        "freeze": "2025-09-12",
        "period": "week",
        "drawings": [
            {
                "type": "line",
                "created_asof": "2025-09-19",
                "points": [{"date": "2025-09-11", "price": 1.52}, {"date": "2025-09-18", "price": 1.57}],
            }
        ],
    }
    did = research.decide(req, "周末练习", "已锁定上周", "观察", "2025-09-25")["id"]
    dec = research.note(did)
    following = research.chart(**req, step=1)
    current = dec["result"]
    prior = research.chart(**req, step=-1)
    check(
        "nav_week_one_step",
        prior["asof"] == "2025-09-12"
        and following["asof"] == "2025-09-26"
        and len(following["bars"]) == len(current["bars"]) + 1
        and same_prefix(prior, current)
        and same_prefix(current, following)
        and following["drawings"] == current["drawings"]
        and len(current["drawings"]) == 1,
        clock=[prior["asof"], current["asof"], following["asof"]],
        last2=following["bars"][-2:],
        drawings=following["drawings"],
    )
    r1 = research.review(did, "2025-09-26")
    r2 = research.review(did, "2025-09-29")
    check("nav_week_review_stability", r1 == r2 and research.note(did) == dec, first=r1, later=r2)
    m = quotes.metadata("OF", "FUND", "990079", "乱序净值", "csv", "nav", share="C")
    der = [
        ("2025-09-11", 1.0, "2025-09-11"),
        ("2025-09-12", 1.01, "2025-09-12"),
        ("2025-09-15", 1.55, "2025-09-18"),
        ("2025-09-16", 1.02, "2025-09-16"),
        ("2025-09-17", 1.03, "2025-09-17"),
        ("2025-09-18", 1.04, "2025-09-18"),
    ]
    quotes.save(m, [quotes.row(d, None, c, None, None, None, known=a) for d, c, a in der])
    late = {"symbol": m["id"], "asof": "2025-09-17", "freeze": "2025-09-12", "boll_n": 2}
    x = research.chart(**late)
    y = research.chart(**late, step=1)
    cid = research.decide(dict(late, asof="2025-09-12"), "首次可见价", "验证", "验证", "2025-09-15")[
        "id"
    ]
    pair = [research.review(cid, d) for d in ("2025-09-17", "2025-09-18")]
    check(
        "late_daily_review_stability",
        same_prefix(x, y)
        and pair[0] == pair[1]
        and pair[0]["actual"] == "2025-09-16"
        and len(research.chart(m["id"], "2025-09-18")["bars"]) == 6,
        observed=[v["actual"] for v in pair],
        changes=[v["change_pct"] for v in pair],
    )


@contextmanager
def browser():
    from playwright.sync_api import sync_playwright
    from werkzeug.serving import make_server

    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    app = api.build_app()
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    endpoint = f"http://127.0.0.1:{server.server_port}/"
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(
                channel="msedge",
                headless=True,
                downloads_path=str(tmp),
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
                    viewport={"width": 1440, "height": 936},
                    locale="zh-CN",
                    service_workers="block",
                    accept_downloads=False,
                )
                issues = []

                def allow(route):
                    u = route.request.url
                    if u.startswith(endpoint):
                        route.continue_()
                    else:
                        issues.append("blocked foreign address")
                        route.abort()

                ctx.route("**/*", allow)
                p = ctx.new_page()
                p.set_default_timeout(5000)
                p.on("pageerror", lambda e: issues.append(str(e)))
                p.on(
                    "response",
                    lambda r: (
                        issues.append(f"{r.status} {urlsplit(r.url).path}") if r.status >= 400 else None
                    ),
                )
                p.goto(endpoint, wait_until="domcontentloaded")
                p.locator("#mainChart").wait_for()
                yield p, issues
            finally:
                b.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(3)


def fire(p, selector):
    with p.expect_response("**/api/chart") as request:
        p.locator(selector).click()
    response = request.value
    assert response.status == 200, response.json()
    p.locator("#main:not([aria-busy]) #mainChart").wait_for()
    return response.json()


def draw(p, key="zone", a=0.32, b=0.56):
    p.locator(f"[data-draw='{key}']").click()
    box = p.locator("#mainChart").bounding_box()
    for i, x in enumerate((a, b)):
        p.mouse.click(box["x"] + box["width"] * x, box["y"] + box["height"] * (0.3 + i * 0.11))
        if not i:
            p.wait_for_function("document.querySelector('#drawTip')?.textContent.includes('再点')")
        else:
            p.wait_for_function("document.querySelector('#drawTip')?.hidden")
    p.mouse.move(1, 1)


def visible(p):
    return {
        "day": p.locator("#asof").input_value(),
        "lock": p.locator("#lock").inner_text(),
        "support": p.locator(".anchor-row b").all_text_contents(),
        "alerts": p.locator(".status-alert").all_text_contents(),
        "manual": "手绘" in p.locator("#chartLegend").inner_text(),
        "hasClear": p.locator("#clear").is_enabled(),
        "notes": p.locator("#chartNotes").inner_text(),
    }


def gui():
    dec = research.decide(
        {"asof": "2025-09-16", "freeze": "2025-09-16", "view": {"side": "support"}},
        "测试原始判断",
        "练习",
        "按计划复核",
        "2025-09-19",
    )
    research.review(dec["id"], "2025-09-19", "更晚复查的自定义内容")
    research.opinion(dec["id"], "外部补充", "未来内容")
    with browser() as (p, issues):
        start = visible(p)
        p.locator("#chartNotes [data-note]").first.click()
        p.locator("#openFrozen").wait_for()
        parentlinks = p.locator("#dialogBody [data-note]").all_text_contents()
        check(
            "ui_blind_review",
            "已复查" not in start["notes"]
            and not parentlinks
            and "1.1208" not in p.locator("#dialogBody").inner_text(),
            links=parentlinks,
        )
        p.locator("#dismiss").click()
        rewind = fire(p, "#back5")
        preview = visible(p)
        p.locator("#help").click()
        helptext = p.locator("#dialogBody").inner_text()
        check(
            "ui_no_answer_in_early_help",
            not any(
                term in "".join(helptext.split())
                for term in ("11日", "09-11", "9月4日", "09-04", "1.044", "1.1208")
            ),
            first_tip=helptext.split("2　")[0][-190:],
            asof=preview["day"],
        )
        p.locator("#dismiss").click()
        p.reload(wait_until="domcontentloaded")
        p.locator("#mainChart").wait_for()
        fire(p, "#fast5")
        restored = visible(p)
        for _ in range(3):
            fire(p, "#step")
        forward = visible(p)
        check(
            "ui_freeze_across_rewind_and_restart",
            preview["day"] == "2025-09-09"
            and "2025-09-16" not in json.dumps(rewind)
            and start["support"] == restored["support"]
            and forward["day"] == "2025-09-19"
            and any("1.1208" in t for t in forward["alerts"]),
            states=[preview, restored, forward],
        )
        draw(p, "zone")
        r = fire(p, "#back")
        hidden = visible(p)
        p.locator("[data-draw=line]").click()
        no_redraw = not visible(p)["manual"]
        p.locator("[data-draw=line]").click()
        again = fire(p, "#step")
        check(
            "ui_hidden_future_annotation",
            not hidden["manual"]
            and not hidden["hasClear"]
            and not r["drawings"]
            and no_redraw
            and len(again["drawings"]) == 1
            and not any("1.1208" in t for t in hidden["alerts"]),
            before=hidden,
            restored=again["drawings"],
        )
        fire(p, "#back")
        draw(p, "line")
        p.locator("#clear").click()
        after_clear = fire(p, "#step")
        check(
            "ui_clear_only_visible",
            len(after_clear["drawings"]) == 1 and after_clear["drawings"][0]["type"] == "zone",
        )
        p.locator("#undo").click()
        fire(p, "#back")
        draw(p, "line")
        fire(p, "#period [data-key=week]")
        raw_week = visible(p)
        draw(p, "zone")
        fire(p, "#period [data-key=day]")
        p.wait_for_load_state("networkidle")

        def saved():
            v = api.resume_chart(base.SAMPLE)["value"]
            return {
                "day": v["asof"],
                "period": v["period"],
                "n": len(v["drawings"]),
                "other": len(v.get("other", [])),
            }

        before = saved()
        p.locator("#symbolBtn").click()
        fire(p, '#searchHits [data-symbol="' + NAV + '"]')
        different = visible(p)
        p.locator("#symbolBtn").click()
        fire(p, '#searchHits [data-symbol="' + base.SAMPLE + '"]')
        p.wait_for_load_state("networkidle")
        p.reload(wait_until="domcontentloaded")
        p.locator("#mainChart").wait_for()
        after_reload = visible(p)
        check(
            "ui_switch_period_symbol_restart",
            not raw_week["manual"]
            and not different["manual"]
            and before["n"] == before["other"] == 1
            and after_reload["manual"]
            and after_reload["day"] == before["day"] == "2025-09-18",
            snapshot=before,
        )
        p.locator("#chartNotes [data-note]").first.click()
        p.locator("#openFrozen").wait_for()
        fire(p, "#openFrozen")
        p.wait_for_load_state("networkidle")
        reopened = visible(p)
        after = saved()
        has_return = bool(p.locator("#returnStudy").count())
        check(
            "ui_record_retains_draft",
            before == after
            and has_return
            and not reopened["manual"]
            and reopened["day"] == "2025-09-16",
            before=before,
            after=after,
        )
        if has_return:
            fire(p, "#returnStudy")
            returned = visible(p)
            fire(p, "#period [data-key=week]")
            returned_week = visible(p)
            check(
                "ui_record_return_both_periods",
                returned["manual"]
                and returned_week["manual"]
                and returned["day"] == returned_week["day"] == before["day"],
            )
        p.locator("nav [data-go=records]").click()
        p.locator("#notes").wait_for()
        p.locator('#notes [data-note="' + dec["id"] + '"]').first.click()
        p.locator("#openFrozen").wait_for()
        linked = p.locator("#dialogBody [data-note]").all_text_contents()
        check("ui_explicit_archive_has_links", len(linked) == 2, linked=linked)
        check("ui_browser_log", not issues, issues=issues)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ui", action="store_true")
    args = parser.parse_args()
    try:
        core()
        if args.ui:
            gui()
    except Exception as exc:
        check("unexpected_exception", False, error=type(exc).__name__, message=str(exc)[:600])
        raise
    finally:
        failures = [name for name, row in results.items() if not row["pass"]]
        summary = {
            "time": base.now(),
            "offline": True,
            "ui": args.ui,
            "public_bars": len(sample),
            "passed": len(results) - len(failures),
            "failures": failures,
            "checks": results,
        }
        path = out / ("recheck-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".json")
        path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print(path.name, summary["passed"], "passed", len(failures), "failed")
        run.cleanup()
    raise SystemExit(int(bool(failures)))
