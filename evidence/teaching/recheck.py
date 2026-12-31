"""Read-only check of all saved lesson requests against the pinned local market versions."""

from __future__ import annotations

import json
import os
import sys
from hashlib import sha256
from pathlib import Path


def main():
    folder = Path(__file__).resolve().parent
    sys.path.insert(0, str(folder.parents[1]))
    sys.dont_write_bytecode = True
    os.environ["STOCK_OFFLINE"] = "1"
    from stock import research, teaching

    checks = json.loads((folder / "api-vs-cli.json").read_text("utf-8"))["checks"]
    for check in checks:
        name = check["name"]
        content = (folder / (name + ".json")).read_bytes()
        if sha256(content).hexdigest() != check["sha256"]:
            raise SystemExit(f"{name} 的原始 CLI 输出发生变化。")
    recorded = json.loads((folder / "replay-check.json").read_text("utf-8"))
    count = 0
    for item in recorded["observations"]:
        query = {k: item[k] for k in ("symbol", "revision", "asof", "period")}
        result = teaching.examples(**query)
        if result["instrument"]["data_version"] != item["data_version"]:
            raise SystemExit(f"{query} 对应的可见数据与原始版本不同。")
        opened = 0
        for group in result["rows"]:
            for case in group["cases"]:
                replay = case["replay"]
                if replay["freeze"] != case["confirmed"] or replay["asof"] != case["confirmed"]:
                    raise SystemExit("冻结日与确认日不一致。")
                chart = research.chart(**replay)
                if chart["actual"] != case["date"] or chart["bars"][-1]["close"] != case["close"]:
                    raise SystemExit(f"{replay} 末条日期或价格变化。")
                if case["anchors"]:
                    line = chart["lines"][case["side"]]
                    for actual, wanted in zip(line["anchors"], case["anchors"], strict=True):
                        if any(actual[k] != wanted[k] for k in ("date", "price", "confirmed")):
                            raise SystemExit(f"{replay} 锚点或确认时间变化。")
                        if (
                            "metric" in wanted
                            and chart["indicators"][wanted["metric"]][actual["i"]] != wanted["value"]
                        ):
                            raise SystemExit(f"{replay} 背离点数值变化。")
                    if group["key"] in ("support", "resistance") and (
                        line["value"] != case["line_value"] or bool(line["invalid"]) != case["immediate"]
                    ):
                        raise SystemExit(f"{replay} 线值或确认时状态变化。")
                else:
                    for i, evidence in zip((-2, -1), case["evidence"], strict=True):
                        if any(
                            chart["indicators"][k][i] != v for k, v in evidence.items() if k != "date"
                        ):
                            raise SystemExit(f"{replay} 交叉读数变化。")
                opened += 1
        if opened != item["replays_checked"]:
            raise SystemExit(f"{query} 可回放案例数量发生变化。")
        count += opened
    print(
        json.dumps(
            {
                "files_verified": len(checks),
                "series_checked": len(recorded["observations"]),
                "replays_verified": count,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
