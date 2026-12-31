"""Start both public .cmd files with no flags. Select a fresh loopback-only Edge context for this test process."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import traceback
import webbrowser
from pathlib import Path

from check_env import ROOT, WORK, base, command, isolated, request

RESULT = "launched-edge.json"


def receive(url):
    """Invoked by Python's standard BROWSER hook. No system browser or global setting is touched."""
    from browser_check import browser, screenshot
    from playwright.sync_api import expect

    path = Path(os.environ["STOCK_DATA_DIR"]).resolve()
    assert path.is_relative_to(WORK)
    info = json.loads((path / "service.json").read_text())
    assert url == info["url"] == f"http://127.0.0.1:{info['port']}/"
    health = request(info["port"])
    assert info["pid"] == health["pid"] and health["home"] == base.digest(str(path))[:16]
    with browser(1366, 768, url) as (p, _, errors):
        p.goto(url)
        p.locator("#mainChart canvas").first.wait_for()
        expect(p.locator("#asof")).to_have_value("2025-09-16")
        expect(p.locator(".level-stats strong")).to_have_text("1.0824")
        expect(p.locator(".ticker")).to_contain_text("159770")
        screenshot(p, "00-launcher-offline" if health["offline"] else "00-launcher")
        assert not errors, errors
        return {
            "ok": True,
            "url": url,
            "pid": info["pid"],
            "offline": health["offline"],
            "date": p.locator("#asof").input_value(),
            "price": p.locator(".price-head>strong").inner_text(),
            "line": p.locator(".level-stats strong").inner_text(),
            "heading": p.title(),
            "errors": errors,
            "edge": p.context.browser.version,
        }


def run(offline):
    with isolated() as folder:
        name = ("离线" if offline else "") + "启动 Agentic Stock.cmd"
        env = os.environ.copy()
        env.pop("STOCK_OFFLINE", None)
        destination = folder / RESULT
        exe = (ROOT / ".venv" / "Scripts" / "python.exe").as_posix()
        here = Path(__file__).resolve().as_posix()
        selected = f'"{exe}" -B -X utf8 "{here}" --browser "%s"'
        env["BROWSER"] = selected
        browser = webbrowser.get(selected)
        assert browser.name == exe and browser.args == ["-B", "-X", "utf8", here, "--browser", "%s"]
        assert ";" not in selected and os.name == "nt"
        start = time.monotonic()
        proc = subprocess.Popen(
            [str(ROOT / name)],
            env=env,
            cwd=WORK,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf8",
            errors="replace",
        )
        try:
            while not destination.is_file():
                if proc.poll() is not None:
                    raise RuntimeError(proc.stdout.read())
                if time.monotonic() - start > 50:
                    raise RuntimeError("No test browser invoked")
                time.sleep(0.12)
            outcome = json.loads(destination.read_text(encoding="utf8"))
            assert outcome["ok"] and outcome["offline"] == offline, outcome
            outcome["launcher"] = name
            outcome["flags"] = []
            outcome["seconds_including_screenshot"] = round(time.monotonic() - start, 2)
            assert request(int(outcome["url"].split(":")[-1].strip("/")))["pid"] == outcome["pid"]
        finally:
            if proc.poll() is None and (folder / "service.json").exists():
                command("停止 Agentic Stock", timeout=30)
            text = proc.communicate(timeout=30)[0]
            assert proc.returncode == 0 and not (folder / "service.json").exists(), text
        assert outcome["url"] in text
        outcome["stopped"] = True
        return outcome


if __name__ == "__main__":
    if sys.argv[1:2] == ["--browser"]:
        try:
            got = receive(sys.argv[2])
        except Exception:  # noqa: BLE001 - send test failure to the parent
            got = {"ok": False, "failure": traceback.format_exc()[-1500:]}
        cache = Path(os.environ["STOCK_DATA_DIR"]).resolve()
        assert cache.is_relative_to(WORK)
        staging = cache / (RESULT + ".part")
        staging.write_text(json.dumps(got, ensure_ascii=False), encoding="utf8")
        staging.replace(cache / RESULT)
    else:
        data = {
            "checked": base.now(),
            "runs": [run(False), run(True)],
            "scope": "Windows 从含空格路径直接执行两个启动文件，均无额外参数。测试进程用 BROWSER 选择项目隔离的无头 Edge，网页仅允许回环访问。未启用个人浏览器配置。",
        }
        print(data, flush=True)
        (ROOT / "evidence/delivery/autorun.json").write_text(base.dumps(data, True), encoding="utf8")
