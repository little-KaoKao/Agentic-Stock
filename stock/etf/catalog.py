"""Official product-to-index snapshots; sector tags are mutually exclusive local research groups."""

from __future__ import annotations

import gzip
import json
import re
from collections import Counter, defaultdict
from datetime import date
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlencode

from .sources import (
    SH_CATALOG,
    SH_CATALOG_REF,
    SZ_CATALOG,
    SZ_CATALOG_REF,
    InvalidReport,
    Unavailable,
    digest,
)
from .store import heartbeat, save_supplement, supplement
from .workbooks import displayed_shares, read_xlsx

SH_LIST = SH_CATALOG + urlencode(
    {
        "isPagination": "true",
        "sqlId": "FUND_LIST",
        "fundType": "00",
        "subClass": "01,02,03,04,06,08,09,31,32,33,34,35,36,37,38",
        "pageHelp.pageSize": 2000,
        "pageHelp.pageNo": 1,
        "pageHelp.beginPage": 1,
        "pageHelp.endPage": 1,
        "pageHelp.cacheSize": 1,
    }
)
SZ_LIST = SZ_CATALOG + "?SHOWTYPE=xlsx&CATALOGID=fund_etf&TABKEY=tab1"
SZ_META = SZ_CATALOG + "/data?SHOWTYPE=JSON&CATALOGID=fund_etf&TABKEY=tab1&PAGENO=1"
SZ_FUNDS = SZ_CATALOG + "?SHOWTYPE=xlsx&CATALOGID=1000_lf&TABKEY=tab1"
SZ_FUNDS_META = SZ_CATALOG + "/data?SHOWTYPE=JSON&CATALOGID=1000_lf&TABKEY=tab1&PAGENO=1"
UNKNOWN = "未分类"
TAG_VERSION = "theme-1.2"


def _read_history():
    """Individual relations are evidence for classification, never a daily roster."""
    records = json.loads(Path(__file__).with_name("mapping_anchors.json").read_text(encoding="utf8"))
    dated = json.loads(Path(__file__).with_name("historical_indices.json").read_text(encoding="utf8"))
    for item in dated["relations"]:
        records.append({**dated["sources"][item["proof"]], **item})
    return sorted(records, key=lambda row: row["effective"], reverse=True)


HISTORICAL = _read_history()
MAPPING_DATES = frozenset((row["market"], row["effective"]) for row in HISTORICAL)
# Explicit dual exchange codes, only merge when both code and label agree.
DUAL_CODES = {
    "399300": ("000300", "沪深300"),
    "399903": ("000903", "中证100"),
    "399905": ("000905", "中证500"),
}
BROAD = {
    "000001",
    "000009",
    "000010",
    "000016",
    "000043",
    "000044",
    "000300",
    "000688",
    "000698",
    "000852",
    "000903",
    "000905",
    "000906",
    "716567.MI",
    "704843.MI",
    "718711.MI",
    "746059.MI",
    "746059",
    "399001",
    "399005",
    "399006",
    "399007",
    "399012",
    "399019",
    "399102",
    "399291",
    "399293",
    "399303",
    "399330",
    "399624",
    "399673",
    "399750",
    "399850",
    "000510",
    "930050",
    "932000",
    "931643",
}
RULES = [
    ("红利与股息", r"红利|股息"),
    ("现金流", r"现金流|CNIFCF"),
    ("机器人与智能制造", r"机器人|ROBOT|智能制造|机床|工业母机|工程机械|工业机械"),
    ("半导体", r"芯片|半导体|集成电路"),
    ("人工智能", r"人工智能|CNTAI50"),
    ("算力与云计算", r"算力|云计算|大数据"),
    ("软件与计算机", r"软件|计算机|信息安全|信创|信息技术应用"),
    ("通信与网络", r"5G|通信|电信|物联网|工业互联网"),
    ("电子与硬件", r"电子|虚拟现实|可穿戴"),
    ("传媒与游戏", r"传媒|影视|游戏|动漫|娱乐|文娱"),
    ("医药医疗", r"生物科技"),
    ("科技与数字经济", r"科技|信息技术|数字经济|TMT|互联网"),
    ("创新药", r"创新药"),
    ("医药医疗", r"医药|医疗|疫苗|中药|制药|生物|医健|医卫"),
    ("航空航天与国防", r"航天|航空|卫星|军工|国防|船舶"),
    ("新能源车与电池", r"新能源车|新能源汽车|电池|电动汽车|储能|新能车|ESBI"),
    ("汽车", r"汽车|车联网"),
    ("光伏与新能源", r"新能源|光伏|绿色能源|中证新能"),
    ("电力与公用事业", r"电力|电网|公用事业"),
    ("油气与煤炭", r"煤炭|石油|油气|石化|能源"),
    ("有色与材料", r"金属|有色|稀土|材料|钢铁|自然资源|化工|大宗商品股票"),
    ("银行", r"(?<!非)银行"),
    ("证券保险", r"证券|保险|非银行"),
    ("地产与基建", r"基建|建筑|地产|房地"),
    ("金融", r"金融"),
    ("食品饮料", r"酒|食品|饮料"),
    ("农业", r"农业|农牧|畜牧|养殖|粮食"),
    ("消费", r"消费|养老|家电|家用电器|旅游"),
    ("交通物流", r"交运|运输|物流"),
    ("央国企", r"国企|国有企业|央企|中央企业|国资"),
    ("环境与治理", r"ESG|环保|低碳|碳中和|治理|可持续|社会责任"),
    ("风格与策略", r"成长|价值|质量|低波|等权|基本面|策略|回报|创新|竞争力"),
    (
        "区域与主题",
        r"民族品牌|专精特新|央视50|湾创|一带一路|大湾区|杭州湾|长三角|长江|湖北|浙江|民企|成渝|制造|装备|产业|自主",
    ),
]
NAMES = json.loads(Path(__file__).with_name("index_names.json").read_text(encoding="utf8"))


