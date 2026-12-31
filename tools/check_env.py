"""Create a private, disposable test workspace using only public series and the bundled lesson."""

from __future__ import annotations

import http.client
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
WORK = ROOT / ".cache" / "acceptance"
WORK.mkdir(parents=True, exist_ok=True)
os.environ.update(
    TMP=str(WORK),
    TEMP=str(WORK),
    TMPDIR=str(WORK),
    PYTHONUTF8="1",
    PYTHONDONTWRITEBYTECODE="1",
    UV_CACHE_DIR=str(ROOT / ".cache" / "uv"),
    PLAYWRIGHT_BROWSERS_PATH=str(WORK),
    PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD="1",
)
from stock import base


def replica(target: Path, shares=True):
    if not target.is_relative_to(WORK) or (target / "research.sqlite3").exists():
        raise ValueError("Test target must be new and inside project cache.")
    base.initialize()
    with base.db(True) as conn:
        source = ROOT / "data" / "research.sqlite3"
        conn.execute("ATTACH DATABASE ? AS maincopy", (str(source),))
        conn.execute(
            "INSERT INTO instruments SELECT * FROM maincopy.instruments WHERE id NOT LIKE 'CSV.%'"
        )
        conn.execute("INSERT INTO series SELECT * FROM maincopy.series WHERE symbol NOT LIKE 'CSV.%'")
        for table in ("extras", "extra_versions"):
            conn.execute(f"INSERT INTO {table} SELECT * FROM maincopy.{table}")
        conn.execute(
            "INSERT INTO sync_log SELECT * FROM maincopy.sync_log WHERE symbol IN (SELECT id FROM instruments)"
        )
    if shares:
        share = "etf/shares.sqlite3"
        (target / "etf").mkdir()
        src = sqlite3.connect((ROOT / "data" / share).as_uri() + "?mode=ro", uri=True)
        dst = sqlite3.connect(target / share)
        try:
            src.backup(dst)
        finally:
            src.close()
            dst.close()


@contextmanager
def isolated(shares=True):
    previous = os.environ.get("STOCK_DATA_DIR")
    with tempfile.TemporaryDirectory(dir=WORK, prefix="含空格 cold ") as folder:
        d = Path(folder).resolve()
        os.environ["STOCK_DATA_DIR"] = str(d)
        try:
            replica(d, shares)
            yield d
        finally:
            if previous is not None:
                os.environ["STOCK_DATA_DIR"] = previous
            else:
                os.environ.pop("STOCK_DATA_DIR", None)


def command(name, *args, timeout=100):
    assert os.name == "nt"
    assert name in ("stock", "启动 Agentic Stock", "停止 Agentic Stock", "离线启动 Agentic Stock")
    return subprocess.run(
        [str(ROOT / (name + ".cmd")), *map(str, args)],
        cwd=WORK,
        env=os.environ.copy(),
        check=True,
        timeout=timeout,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf8",
        errors="replace",
    ).stdout.strip()


def cli(*args, timeout=100):
    return json.loads(command("stock", *args, timeout=timeout))


def request(port, op=None, params=None, timeout=12):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        if op:
            c.request(
                "POST",
                "/api/" + op,
                base.dumps(params or {}).encode(),
                {"X-Stock": "local", "Content-Type": "application/json"},
            )
        else:
            c.request("GET", "/health")
        r = c.getresponse()
        data = json.loads(r.read())
        if r.status != 200:
            raise ValueError(data)
        return data
    finally:
        c.close()


@contextmanager
def started(directory, *, offline=False, conflict=False, check=False):
    block = None
    port = 18771
    if conflict:
        block = socket.socket()
        block.bind(("127.0.0.1", 0))
        block.listen()
        port = block.getsockname()[1]
    name = "离线启动 Agentic Stock" if offline else "启动 Agentic Stock"
    options = ["--no-open", "--port", str(port)]
    if not check:
        options.append("--no-check")
    env = os.environ.copy()
    if not offline:
        env.pop("STOCK_OFFLINE", None)
    else:
        env["STOCK_OFFLINE"] = "1"
    proc = subprocess.Popen(
        [str(ROOT / (name + ".cmd")), *options],
        cwd=WORK,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf8",
        errors="replace",
    )
    info = None
    try:
        for _ in range(140):
            if proc.poll() is not None:
                raise RuntimeError(proc.stdout.read())
            try:
                info = json.loads((directory / "service.json").read_text())
                health = request(info["port"])
                if health["app"] == "agentic-stock" and info["pid"] == health["pid"]:
                    break
            except (OSError, ValueError, KeyError, http.client.HTTPException):
                pass
            time.sleep(0.12)
        else:
            raise ValueError("Cold start timed out")
        assert not conflict or info["port"] != port
        assert health["offline"] == offline
        assert info["url"] == f"http://127.0.0.1:{info['port']}/"
        assert health["home"] == base.digest(str(directory))[:16]
        info.update(offline=offline, conflict=conflict, launcher=name, requested_port=port)
        yield info
    finally:
        if block:
            block.close()
        if proc.poll() is None:
            out = command("停止 Agentic Stock", timeout=23)
            print(out, flush=True)
        try:
            text = proc.communicate(timeout=12)[0]
            if proc.returncode:
                raise RuntimeError(text)
        finally:
            assert not (directory / "service.json").exists()
