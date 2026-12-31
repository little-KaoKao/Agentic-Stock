"""Stopped-service, local-only backups. Never restore over a working directory."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import zipfile
import zlib
from contextlib import ExitStack, closing
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from . import __version__, base, server
from .etf.store import busy
from .reports import NAMES, SAFE_FILES

FORMAT = "agentic-stock-backup/1"
DBS = {
    "research.sqlite3": ("instruments", "series", "notes", "exports", "prefs"),
    "etf/shares.sqlite3": ("active", "batches", "revisions", "lease"),
    "accounts/portfolio.sqlite3": ("imports", "events"),
    "accounts/paper-history.sqlite3": ("controls", "snapshots", "postings", "intents"),
    "accounts/paper-clock.sqlite3": ("controls", "snapshots", "postings", "intents"),
}
SOURCES = ("csi", "dividends", "fund", "tencent", "valuation")
HASH = r"[a-f0-9]{64}"
DATE = r"[0-9]{8}-[0-9]{6}"
ARCHIVE = re.compile(rf"agentic-stock-{DATE}-[0-9]{{6}}-({HASH})\.zip")
SLUG = re.compile(
    r"(?:" + "|".join(re.escape(k) for k in NAMES) + r")-[0-9]{4}-[0-9]{2}-[0-9]{2}-[a-f0-9]{10}"
)
NOTICE = re.compile(rf"(?:SH|SZ)-[0-9]{{6}}-{HASH}\.json")
LIMIT = 32 * 1024**3


def _check(path, *, folder=False):
    """Reject links and Windows reparse points before using a known path."""
    if not path.is_relative_to(base.ROOT) or ".." in path.parts:
        raise ValueError("目录必须位于项目内。")
    for part in (*reversed(path.parents), path):
        if not part.is_relative_to(base.ROOT):
            continue
        try:
            info = part.lstat()
        except FileNotFoundError:
            return None
        directory = part != path or folder
        if (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or (directory and not stat.S_ISDIR(info.st_mode))
            or (not directory and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1))
        ):
            raise ValueError("备份路径含链接、特殊文件或意外的目录。请先检查目录。")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _paths():
    home = base.ROOT
    data = Path(os.environ.get("STOCK_DATA_DIR") or home / "data")
    if not data.is_absolute() or not data.is_relative_to(home) or ".." in data.parts:
        raise ValueError("备份仅适用于项目的本机数据目录。")
    if data == home / "data":
        return home, data, home / "reports"
    # Isolated test data and previously restored copies must not mix with production.
    rel = data.relative_to(home).as_posix()
    if re.fullmatch(rf"restored/{DATE}-[a-f0-9]{{10}}/data", rel):
        home = data.parent
    elif rel.startswith(".cache/"):
        home = data
    else:
        raise ValueError("请用默认工作台目录，或指定先前恢复出的 data 目录。")
    return home, data, data / "reports"


def _folder(path):
    if _check(path, folder=True) is None:
        path.mkdir(exist_ok=True)
    _check(path, folder=True)
    return path


def _sha(handle):
    return hashlib.file_digest(handle, "sha256").hexdigest()


def _allowed(name):
    if name in DBS:
        return True
    parts = name.split("/")
    if len(parts) == 2 and parts[0] == "disclosures":
        return bool(NOTICE.fullmatch(parts[1]))
    if len(parts) == 3:
        if parts[0] == "sources":
            return parts[1] in SOURCES and bool(re.fullmatch(HASH, parts[2]))
        if parts[0] == "reports":
            return bool(SLUG.fullmatch(parts[1])) and parts[2] in SAFE_FILES
    return False


def _inventory(data, reports, registered):
    files = {}
    for name in DBS:
        path = data / name
        if signature := _check(path):
            for suffix in ("-wal", "-shm", "-journal"):
                _check(path.with_name(path.name + suffix))
            files[name] = path, signature
    if "research.sqlite3" not in files:
        raise ValueError("未找到研究库，请先使用工作台。")
    for item in ("disclosures", *("sources/" + source for source in SOURCES)):
        folder = data / item
        if _check(folder, folder=True):
            for f in folder.iterdir():
                key = item + "/" + f.name
                if _allowed(key):
                    files[key] = f, _check(f)
    missing = 0
    for slug in registered:
        if not SLUG.fullmatch(slug):
            raise ValueError("报告登记路径无效，请核对研究档案。")
        for name in SAFE_FILES:
            path = reports / slug / name
            if signature := _check(path):
                files["reports/" + slug + "/" + name] = path, signature
            else:
                missing += 1
    return files, missing


def _missing_sources(db, files):
    required = set()
    for (encoded,) in db.execute("SELECT info FROM series"):
        meta = json.loads(encoded)
        if meta.get("raw_hash") and meta.get("source") in SOURCES:
            required.add("sources/" + meta["source"] + "/" + meta["raw_hash"])
    providers = {"valuation": "valuation", "distribution": "dividends", "csi-history": "csi"}
    for key, blob in db.execute("SELECT key,value FROM extra_versions"):
        provider = providers.get(key.partition(":")[0])
        if provider and (digest := base.unpack(blob).get("hash")):
            required.add("sources/" + provider + "/" + digest)
    return len(required - files.keys())


def _database(path):
    conn = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0.1, isolation_level=None)
    try:
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("BEGIN IMMEDIATE")
        return conn
    except BaseException:
        conn.close()
        raise


def _inspect(path, name):
    # Every DB here is a closed SQLite backup, never a live database or WAL.
    url = path.as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(url, uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA temp_store=MEMORY")
        if (
            db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
            or db.execute("PRAGMA foreign_key_check").fetchone()
        ):
            raise ValueError("数据库完整性或关联关系校验失败。")
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not set(DBS[name]) <= tables:
            raise ValueError("数据库缺少预期的数据表。")
        return {t: db.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0] for t in DBS[name]}


def _collect(data, reports, work, target):
    if not _check(data, folder=True):
        raise ValueError("未找到研究库，请先使用工作台。")
    _check(data / "service.lock")
    with server._guard(), ExitStack() as locks:
        if _check(data / "service.json"):
            raise ValueError("请先双击「停止 Agentic Stock.cmd」，确认工作台已退出后再备份。")
        # Reserve every writer before reading. The backup API needs a different
        # connection because a writing connection cannot back itself up.
        initial, _ = _inventory(data, reports, {})
        locked = {}
        for name in DBS:
            if name in initial:
                db = locks.enter_context(closing(_database(initial[name][0])))
                if name == "etf/shares.sqlite3" and busy(db):
                    raise ValueError("份额采集尚未结束，请稍后重试。")
                locked[name] = db
        registered = dict(locked["research.sqlite3"].execute("SELECT path,metadata FROM exports"))
        files, missing = _inventory(data, reports, registered)
        if files.keys() & DBS.keys() != locked.keys():
            raise ValueError("账本正在创建，稍后重新备份。")
        manifest = {
            "format": FORMAT,
            "version": __version__,
            "created": base.now(),
            "files": {},
            "missing_report_files": missing,
            "missing_source_files": _missing_sources(locked["research.sqlite3"], files),
        }
        with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=3) as bundle:
            for name, (source, signature) in sorted(files.items()):
                if not signature or _check(source) != signature:
                    raise ValueError("数据在备份中发生变化，请稍后重试。")
                path = source
                if name in DBS:
                    path = work / source.name
                    url = source.as_uri() + "?mode=ro"
                    with (
                        closing(sqlite3.connect(url, uri=True)) as reader,
                        closing(sqlite3.connect(path)) as dest,
                    ):
                        reader.backup(dest)
                with path.open("rb") as handle:
                    digest = _sha(handle)
                if name.startswith(("disclosures/", "sources/")) and digest not in source.name:
                    raise ValueError("来源原件与文件名摘要不符，请先核查文件。")
                if name.startswith("reports/"):
                    expected = json.loads(registered[source.parent.name]).get(source.name)
                    if expected and digest != expected:
                        raise ValueError("研究报告与档案摘要不符，请先核对原件。")
                manifest["files"][name] = digest
                bundle.write(path, name)
            bundle.writestr("manifest.json", base.dumps(manifest, True))
        if _inventory(data, reports, registered) != (files, missing):
            raise ValueError("备份期间文件发生变化，未发布此版本。")


def _read_zip(handle, output):
    """Extract exclusively into a freshly allocated private staging directory."""
    handle.seek(0)
    with zipfile.ZipFile(handle) as z:
        entries = z.infolist()
        names = {x.filename for x in entries}
        if (
            len(entries) > 200_000
            or len(entries) != len(names)
            or not {"manifest.json", "research.sqlite3"} <= names
            or z.getinfo("manifest.json").file_size > 32 * 1024**2
        ):
            raise ValueError("备份清单缺失、重复或过大。")
        total = sum(x.file_size for x in entries)
        if total > LIMIT or total > shutil.disk_usage(output).free:
            raise ValueError("解包超过 32 GiB 或项目所在磁盘空间不足。")
        for x in entries:
            if (
                x.orig_filename != x.filename
                or x.flag_bits & 1
                or stat.S_IFMT(x.external_attr >> 16) not in (0, stat.S_IFREG)
                or x.external_attr & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or x.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                or (x.filename != "manifest.json" and not _allowed(x.filename))
            ):
                raise ValueError("备份含未知文件、危险路径、链接或不兼容的压缩方式。")
        manifest = json.loads(z.read("manifest.json"))
        if (
            not isinstance(manifest, dict)
            or manifest.get("format") != FORMAT
            or not isinstance(manifest.get("files"), dict)
            or set(manifest["files"]) != names - {"manifest.json"}
        ):
            raise ValueError("备份版本或清单与实际文件不符。")
        counts = {}
        for name, digest in manifest["files"].items():
            path = output / name
            path.parent.mkdir(parents=True, exist_ok=True)
            _check(path)
            with z.open(name) as src, path.open("xb") as dest:
                shutil.copyfileobj(src, dest, length=256 * 1024)
            with path.open("rb") as restored:
                if _sha(restored) != digest:
                    raise ValueError("解包后的文件与清单摘要不符。")
            if name in DBS:
                counts[name] = _inspect(path, name)
    return {
        "files": len(manifest["files"]),
        "databases": counts,
        "unpacked_bytes": total,
        "missing_report_files": manifest.get("missing_report_files", 0),
        "missing_source_files": manifest.get("missing_source_files", 0),
        "created": manifest.get("created"),
        "version": manifest.get("version"),
    }


def _choose(folder, name):
    if name is not None and (not isinstance(name, str) or not ARCHIVE.fullmatch(name)):
        raise ValueError("仅接受 backups 目录中原样保留的备份文件名，不接受路径。")
    if not _check(folder, folder=True):
        raise ValueError("尚无本地备份。")
    if name is None:
        name = max((p.name for p in folder.iterdir() if ARCHIVE.fullmatch(p.name)), default=None)
    if not name or not _check(folder / name):
        raise ValueError("未找到指定的备份。")
    return folder / name


def run(action="create", archive=None):
    """Create, verify, or restore into a new directory. Never replace current data."""
    if action not in ("create", "verify", "restore") or (action == "create" and archive is not None):
        raise ValueError("请选择 create、verify 或 restore。新备份由系统自动命名。")
    home, data, reports = _paths()
    folder = home / "backups"
    cache = _folder(base.ROOT / ".cache")
    stamp = datetime.now(base.CST).strftime("%Y%m%d-%H%M%S-%f")
    try:
        with tempfile.TemporaryDirectory(dir=cache, prefix="backup-") as temp:
            work = Path(temp)
            path = work / "pending.zip" if action == "create" else _choose(folder, archive)
            if action == "create":
                _collect(data, reports, work, path)
            output = work / "copy" / "data"
            output.mkdir(parents=True)
            with path.open("rb") as handle:
                digest = _sha(handle)
                if action != "create" and ARCHIVE.fullmatch(path.name).group(1) != digest:
                    raise ValueError("备份文件 SHA-256 与原文件名不符，请换用完整的备份。")
                result = _read_zip(handle, output)
            if action == "create":
                filename = f"agentic-stock-{stamp}-{digest}.zip"
                ready = _folder(folder) / filename
                if _check(ready):
                    raise ValueError("目标备份已存在。")
                path = path.rename(ready)
            elif action == "restore":
                restore_home = home if home.is_relative_to(cache) else base.ROOT
                dest = _folder(restore_home / "restored") / (stamp[:15] + "-" + uuid4().hex[:10])
                if _check(dest, folder=True):
                    raise ValueError("恢复目标已存在，未覆盖任何文件。")
                output.parent.rename(dest)
                result["restored_data"] = str(dest / "data")
    except sqlite3.OperationalError as exc:
        raise ValueError("数据库正在写入或无法打开，请待所有任务结束后重试。") from exc
    except (
        sqlite3.Error,
        zlib.error,
        zipfile.BadZipFile,
        json.JSONDecodeError,
        UnicodeDecodeError,
        RecursionError,
        EOFError,
        KeyError,
        AttributeError,
    ) as exc:
        raise ValueError("数据或备份结构损坏，请核查来源。") from exc
    except OSError as exc:
        raise ValueError("本地文件读写失败，请检查剩余空间与访问权限。") from exc
    result.update(
        ok=True,
        action=action,
        archive=path.name,
        path=str(path),
        bytes=path.stat().st_size,
        sha256=digest,
        notice="仅限本人保管。未加密，可能包含个人流水、笔记、关注和模拟账本。",
    )
    if result["missing_report_files"] or result["missing_source_files"]:
        result["warning"] = "部分已登记报告或来源文件缺失，备份仅含现有数据。请核对研究档案和来源。"
    return result
