"""离线核对深交所 2026 年 10、11 月统计月报。仅写入本目录的候选与核对结果。"""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import sqlite3
from datetime import date, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
CST = timezone(timedelta(hours=8))


def read_json(path):
    return path.read_text(encoding="utf8")


def parsed(path):
    return json.loads(read_json(path))


def ensure(ok, message):
    if not ok:
        raise ValueError(message)


def write_json(name, obj):
    body = json.dumps(obj, ensure_ascii=False, indent=2) + "\n"
    (HERE / name).write_text(body, encoding="utf8", newline="\n")


def stamp_from_headers(info):
    h = info["headers"]
    ensure(h["url"] == info["url"] and h["status"] == 200, "HTTP 标头与文件不符")
    if h["Content-Length"]:
        ensure(int(h["Content-Length"]) == info["bytes"], "HTTP 文件长度不符")
    return parsedate_to_datetime(h["Last-Modified"]).astimezone(CST)


def unpack(name):
    item = SOURCES[name]
    body = gzip.decompress((HERE / "sources" / (name + ".gz")).read_bytes())
    ensure(len(body) == item["bytes"], f"{name} 长度不符")
    ensure(hashlib.sha256(body).hexdigest() == item["sha256"], f"{name} 摘要不符")
    return body


def cotext(name):
    return re.sub(r"\s+", "", re.sub(r"<[^>]+>", "", unpack(name).decode("utf8")))


def labels():
    # Only previously published official labels and dated, exact code-name pairs.
    result = parsed(HERE / "sources" / "index-names.json")
    cni = cotext("980022.html")
    for code, label in (
        ("980022", "国证机器人产业指数"),
        ("980026", "国证风电光伏装备指数"),
        ("980027", "国证新能源电池指数"),
    ):
        ensure(
            f"修订为{code}，名称和简称分别修订为{label}" in cni and "2023年3月3日实施" in cni,
            f"{code} 指数修订证据不符",
        )
        result[code] = {
            "name": label,
            "published": "2023-03-03",
            "source": SOURCES["980022.html"]["url"],
        }
    return result


def checks_on_exits():
    exits = {}
    for code, release, end in (
        ("159528", "2026-11-25", "2026-11-30"),
        ("159895", "2026-12-17", "2026-12-22"),
    ):
        text = cotext(code + ".html")
        day = date.fromisoformat(end)
        ensure(
            f"时间：{release}" in text
            and f"证券代码：{code}" in text
            and f"{day.year}年{day.month}月{day.day}日" in text
            and "终止上市" in text,
            "退市公告文本不符",
        )
        exits[code] = {
            "market": "SZ",
            "code": code,
            "announced": release,
            "delisted": end,
            "source": SOURCES[code + ".html"]["url"],
        }
    return exits


def notice_records(label_map):
    items = []
    # Reviewed manually, pages 1-2 of the two identified summaries. No inference from the fund name.
    for row in parsed(HERE / "sources" / "notice-fields.json"):
        code = row["code"]
        filename = code + ".pdf"
        info = SOURCES[filename]
        ensure(unpack(filename).startswith(b"%PDF-"), f"{filename} 格式异常")
        ix = label_map[row["index_code"]]
        ensure(ix["name"] == row["index"], "基金文件所列标的名称与指数资料不符")
        ensure(
            ix["published"] <= row["published"] and row["listed"] <= row["published"],
            "基金资料早于上市或指数发布",
        )
        items.append(
            {
                **row,
                "source": info["url"],
                "sha256": info["sha256"],
                "fetched": info["fetched"],
                "effective": row["published"],
                "index_name_source": ix["source"],
                "index_name_as_of": ix["published"],
            }
        )
    return items


