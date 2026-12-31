"""After stopping the workbench, exercise a real backup and start a fresh restored copy."""

import hashlib
import http.client
import json
import os
from pathlib import Path

from check_env import ROOT, base, cli, request, started

from stock import api

OUT = ROOT / "evidence" / "delivery" / "backup.json"


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def run():
    if os.getenv("STOCK_DATA_DIR") or (ROOT / "data/service.json").exists():
        raise ValueError("请先停止工作台，使用默认数据目录。")
    os.environ["STOCK_OFFLINE"] = "1"
    before = api.overview()
    forecasts = cli("calibration")
    dates = before["shares"]["dates"]
    assert len(before["symbols"]) >= 21 and len(dates) >= 21
    day = before["shares"]["latest"]
    params = {"symbol": base.SAMPLE, "asof": "2025-09-16", "freeze": "2025-09-16"}
    chart = api.compute("chart", params)
    daily = api.compute("etf", {"end": day})
    turnover = [
        cli("etf", "turnover", code, "--end", "2026-12-25") for code in ("510300", "159770", "588060")
    ]
    details = {
        k: api.compute("detail", {"code": k, "end": "2026-12-25"})
        for k in ("510300", "159770", "510880", "588060")
    }
    assert details["588060"]["history"][-1]["turnover"]["volume"] == 11409736300
    assert details["510880"]["history"][-2]["nav_identity"]
    assert details["159770"]["history"][-2]["official_nav"]
    assert details["510300"]["history"][-2]["focus_nav"]
    assert all(t["turnover"] for t in turnover)
    assert daily["ok"] and chart["actual"] == "2025-09-16"
    files_before = {
        x["path"]: sha(ROOT / "reports" / x["path"] / "research.zip") for x in before["reports"]
    }
    created = cli("backup", "create", timeout=300)
    print("Created", created["archive"], created["databases"], flush=True)
    verified = cli("backup", "verify", created["archive"], timeout=300)
    assert sha(Path(created["path"])) == created["sha256"] == verified["sha256"]
    assert not created["missing_source_files"] and not created["missing_report_files"], created
    copy = cli("backup", "restore", created["archive"], timeout=300)
    directory = Path(copy["restored_data"]).resolve(strict=True)
    assert directory.parent.parent == ROOT / "restored" and directory.name == "data"
    assert all(
        all(
            x[k] == created[k]
            for k in (
                "ok",
                "files",
                "sha256",
                "bytes",
                "created",
                "databases",
                "missing_report_files",
                "missing_source_files",
            )
        )
        for x in (verified, copy)
    )
    assert copy["databases"]["research.sqlite3"]["exports"] == len(files_before)
    os.environ["STOCK_DATA_DIR"] = str(directory)
    try:
        with started(directory, offline=True, conflict=True) as instance:
            port = instance["port"]
            home = request(port, "home")
            assert home["offline"]
            assert request(port, "calibration") == forecasts
            for key in ("reports", "symbols", "watch", "draft", "recent", "notes"):
                assert home[key] == before[key], key
            assert home["shares"]["dates"] == dates
            result = request(port, "chart", params)
            assert result == chart
            assert request(port, "etf", {"end": day}) == daily
            for t in turnover:
                restored = request(port, "detail", {"code": t["code"], "end": t["day"]})["history"][-1]
                assert restored["turnover"] == t["turnover"] and restored["asset_bridge"]
            for code, original in details.items():
                assert request(port, "detail", {"code": code, "end": "2026-12-25"}) == original
            for report in home["reports"]:
                expected = files_before[report["path"]]
                assert sha(directory / "reports" / report["path"] / "research.zip") == expected
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=12)
                try:
                    conn.request("GET", report["zip"])
                    resp = conn.getresponse()
                    assert resp.status == 200 and hashlib.sha256(resp.read()).hexdigest() == expected
                finally:
                    conn.close()
    finally:
        os.environ.pop("STOCK_DATA_DIR", None)
    assert not (directory / "service.json").exists() and not (ROOT / "data/service.json").exists()
    assert api.overview()["reports"] == before["reports"]
    info = {
        "checked": base.now(),
        "ok": True,
        "command": [
            "stock.cmd backup create",
            "stock.cmd backup verify <archive>",
            "stock.cmd backup restore <archive>",
            "离线启动 Agentic Stock.cmd --no-open --no-check",
            "停止 Agentic Stock.cmd",
        ],
        **{k: v for k, v in created.items() if k not in ("path", "action")},
        "restored": directory.relative_to(ROOT).as_posix(),
        "offline": True,
        "stopped": True,
        "identical": {
            "symbols": len(home["symbols"]),
            "etf_dates": len(dates),
            "latest": day,
            "etf_report": base.digest(daily),
            "chart": base.digest(chart),
            "chart_bars": len(chart["bars"]),
            "notes": len(home["notes"]),
            "forecasts": forecasts["registered"],
            "watch_and_drafts": True,
            "turnover_and_scale": len(turnover),
            "history_and_nav": {k: v["coverage"] for k, v in details.items()},
            "zip_files_via_http": len(files_before),
        },
    }
    OUT.write_text(base.dumps(info, True) + "\n", encoding="utf8")
    print("PASS", json.dumps(info["identical"], ensure_ascii=False))


if __name__ == "__main__":
    run()