class RosterMismatch(InvalidReport):
    """A nonempty primary roster conflicts with an otherwise complete share batch."""


def _sh_rows(body, day, active):
    j = json.loads(body)
    rows = j["result"]
    meta = j["pageHelp"]
    if (
        j.get("sqlId") not in ("FUND_LIST", None)
        or not rows
        or int(meta["total"]) != len(rows)
        or int(meta["pageCount"]) != 1
    ):
        raise InvalidReport("沪市产品名录分页不全。")
    result = {}
    for x in rows:
        code = str(x["fundCode"]).strip()
        listed = date.fromisoformat(x["listingDate"]).isoformat() if x["listingDate"] else None
        if code in result or not re.fullmatch("[0-9]{6}", code) or (listed and listed > day):
            raise InvalidReport("沪市名录日期或代码异常。")
        result[code] = {
            "name": x["secNameFull"].strip() or x["fundAbbr"].strip(),
            "abbreviation": x["fundAbbr"].strip(),
            "listed": listed,
            "raw_index": x["INDEX_CODE"].strip(),
            "label": x["INDEX_NAME"].strip(),
            "class": str(x["subClass"]),
        }
    if not active or set(result) != set(active):
        raise RosterMismatch("沪市名录没有日期字段，代码集合与当日份额表不一致，暂不套用。")
    return result


def _sz_rows(body, metadata, day, active):
    page = json.loads(metadata)[0]
    m = page["metadata"]
    if m["catalogid"] != "fund_etf" or day not in m["cols"]["dqgm"] or m["cols"]["nhzs"] != "拟合指数":
        raise InvalidReport("深市拟合指数名录与份额表日期或字段不一致。")
    cols = ("证券代码", "证券简称", "拟合指数", "当前规模(份)", "基金管理人")
    rows = read_xlsx(body, cols, int(m["recordcount"]))
    if not rows:
        raise InvalidReport("深市拟合指数名录为空。")
    result = {}
    quantities = {}
    for code, name, fit, amount, _ in rows:
        code = code.strip()
        if code in result or not re.fullmatch("[0-9]{6}", code):
            raise InvalidReport("深市拟合指数名录代码异常。")
        quantities[code] = displayed_shares(amount)
        parts = fit.strip().split(maxsplit=1)
        result[code] = {
            "name": name.strip(),
            "abbreviation": name.strip(),
            "listed": None,
            "raw_index": parts[0] if parts else "",
            "label": parts[1] if len(parts) > 1 else "",
            "class": None,
        }
    if quantities != active:
        raise RosterMismatch("深市名录与份额表代码或规模不符，需等待清算后数据。")
    return result


