"""Use only generated records in disposable directories below the project cache."""

from __future__ import annotations

import json
import os
import socket
import sqlite3
import stat
import tempfile
from datetime import date, timedelta
from pathlib import Path
from zipfile import ZipFile, ZipInfo

import pytest

from stock import backup, base, calibration, paper, portfolio, quotes, reports, research
from stock.etf import store


@pytest.fixture
def isolated(monkeypatch):
    cache = base.ROOT / ".cache" / "backup-tests"
    cache.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=cache, prefix="演练 空间 ") as folder:
        monkeypatch.setenv("STOCK_DATA_DIR", folder)
        monkeypatch.setenv("STOCK_OFFLINE", "1")

        def blocked(*args, **kwargs):
            pytest.fail("Local backup attempted a network operation")

        monkeypatch.setattr(socket, "create_connection", blocked)
        monkeypatch.setattr(socket, "getaddrinfo", blocked)
        base.initialize()
        yield Path(folder)


@pytest.mark.parametrize("kind", sorted(reports.NAMES))
def test_backup_includes_all_report_types_but_only_known_files(kind):
    slug = kind + "-2026-12-25-14d6fd79e0"
    for f in reports.SAFE_FILES:
        assert backup._allowed("reports/" + slug + "/" + f)
    for invalid in (
        slug + "/private.txt",
        slug + "/../data.json",
        "../" + slug + "/data.json",
        "x" + slug + "/index.html",
    ):
        assert not backup._allowed("reports/" + invalid)


def seed(data):
    start = date(2025, 5, 6)
    dates = [start + timedelta(days=i) for i in range(80)]
    bars = [quotes.row(d.isoformat(), 1.02, 1.024, 1.05, 1, 100) for d in dates if d.weekday() < 5]
    meta = quotes.metadata("SZ", "ETF", "159999", "虚拟备份演练", "csv", "raw")
    code = quotes.save(meta, bars)["symbol"]
    sketch = {
        "type": "line",
        "created_asof": bars[-1]["date"],
        "points": [{"date": b["date"], "price": 1.0} for b in [bars[-8], bars[-4]]],
    }
    req = {"symbol": code, "asof": bars[-1]["date"], "drawings": [sketch]}
    journal = research.decide(req, "模拟判断", "示例理由", "低于前低时复查", "2025-08-31", 70)
    snap = research.note(journal["id"])
    report = reports.saved(journal["id"])
    base.set_pref("watch", [code])
    with store.connection() as db:
        store.set_value(db, "exercise", {"paused": True})
    text = "流水号,日期,类型,标的,名称,份额,金额,费用,净值\nR1,2024-01-02,入金,,,,100,,\n"
    portfolio.commit(text, portfolio.preview(text)["digest"])
    for book in ("clock", "history"):
        paper.stop(code, book=book)
    raw = quotes.archive(b"public-source-example", "csi")
    notice = b'{"type":"fixture"}'
    (data / "disclosures").mkdir()
    (data / "disclosures" / f"SZ-159999-{base.digest(notice)}.json").write_bytes(notice)
    return code, snap, report, raw


