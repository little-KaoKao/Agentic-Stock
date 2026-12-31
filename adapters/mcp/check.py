"""Offline acceptance through two fresh SDK stdio clients. No host registration or live services."""

import asyncio
import json
import os
import sqlite3
import subprocess
import sys
from importlib.metadata import distributions, metadata, version
from pathlib import Path
from xml.etree import ElementTree

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT)]

from mcp import Client, ClientSession, StdioServerParameters, stdio_client
from stock import base

import market
import stdio


def offline(event, args):
    if event.startswith("socket."):
        stdio.no_network(event, args)


def inspect_boundaries():
    for path, forbidden in ((market.PRICES, "notes"), (market.SHARES, "settings")):
        with market.read_only(path) as db:
            for sql in (f"SELECT 1 FROM {forbidden} LIMIT 0", "CREATE TEMP TABLE denied(id)"):
                try:
                    db.execute(sql)
                except sqlite3.DatabaseError:
                    continue
                raise AssertionError("database guard")
    for event, args, guard in (
        ("socket.bind", (), stdio.no_network),
        ("socket.connect", (), stdio.no_network),
        ("socket.getaddrinfo", (), stdio.no_network),
        ("subprocess.Popen", (), stdio.no_network),
        ("sqlite3.connect", (str(market.PRICES),), stdio.restrict_storage),
        ("open", (str(ROOT / "reports" / "test"), "r", os.O_RDONLY), stdio.restrict_storage),
        ("open", (str(HERE / "forbidden.txt"), "w", os.O_WRONLY), stdio.restrict_storage),
    ):
        try:
            guard(event, args)
        except PermissionError:
            continue
        raise AssertionError(event)


