"""Verify reading annotations, hiding them on rewind, and replaying a portable research package."""

from __future__ import annotations

import os

from check_env import ROOT, base, cli
from sample_reports import args_for, brief_summary, read, request, verify_files

from stock import api

OUT = ROOT / "evidence/delivery/manual.json"
SOURCE = "templates/annotations-159770.json"
PIN = "2025-09-16"
REVEAL = "2025-09-19"


def main():
    os.environ["STOCK_OFFLINE"] = "1"
    assert not os.getenv("STOCK_DATA_DIR")
    client = api.build_app().test_client()
    annotations = read(ROOT / SOURCE)
    summary = {}
    for asof in ("2025-09-15", PIN, "2025-09-17", "2025-09-18", REVEAL):
        params = {"symbol": base.SAMPLE, "asof": asof, "side": "support", "window": 65}
        if asof >= PIN:
            params["freeze"] = PIN
        args, query = args_for("chart", params)
        query["drawings"] = annotations["drawings"]
        value = request(client, "chart", query)
        cmd = [*args, "--annotations", SOURCE, "--brief"]
        brief = cli(*cmd)
        assert brief == brief_summary("chart", value)
        checks = value.get("manual_checks", [])
        if asof < PIN:
            assert not checks and not value["drawings"] and PIN not in base.dumps(brief)
            summary[asof] = {"visible": 0}
            continue
        line, zone = checks
        assert [a["confirmed"][0]["confirmed"] for a in line["anchors"]] == ["2025-09-08", "2025-09-15"]
        assert line["slope"] == 0.0128 and line["intervals"] == 5
        assert (
            zone["tests"]["support"]["value"] == 0.908 and zone["tests"]["resistance"]["value"] == 0.910
        )
        support = line["tests"]["support"]
        assert support["at_creation"] == 1.0824 and support["first_probe"]["date"] == PIN
        if asof < REVEAL:
            assert not support["invalid"] and REVEAL not in base.dumps(brief)
        else:
            violation = support["invalid"]
            assert (violation["date"], violation["close"], violation["value"]) == (REVEAL, 1.106, 1.1208)
        summary[asof] = {
            "visible": len(checks),
            "support": support["value"],
            "first_close_below": support["invalid"],
        }
    folder = ROOT / read(OUT)["dir"] if OUT.is_file() else None
    if (
        not folder
        or not (folder / "data.json").is_file()
        or read(folder / "data.json")["result"] != value
    ):
        from pathlib import Path

        exported = cli(*cmd, "--export")
        assert exported["result"] == brief
        folder = Path(exported["report"]["path"])
    assert folder.resolve().parent == ROOT / "reports"
    manifest = verify_files(folder, value)
    path = folder.relative_to(ROOT).as_posix()
    data = read(folder / "data.json")
    assert "--annotations " + path + "/data.json" in data["reproduce"]
    replayed = cli(*args, "--annotations", path + "/data.json", "--brief")
    assert replayed == brief
    assert "1.1208" in (folder / "report.md").read_text(encoding="utf8")
    proof = {
        "verified": base.now(),
        "api_cli_equal": True,
        "exported_data_replayed": True,
        "dir": path,
        "sha256": manifest["sha256"],
        "command": ".\\stock.cmd " + " ".join(cmd) + " --export",
        "reproduce": data["reproduce"],
        "visibility": summary,
        "version": line["version"],
        "note": "固定教学行情与手绘模板复算。作画日期仅作可见边界，不能证明当时已作出真实判断。",
    }
    OUT.write_text(base.dumps(proof, True), encoding="utf8")
    print("PASS", path, summary[REVEAL])


if __name__ == "__main__":
    main()
