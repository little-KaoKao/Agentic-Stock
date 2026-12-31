"""Verify the 931468 fact sheet. Network access is opt-in and uses stock.network only."""
import argparse
import hashlib
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D, ROUND_HALF_UP
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
os.environ.update(TEMP=str(HERE), TMP=str(HERE), TMPDIR=str(HERE))
sys.path.insert(0, str(HERE.parents[1]))
raw = (HERE / "931468.json").read_bytes()
record = json.loads(raw)
sources = record["sources"]
checks = {}
observations = {}


def check(key, ok):
    checks[key] = bool(ok)


def tier(rows, n, unit):
    return [v for v in rows if n >= v["from_"+unit] and
            (v["below_"+unit] is None or n < v["below_"+unit])]


def rounded(x):
    return x.quantize(D(".01"), rounding=ROUND_HALF_UP)


def local():
    a, c = record["classes"]
    check("身份与标的链", [v["id"] for v in (a,c)] == ["OF.FUND.016440.A", "OF.FUND.016441.C"]
          and record["fund"]["target"] == record["etf"]["id"] == "SZ.ETF.159758"
          and record["fund"]["index"] == record["etf"]["index"] == record["index"]["id"] == "CSI.INDEX.931468")
    check("费率文件与观察时点", all(sources[k]["date"]==record["fee_document_date"]<=record["as_of"]
                                       for k in ("a","c","etf","prospectus")))
    check("费率口径", [a["annual_sales_service_pct"],c["annual_sales_service_pct"],
                      record["ongoing"]["annual_management_pct"],record["ongoing"]["annual_custody_pct"]]
          == [0,0.3,0.15,0.05] and record["ongoing"]["in_nav"])
    for amount, expected in ((1,1.2),(999999.99,1.2),(1000000,0.9),(1999999.99,0.9),
                             (2000000,0.6),(4999999.99,0.6),(5000000,1000)):
        rows = tier(a["front"],amount,"cny")
        key = "fixed_cny" if amount>=5000000 else "fee_pct"
        check("A 申购 "+str(amount),len(rows)==1 and rows[0].get(key)==expected)
        matched = tier(c["front"],amount,"cny")
        check("C 申购 "+str(amount),len(matched)==1 and matched[0].get("fee_pct")==0)
    for days, expected in ((6,1.5),(7,0.5),(29,0.5),(30,0)):
        rows = tier(record["redemption"],days,"days")
        check("赎回 "+str(days)+" 天",len(rows)==1 and rows[0]["fee_pct"]==expected)
    examples = []
    for amount, net, expected in ((1000, "988.14","803.37"),(1000000,"991080.28","805756.33"),
                                  (2000000,"1988071.57","1616318.35"),(5000000,"4999000","4064227.64")):
        row = tier(a["front"],amount,"cny")[0]
        value = rounded(D(amount)-row["fixed_cny"] if "fixed_cny" in row else
                        D(amount)/(1+D(str(row["fee_pct"]))/100))
        units = rounded(value / D("1.2300"))
        check("招募说明书示例 "+str(amount),value==D(net) and units==D(expected))
        examples.append({"gross":amount, "net":float(value), "nav":1.23, "units":float(units)})
    observations["A 申购示例"] = examples


class Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def public():
    from stock.network import fetch
    for key, info in sources.items():
        url = info["url"]
        if urlsplit(url).hostname not in ("www.chinaamc.com", "oss-ch.csindex.com.cn"):
            raise ValueError("Unexpected publisher")
        data = fetch(url,timeout=18)
        probe = {"bytes":len(data), "sha256":hashlib.sha256(data).hexdigest()}
        observations[key] = probe
        if url.endswith(".pdf"):
            check(key+" 原文件可读", data.startswith(b"%PDF-"))
            continue
        try:
            html = data.decode("utf8")
        except UnicodeDecodeError:
            html = data.decode("gb18030", "replace")
        parser = Tags()
        parser.feed(html)
        text = " ".join(" ".join(parser.parts).split())
        if key.startswith("announcements_"):
            latest = re.findall(r'/c/([0-9-]+)/[0-9]+\.shtml[^>]*>[^<]*(?:基金产品资料概要更新|招募说明书更新)', html)
            probe["latest_terms_not_after_cutoff"] = max((d for d in latest if d<=record["as_of"]), default=None)
            check(key+" 费率文件日期",probe["latest_terms_not_after_cutoff"]==record["fee_document_date"])
        elif key.startswith("status_"):
            sample = record["classes"][0 if key.endswith("_a") else 1]
            values = re.search(r"([\d.]+) 净值 （([0-9-]+)） ([+-]?[\d.]+)% 日涨跌幅",text)
            codes = re.search(r"基金代码[：:]([0-9]+)", text)
            status = re.search(r"交易状态 (\S+)",text)
            if values:
                probe.update(nav=float(values[1]), date=values[2], change_pct=float(values[3]))
            probe["offer_status_at_check"] = status[1] if status else None
            check(key+" 名称与身份",codes and codes[1]==sample["code"] and
                  "华夏中证红利质量ETF发起式联接"+sample["share"] in text)
            check(key+" 单位净值与日期",probe.get("date")==record["as_of"] and
                  probe.get("nav")==sample["nav"] and probe.get("change_pct")==sample["day_change_pct"])
            fee = text[text.index("申购费率"):text.index("基金工具",text.index("申购费率"))]
            extra = ["1.20%", "0.90%", "0.60%", "1000.00元/笔"] if key.endswith("_a") else ["前端 0.00%","销售服务费 0.30%"]
            check(key+" 收费结构",all(p in fee for p in ["1.50%", "0.50%", "30日 0.00%", "0.15%", "0.05%"]+extra))
        else:
            check(key+" 附件入口",".pdf" in html and "华夏中证红利质量" in html)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--online",action="store_true")
    args=p.parse_args()
    local()
    if args.online:
        public()
    failed = [k for k,ok in checks.items() if not ok]
    result = dict(measured=datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
                  online=args.online, sha256=hashlib.sha256(raw).hexdigest(), checks=len(checks),
                  passed=len(checks)-len(failed), failed=failed, observations=observations,
                  scope="手工逐页核对 PDF 内容。自动检查费用边界和示例。联网模式另检查官网身份、费率、净值、公告日期与资料入口，原文只在内存读取。")
    if args.online and not failed:
        dest = HERE / "verified.json"
        if not dest.exists():
            dest.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(result,ensure_ascii=False,indent=2))
    if failed:
        raise SystemExit(1)