async def verify(core):
    config = StdioServerParameters(
        command=sys.executable,
        args=["-I", "-B", "-X", "utf8", str(HERE / "stdio.py")],
        env={
            "STOCK_DATA_DIR": "ignored",
            "STOCK_OFFLINE": "0",
            "TEMP": os.environ["TEMP"],
            "TMP": os.environ["TMP"],
            "PYTHONUTF8": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        },
    )
    evidence = {
        "checked_at": base.now(),
        "python": sys.version.split()[0],
        "sdk": {"mcp": version("mcp"), "license": metadata("mcp")["License"]},
        "external_host": False,
        "transport": "stdio",
        "checks": [],
    }
    async with (
        stdio_client(config) as (reader, writer),
        ClientSession(reader, writer, read_timeout_seconds=25) as session,
    ):
        init = await session.initialize()
        assert init.protocol_version == "2025-11-25"
        assert not init.capabilities.prompts and not init.capabilities.resources
        evidence["initialize"] = init.protocol_version
        listing = (await session.list_tools()).tools
        evidence["tools/list"] = [item.name for item in listing]
        assert set(evidence["tools/list"]) == {
            "market_symbols",
            "market_chart",
            "market_strategy",
            "etf_daily",
        }
        for tool in listing:
            hints = tool.annotations
            assert hints.read_only_hint and hints.idempotent_hint
            assert not hints.open_world_hint and not hints.destructive_hint
            assert tool.input_schema["additionalProperties"] is False

        async def call(name, arguments, bad=False):
            answer = await session.call_tool(name, arguments)
            assert answer.is_error == bad, (name, answer.content[0].text[:160])
            raw = answer.model_dump_json()
            assert all(
                k not in raw
                for k in (
                    "CSV.",
                    "private-probe",
                    "个人文件背景",
                    "练习行情.json",
                    "research.sqlite3",
                    "shares.sqlite3",
                    "Traceback",
                    "file://",
                    "Agent方案记录",
                    "Agent对话记录",
                )
            )
            if bad:
                assert not answer.structured_content
                return
            assert answer.structured_content == json.loads(answer.content[0].text)
            return answer.structured_content, answer.content[1:]

        items, _ = await call("market_symbols", {})
        ids = [i["id"] for i in items["symbols"]]
        assert set(ids) <= set(market.SYMBOLS) and base.SAMPLE in ids and "SZ.ETF.159770" in ids
        evidence["whitelisted_available"] = len(ids)

        day = "2025-09-16"
        query = {"asof": day, "freeze": day, "with_svg": True}
        first, blocks = await call("market_chart", query)
        shown, _ = await call("market_chart", dict(query, asof="2025-09-19", with_svg=False))
        again, _ = await call("market_chart", dict(query, with_svg=False))
        assert first == again
        assert first["lines"]["support"]["invalid"] is None
        assert [(p["date"], p["price"]) for p in first["lines"]["support"]["anchors"]] == [
            ("2025-09-04", 0.98),
            ("2025-09-11", 1.044),
        ]
        assert shown["lines"]["support"]["invalid"]["value"] == 1.1208
        for item in (first, shown):
            reference = core[item["asof"]]
            assert all(item[key] == reference[key] for key in ("lines", "latest", "summary"))
            assert item["instrument"]["data_version"] == reference["version"]
        image = blocks[0].resource
        assert image.mime_type == "image/svg+xml"
        assert ElementTree.fromstring(image.text).tag.endswith("}svg")
        assert not any(token in image.text for token in ("<script", "href=", "2025-09-19"))
        svg_hash = base.digest(image.text.encode())
        assert svg_hash == core[day]["svg_hash"]
        evidence["market_chart"] = {
            "request": query,
            "before": first["summary"],
            "after": shown["summary"],
            "anchors": first["lines"]["support"]["anchors"],
            "svg_sha256": svg_hash,
            "invalid": shown["lines"]["support"]["invalid"],
            "rollback_identical": True,
        }
        weekly, _ = await call("market_chart", {"asof": day, "period": "week"})
        assert weekly["actual"] < day
        other, _ = await call("market_chart", {"asof": "2025-12-01", "symbol": "SZ.ETF.159770"})
        assert other["instrument"]["adjustment"] == "raw"
        assert other["actual"] == "2025-12-01" and first["instrument"]["adjustment"] == "sample"
        evidence["checks"].append("completed weeks and exact source selection")

        experiment = {"start": "2025-01-01", "end": day}
        strategy, _ = await call("market_strategy", experiment)
        assert all(strategy[k] == value for k, value in core["strategy"].items())
        changed, _ = await call("market_strategy", dict(experiment, threshold=5, budget=500))
        assert changed["invested"] * 2 == strategy["invested"]
        evidence["market_strategy"] = {
            "request": experiment,
            "invested": strategy["invested"],
            "delta": strategy["delta"],
            "fixed": strategy["fixed"]["assets"],
            "timing": strategy["timing"]["assets"],
        }

        details = {}
        for code in ("159770", "510300"):
            daily, _ = await call("etf_daily", {"end": "2026-12-25", "code": code})
            assert daily["ok"] and daily["end"] == "2026-12-25" and daily["start"] == "2026-12-24"
            assert all(daily[k] == core["etf"][k] for k in ("total", "leaders", "decliners"))
            product = daily["products"][0]
            assert product["delta"] == core["etf"]["products"][code]
            details[code] = market.pick(product, ("previous", "current", "delta", "pct"))
        assert details["159770"]["delta"] == 3600 and details["510300"]["delta"] == 34380
        evidence["etf_daily"] = {
            "start": daily["start"],
            "end": daily["end"],
            "unit": daily["unit"],
            "markets": daily["markets"],
            "products": details,
            "total": daily["total"],
            "leader": daily["leaders"][0],
            "warnings": daily["warnings"],
        }
        gap, _ = await call("etf_daily", {"end": "2024-01-02"})
        assert not gap["ok"] and not gap["leaders"] and gap["total"]["delta"] is None
        latest, _ = await call("etf_daily", {})
        assert latest["ok"] and latest["latest"] == latest["end"]
        evidence["latest_common_day"] = latest["end"]
        evidence["checks"].append("missing exchange day is not treated as zero")

        bad = [
            ("market_symbols", {"file": "private-probe"}),
            ("market_chart", {"asof": day, "symbol": "CSV.SZ.ETF.159770"}),
            ("market_chart", {"asof": day, "symbol": "159770"}),
            ("market_chart", {"asof": day, "export": True}),
            ("market_chart", {"asof": day, "drawings": []}),
            ("market_chart", {"asof": day, "radius": True}),
            ("market_chart", {"asof": "2025-02-30"}),
            ("market_chart", {"asof": "2099-01-01"}),
            ("market_chart", {"asof": day, "freeze": "2025-09-19"}),
            ("market_chart", {"symbol": base.SAMPLE}),
            ("market_strategy", dict(experiment, budget=-10)),
            ("market_strategy", dict(experiment, window="20")),
            ("market_strategy", dict(experiment, symbol="CSI.INDEX.000300")),
            ("etf_daily", {"code": "private-probe"}),
            ("etf_daily", {"days": 21}),
            ("etf_daily", {"end": "2026-12-26"}),
            ("etf_daily", {"refresh": True}),
        ] + [
            (name, {}) for name in ("refresh", "stop", "import", "portfolio", "paper", "notes", "draft")
        ]
        for name, args in bad:
            await call(name, args, bad=True)
        evidence["rejected_requests"] = len(bad)
        assert (await call("market_chart", {"asof": day, "freeze": day}))[0] == first

    async with Client(config, read_timeout_seconds=25) as restarted:
        evidence["fresh_sdk_client"] = restarted.protocol_version
        assert restarted.protocol_version == "2026-07-28"
        assert len((await restarted.list_tools()).tools) == len(listing)
        replay = await restarted.call_tool("market_chart", {"asof": day, "freeze": day})
        assert replay.structured_content == first
    evidence["checks"].extend(
        [
            "official SDK initialize, tools/list and tools/call",
            "second stdio process returned identical data via the newer SDK protocol",
            "CLI main() and Flask test_client() agree with the MCP projections, initialization skipped",
            "socket audit guard, fixed database URIs, table access rules, read-only mode",
        ]
    )
    return evidence, image.text