def _sz_securities(db, owner, day, transport, active):
    metadata = transport("SZ", SZ_FUNDS_META)
    page = json.loads(metadata)[0]
    m = page["metadata"]
    if m["catalogid"] != "1000_lf" or day not in m["cols"]["dqgm"] or m["cols"]["ssrq"] != "上市日期":
        raise InvalidReport("深市基金列表与报表日不一致，暂不使用新增上市日期。")
    body = transport("SZ", SZ_FUNDS)
    fields = (
        "基金代码",
        "基金简称",
        "基金类别",
        "投资类别",
        "上市日期",
        "当前规模(份)",
        "基金管理人",
        "基金发起人",
        "基金托管人",
        "净值",
    )
    result = {}
    for row in read_xlsx(body, fields, int(m["recordcount"])):
        code, name, kind, cls, listed, shares = (v.strip() for v in row[:6])
        if kind != "ETF":
            continue
        if code not in active or code in result or displayed_shares(shares) != active[code]:
            raise InvalidReport("深市基金列表与份额清算数不符，暂不记录上市日期。")
        result[code] = {
            "listed": date.fromisoformat(listed).isoformat() if listed else None,
            "fund_type": cls,
            "name": name,
        }
    if set(result) != set(active):
        raise InvalidReport("深市基金列表未覆盖所有 ETF，暂不使用本期上市日期。")
    with db:
        heartbeat(db, owner)
        for payload in (body, metadata):
            db.execute(
                "INSERT OR IGNORE INTO responses VALUES(?,?)",
                (digest(payload), gzip.compress(payload, mtime=0)),
            )
        save_supplement(
            db, "securities", day, body, result, market="SZ", metadata=metadata, url=SZ_FUNDS
        )


def update_catalog(db, owner, day, transport, markets=("SH", "SZ"), *, checks=None):
    """Refresh only a currently observed roster. Catalog defects do not cancel valid share batches."""
    warnings = []
    for m, url, source in (("SH", SH_LIST, SH_CATALOG_REF), ("SZ", SZ_LIST, SZ_CATALOG_REF)):
        if m not in markets:
            continue
        active = {
            r["code"]: r["shares"]
            for r in db.execute(
                "SELECT code,shares FROM current_data WHERE day=? AND market=?", (day, m)
            )
        }
        if not active:
            continue
        try:
            metadata = transport(m, SZ_META) if m == "SZ" else None
            body = transport(m, url)
            data = _sh_rows(body, day, active) if m == "SH" else _sz_rows(body, metadata, day, active)
            with db:
                heartbeat(db, owner)
                for payload in (body, metadata):
                    if payload:
                        db.execute(
                            "INSERT OR IGNORE INTO responses VALUES(?,?)",
                            (digest(payload), gzip.compress(payload, mtime=0)),
                        )
                save_supplement(
                    db,
                    "catalogues",
                    day,
                    body,
                    data,
                    market=m,
                    metadata=metadata,
                    url=url,
                    source=source,
                )
            if checks is not None:
                checks[m] = "matched"
            if m == "SZ":
                _sz_securities(db, owner, day, transport, active)
        except RosterMismatch as e:
            if checks is not None:
                checks[m] = "mismatch"
            warnings.append(str(e))
        except (InvalidReport, Unavailable) as e:
            warnings.append(str(e))
        except (TypeError, ValueError, IndexError, KeyError, AttributeError):
            warnings.append(f"{m} 产品名录结构已变动，保存份额，未替换名录。")
    return warnings


def _sector(code, info, market, label):
    return _sector_for_label(code, info.get("class"), info["name"], label)


@lru_cache(maxsize=16384)
def _sector_for_label(code, cls, fund_name, label):
    title = fund_name.upper()
    if cls == "货币市场基金":
        return "货币", False
    if cls in {"债券基金", "02", "32", "37"} or re.search(r"债|短融|国开|CBA", title + " " + label):
        return "债券", False
    if cls == "06" or code in {"AU9999", "SHAU", "IMCI", "DCESMFI", "000201"}:
        return "商品", False
    if (
        code in {"GPCCH003", "SPSIOP", "IBOVESPA", "SPNCSCHN"}
        or cls in {"33", "04", "08"}
        or re.search(
            r"港|美股|海外|境外|沙特|日本|日经|德国|中概|纳斯达克|纳指|亚太|法国|印度|东南亚|标普500|标普消费|标普生物|美国|AH价格|越南|恒指|恒生(?!A股)|巴西",
            title + " " + label,
        )
    ):
        return "跨境与跨市场", False
    if not code:
        return UNKNOWN, False
    if code == "932039":
        return "央国企", True
    if code in BROAD or re.fullmatch(
        r"(?:中证(?:小盘)?(?:A?[0-9]+|A股)|沪深300|上证(?:综合|[0-9]+|科创板(?:[0-9]+(?:成份)?|综合(?:价格)?))|"
        r"深证(?:成份|[0-9]+)|创业板指|创业板综|富时中国A50)指数",
        label.replace(" ", ""),
    ):
        return "宽基", True
    # Never infer an unknown index identity from a ticker or abbreviated fund name.
    # The thematic tags themselves are research conventions, not official sector classifications.
    text = label + " " + fund_name.split("ETF")[0]
    for name, pattern in RULES:
        if re.search(pattern, text, re.IGNORECASE):
            return name, True
    return UNKNOWN, bool(cls in {"01", "03", "09", "31"} and code)


