"""Verify local, frozen uv dependencies without modifying the application venv."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
from stock import base


def main():
    temp = ROOT / ".cache" / "tmp"
    temp.mkdir(parents=True, exist_ok=True)
    env = dict(
        os.environ,
        STOCK_OFFLINE="1",
        TMP=str(temp),
        TMPDIR=str(temp),
        TEMP=str(temp),
        UV_CACHE_DIR=str(ROOT / ".cache" / "uv"),
        UV_PYTHON_DOWNLOADS="never",
        UV_PYTHON_INSTALL_DIR=str(Path(os.environ["APPDATA"]) / "uv" / "python"),
        PYTHONUTF8="1",
        PYTHONDONTWRITEBYTECODE="1",
        UV_OFFLINE="1",
    )

    def command(*args):
        result = subprocess.run(
            args,
            check=False,
            env=env,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=160,
        )
        if result.returncode:
            raise ValueError(result.stdout[:600])
        return result.stdout.replace(str(ROOT), ".").replace(str(Path.home()), "~")

    report = {"at": base.now(), "lock": base.digest((ROOT / "uv.lock").read_bytes()), "offline": True}
    with tempfile.TemporaryDirectory(dir=temp, prefix="uv-restore-") as d:
        env["UV_PROJECT_ENVIRONMENT"] = str(Path(d) / "clean")
        report["installation"] = command(
            "uv",
            "sync",
            "--frozen",
            "--offline",
            "--inexact",
            "--link-mode",
            "copy",
            "--no-python-downloads",
        )
        env["STOCK_DATA_DIR"] = str(Path(d) / "isolated")
        report["example"] = json.loads(
            command(
                str(Path(d) / "clean" / "Scripts" / "python.exe"),
                "-X",
                "utf8",
                "-m",
                "stock",
                "chart",
                base.SAMPLE,
                "--asof",
                "2025-09-16",
                "--brief",
            )
        )
        assert report["example"]["lines"]["support"]["value"] == 1.0824
        report["launcher"] = command(str(ROOT / "离线修复环境.cmd"), "--verify")
    check = (
        Path.home() / ".codex" / "skills" / ".system" / "skill-creator" / "scripts" / "quick_validate.py"
    )
    if check.is_file():
        for skill in ("chart-review", "etf-daily", "plan-compare"):
            report[skill] = command(
                sys.executable, "-X", "utf8", str(check), str(ROOT / "skills" / skill)
            ).strip()
    report["result"] = "pass"
    (ROOT / "evidence" / "delivery" / "offline-restore.json").write_text(
        base.dumps(report, True), encoding="utf-8"
    )
    print(
        report["installation"][:180],
        report.get("etf-daily"),
        report.get("chart-review"),
        report.get("plan-compare"),
    )


if __name__ == "__main__":
    main()