def month_rows(month, labels_by_code, notices, exits):
    main = SOURCES[f"{month}index.html"]
    data = SOURCES[f"{month}etf.html"]
    index_html = unpack(f"{month}index.html").decode("utf8")
    table_html = unpack(f"{month}etf.html").decode("gb18030")
    period = f"2026-{month}"
    ensure(f"{period.replace('-', '年')}月 深圳证券交易所市场统计月报" in index_html, "目录月份错位")
    end_match = re.search(r'<div class="time">时间：<span>([\d-]+)</span>', index_html)
    ensure(end_match and end_match[1].startswith(period), "主页面日期标签缺失或错位")
    end = end_match[1]
    href = re.findall(r'href="(https?://docs\.static\.szse\.cn/[^"]+)"[^>]*>ETFs成交统计', index_html)
    ensure(len(href) == 1 and href[0].replace("http:", "https:") == data["url"], "月报目录链接不符")
    modified = max(stamp_from_headers(main), stamp_from_headers(data))
    tag = modified.strftime("%Y%m%d")
    ensure(f"/t{tag}_" in main["url"] and f"/W0{tag}" in data["url"], "主页面、附件路径日期与修改日不符")
    ensure(end < modified.date().isoformat(), "修改时间早于统计截止日")
    available = (modified.date() + timedelta(days=1)).isoformat()
    ensure(
        f"（2026.{month}）" in table_html
        and "ETF证券成交统计" in table_html
        and "目标指数</br>Underlying</br>Index" in table_html,
        "月报标题或口径不符",
    )
    rows = {}
    for pos, line in enumerate(re.findall(r"<tr\b[^>]*>(.*?)</tr>", table_html, re.DOTALL), 1):
        if "<td" not in line:
            continue
        cells = re.findall(r'<td class="(c\d+)">([^<]*)</td>', line)
        ensure([x[0] for x in cells[:5]] == ["c1", "c2", "c3", "c4", "c5"], "基金行列错位")
        code, name, shares, nav, target = (x[1].strip() for x in cells[:5])
        ensure(
            re.fullmatch(r"15[89]\d{3}", code) and name and code not in rows, "基金代码重号或格式变动"
        )
        ensure(shares.isdigit() and re.fullmatch(r"[0-9]+\.[0-9]+", nav), "规模或净值字段格式变动")
        ensure(not target or re.fullmatch(r"[A-Z0-9.]{3,12}", target), "目标代码格式变动")
        ensure(target not in {"000000", "000"}, "目标代码为占位值")
        rows[code] = {"name": name, "index_code": target, "shares": int(shares), "row": pos}
    ensure(
        len(rows) == table_html.count('<td class="c1">') == {10: 768, 11: 782}[month],
        "原件行数与解析结果不符",
    )
    ensure(len({r["name"] for r in rows.values()}) == len(rows), "存在同名不同代码，需复核")
    valid = []
    for code, v in rows.items():
        target = v["index_code"]
        if not target:
            continue
        exit_info = exits.get(code)
        if exit_info and exit_info["announced"] <= available and exit_info["delisted"] <= available:
            continue
        known = labels_by_code.get(target)
        if known and known["published"] > available:
            known = None
        notice = notices.get(code)
        if notice:
            ensure(
                notice["listed"] <= end
                and notice["published"] <= available
                and notice["index_code"] == target
                and notice["name"] == v["name"],
                "与已有基金文件冲突",
            )
        valid.append(
            {
                "market": "SZ",
                "code": code,
                "name": v["name"],
                "index_code": target,
                "index": known["name"] if known else f"拟合指数 {target}",
                "effective": available,
                "source": data["url"],
                "month": period,
                "period_end": end,
                "published": None,
                "last_modified": modified.isoformat(timespec="seconds"),
                "fetched": data["fetched"],
                "sha256": data["sha256"],
                "report_url": main["url"],
                "row": v["row"],
                "listed": notice["listed"] if notice else None,
                "currency": notice["currency"] if notice else None,
                "full_name": notice["full_name"] if notice else None,
                "notice_source": notice["source"] if notice else None,
                "index_name_source": known["source"] if known else None,
                "index_name_as_of": known["published"] if known else None,
            }
        )
    selected = {v["code"] for v in valid}
    counts = {
        "month": period,
        "period_end": end,
        "published": None,
        "last_modified": modified.isoformat(timespec="seconds"),
        "effective": available,
        "source": data["url"],
        "report_url": main["url"],
        "rows": len(rows),
        "without_target": [code for code, x in rows.items() if not x["index_code"]],
        "with_target": sum(bool(v["index_code"]) for v in rows.values()),
        "distinct_targets": len({v["index_code"] for v in rows.values()} - {""}),
        "candidate_count": len(valid),
        "excluded_ended": sorted(c for c in rows if rows[c]["index_code"] and c not in selected),
        "with_index_name": sum(v["index_name_source"] is not None for v in valid),
    }
    return rows, valid, counts