def test_backup_roundtrip_and_duplicate_restore(isolated, monkeypatch):
    code, snap, report, raw = seed(isolated)
    report_zip = reports.find(report["id"], "research.zip").read_bytes()
    holdings = portfolio.status()
    paper_states = {b: paper.status(code, book=b) for b in ("clock", "history")}
    for f in (
        isolated / ".env",
        isolated / "cache.tmp",
        isolated / "unrelated.sqlite3",
        isolated / "disclosures" / "ignored.tmp",
        isolated / "sources" / "csi" / "other",
        Path(report["path"]) / "unrelated.csv",
    ):
        f.write_bytes(b"not for export")
    # Keep a real WAL open to ensure SQLite's backup API includes committed pages.
    with base.db() as writer:
        writer.execute("INSERT INTO prefs VALUES (?,?)", ("latest", base.dumps("写入后取快照")))
        writer.commit()
        assert (isolated / "research.sqlite3-wal").stat().st_size > 0
        first = backup.run()
    assert first["ok"] and first["missing_report_files"] == 0
    assert first["files"] == 13 and set(first["databases"]) == set(backup.DBS)
    assert first["databases"]["research.sqlite3"]["notes"] == 1
    assert first["databases"]["accounts/portfolio.sqlite3"]["events"] == 1
    assert backup.run("verify")["sha256"] == first["sha256"]
    with ZipFile(first["path"]) as data:
        assert all(n == "manifest.json" or backup._allowed(n) for n in data.namelist())
        assert not any(
            n.endswith(("lock", "-wal", "-shm", "tmp", ".csv", ".env", "unrelated.sqlite3"))
            for n in data.namelist()
        )
        assert "sources/csi/" + raw in data.namelist()
    base.set_pref("latest", "原库后续写入")
    second = backup.run()
    assert second["archive"] != first["archive"] and backup.run("verify")["archive"] == second["archive"]
    copy = Path(backup.run("restore", first["archive"])["restored_data"])
    other = Path(backup.run("restore", first["archive"])["restored_data"])
    assert copy != other and (copy / "research.sqlite3").is_file()
    assert base.preference("latest") == "原库后续写入"
    monkeypatch.setenv("STOCK_DATA_DIR", str(copy))
    assert base.preference("latest") == "写入后取快照" and base.preference("watch") == [code]
    assert research.note(snap["id"]) == snap
    assert snap["up_probability"] == 70
    assert calibration.summarize()["registered"] == 1
    assert reports.find(report["id"], "research.zip").read_bytes() == report_zip
    assert reports.find(report["id"], "chart.svg").read_text(encoding="utf8") == snap["figure"]
    assert portfolio.status() == holdings
    assert {b: paper.status(code, book=b) for b in ("clock", "history")} == paper_states
    with store.connection() as db:
        assert store.setting(db, "exercise") == {"paused": True}


def test_default_layout_and_rebackup_of_restored_copy(isolated, monkeypatch):
    project = isolated / "模拟项目"
    project.mkdir()
    monkeypatch.setattr(base, "ROOT", project)
    monkeypatch.delenv("STOCK_DATA_DIR")
    base.initialize()
    slug = "chart-2025-07-18-abc001cfed"
    report = project / "reports" / slug
    report.mkdir(parents=True)
    (report / "index.html").write_bytes(b"saved")
    with base.db(True) as db:
        db.execute(
            "INSERT INTO exports VALUES (?,?,?,?,?,?)", ("id", "chart", base.now(), "test", slug, "{}")
        )
    package = backup.run()
    assert Path(package["path"]).parent == project / "backups"
    restored = Path(backup.run("restore")["restored_data"])
    assert restored.parent.parent == project / "restored"
    assert (restored / "reports" / slug / "index.html").read_bytes() == b"saved"
    monkeypatch.setenv("STOCK_DATA_DIR", str(restored))
    package2 = backup.run()
    assert Path(package2["path"]).parent == restored.parent / "backups"
    third = Path(backup.run("restore")["restored_data"])
    assert third.parent.parent == project / "restored" and third != restored


def test_no_publication_during_write_or_task(isolated):
    with base.db(write=True), pytest.raises(ValueError, match="写入"):
        backup.run()
    with store.connection() as db, store.locked(db), pytest.raises(ValueError, match="尚未结束"):
        backup.run()
    (isolated / "service.json").write_text("{}", encoding="utf8")
    with pytest.raises(ValueError, match="停止"):
        backup.run()
    assert not (isolated / "backups").exists()


def test_new_file_during_backup_does_not_publish(isolated, monkeypatch):
    initial = backup._sha

    def change(handle):
        quotes.archive(b"concurrent", "fund")
        return initial(handle)

    monkeypatch.setattr(backup, "_sha", change)
    with pytest.raises(ValueError, match="变化"):
        backup.run()
    assert not (isolated / "backups").exists()


