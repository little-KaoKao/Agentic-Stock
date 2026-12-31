"""One deliberate live acceptance, separate from the offline regression suite.

This hits the exchanges using the application's proxy-only transport. No fixtures,
saved exchange pages, personal documents or historical websites are imported.
"""

from __future__ import annotations

import sqlite3
import sys
import time
from contextlib import closing

from browser_check import browser, screenshot
from check_env import ROOT, base, cli, isolated, request, started
from playwright.sync_api import expect

OUT = ROOT / "evidence" / "delivery"
OUT.mkdir(parents=True, exist_ok=True)
EVIDENCE = {"started": base.now(), "historical_inputs": False, "actions": []}


def save(action, **payload):
    EVIDENCE["actions"].append(dict(action=action, at=base.now(), **payload))
    (OUT / "live-browser.json").write_text(base.dumps(EVIDENCE, True), encoding="utf8")
    print(action, str(payload)[:380], flush=True)


def wait_job(p, s, previous=None):
    begin = time.monotonic()
    while time.monotonic() - begin < 420:
        p.wait_for_timeout(800)
        j = request(s["port"], "job")
        if j.get("id") != previous and not j.get("running"):
            if j.get("error"):
                raise ValueError(j["error"])
            return j["result"]
    raise RuntimeError("Update did not finish in 7 minutes.")


def live():
    with isolated(shares=False) as folder:
        path = folder / "etf" / "shares.sqlite3"
        assert not path.exists()
        with started(folder) as s:
            assert request(s["port"], "etf-status")["dates"] == []
            save("空份额库启动", saved_dates=0, offline=False)
            with browser(1366, 768, s["url"]) as (p, url, errors):
                try:
                    p.goto(url + "#etf")
                    p.locator("#fetchRange").click()
                    for name in ("start", "end"):
                        p.locator("#fetchForm [name=" + name + "]").fill("2026-12-24")
                    p.locator("#fetchForm button").click()
                    x = wait_job(p, s)
                    save("历史补采 12-24", result=x)
                    assert x["ok"] and x["completed"] == 2
                    last = request(s["port"], "job")["id"]
                    expect(p.locator("#fetchNew")).to_be_enabled(timeout=12000)
                    p.locator("#fetchNew").click()
                    p.wait_for_timeout(2300)
                    screenshot(p, "11-live-progress")
                    y = wait_job(p, s, last)
                    save("按立即刷新获取 12-25 及其余缺口", result=y)
                    assert y["ok"] and any(v["day"] == "2026-12-25" for v in y["batches"])
                    expect(p.locator("#fetchNew")).to_be_enabled(timeout=12000)
                    expect(p.locator("#productTable")).to_be_visible(timeout=12000)
                    p.locator("#findEtf").fill("159770")
                    expect(p.locator("#productTable")).to_contain_text("+3,600.00")
                    screenshot(p, "12-live-finished")
                    p.locator("#pauseJob").click()
                    expect(p.locator("#pauseJob")).to_contain_text("恢复")
                    assert request(s["port"], "etf-status")["paused"]
                    p.locator("#pauseJob").click()
                    expect(p.locator("#pauseJob")).to_contain_text("暂停")
                    assert not request(s["port"], "etf-status")["paused"]
                    p.locator('#nav [data-go="sources"]').click()
                    last = request(s["port"], "job")["id"]
                    p.locator('[data-refresh="SZ.ETF.159770"]').click()
                    q = wait_job(p, s, last)
                    save(
                        "通过界面请求真实行情并核对",
                        result={
                            k: q[k]
                            for k in ("symbol", "first", "last", "added", "revised", "skipped", "count")
                        },
                    )
                    assert q["last"] == "2026-12-25" and q["count"] == 723
                    assert not errors, errors
                finally:
                    if sys.exc_info()[0]:
                        screenshot(p, "live-interrupted")
                        save("验收中断", errors=errors)
            r = request(s["port"], "etf", {"end": "2026-12-25"})
            assert r["ok"] and r["total"]["count"] == 1737
            for m, n, npage in [("SH", 952, 1), ("SZ", 786, 40)]:
                v = r["markets"][m]
                assert v["received"] == n and v["pages"] == npage and v["expected"] == n
            proof = {}
            for code, a, b, delta, rate in [
                ("510300", 6780288.77, 6814668.77, 34380, 0.5071),
                ("159770", 583908.77, 587508.77, 3600, 0.6165),
            ]:
                x = next(i for i in r["products"] if i["code"] == code)
                assert [x["previous"], x["current"], x["delta"], round(x["pct"], 4)] == [
                    a,
                    b,
                    delta,
                    rate,
                ]
                proof[code] = {
                    k: x[k]
                    for k in [
                        "name",
                        "previous",
                        "current",
                        "delta",
                        "pct",
                        "market",
                        "page",
                        "industry",
                        "index_code",
                    ]
                }
            save("两市查验", products=proof, markets=r["markets"], total=r["total"])
            dup = cli("etf", "refresh", "--start", "2026-12-24", "--end", "2026-12-25")
            assert dup["ok"] and dup["requested"] == 0
            save("同区间增量重跑", result=dup)
        with started(folder, offline=True) as again:
            offline = request(again["port"], "etf", {"end": "2026-12-25"})
            assert r == offline
            with closing(sqlite3.connect(path)) as db:
                batches = [
                    dict(zip(("market", "day", "state", "pages", "received", "fingerprint"), row))
                    for row in db.execute(
                        "SELECT market,day,state,pages,received,fingerprint FROM batches ORDER BY day,market"
                    )
                ]
            save("脱机重开后日报逐字段一致", batches=batches, hash=base.digest(r), equal=True)
    EVIDENCE.update(result="pass", ended=base.now(), cleanup="pass")
    (OUT / "live-browser.json").write_text(base.dumps(EVIDENCE, True), encoding="utf8")
    print("PASS", flush=True)


if __name__ == "__main__":
    live()
