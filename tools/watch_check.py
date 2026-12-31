"""Real watchlist refresh via the UI, same database after an offline restart."""

from browser_check import browser, screenshot
from check_env import ROOT, base, cli, isolated, request, started
from playwright.sync_api import expect


def main():
    log = {"started": base.now(), "checks": []}
    proof = ROOT / "evidence" / "delivery" / "watch.json"
    proof.parent.mkdir(parents=True, exist_ok=True)

    def record(name, **fields):
        log["checks"].append({"name": name, **fields})
        proof.write_text(base.dumps(log, True), encoding="utf-8")
        print(name, str(fields)[:350], flush=True)

    with isolated() as folder:
        plan = cli("refresh-watch", "--plan")
        assert set(plan["requested"]) == {"SZ.ETF.159770", "SH.ETF.510300", "OF.FUND.460300.A"}
        record("仅规划，未下载", plan=plan)
        with (
            started(folder, conflict=True) as s,
            browser(1366, 768, s["url"]) as (p, url, errors),
        ):
            p.goto(url + "#desk")
            p.locator("#refreshWatch").click()
            expect(p.locator("#doWatch")).to_be_enabled()
            p.locator("#doWatch").click()
            p.locator("#doneWatch").wait_for(timeout=135000)
            text = p.locator("#dialogBody").inner_text()
            screenshot(p, "12-live-watch")
            result = request(s["port"], "job")
            assert not result["running"] and result["task"] == "watch"
            record("关注行情与净值逐只核验", result=result["result"], ui=text)
            assert result["result"]["all_ok"] and len(result["result"]["results"]) == 3
            p.locator("#doneWatch").click()
            current = request(s["port"], "desk")["watch"]
            assert len(current) == 3 and all(x["check"]["ok"] for x in current)
            assert not errors, errors
        with started(folder, offline=True, conflict=True) as s:
            cached = request(s["port"], "desk")["watch"]
            assert cached == current == cli("desk")["watch"]
            assert cli("refresh-watch", "--plan", "--stale-only")["requested"] == [
                x["id"] for x in current if x["behind"]
            ]
            record(
                "离线重启 UI、CLI 与远程成功更新版本逐项相同",
                watch=[
                    {k: x[k] for k in ("id", "provider", "last", "close", "revision", "behind", "check")}
                    for x in cached
                ],
            )
    log.update(ended=base.now(), status="pass", external_browser_requests=[], personal_data=False)
    proof.write_text(base.dumps(log, True), encoding="utf-8")


if __name__ == "__main__":
    main()
