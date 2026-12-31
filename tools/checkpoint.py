"""Local release checkpoint. Keep source separate from databases, raw inputs and user drafts."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import sqlite3
from contextlib import closing
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from check_env import ROOT, base

OUT = ROOT / "evidence" / "delivery"
ROOT_FILES = (
    "启动 Agentic Stock.cmd",
    "停止 Agentic Stock.cmd",
    "离线启动 Agentic Stock.cmd",
    "离线修复环境.cmd",
    "备份研究数据.cmd",
    "stock.cmd",
    ".gitattributes",
    ".gitignore",
    ".python-version",
    "pyproject.toml",
    "uv.lock",
    "README.md",
)
DIRECTORIES = {
    "stock": ("*.py", "*.json"),
    "tests": ("*.py",),
    "tools": ("*.py", "*.css"),
    "web": ("*.js", "*.css", "*.html", "*.svg", "*.txt", "*.json", "LICENSE-*"),
    "skills": ("*.md",),
    "docs": ("*.md",),
    "templates": ("*.csv", "*.json"),
    "adapters/mcp": ("*.cmd", "*.py", "uv.lock", "pyproject.toml"),
    "evidence/licenses": ("*.txt", "*.json", "*.py"),
}


def read(file):
    return json.loads(file.read_bytes())


def digest(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def source_files():
    files = {ROOT / f for f in ROOT_FILES}
    for directory, patterns in DIRECTORIES.items():
        root = ROOT / directory
        for mask in patterns:
            # The MCP venv is a private build artifact and must not enter a checkpoint.
            paths = root.glob(mask) if directory == "adapters/mcp" else root.rglob(mask)
            for path in paths:
                if path == ROOT / "docs" / "开发进度.md":
                    continue
                if not path.is_file() or any(p.startswith(".") for p in path.relative_to(root).parts):
                    continue
                if path.resolve() != path:
                    raise ValueError("检查点不接受链接。")
                files.add(path)
    return {p.relative_to(ROOT).as_posix(): p.read_bytes() for p in sorted(files)}


def checkpoint():
    contents = source_files()
    assert len(contents) > 100
    hashes = {name: base.digest(b) for name, b in contents.items()}
    data = io.BytesIO()
    with ZipFile(data, "w") as z:
        for name, blob in contents.items():
            item = ZipInfo(name, date_time=(2026, 12, 27, 0, 0, 0))
            item.compress_type = ZIP_DEFLATED
            z.writestr(item, blob)
    binary = data.getvalue()
    sha = base.digest(binary)
    folder = OUT / "source"
    folder.mkdir(exist_ok=True, parents=True)
    path = folder / ("agentic-stock-" + sha[:16] + ".zip")
    if not path.exists():
        with path.open("xb") as handle:
            handle.write(binary)
    assert digest(path) == sha
    with ZipFile(path) as src:
        assert src.testzip() is None
        assert list(hashes) == src.namelist() and all(
            base.digest(src.read(k)) == v for k, v in hashes.items()
        )
    result = {
        "path": path.relative_to(ROOT).as_posix(),
        "count": len(hashes),
        "bytes": len(binary),
        "sha256": sha,
        "files": hashes,
        "scope": "本机代码、启动脚本、锁文件、前端资源、说明、测试与模板。无个人研究库、原始资料、环境、缓存、研究包、测试数据或外部来源原件。仅供同一项目回退，不是可独立运行的安装包。",
    }
    (OUT / "source.json").write_text(base.dumps(result, True) + "\n", encoding="utf-8")
    print("Verified", len(hashes), "source files", path.name)
    return result


def checked_db(name):
    conn = sqlite3.connect((ROOT / "data" / name).as_uri() + "?mode=ro", uri=True)
    assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    return closing(conn)


def evidence():
    def result(key):
        return read(OUT / (key + ".json"))

    auto = result("autorun")["runs"]
    assert {v["offline"] for v in auto} == {False, True}
    assert all(v["ok"] and v["stopped"] and not v["flags"] and not v["errors"] for v in auto)
    app = result("acceptance")
    assert app["result"] == "pass" and not app["browser_errors"] and not app["external_requests"]
    live = result("live-browser")
    assert live["result"] == live["cleanup"] == "pass" and not live["historical_inputs"]
    assert result("startup")["result"]["due"] == "2026-12-25"
    assert result("offline-restore")["result"] == "pass"
    assert result("watch")["status"] == "pass"
    assert result("manual")["api_cli_equal"] and result("manual")["exported_data_replayed"]
    test = result("tests")
    assert test["ok"] and all(i["exit"] == 0 for i in test["commands"])
    audit = result("audits")
    assert audit["ok"] and all(i["code"] == 0 for i in audit["checks"])
    layout = result("layout")
    assert len(layout["results"]) == 40 and not layout["errors"]
    assert not any(i["stats"]["over"] for i in layout["results"])
    for key in (
        "samples",
        "gallery",
        "ports",
        "calibration",
        "backup",
        "coverage",
        "turnover-live",
        "release",
    ):
        assert result(key)["ok"], key
    assert (
        result("gallery")["sha256"] == result("samples")["page_sha256"] == digest(ROOT / "研究样例.html")
    )
    assert len(result("samples")["examples"]) == result("gallery")["charts"] == 11
    j = read(ROOT / "evidence/forecast-retest/observations.json")
    assert j["summary"]["total"] == j["summary"]["passed"] == 75
    assert all(digest(ROOT / name) == h for name, h in j["app_sha256"].items())
    skills = read(ROOT / "evidence/release-skills/selection.json")
    assert len(skills["checks"]) == 3 and all(
        v["matches_data_json"] and v["zip_crc_and_bytes_match"] for v in skills["checks"].values()
    )
    b1 = read(ROOT / "evidence/etf/B1.json")
    assert b1["status"] == "pass" and b1["independent"] and not b1["weekly_inputs"]
    release = result("release")
    assert not release["links"]["missing"] and all(v["ok"] for v in release["examples"])
    return {
        "test_summary": test["commands"][0]["output"].splitlines()[-1],
        "audits": len(audit["checks"]),
        "browser_flows": len(app["checks"]),
        "layouts": len(layout["results"]),
        "separate_forecast_assertions": j["summary"]["passed"],
        "skills": len(skills["checks"]),
        "local_document_links": release["links"]["local"],
        "cli_examples": len(release["examples"]),
        "gallery_charts": result("gallery")["charts"],
        "gallery_links": result("gallery")["links"],
        "evidence_files": {
            p.name: digest(p)
            for p in sorted(OUT.glob("*.json"))
            if p.name != "verified.json" and "progress" not in p.name
        },
    }


def final():
    """Check this delivery's frozen sample before first use, not future live data."""
    assert not os.getenv("STOCK_DATA_DIR")
    assert not (ROOT / "data/service.json").exists()
    assert not (ROOT / "data/accounts").exists()
    source = read(OUT / "source.json")
    assert digest(ROOT / source["path"]) == source["sha256"]
    assert {k: base.digest(v) for k, v in source_files().items()} == source["files"]
    with checked_db("research.sqlite3") as db:
        active = db.execute(
            "SELECT i.id,s.count,s.first,s.last FROM instruments i JOIN series s ON i.revision=s.id AND i.id=s.symbol ORDER BY i.id"
        ).fetchall()
        assert len(active) == 21
        assert all(x[3] == ("2025-11-07" if x[0] == base.SAMPLE else "2026-12-25") for x in active)
        assert db.execute("SELECT COUNT(*) FROM notes").fetchone() == (0,)
        assert db.execute("SELECT COUNT(*) FROM forecasts").fetchone() == (0,)
        draft = json.loads(db.execute("SELECT value FROM prefs WHERE key='draft'").fetchone()[0])
        assert draft["asof"] == "2025-09-16" and not draft["drawings"]
        reports = dict(db.execute("SELECT path,metadata FROM exports"))
        assert len(reports) == len(list((ROOT / "reports").iterdir()))
        assert set(reports) == set(read(OUT / "release.json")["bundles"]["index_html"])
        for folder, payload in reports.items():
            for key, sha in json.loads(payload).items():
                if key in {
                    "index.html",
                    "report.md",
                    "chart.svg",
                    "data.json",
                    "manifest.json",
                    "research.zip",
                }:
                    assert digest(ROOT / "reports" / folder / key) == sha
    with checked_db("etf/shares.sqlite3") as db:
        rows = db.execute(
            "SELECT market,COUNT(*),COUNT(DISTINCT day),MIN(day),MAX(day) FROM current_data GROUP BY market ORDER BY market"
        ).fetchall()
        assert rows == [
            ("SH", 19809, 21, "2026-11-27", "2026-12-25"),
            ("SZ", 16430, 21, "2026-11-27", "2026-12-25"),
        ]
        turnover = dict(db.execute("SELECT market,COUNT(*) FROM turnover GROUP BY market"))
        assert turnover == {"SH": 147, "SZ": 16424}
        assert not db.execute("SELECT * FROM lease").fetchall()
        assert not db.execute("SELECT 1 FROM batches WHERE state<>'ok' OR received<>expected").fetchall()
        n = 0
        for key, blob in db.execute("SELECT hash,payload FROM responses"):
            assert hashlib.sha256(gzip.decompress(blob)).hexdigest() == key
            n += 1
        assert n >= 500
        first, last = "2026-12-24", "2026-12-25"
        totals = dict(
            db.execute("SELECT market,COUNT(*) FROM current_data WHERE day=? GROUP BY market", (last,))
        )
        assert totals == {"SH": 952, "SZ": 786}
        changes = dict(
            db.execute(
                """SELECT b.code,b.shares-a.shares FROM current_data a
            JOIN current_data b ON a.code=b.code AND a.market=b.market
            WHERE a.day=? AND b.day=?""",
                (first, last),
            )
        )
        assert len(changes) == 1737 and changes["159770"] == 36000000 and changes["510300"] == 343800000
        assert sum(changes.values()) == 12661898900
    backup = read(OUT / "backup.json")
    assert (
        backup["stopped"] and not backup["missing_report_files"] and not backup["missing_source_files"]
    )
    assert digest(ROOT / "backups" / backup["archive"]) == backup["sha256"]
    assert backup["identical"]["zip_files_via_http"] == len(reports)
    # The verified restore is disposable. Recheck the retained archive after cleanup.
    with ZipFile(ROOT / "backups" / backup["archive"]) as archived:
        for name in reports:
            expected = digest(ROOT / "reports" / name / "research.zip")
            assert base.digest(archived.read(f"reports/{name}/research.zip")) == expected
            restored = ROOT / backup["restored"]
            if restored.is_dir():
                assert digest(restored / "reports" / name / "research.zip") == expected
    out = {
        "checked": base.now(),
        "ok": True,
        "source_sha256": source["sha256"],
        "source_files": source["count"],
        "backup_sha256": backup["sha256"],
        "reports": len(reports),
        "latest": totals,
        "etf_history": rows,
        "etf_raw_payloads_verified": n,
        "turnover": turnover,
        "both_db_integrity": "ok",
        "personal_notes": 0,
        "automatic_service_running": False,
        "comparable": len(changes),
        "change_shares": sum(changes.values()),
        "series": active,
        "verification": evidence(),
    }
    (OUT / "verified.json").write_text(base.dumps(out, True) + "\n", encoding="utf-8")
    print("PASS", base.now(), len(reports), "reports", n, "stored responses")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    final() if args.verify else checkpoint()
