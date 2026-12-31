# 深市 ETF 历史单位净值的批量核验

**深交所支持按净值日期批量查询。** 本次下载 2026-11-27 至 12-24 六个窗口的 [深交所开放式基金净值](https://www.szse.cn/disclosure/fund/open/index.html)，共 20 个交易日、21,277 条开放式基金记录。逐日与本地独立采集的深市 ETF 份额表按代码、简称核对，命中 **15,623 / 15,644** 条，覆盖 99.87%。[候选值](candidates.json) 只收录交易所交集，未混入其他来源。

| 净值日 | 深市 ETF 份额表 | 深交所同日单位净值 | 缺项 |
| --- | ---: | ---: | ---: |
| 11-27 至 12-22，共 18 天 | 14,072 | 14,072 | 0 |
| 12-23 | 786 | 786 | 0 |
| 12-24 | 786 | 765 | 21 |

[核查结果](verified.json) 的 `coverage` 列出逐日数量，`missing` 列出缺项代码和简称。缺项集中在 12-24，包括 159100 巴西ETF华夏、159941 纳指ETF广发等。它们在 12-25 的基金名单中均归入“其它基金”。这份较晚的名单只用于事后核查。现有资料无法确认缺报原因或首次披露时刻。缺值保留为空，不沿用前一日数值。本批范围截至 12-24，未查 12-25 的交易所净值。

## 如何查看原件

[清单](manifest.json) 中每个键对应 `sources/<键>.gz`，含完整网址、来源页、抓取时间、字节数及 SHA256。长度与 SHA256 均针对解除 gzip 包装后的原始响应。采集经 `stock.network` 既有本地代理、HTTPS 白名单完成，未登录、未使用 Key。清单同时保留了接口辨认时的页面，正式取值只用 `verified.json` 的 `batches` 指向的六份 XLSX。

以 [12-23 至 12-24 的查询首页](https://www.szse.cn/api/report/ShowReport/data?SHOWTYPE=JSON&CATALOGID=1833&TABKEY=tab1&txtKsrq=2026-12-23&txtZzrq=2026-12-24&PAGENO=1) 和 [对应 XLSX](https://www.szse.cn/api/report/ShowReport?SHOWTYPE=xlsx&CATALOGID=1833&TABKEY=tab1&txtKsrq=2026-12-23&txtZzrq=2026-12-24) 为例，接口按 `CATALOGID=1833`、`TABKEY=tab1`、`txtKsrq`、`txtZzrq` 返回日期区间。每个窗口最多 5 个自然日。校验 JSON 日期条件、列名、总记录数和首页 20 行，六批共 120 行均与 XLSX 一致。日期读取 A 列“净值日期”，数值读取 D 列“单位基金净值(元)”。不取累计净值、盘中参考净值 IOPV、收盘或折溢价，不做反推。

| 代码与交易所简称 | 12-23 元/份 | 12-24 元/份 | 原件单元格，先 23 日再 24 日 |
| --- | ---: | ---: | --- |
| 159770 机器人ETF天弘 | 0.9106 | 0.9555 | D1673、D622 |
| 159915 创业板ETF易方达 | 2.2431 | 2.2539 | D1779、D729 |
| 159758 红利质量ETF华夏 | 1.0046 | 1.0018 | D1666、D615 |

离线原件为 [首页](sources/sz-open-23-24.gz) 和 [完整表](sources/sz-open-23-24.xlsx.gz)，2026-12-27 05:02:40（北京时间）保存完整表。`day` 表示净值所属日，`fetched` 表示本次取得时间。**做历史决策时，不能假定当天收盘前已知此值。**

## 另一来源如何核对

深交所单品种 `fund_jjjz` 接口仅作样本复核，159770 返回的 10 条与整表同日记录一致。未逐只请求。另用项目已存的 [天天基金场内净值页](https://fund.eastmoney.com/cnjy_dwjz.html) 检查 12-24 的“单位净值”列。当天 762 个相同代码在两处都有数值，逐项相等，575 个简称完全相同，其他显示名有截短或写法差异。

- 159001、159003、159005 仅深交所可取，原值均为 100.0000 元/份。
- 深交所 21 个缺项中，天天基金有 20 个同日单位净值，其中 17 个完全同名、3 个截短。`verified.json` 的 `comparisons.east.only_east` 单列这 20 条，原件身份见 `sources.east`。以 159941 为例，该页单位净值 1.3966，累计净值 5.5864，不能混用。
- 两源按代码和日期去重后有 785 / 786 个可观测值，159822 新经济ETF银华两边都缺。该并集只说明取值潜力，不计入上文交易所覆盖率。

## 离线复验与读取

在项目根目录运行下列命令，约数秒。程序禁用网络，按 SHA256 核验原件，用只读方式打开 `data/etf/shares.sqlite3` 中本次验收所用的历史份额批次、名单和天天基金原文，重新计算并逐字节检查两个输出。可选参数 `--write` 只会重建本目录的 `candidates.json` 和 `verified.json`。

```powershell
.\.venv\Scripts\python.exe -B -X utf8 evidence\old-nav-sz\verify.py
```

`candidates.json` 是按日期和代码排序的 UTF-8 数组。读取时保留六位代码，把四位小数字符串交给 `Decimal`，并保留 `source`、`sha256`、`fetched`、`locator` 以便回查。

```python
import json
from decimal import Decimal
from pathlib import Path

rows = json.loads(Path("evidence/old-nav-sz/candidates.json").read_bytes())
index = {(r["market"], r["code"], r["day"]): r for r in rows}
item = index["SZ", "159770", "2026-12-24"]
assert item["unit"] == "元/份" and Decimal(item["nav"]) == Decimal("0.9555")
assert item["locator"] == "开放式基金净值!D622"
```
