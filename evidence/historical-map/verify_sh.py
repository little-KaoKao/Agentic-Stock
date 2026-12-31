"""只读取指纹已锁定的《上交所 ETF 行业发展报告（2026）》四张含目标字段的表。"""

from __future__ import annotations

import gzip
import hashlib
import re
import zlib
from collections import Counter
from datetime import date

from verify import HERE, ensure, parsed, stamp_from_headers, write_json

MANIFEST = parsed(HERE / "sh-manifest.json")
PDF = MANIFEST["sse-report.pdf"]
LIST = MANIFEST["sse-2.html"]
DIGEST = "15338f673e36ba7f907848632e6f6667ceb500013513ca0246aa3c630efde91b"
SSE = "https://www.sse.com.cn/market/sseindex/diclosure/c/"
CSI = "https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/indices/detail/files/zh_CN/"
# The report explicitly identifies the benchmark. Only resolve exact published aliases here.
# Month-only versions retain month precision instead of inventing a day.
NAMES = {
    "上证50": ("000016", "上证50指数", PDF["url"], "2026-02-06"),
    "上证180": ("000010", "上证180指数", PDF["url"], "2026-02-06"),
    "上证380": ("000009", "上证380指数", PDF["url"], "2026-02-06"),
    "上证580": ("950580", "上证580指数", PDF["url"], "2026-02-06"),
    "科创综指": ("000680", "上证科创板综合指数", PDF["url"], "2026-02-06"),
    "科创价格": (
        "000681",
        "上证科创板综合价格指数",
        SSE + "10767836/files/67865c8c56144c28a6fd6b33b840fbd9.pdf",
        "2025-01",
    ),
    "沪AAA科创债": (
        "950167",
        "上证AAA科技创新公司债指数",
        SSE + "10648728/files/d14795f0ba9a49f0bc9e7c64f569ab45.pdf",
        "2023-08",
    ),
    "AAA科创债": ("932160", "中证AAA科技创新公司债指数", CSI + "932160factsheet.pdf", "2025-10-31"),
    "红利低波": ("H30269", "中证红利低波动指数", CSI + "H30269factsheet.pdf", "2025-10-31"),
    "红利指数": ("000015", "上证红利指数", CSI + "000015_Index_Methodology_cn.pdf", "2022-04"),
    "红利低波100": (
        "930955",
        "中证红利低波动100指数",
        CSI + "20231208180204-930955_Index_Methodology_cn.pdf",
        "2023-12",
    ),
    "中证红利": (
        "000922",
        "中证红利指数",
        "https://www.csindex.com.cn/csindex-home/indexInfo/index-basic-info/000922",
        parsed(HERE / "sources/index-names.json")["000922"]["published"],
    ),
}


def decode_pdf(body):
    obj = {int(n): x for n, x in re.findall(rb"(\d+) 0 obj\s*(.*?)endobj", body, re.DOTALL)}
    kids = [int(x) for x in re.findall(rb"(\d+) 0 R", obj[2])]

    def stream(oid):
        return zlib.decompress(re.search(rb"stream[\r\n]+(.+?)endstream", obj[int(oid)], re.DOTALL)[1])

    return obj, kids, stream


def extract(body):
    objects, pages, stream = decode_pdf(body)
    fontmaps = {}

    def page(n):
        data = objects[pages[n - 1]]
        stream_number = re.search(rb"Contents (\d+) 0 R", data)[1]
        text = stream(stream_number)
        out = []
        for block in re.findall(rb"BT\b(.+?)\bET", text, re.DOTALL):
            font = int(re.search(rb"/FT(\d+)", block)[1])
            if font not in fontmaps:
                mapping = stream(re.search(rb"ToUnicode (\d+) 0 R", objects[font])[1])
                fontmaps[font] = {
                    cid: chr(int(v, 16))
                    for cid, v in re.findall(rb"<([A-F0-9]{4})> <([A-F0-9]{4})>", mapping)
                }
            xy = re.search(rb"([\d.]+) ([\d.]+) Tm", block)
            glyphs = re.findall(rb"<([A-F0-9]{4})>Tj", block)
            out.append((float(xy[1]), float(xy[2]), "".join(fontmaps[font][cid] for cid in glyphs)))
        return out

    return page


def load_raw(filename):
    raw = gzip.decompress((HERE / "sources" / (filename + ".gz")).read_bytes())
    ensure(hashlib.sha256(raw).hexdigest() == MANIFEST[filename]["sha256"], "原件指纹异常")
    return raw