def _canonical(raw, label):
    pair = DUAL_CODES.get(raw)
    if pair and label.replace(" ", "") == pair[1]:
        return pair[0]
    if raw in {"", "-", "--", "0", "无", "000000"} or "/" in raw:
        return ""
    return raw


def _latest_rows(db, day):
    rows = {}
    for m in ("SH", "SZ"):
        r = supplement(db, "catalogues", day, m, earlier=True)
        if r:
            rows[m] = r
    return rows


def _align_labels(by_key):
    """Only use names available on this day, retaining the two sources separately."""
    known = defaultdict(dict)
    for ref in by_key.values():
        code, title = ref["index_code"], ref["index"]
        if code and title not in (UNKNOWN, "拟合指数 " + code):
            known[code].setdefault(title, ref)
    for ref in by_key.values():
        code = ref["index_code"]
        if not code or len(known.get(code, ())) != 1 or ref["index"] != "拟合指数 " + code:
            continue
        label, authority = next(iter(known[code].items()))
        ref["index"] = label
        ref["index_source"] = authority.get("index_source") or authority["source"]
        ref["index_label_evidence"] = {
            "effective": authority["effective"],
            "source": authority["source"],
            "hash": authority["mapping_hash"],
        }
        ref["industry"], ref["a"] = _sector_for_label(code, ref.get("fund_type"), ref["name"], label)


def mappings(db, day):
    rows = _latest_rows(db, day)
    maps = {m: json.loads(r["entries"]) for m, r in rows.items()}
    extra = supplement(db, "securities", day, "SZ", earlier=True)
    if extra:
        for code, security in json.loads(extra["entries"]).items():
            info = maps.get("SZ", {}).get(code)
            if info and security["name"] == info["name"]:
                info["listed"] = security["listed"]
                info["class"] = security["fund_type"]
                info["listing_hash"] = extra["hash"]
    names = defaultdict(Counter)
    for entries in maps.values():
        for info in entries.values():
            code = _canonical(info["raw_index"], info["label"])
            if code and info["label"]:
                names[code][info["label"].strip()] += 1
    chosen = {k: v.most_common(1)[0][0] for k, v in names.items()}
    chosen.update(
        {k: v["name"] for k, v in NAMES.items() if v.get("published") and v["published"] <= day}
    )
    by_key = {}
    for m, entries in maps.items():
        r = rows[m]
        for code, info in entries.items():
            target = _canonical(info["raw_index"], info["label"])
            name = chosen.get(target) or ("拟合指数 " + target if target else UNKNOWN)
            sector, a = _sector(target, info, m, name)
            by_key[m, code] = {
                "name": info["name"],
                "index": name,
                "index_code": target or None,
                "industry": sector,
                "a": a,
                "effective": r["day"],
                "source": r["source"],
                "listed": info["listed"],
                "raw_index": info["raw_index"],
                "raw_label": info["label"],
                "mapping_hash": r["hash"],
                "snapshot": True,
                "fund_type": info.get("class"),
                "listing_hash": info.get("listing_hash"),
                "listing_url": SZ_FUNDS if info.get("listing_hash") else None,
            }
    for record in HISTORICAL:
        key = record["market"], record["code"]
        effective, target = record["effective"], record["index_code"]
        label, name, source = record["index"], record["name"], record["source"]
        if (
            effective <= day < record.get("ends_before", "9999-12-31")
            and key not in by_key
            and key[0] not in rows
        ):
            sector, a = _sector(target, {"name": name}, key[0], label)
            kind = "历史披露文件"
            if record.get("month"):
                kind = "深交所统计月报" if key[0] == "SZ" else "上交所 ETF 行业发展报告"
            by_key[key] = {
                **{
                    k: record[k]
                    for k in (
                        "report_url",
                        "month",
                        "period_end",
                        "last_modified",
                        "published",
                        "fetched",
                        "page",
                        "row",
                        "locator",
                        "alias",
                        "index_source",
                        "table_attribution",
                        "listing_pages",
                        "ends_before",
                    )
                    if k in record
                },
                "kind": kind,
                "name": name,
                "index": label,
                "index_code": target,
                "industry": sector,
                "a": a,
                "effective": effective,
                "source": source,
                "listed": record.get("listed"),
                "raw_index": record.get("raw_index", target),
                "raw_label": record.get("raw_label", label),
                "mapping_hash": record.get("sha256"),
                "snapshot": False,
            }
    _align_labels(by_key)
    evidence = {
        m: {k: r[k] for k in ("day", "fetched", "source", "hash", "expected")} for m, r in rows.items()
    }
    return by_key, evidence