def main():
    if not __debug__:
        raise SystemExit("验证时不要启用 -O。")
    sys.addaudithook(offline)
    os.environ.update(
        STOCK_OFFLINE="1", TEMP=str(ROOT / ".cache" / "tmp"), TMP=str(ROOT / ".cache" / "tmp")
    )
    paths = (market.PRICES, market.SHARES, ROOT / "pyproject.toml", ROOT / "uv.lock")
    before = [market._stable(path) for path in paths]
    inspect_boundaries()
    command = [
        str(ROOT / ".venv" / "Scripts" / "python.exe"),
        "-I",
        "-B",
        "-X",
        "utf8",
        str(HERE / "check_core.py"),
    ]
    core = json.loads(subprocess.check_output(command, timeout=40))
    with asyncio.Runner(loop_factory=stdio.StdioLoop) as runner:
        evidence, svg = runner.run(verify(core))
    assert before == [market._stable(path) for path in paths]
    evidence["checks"].append(
        "database file identities, sizes and mtimes unchanged, root project and lock unchanged"
    )
    text = base.dumps(evidence, True)
    if sys.argv[1:] == ["--record"]:
        output = ROOT / "evidence" / "mcp"
        output.mkdir(exist_ok=True, parents=True)
        (output / "acceptance.json").write_text(text + "\n", encoding="utf8")
        (output / "159770-20250916.svg").write_bytes(svg.encode())
        packages = {
            dep.name: {
                "version": dep.version,
                "license": dep.metadata["License-Expression"] or dep.metadata["License"],
            }
            for dep in distributions(path=[str(HERE / ".venv" / "Lib" / "site-packages")])
        }
        (output / "dependencies.json").write_text(base.dumps(packages, True) + "\n", encoding="utf8")
    print(text)


if __name__ == "__main__":
    main()
