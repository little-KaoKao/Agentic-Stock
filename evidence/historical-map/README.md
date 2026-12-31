# ETF 历史跟踪关系核对

本目录提供按日期核验的候选记录及原件，面向本地研究。2026-12-24 共有 1,737 只 ETF 在两市日份额报表中出现。仅按本目录的资料和当天实得代码取交集，**深市 769 / 786、沪市 72 / 951，合计 841 / 1,737**。这只说明能找到目标代码的范围。未纳入项目原有的其他公告、后续补充证据或可比性判断。实际工作台的数字还要经过版本选择、去重和异常核验。

## 日期和证据

| 记录 | 统计范围 | 本地允许使用的最早日期 | 证据和限制 |
|---|---|---|---|
| [深交所 10 月月报](https://www.szse.cn/market/periodical/month/t20261103_623702.html) · [ETFs 成交统计](https://docs.static.szse.cn/www/market/periodical/month/W020261103558201737216.html) | 2026-10，页面标注 10 月 30 日 | 2026-11-04 | 表中 768 只，有目标代码 765 只。主页面和附件的 HTTP 最后修改日期是 11 月 3 日 |
| [深交所 11 月月报](https://www.szse.cn/market/periodical/month/t20261203_624236.html) · [ETFs 成交统计](https://docs.static.szse.cn/www/market/periodical/month/W020261203327712641952.html) | 2026-11，页面标注 11 月 30 日 | 2026-12-04 | 表中 782 只，有目标代码 771 只。主页面和附件的 HTTP 最后修改日期是 12 月 3 日。排除已终止上市的 159528，留下 770 条 |
| [上交所 ETF 行业发展报告（2026）](https://etf.sse.com.cn/fundtrends/c/10808765/files/31409f49c20a4ca6944fb4cfd387cff8.pdf) | 表内 2025-12-31 或 2026-01-10 | 2026-02-06 | [上交所基金动态列表](https://etf.sse.com.cn/fundtrends/s_list_fundtrends_2.shtml)列有刊发日，PDF 最后修改日相同。翻页链接日后会变化，原列表留在 `sources/sse-2.html.gz`。报告表内标明原资料来自 Wind |
| 基金产品资料概要 | 6 份文件，见下表 | 各份文件送出日 | 基金名称、代码、交易所、上市日期、交易币种和标的指数均以文件为准。指数代码另查指数编制文件或公告 |

深交所月报提供的是有明确月份的产品与目标代码关系。目录以及附件的路径日期和两个 HTTP `Last-Modified` 日期相符，取上海时区较晚修改时间的次日作为研究用的最早日期。**正式首次刊发日未经独立确认，月报的 `published` 留空。** 服务器时间只能支持保守的事后重建，无法证明历史上的任意时刻可访问。若场景要求已独立核实的精确披露时间，应排除这两期月报。各类资料中 `effective` 都表示本地使用下限，不能据此认定产品从该日才跟踪指数，也不能保证之后一直没有换标。

### 深市月报的三个边界

1. 仅读取列名明确为“目标指数”的第五列，代码保留前导零与字母。两个月共有 768 只，未发现共同代码改名、改标或单月重名。月报只列简称，不提供全名、交易币种或确切上市日。无独立依据一律留空。11 月份额表中新出现 14 只，当中 6 只有指数代码，须等 11 月月报达到使用下限后才能增加这 6 条候选。
2. 11 月月报的“当前规模”按百份截断后，与 11 月 27 日日表共同的 781 只逐只相符。与 11 月 30 日的 781 只对照时，只有 282 只相符。月报规模、单位净值和成交数据均未进入日份额计算。月报多出的 [159528](https://www.szse.cn/disclosure/notice/fund/t20261125_624042.html) 于 11 月 30 日终止上市，[159895](https://www.szse.cn/disclosure/notice/fund/t20261217_624452.html) 于 12 月 22 日终止上市。可用范围还要按当日实得产品过滤。
3. 无法核实名称时，`index` 仅显示“拟合指数”及目标代码。已知名称来自项目已记录日期的中证指数资料、既有 159915 公告关系，以及[国证指数修订公告](https://www.cnindex.com.cn/zh_information/notices_news/2023/202302/t20230228_18049.html?act_menu=2)。同一指数在两地使用不同代码时，保留月报原码，须有独立名称依据才可合并。基金简称不用于反推跟踪指数。

可补查科创债表中的两个深市标的。[中证 AAA 科技创新公司债指数](https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/indices/detail/files/zh_CN/932160factsheet.pdf)为 932160，[深证 AAA 科技创新公司债指数修订公告](https://www.cnindex.com.cn/zh_information/notices_news/2025/202504/P020250424592108255615.pdf)确认 921130。两期月报对应 8 只和 2 只，与上交所报告第 104–105 页列出的产品代码及标的吻合。这两条资料供复核，未据此改写月报原始列。

### 沪市报告核对

仅使用表中明确出现“跟踪指数”“标的指数”“跟踪指数名称”列的产品。第 68–69 页的科创综指 15 只、科创价格 7 只必须分开。第 104–105 页沪市科创债 14 只。第 118–119 页上证 50、180、380、580 共 25 只。第 143 页红利相关产品 6 只，未采用不能由现有材料独立核对标的代码的 515450。该页代码原后缀为 `.OF`，按沪市实得证券代码核对其交易场所。四组共 67 只，其中 36 只在相应表有上市日期。另外第 22、23、27、28 页提供 11 只补充上市日期，见 [sh-listings.json](sh-listings.json)。沪市报告中的基金名称与日表的场内简称可能不同，保留原口径。

公开报告的分组只代表表中有日期的历史观察。编制方案版本精确到月时，`index_name_as_of` 或 `index_name_version` 仅记年和月。部分中证指数链接会滚动更新，复核时须看文件内的日期和版本。PDF 原件仅供本地证据核验，未取得额外传播许可。分享时宜提供原始链接、页码与摘要。

| 代码 | 目标及代码 | 上市日期 | 送出日及基金资料 |
|---|---|---|---|
| 159530 | 国证机器人产业指数 980022 | 2024-01-18 | [2026-05-19 易方达](https://disc.static.szse.cn/disc/disk03/finalpage/2026-05-19/16f1274a-c629-47f5-b186-794e757e3f85.PDF) |
| 562500 | 中证机器人指数 H30590 | 2021-12-29 | [2026-03-23 华夏](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-03-23/562500_20260323_MWJW.pdf) |
| 588080 | 上证科创板 50 成份指数 000688 | 2020-11-16 | [2026-08-11 易方达](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-08-11/588080_20260811_GUBK.pdf) |
| 588000 | 上证科创板 50 成份指数 000688 | 2020-11-16 | [2026-05-29 华夏](https://www.chinaamc.com/upload/resources/file/2026/05/29/9ffa5179b7af4248a2c92b949f2cf617.pdf) |
| 512100 | 中证 1000 指数 000852 | 2016-11-04 | [2026-03-23 南方](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-03-23/512100_20260323_H1XE.pdf) |
| 512690 | 中证酒指数 399987 | 2019-05-06 | [2026-03-04 鹏华](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-03-04/512690_20260304_2X3X.pdf) |

12 月 24 日相对 23 日，588080 增加 581,100 万份，588000 减少 86,100 万份。两只同属 000688，单只方向相反。只看这两只不能代表该指数所有产品的份额变化。512100 减少 53,400 万份，512690 减少 33,120 万份。数字仅表达份额差，无法从中认定持有人、资金金额或交易动机。两日原值见 [candidate-coverage.json](candidate-coverage.json)，单位为份。

## 为什么没有使用最新名录回填

实测 [上交所基金列表](https://www.sse.com.cn/assortment/fund/list/)的 `FUND_LIST` 附上 `STAT_DATE=2026-12-24`，仍然返回 952 只，包含次日上市的 562730，且没有对应的统计日期字段。[深交所 ETF 列表](https://fund.szse.cn/marketdata/etf/)的 `fund_etf` 附上同日的 `txtStart` 和 `txtEnd`，规模列仍标 12 月 25 日。这两个试验均不支持此次回填。请求和证据摘要保存在 [catalogue-probes.json](catalogue-probes.json)，只用于说明排除理由。未据此断言交易所没有其他可供查询的历史接口。

## 离线复验

在项目根目录运行下列 PowerShell 命令。需要现有的项目 Python 3.11 和 2026-11-27 至 12-24 日表，SQLite 按只读模式打开。脚本不发起网络请求，不写入业务库。验证结果写回本目录。

~~~powershell
.\.venv\Scripts\python.exe -B .\evidence\historical-map\verify.py
.\.venv\Scripts\python.exe -B .\evidence\historical-map\verify_sh.py
.\.venv\Scripts\python.exe -B .\evidence\historical-map\verify_drivers.py
~~~

- [verify.py](verify.py) 核对 [manifest.json](manifest.json)，解压原件并重算指纹，校验两期月报、表格、代码、时间界限、退市信息和日表交集，生成 [sz-candidates.json](sz-candidates.json)、[notice-candidates.json](notice-candidates.json) 和 [checks.json](checks.json)。
- [verify_sh.py](verify_sh.py) 使用 [sh-manifest.json](sh-manifest.json) 与固定 SHA-256，只为已锁定版本解析 PDF 字形及表格坐标，重新生成 [sh-candidates.json](sh-candidates.json) 和 [sh-listings.json](sh-listings.json)。不接受其他版本的 PDF。
- [verify_drivers.py](verify_drivers.py) 核对 [driver-manifest.json](driver-manifest.json) 并生成 [driver-candidates.json](driver-candidates.json) 和 [candidate-coverage.json](candidate-coverage.json)。后者核验全部 20 个交易日的交集。
- 六份基金产品概要均按列出的原件和页码人工查读，结构化记录分别在 [notice-fields.json](sources/notice-fields.json) 和 [driver-fields.json](sources/driver-fields.json)。脚本复验原件指纹和字段约束，人工摘录内容仍需按页复核。目录内候选存在跨期、跨来源重复，须按截至日过滤后按市场与代码去重。
