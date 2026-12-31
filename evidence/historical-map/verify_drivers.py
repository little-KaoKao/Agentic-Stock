"""逐一校验补充的四份产品概要并核对候选与已存日份额的交集。"""

from __future__ import annotations

import gzip
import hashlib
import sqlite3
from datetime import date

from verify import HERE, PROJECT, ensure, parsed, write_json


def driver_rows():
    records = parsed(HERE / "sources/driver-fields.json")
    manifest = parsed(HERE / "driver-manifest.json")
    out = []
    for r in records:
        code = r["code"]
        f = code + ".pdf"
        info = manifest[f]
        data = gzip.decompress((HERE / "sources" / (f + ".gz")).read_bytes())
        ensure(
            data.startswith(b"%PDF-")
            and len(data) == info["bytes"]
            and hashlib.sha256(data).hexdigest() == info["sha256"],
            f"{f} 摘要异常",
        )
        ensure(
            date.fromisoformat(r["listed"]) <= date.fromisoformat(r["published"]) <= date(2026, 11, 27),
            "上市或披露日异常",
        )
        ensure(r["index_name_version"] < r["published"][:7], "指数编制方案版本不符")
        ensure(r["raw_index_codes"].split("/")[0] == r["index_code"], "沪市代码与编制方案不符")
        out.append(
            {
                **r,
                "source": info["url"],
                "sha256": info["sha256"],
                "fetched": info["fetched"],
                "effective": r["published"],
            }
        )
    ensure(len({x["code"] for x in out}) == len(out) == 4, "补充锚点缺失或重号")
    return out


def coverage(drivers):
    candidates = drivers[:]
    for name in ("sh-candidates.json", "sz-candidates.json", "notice-candidates.json"):
        candidates.extend(parsed(HERE / name))
    candidates.sort(key=lambda r: r["effective"])
    exits = {(v["market"], v["code"]): v for v in parsed(HERE / "checks.json")["delisting"]}
    path = PROJECT / "data" / "etf" / "shares.sqlite3"
    db = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
    try:
        db.execute("PRAGMA query_only=on")
        days = {}
        for market, code, day, name, shares in db.execute(
            "SELECT market,code,day,name,shares FROM current_data "
            "WHERE day BETWEEN '2026-11-27' AND '2026-12-24' ORDER BY day, market, code"
        ):
            days.setdefault(day, {})[(market, code)] = (name, shares)
    finally:
        db.close()
    ensure(len(days) == 20, "历史区间日数有变，需复核")
    grouped = {}
    for day, daily in days.items():
        active = {}
        for r in candidates:
            if r["effective"] > day or (r.get("listed") and r["listed"] > day):
                continue
            key = (r["market"], r["code"])
            if key not in daily:
                continue
            if key in exits and exits[key]["announced"] <= day and exits[key]["delisted"] <= day:
                continue
            ensure(key not in active or r["index_code"] == active[key], f"{day} {key} 存在目标冲突")
            if key[0] == "SZ":
                ensure(daily[key][0] == r["name"], f"{day} {key} 简称冲突")
            active[key] = r["index_code"]
        grouped[day] = {
            m: {"daily": sum(k[0] == m for k in daily), "mapped": sum(k[0] == m for k in active)}
            for m in ("SH", "SZ")
        }
    before = days["2026-12-23"]
    after = days["2026-12-24"]
    delta = {}
    for r in drivers:
        k = (r["market"], r["code"])
        delta[k[1]] = {
            "2026-12-23": before[k][1],
            "2026-12-24": after[k][1],
            "delta": after[k][1] - before[k][1],
        }
    return {
        "scope": "仅本目录四组候选与规模实得数的交集。未加入原项目锚点，未判断是否可比。",
        "daily": grouped,
        "unit": "份",
        "drivers": delta,
    }


if __name__ == "__main__":
    items = driver_rows()
    audit = coverage(items)
    write_json("driver-candidates.json", items)
    write_json("candidate-coverage.json", audit)
    print(audit["daily"]["2026-12-24"], audit["drivers"])
