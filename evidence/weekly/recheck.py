"""Read-only replay of the stored snapshot audit. No updates or network access."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def main():
    folder = Path(__file__).resolve().parent
    os.environ["STOCK_OFFLINE"] = "1"
    sys.path.insert(0, str(folder.parents[1]))
    from stock.weekly import SNAPSHOT, reference

    expected = json.loads((folder / "catalog-audit.json").read_text("utf8"))
    data = json.loads(SNAPSHOT.read_text("utf-8-sig"))
    if data["dates"][-1] != expected["to"]:
        raise SystemExit("归档末日已变，无法直接复核该次快照的产品名单。")
    checks = {r["name"]: r for r in expected["groups"]}
    if len(checks) != len(data["indexes"]):
        raise SystemExit("归档分组数已变。")
    different = []
    for group in data["indexes"]:
        key = group["n"]
        item = reference(key, expected["from"], expected["to"])
        actual = item["comparison"]
        if not actual or key not in checks:
            different.append({"name": key, "reason": "缺失可复核的分组或逐只对照"})
            continue
        for field, value in checks[key].items():
            calculated = {"name": item["name"], "valid": item["ok"]}.get(field, actual.get(field))
            if calculated != value:
                different.append({"name": key, "field": field, "stored": value, "current": calculated})
        if (item["previous"], item["current"]) != (group["v"][-6], group["v"][-1]):
            different.append({"name": key, "reason": "与原始端点不符"})
    print(json.dumps({"checked": len(checks), "mismatches": different}, ensure_ascii=False, indent=2))
    return 2 if different else 0


if __name__ == "__main__":
    raise SystemExit(main())
