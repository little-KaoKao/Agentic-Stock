"""Recheck the separate source and calculation audits without external downloads."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "evidence" / "delivery" / "audits.json"
CHECKS = [
    "evidence/licenses/verify.py",
    "evidence/account-audit/verify.py",
    "evidence/weekday-check/verify.py",
    "evidence/fund-doc/verify.py",
    "evidence/teaching/recheck.py",
    "evidence/weekly/recheck.py",
    "evidence/etf-events/verify.py",
    "evidence/disclosures/verify.py --market SH",
    "evidence/disclosures/verify.py --market SZ",
    "evidence/valuation-proof/verify.py",
    "evidence/historical-map/verify.py",
    "evidence/historical-map/verify_sh.py",
    "evidence/historical-map/verify_drivers.py",
    "evidence/sh-extension/verify.py",
    "evidence/sh-extension/integration.py",
    "evidence/volume-sh/verify.py",
    "evidence/volume-sz/verify.py",
    "evidence/old-nav-sz/verify.py",
    "evidence/old-nav-sh/verify.py",
    "evidence/old-nav-focus/verify.py",
    "evidence/old-nav-focus/mapping/verify.py",
    "evidence/sh-aliases/verify.py",
    "evidence/nav-review/verify.py",
    "tools/nav_history_check.py",
    "tools/focus_nav_check.py",
    "tools/turnover_check.py",
    "tools/driver_check.py",
    "tools/calibration_check.py",
    "-m stock.etf.replay",
    "evidence/future-review/verify.py",
    "tools/dated_indices.py",
    "tools/coverage_check.py",
    "adapters/mcp/check.cmd",
]


def main():
    work = ROOT / ".cache" / "tmp"
    work.mkdir(exist_ok=True, parents=True)
    env = dict(
        os.environ,
        TMP=str(work),
        TEMP=str(work),
        TMPDIR=str(work),
        STOCK_OFFLINE="1",
        UV_OFFLINE="1",
        UV_CACHE_DIR=str(ROOT / ".cache" / "uv"),
        PYTHONUTF8="1",
        PYTHONDONTWRITEBYTECODE="1",
    )
    env.pop("STOCK_DATA_DIR", None)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    summary = {
        "at": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
        "checks": [],
    }
    for item in CHECKS:
        t = time.monotonic()
        args = item.split()
        cmd = (
            [str(ROOT / args[0])] if args[0].endswith(".cmd") else [sys.executable, "-X", "utf8", *args]
        )
        result = subprocess.run(
            cmd,
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=150,
            env=env,
            check=False,
            encoding="utf-8",
            errors="replace",
        )
        status = {
            "command": item,
            "code": result.returncode,
            "duration": round(time.monotonic() - t, 2),
            "output": result.stdout.strip()
            .replace(str(ROOT), ".")
            .replace(str(Path.home()), "~")[-1600:],
        }
        summary["checks"].append(status)
        print(
            item,
            "PASS" if result.returncode == 0 else "FAIL",
            status["output"][-110:] if result.returncode == 0 else status["output"][-500:],
            flush=True,
        )
    summary["ok"] = all(q["code"] == 0 for q in summary["checks"])
    OUT.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
