"""Run the real CLI and Flask handler on short-lived offline copies of both local databases."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def main():
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT))
    os.environ["STOCK_OFFLINE"] = "1"
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    os.environ["PYTHONUTF8"] = "1"
    with TemporaryDirectory(dir=HERE, prefix="isolated-") as tmp:
        dest = Path(tmp).resolve()
        os.environ.update(STOCK_DATA_DIR=str(dest), TEMP=tmp, TMP=tmp)
        for file in ("research.sqlite3", "etf/shares.sqlite3"):
            source = (ROOT / "data" / file).resolve(strict=True)
            local = dest / file
            local.parent.mkdir(parents=True, exist_ok=True)
            with (
                closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original,
                closing(sqlite3.connect(local)) as copy,
            ):
                original.backup(copy)
        from stock import api, base
        from stock.etf.events import study

        if base.data_path() != dest:
            raise RuntimeError("临时数据目录隔离失败。")
        args = {
            "code": "159770",
            "market": "SZ",
            "end": "2026-12-25",
            "days": 20,
            "horizon": 3,
            "threshold": 0.5,
            "revision": 2,
        }
        direct = study(**args)
        cmd = ["-X", "utf8", "-m", "stock", "etf", "events", args["code"]]
        for key, value in args.items():
            if key != "code":
                cmd.extend(["--" + key, str(value)])
        result = subprocess.run(
            [sys.executable, *cmd],
            cwd=ROOT,
            env=os.environ.copy(),
            capture_output=True,
            encoding="utf8",
            check=True,
            timeout=40,
        )
        cli = json.loads(result.stdout)
        client = api.build_app().test_client()
        valid = client.post("/api/events", json=args, headers={"X-Stock": "local"})
        invalid = client.post("/api/events", json={**args, "revision": 1}, headers={"X-Stock": "local"})
        bad = client.post("/api/events", json={**args, "horizon": 0}, headers={"X-Stock": "local"})
        report = {
            "generated": base.now(),
            "offline": True,
            "isolated": True,
            "args": args,
            "cli_exit": result.returncode,
            "cli_matches_function": cli == direct,
            "api_http": valid.status_code,
            "api_matches_function": valid.get_json() == direct,
            "other_quote_revision_http": invalid.status_code,
            "zero_horizon_http": bad.status_code,
            "method": "命令行使用独立 Python 进程，HTTP 路由通过 Flask 应用内测试客户端验证。工作库只读复制到临时目录。",
        }
        if not (
            cli == direct == valid.get_json()
            and valid.status_code == 200
            and invalid.status_code == bad.status_code == 400
        ):
            raise RuntimeError("CLI、路由与 Python 计算未对齐。")
    report["status"] = "pass"
    (HERE / "integration.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    print(
        "pass",
        report["cli_exit"],
        report["api_http"],
        report["other_quote_revision_http"],
        report["zero_horizon_http"],
    )


if __name__ == "__main__":
    main()
