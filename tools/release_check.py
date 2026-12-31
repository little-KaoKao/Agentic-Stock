"""Check local handoff links, all registered report bundles and documented offline CLI examples."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile

from check_env import ROOT, base, cli, isolated

from stock import reports

OUT = ROOT / "evidence" / "delivery" / "release.json"
GUIDES = [
    "README.md",
    "docs/跨Agent使用.md",
    "docs/定投日对照.md",
    "docs/成交与净值.md",
    "docs/technical.md",
    "docs/判断统计.md",
]
if (ROOT / "验收.md").is_file():
    GUIDES.append("验收.md")
LINK = re.compile(r"\]\((?:<([^>\n]+)>|([^\n)]+))\)")


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def links():
    missing = []
    internal = external = 0
    files = set(ROOT.glob("*.md"))
    for folder in ("docs", "skills", "adapters/mcp", "evidence"):
        files.update(
            p
            for p in (ROOT / folder).rglob("*.md")
            if not {".venv", ".cache", "site-packages"}.intersection(p.parts)
        )
    for f in sorted(files):
        for i, line in enumerate(f.read_text(encoding="utf-8-sig").splitlines(), 1):
            for match in LINK.finditer(line):
                ref = (match.group(1) or match.group(2)).strip()
                if ref.startswith(("https://", "http://", "mailto:")):
                    external += 1
                    continue
                path = unquote(urlsplit(ref).path)
                if not path:
                    continue
                p = (f.parent / path).resolve()
                internal += 1
                if not p.is_relative_to(ROOT) or not p.exists():
                    missing.append([f.relative_to(ROOT).as_posix(), i, ref])
    return {"files": len(files), "local": internal, "external_not_opened": external, "missing": missing}


def verify(path):
    manifest = read(path / "manifest.json")
    assert manifest["format"] == "agentic-stock/1"
    assert set(manifest["sha256"]) == {"chart.svg", "index.html", "report.md", "data.json"}
    with ZipFile(path / "research.zip") as archive:
        assert len(archive.namelist()) == 5 and set(archive.namelist()) == set(reports.SAFE_FILES) - {
            "research.zip"
        }
        for name in archive.namelist():
            data = archive.read(name)
            assert data == (path / name).read_bytes()
            if name != "manifest.json":
                assert manifest["sha256"][name] == base.digest(data)
        figure = archive.read("chart.svg")
        assert ET.fromstring(figure).tag.endswith("svg")
        document = archive.read("index.html")
        assert figure in document and b"<script" not in document.lower()
        payload = json.loads(archive.read("data.json"))
        assert payload["result"]["version"]
        assert not any(
            k in payload for k in ("accounts", "ledger", "opinion", "password", "token", "secret")
        )
    return manifest["sha256"]


def bundles():
    gallery = read(OUT.parent / "samples.json")
    assert gallery["ok"] and gallery["page_sha256"] == base.digest((ROOT / "研究样例.html").read_bytes())
    current = {e["dir"].split("/")[-1]: e for e in gallery["examples"].values()}
    checked = {}
    with base.db() as db:
        for name, meta in db.execute("SELECT path,metadata FROM exports ORDER BY path"):
            p = (ROOT / "reports" / name).resolve()
            assert p.parent == ROOT / "reports"
            checks = verify(p)
            assert json.loads(meta) == checks
            if name in current:
                assert current[name]["sha256"] == checks
            checked[name] = checks["index.html"]
    assert current.keys() <= checked.keys()
    return {"total": len(checked), "featured": len(current), "index_html": checked}


def offline_examples():
    commands = {}
    for guide in GUIDES:
        for line in (ROOT / guide).read_text(encoding="utf8").splitlines():
            if not line.startswith(".\\stock.cmd "):
                continue
            args = shlex.split(line.partition(" ")[-1])
            if args[:2] == ["etf", "refresh"]:
                assert args == ["etf", "refresh", "--start", "2026-12-24", "--end", "2026-12-25"]
                continue
            assert args[0] in (
                "desk",
                "calibration",
                "chart",
                "weekdays",
                "strategy",
                "portfolio",
                "paper",
                "etf",
                "symbols",
                "lessons",
                "fundamentals",
                "dividend",
                "feeder",
                "status",
                "refresh-watch",
            )
            if args[0] == "paper":
                assert args[1] == "status"
            if args[0] == "portfolio":
                assert args[1:] == ["--sample"]
            if args[0] == "refresh-watch":
                assert args[1:] == ["--plan"]
            if args[0] == "etf":
                assert args[1] in (
                    "daily",
                    "trend",
                    "search",
                    "detail",
                    "notices",
                    "status",
                    "turnover",
                    "sh-nav",
                    "sz-nav",
                )
                assert "--refresh" not in args
            commands.setdefault(tuple(args), {"command": line, "guides": []})["guides"].append(guide)
    with isolated() as folder:
        for args, item in commands.items():
            result = cli(*args, timeout=80)
            assert result, item
            if "--export" in args:
                path = Path(result["report"]["path"]).resolve()
                assert path.parent == folder / "reports"
                verify(path)
                result = result["result"]
                item["zip_checked"] = True
            if isinstance(result, dict):
                assert (
                    not result.get("error") and result.get("ok", True) and result.get("valid", True)
                ), item
                if args[:2] == ("etf", "notices"):
                    assert (
                        result.get("notices")
                        or result.get("items")
                        or result.get("announcements")
                        or result.get("titles")
                    ), list(result)
                if args[0] == "calibration":
                    assert result["registered"] == result["reviewed"] == 0
                if args[0] == "weekdays":
                    assert len(result["accounts"]) == 5
                if args[:2] == ("etf", "daily"):
                    assert result["total"]["count"] == 1737
            item["ok"] = True
            print("PASS", item["command"], flush=True)
    return list(commands.values())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--links-only", action="store_true")
    opts = parser.parse_args()
    if os.getenv("STOCK_DATA_DIR"):
        raise RuntimeError("从默认项目目录运行，示例在隔离库执行。")
    os.environ["STOCK_OFFLINE"] = "1"
    checked = links()
    print(checked, flush=True)
    if opts.links_only:
        return
    result = {
        "checked": base.now(),
        "offline": True,
        "links": checked,
        "bundles": bundles(),
        "examples": offline_examples(),
        "live_refresh": "见 live-browser.json，此核验不发起外部请求。",
    }
    result["ok"] = not checked["missing"]
    OUT.write_text(base.dumps(result, True) + "\n", encoding="utf8")
    print("Checked", len(result["examples"]), "examples and", result["bundles"]["total"], "bundles")
    assert result["ok"], checked["missing"]


if __name__ == "__main__":
    main()