def listings(read_page, rows, published):
    """Additional dated listings from the same report, never used to identify an index."""
    codes = {r["code"] for r in rows if not r["listed"]}
    codes.update({"510300", "510330", "588060", "588170"})
    results = {}
    for page_no in (22, 23, 27, 28):
        page = read_page(page_no)
        ensure("上市日期" in "".join(t for _, _, t in page), "缺少上市日期列")
        for _, y, text in page:
            if not text.endswith(".SH") or text[:-3] not in codes:
                continue
            code = text[:-3]
            dates = [t for _, yy, t in page if abs(yy - y) < 9 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", t)]
            ensure(
                len(dates) == 1 and date.fromisoformat(dates[0]) <= date(2025, 12, 31),
                f"{code} 上市日错位",
            )
            item = results.setdefault(
                code,
                {
                    "market": "SH",
                    "code": code,
                    "listed": dates[0],
                    "published": published,
                    "source": PDF["url"],
                    "sha256": DIGEST,
                    "pages": [],
                },
            )
            ensure(item["listed"] == dates[0], f"{code} 上市日存在冲突")
            item["pages"].append(page_no)
    ensure(len(results) == 11, "补充上市日记录数不符")
    return [results[k] for k in sorted(results)]


def run():
    page_html = load_raw("sse-2.html").decode("utf8")
    body = load_raw("sse-report.pdf")
    ensure(PDF["sha256"] == DIGEST, "只接受已核验的固定版报告")
    url_path = PDF["url"].removeprefix("https://etf.sse.com.cn")
    ensure(url_path in page_html, "原件地址变化")
    blurb = page_html.split(url_path, 1)[1].split("</div>", 3)
    ensure("上交所ETF行业发展报告（2026）" in blurb[0] and "2026年02月06日" in blurb[2], "刊发日异常")
    modified = stamp_from_headers(PDF)
    ensure(modified.date() == date(2026, 2, 6), "HTTP 日期与列表不符")
    published = "2026-02-06"
    read_page = extract(body)
    pages = {n: read_page(n) for n in (60, 68, 69, 104, 105, 116, 118, 119, 143)}
    text = {n: "".join(t for _, _, t in lines) for n, lines in pages.items()}
    for pg, phrase in [
        (60, "科创综指（000680.SH）"),
        (60, "科创价格（000681.SH）"),
        (68, "代码简称管理人跟踪指数上市日期规模"),
        (69, "截至2025/12/31"),
        (104, "基金代码基金简称基金托管人标的指数上市日期基金上市地点"),
        (105, "截至2025/12/31"),
        (116, "000016.SH上证50"),
        (116, "000010.SH上证180"),
        (116, "000009.SH上证380"),
        (116, "950580.CSI上证580"),
        (118, "基金代码基金名称跟踪指数名称"),
        (119, "截止2026/1/10"),
        (143, "跟踪指数管理人分类"),
        (143, "数据截至20251231"),
    ]:
        ensure(phrase in text[pg], f"第 {pg} 页缺少定位字段 {phrase}")
    candidates = []
    for pg in (68, 69, 104, 105, 118, 119, 143):
        page = pages[pg]
        for x, y, sec in page:
            if not re.fullmatch(r"\d{6}\.(SH|SZ|OF)", sec):
                continue
            if pg == 69 and y > 160:  # remaining rows are the next table, without the target field
                continue
            if sec.endswith(".SZ") or sec.startswith("159"):
                continue
            code = sec[:6]
            if (
                pg == 143 and code == "515450"
            ):  # no independent identifier for the abbreviated S&P reference
                continue

            def read_column(left, right, page=page, y=y):
                return "".join(t for xx, yy, t in page if abs(y - yy) < 18 and left < xx < right)

            listed = None
            end = "2025-12-31"
            if pg in (68, 69):
                name = read_column(128, 266)
                target = read_column(335, 399)
                listed = read_column(409, 477)
                locator = "表7 科创综指ETF产品体系（指数代码见第60页）"
            elif pg in (104, 105):
                name = read_column(93, 220)
                target = read_column(302, 401)
                listed = read_column(410, 480)
                locator = "表4 科创债ETF基本信息概览"
            elif pg in (118, 119):
                name = read_column(134, 282)
                target = read_column(286, 350)
                end = "2026-01-10"
                locator = "表4 上证系列宽基指数跟踪ETF持有人结构和费率（代码见第116页表3）"
            else:
                name = read_column(111, 265)
                target = read_column(310, 412)
                locator = "表4 Smart-Beta ETF 规模 TOP10"
            ensure(target in NAMES and "ETF" in name, f"第{pg}页 {code} 列错位 {name} {target}")
            if listed is not None:
                ensure(date.fromisoformat(listed) <= date.fromisoformat(end), "表格日期错位")
            ix, label, source, label_date = NAMES[target]
            ensure(label_date <= published, "指数代码依据晚于报告")
            candidates.append(
                {
                    "market": "SH",
                    "code": code,
                    "name": name,
                    "index_code": ix,
                    "index": label,
                    "effective": published,
                    "source": PDF["url"],
                    "month": end[:7],
                    "period_end": end,
                    "published": published,
                    "last_modified": modified.isoformat(timespec="seconds"),
                    "fetched": PDF["fetched"],
                    "sha256": PDF["sha256"],
                    "report_url": LIST["url"],
                    "listed": listed,
                    "currency": None,
                    "full_name": None,
                    "page": pg,
                    "locator": locator,
                    "index_name_source": source,
                    "index_name_as_of": label_date,
                    "raw_index_label": target,
                    "raw_code": sec,
                    "table_attribution": "Wind",
                }
            )
    distribution = Counter(c["index_code"] for c in candidates)
    ensure(len(candidates) == len({r["code"] for r in candidates}) == 67, "沪市样本总数或唯一性异常")
    ensure(
        distribution
        == Counter(
            {
                "000016": 11,
                "000010": 10,
                "000009": 2,
                "950580": 2,
                "000680": 15,
                "000681": 7,
                "950167": 6,
                "932160": 8,
                "H30269": 2,
                "000922": 2,
                "000015": 1,
                "930955": 1,
            }
        ),
        f"分组不符 {distribution}",
    )
    write_json("sh-listings.json", listings(read_page, candidates, published))
    write_json("sh-candidates.json", sorted(candidates, key=lambda c: c["code"]))
    print(len(candidates), "只沪市候选，分布", distribution)


if __name__ == "__main__":
    run()