def cross_check(rows, candidates, exits):
    # Validation reads only existing exchange shares. Never consume a later catalogue.
    path = PROJECT / "data" / "etf" / "shares.sqlite3"
    db = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
    db.execute("PRAGMA query_only=on")
    checks = {}
    try:
        for day in ("2026-11-27", "2026-11-30", "2026-12-03", "2026-12-04", "2026-12-24"):
            daily = {
                code: (name, amount)
                for code, name, amount in db.execute(
                    "SELECT code,name,shares FROM current_data WHERE day=? AND market='SZ'", (day,)
                )
            }
            ensure(daily, f"缺少 {day} 深市原始日表")
            active = {
                r["code"]: r
                for r in candidates
                if r["effective"] <= day
                and (not r["listed"] or r["listed"] <= day)
                and not (
                    r["code"] in exits
                    and exits[r["code"]]["announced"] <= day
                    and exits[r["code"]]["delisted"] <= day
                )
            }
            overlap = active.keys() & daily.keys()
            conflicts = sorted(code for code in overlap if active[code]["name"] != daily[code][0])
            ensure(not conflicts, f"{day} 简称与当日记录冲突，请人工核实代码复用")
            common = rows.keys() & daily.keys()
            checks[day] = {
                "daily_count": len(daily),
                "candidates_in_daily": len(overlap),
                "daily_without_target": sorted(daily.keys() - overlap),
                "daily_name_conflicts": conflicts,
                "november_comparison_only": {
                    "common": len(common),
                    "monthly_only": sorted(rows.keys() - daily.keys()),
                    "same_shares_truncated_to_hundreds": sum(
                        rows[code]["shares"] // 100 * 100 == daily[code][1] for code in common
                    ),
                },
            }
    finally:
        db.close()
    return checks


def run():
    names = labels()
    exits = checks_on_exits()
    disclosures = notice_records(names)
    notices = {v["code"]: v for v in disclosures if v["market"] == "SZ"}
    old, a, stat1 = month_rows(10, names, notices, exits)
    new, b, stat2 = month_rows(11, names, notices, exits)
    both = old.keys() & new.keys()
    changes = {
        "common": len(both),
        "renamed": sorted(k for k in both if old[k]["name"] != new[k]["name"]),
        "target_changed": sorted(k for k in both if old[k]["index_code"] != new[k]["index_code"]),
        "added": sorted(new.keys() - old.keys()),
        "removed": sorted(old.keys() - new.keys()),
    }
    ensure(
        not changes["renamed"] and not changes["target_changed"], "跨月简称或跟踪代码变化，请人工复核"
    )
    candidates = a + b
    results = {
        "months": [stat1, stat2],
        "comparison": changes,
        "delisting": list(exits.values()),
        "share_checks": cross_check(new, candidates, exits),
    }
    write_json("sz-candidates.json", candidates)
    write_json("notice-candidates.json", disclosures)
    write_json("checks.json", results)
    print(f"两个统计月份 {len(a)} + {len(b)} 条候选，另有 {len(disclosures)} 份基金产品资料。")
    print("2026-12-24 深市有效交集", results["share_checks"]["2026-12-24"]["candidates_in_daily"])


SOURCES = parsed(HERE / "manifest.json")
if __name__ == "__main__":
    run()
