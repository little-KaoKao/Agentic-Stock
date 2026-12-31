"""Reproducible offline regression and static checks, with outputs inside the project."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".cache"
OUT = ROOT / "evidence" / "delivery"
TMP = CACHE / "tmp"


def main():
    for p in (TMP, OUT):
        p.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env.update(
        TEMP=str(TMP),
        TMP=str(TMP),
        TMPDIR=str(TMP),
        UV_CACHE_DIR=str(CACHE / "uv"),
        RUFF_CACHE_DIR=str(CACHE / "ruff"),
        STOCK_OFFLINE="1",
        PYTHONUTF8="1",
        PYTHONDONTWRITEBYTECODE="1",
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
    )
    env.pop("STOCK_DATA_DIR", None)
    py = sys.executable
    ruff = Path(py).with_name("ruff.exe" if os.name == "nt" else "ruff")
    at = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")
    result = {"at": at, "python": sys.version.split()[0], "commands": []}
    for args in [
        [py, "-m", "pytest", "-q", "--durations=8", "--junitxml=evidence/delivery/tests.xml"],
        [str(ruff), "--version"],
        [str(ruff), "check", "--config", "pyproject.toml", "stock", "tools", "tests"],
        [str(ruff), "format", "--config", "pyproject.toml", "--check", "stock", "tools", "tests"],
    ]:
        t = time.monotonic()
        proc = subprocess.run(
            args,
            check=False,
            capture_output=True,
            cwd=ROOT,
            env=env,
            encoding="utf8",
            errors="replace",
            timeout=300,
        )
        rec = {
            "command": " ".join([Path(args[0]).name, *args[1:]]),
            "seconds": round(time.monotonic() - t, 3),
            "exit": proc.returncode,
            "output": (proc.stdout + proc.stderr).strip().replace(str(ROOT), "./"),
        }
        result["commands"].append(rec)
        print(rec["command"], rec["output"][-2000:], sep="\n", flush=True)
    result["ok"] = all(r["exit"] == 0 for r in result["commands"])
    (OUT / "tests.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