def test_source_filename_digest_and_hardlink(isolated):
    name = quotes.archive(b"fixture", "fund")
    file = isolated / "sources" / "fund" / name
    file.write_bytes(b"changed")
    with pytest.raises(ValueError, match="原件"):
        backup.run()
    os.link(file, isolated / "linked-fixture")
    with pytest.raises(ValueError, match="链接"):
        backup.run()


def test_missing_report_warns_instead_of_claiming_completeness(isolated):
    with base.db(True) as db:
        db.execute(
            "INSERT INTO exports VALUES (?,?,?,?,?,?)",
            ("id", "chart", base.now(), "test", "chart-2025-02-11-abbada1160", "{}"),
        )
    result = backup.run()
    assert result["missing_report_files"] == 6 and "warning" in result
    assert backup.run("verify")["missing_report_files"] == 6


def test_missing_source_warns_and_deduplicates_references(isolated):
    digest = base.digest(b"missing")
    base.save_extra("valuation:000300", {"hash": digest})
    base.save_extra("valuation:000300", {"hash": digest, "new": True})
    result = backup.run()
    assert result["missing_source_files"] == 1 and "warning" in result
    assert backup.run("verify")["missing_source_files"] == 1


def test_corruption_or_out_of_scope_name_stops_recovery(isolated):
    out = backup.run()
    for name in [
        "../" + "not-a-backup",
        out["path"],
        "a.zip",
        "",
        r"..\bad.zip",
        out["archive"] + ":alt",
    ]:
        with pytest.raises(ValueError, match="不接受路径"):
            backup.run("restore", name)
    with Path(out["path"]).open("ab") as file:
        file.write(b"tampered")
    with pytest.raises(ValueError, match="SHA-256"):
        backup.run("restore")
    assert not (isolated / "restored").exists()


def test_cannot_write_outside_workbench_or_to_original_materials(isolated, monkeypatch):
    for invalid in (base.ROOT / "个人文件背景", base.ROOT / "docs", isolated / ".." / "escape"):
        monkeypatch.setenv("STOCK_DATA_DIR", str(invalid))
        with pytest.raises(ValueError, match="目录"):
            backup.run("restore")


@pytest.mark.parametrize(
    "bad",
    [
        "../escape",
        "/root",
        "C:/top",
        "reports/../data",
        "reports/secret",
        "research.sqlite3:alt",
        r"x\..\bad",
        "service.json",
    ],
)
def test_invalid_paths_in_archive_cannot_be_restored(isolated, bad):
    archive = isolated / "invalid.zip"
    with ZipFile(archive, "x") as bundle:
        for name in ("manifest.json", "research.sqlite3", bad):
            bundle.writestr(name, b"{}")
    with archive.open("rb") as f, pytest.raises(ValueError, match="危险路径"):
        backup._read_zip(f, isolated)
    assert not (isolated / "escape").exists()


def test_archive_symlink_and_changed_file(isolated):
    work = isolated / "copy"
    work.mkdir()
    archive = isolated / "bad.zip"
    with ZipFile(archive, "x") as bundle:
        link = ZipInfo("research.sqlite3")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        bundle.writestr(link, b"not-a-real-target")
        bundle.writestr("manifest.json", b"{}")
    with archive.open("rb") as f, pytest.raises(ValueError, match="链接"):
        backup._read_zip(f, work)
    archive = isolated / "mismatch.zip"
    with ZipFile(archive, "x") as bundle:
        bundle.writestr("research.sqlite3", b"test")
        bundle.writestr(
            "manifest.json",
            json.dumps({"format": backup.FORMAT, "files": {"research.sqlite3": "changed"}}),
        )
    with archive.open("rb") as f, pytest.raises(ValueError, match="清单摘要"):
        backup._read_zip(f, work)


def test_reject_wrong_database_schema(isolated):
    extra = isolated / "accounts"
    extra.mkdir()
    with sqlite3.connect(extra / "portfolio.sqlite3") as db:
        db.execute("CREATE TABLE wrong(name TEXT)")
    db.close()
    with pytest.raises(ValueError, match="缺少预期"):
        backup.run()
    assert not (isolated / "backups").exists()
