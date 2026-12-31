# 沪深 ETF 每日份额研究

**先看两市披露日期，再读增减，最后查到具体产品。** 基金的场内交易会改变持有人，份额总数可以不动。份额增减也可能受上市、退市、折算等事件影响。这里记录交易所公布的日终份额，不凭变动推断现金流或投资者身份。

## 第一次打开

在工作台进入“每日份额”。选择 2026-12-25、单日、全部市场，依次看沪深进度、可比产品、行业、指数、单只明细。可试用以下问题。

1. 两市最新交易日相同吗？沪市 952 只，深市 786 只。此日名录与报表逐代码一致，沪市新上市 562730 缺少同口径基期。可比产品合计 1,737 只。
2. 哪个方向的变化受单只产品影响最大？展开“宽基”。382 只合计增加 1,398,320 万份，588060 一只增加 1,020,000 万份。剔除这只后仍增加 378,320 万份。单只变动幅度接近 89.42%，应继续核对公告和异常成因。
3. 同主题和同指数有什么区别？“机器人与智能制造”覆盖 37 只，合计增加 154,500 万份。其中跟踪 H30590 中证机器人指数的 10 只增加 53,550 万份。点 159770，核对 12 月 24、25 日原值、增幅、来源和证据页。
4. 改成近 5 个交易日，基期是 12 月 18 日。对照单日结论，观察是否集中在某一天。近 20 日趋势需要 21 个交易日的原始值。页面的日报导出和命令行导出使用同一套计算。

所有示例数值取自 2026-12-27 凌晨实际采集的本地快照，统计日截至 2026-12-25。重抓发现官方修订时应阅读新版本及明细，不要强求旧数字。

## 命令行与 Agent

在项目根目录用 PowerShell 运行。查询和分析默认只读本地库，带 `--brief` 压缩终端输出，`--export` 另存完整图文与 JSON 研究包。支持 Skill 的 Agent 可读 [etf-daily](../skills/etf-daily/SKILL.md)。

~~~powershell
.\stock.cmd etf status
.\stock.cmd etf daily --end 2026-12-25 --days 1 --brief --export
.\stock.cmd etf daily --start 2026-12-18 --end 2026-12-25 --scope a --brief
.\stock.cmd etf trend --industry "机器人与智能制造" --days 20 --end 2026-12-25
.\stock.cmd etf trend --index-code H30590 --days 5 --end 2026-12-25
.\stock.cmd etf detail 159770 --market SZ --start 2026-12-24 --end 2026-12-25
~~~

`--scope all` 包含全部 ETF，`--scope a` 只保留本地已识别的境内 A 股股票型。`--market SH` 或 `--market SZ` 可单独研究一个市场。`--start` 指比较基期，未指定时由 `--days` 计算基期。同日不能同时作基期和比较日。

**历史名录的两种读法**　默认只使用统计截止日及此前留有依据的分组。首次完整名录归属 2026-12-25，更早日期大量未分类是正常结果。需要沿用较晚名录复看时显式提供 `--mapping-day`。覆盖区仍保留原日真实的名录缺口，排名将标明“事后重建”。上市前产品不加入。重建结果存在存续偏差、换组和事后信息风险，不适合作为彼时交易依据。

~~~powershell
.\stock.cmd etf daily --end 2026-12-24 --brief
.\stock.cmd etf daily --end 2026-12-24 --mapping-day 2026-12-25 --brief
~~~

### 更新与历史回补

~~~powershell
.\stock.cmd etf refresh
.\stock.cmd etf refresh --start 2026-12-18 --end 2026-12-25
.\stock.cmd etf refresh --market SZ --start 2026-12-25 --end 2026-12-25 --force
.\stock.cmd etf pause
.\stock.cmd etf resume
.\stock.cmd etf check
~~~

- 无参数刷新会重查最近应披露日，并从近到远填补缺口。首轮建立 6 个交易日的比较基线。一次自动补采最多处理 12 个“市场与交易日”批次。待处理缺口会保存，重启查缺时跳过已成功批次。长时间停机后，计划从上次应检查日延续。首次手动单查多年以前某天不会触发多年全量补采。
- 指定区间只请求缺失的交易日，每次最多 65 个交易日。`--force` 用于回查修订，指定区间时重新下载选中日期，未指定区间时重查最近 3 个交易日并补缺。深市强制重查逐页获取 JSON，耗时较长。无需反复点击。
- 工作台正常在线运行时，启动查缺，随后每分钟只判断是否到点，计划在上海时间交易日 15:30 检查。15:00 后可主动检查当日。发布时间并无保证，未披露、响应异常或补充资料迟发时，按 20、60、150 分钟有限重试，再延至次日 08:15 或更早的计划检查。已完成份额但名录或净值迟发时，可只重试缺少的资料。近期两个交易日的成功批次满 18 小时后可在常规检查时重查修订。`check` 只执行一次到期判断。
- 若同日非空、格式有效的主要名录与规模表存在代码冲突，或深市同日名录所列份额不一致，至少等 20 分钟，仅给冲突市场当日一次额外的规模复核。主动重查该日会占用这次额度。名录单纯迟发、空表、字段异常与日期不符只补辅助资料。常规修订检查与主动刷新仍可另行执行。
- 暂停会持久保存，正在下载的批次在页或交易日边界停止。暂停后仍可主动发起手动任务。恢复将检查时间设为当前，运行中的工作台会接续。关闭工作台后无常驻系统服务，离线启动只读既有数据。
- 份额、名录、证券资料、净值的原件与当前生效版本分开。恢复已见的原文件时保留首次取到的版本与中间修订。网页“生成日报”会核对当前结果与屏幕快照的摘要，若数据已变化须重新打开页面。详见[迟发、断电和版本恢复核验](../evidence/future-review/README.md)。
- 访问公开 HTTPS 来源时只允许本机回环 HTTP 代理，通过 CONNECT 把远端域名交给代理。不能建立连接时保留既有数据，无直连回退。既有代理自身的出站和 DNS 策略由用户环境决定。可用根目录“离线启动 Agentic Stock.cmd”或当前进程 `STOCK_OFFLINE=1` 明确禁用下载。

## 读懂结果

| 字段或状态 | 口径 |
|---|---|
| 最新日、期末日、首次看见 | 交易所统计日、此次分析使用的结束日、本机首次获得该条记录的时间。没有独立披露时间时 `published` 留空。回补只供事后研究 |
| 应有、实得、待披露 | 同日名录和份额代码逐一相符才标记名录覆盖可核实。缺名录时应有数只代表交易所报表标称总数，真实待披露数未知。报表与旧名录冲突时列出增减代码 |
| 可比 | 同市场、同代码、两端均有份额且未触发排除规则。新上市、终止上市、已知换组、疑似折算、缺报等另列。前值为 0 时可算差值，增幅为空 |
| 单只日差、增幅 | 当日份额减前一个交易日份额。增幅等于差值除以前一日份额再乘 100。缺前一交易日不得跨日代替，区间两端完整时可另算区间变化 |
| 合计、行业、指数 | 对同一批可比产品先求两端份额总和，再算差值和增幅。单只份额的价格和资产性质不同，不能由份额变化额推导资产规模排名 |
| 贡献 | 每组 `drivers` 按绝对变化列前三。`gross_pct` 为单只绝对变化除以组内所有产品绝对变化之和。`net_without` 为剔除该只后的组内净变化，单位万份。逐只结果在 `products` |
| 趋势 | 用区间末日分组回看，逐日只比较相邻交易日的可比集合。观察到换组的当天暂停比较，分组趋势排除已知换组前的数据。区间中途换组后又换回的产品同样单列。成员会变动，逐日净变化之和不保证等于固定区间两端差值。缺口留空 |
| 部分披露 | 两市进度分列，跨市场排名取最近公共可比日。跟踪请求时核对 `requested_end`、`end`、`missing`、`warnings`。同日但基期缺失时停止汇总。单市场可独立成功 |
| 异常 | 已核实公司行动据公告单列。单只份额呈可疑整数倍或极端倍数时暂排除，绝对变动幅度达到 50% 另列警示。规则会有漏检和误报，未穷尽所有折算和公司行动 |

**金额估算单列。** 仅单日且已识别的境内 A 股可比产品进入分母。用[天天基金场内交易基金单位净值](https://fund.eastmoney.com/cnjy_dwjz.html)的对应日单位净值，校验代码、简称前缀、类型、相邻交易日和净值比率。两日单位净值之比超出 0.70–1.30 的暂不估算。逐只计算“份额差（万份） × 单位净值（人民币元/份）”，再求和，单位为万元。多日区间不乘期末净值，累计净值和场内价格不参与。2026-12-25 覆盖 1,314 / 1,346 只，97.6226%。30 只简称未核实，2 只缺当日单位净值。已覆盖部分估算合计约 +1,982,585.77 万元。分类和机械变化核验仍有局限，真实资金流、成交额、资产规模和机构身份无法由此得到。

**再做一次敏感性核对。** 已估算样本中，588060 份额由 1,140,714 增至 2,160,714 万份，单位净值从 0.8017 变为 0.7838 元。用日差 1,020,000 万份乘以期末单位净值得 +799,476 万元。若暂时剔除单日变化幅度达到 50% 的这只产品，其余 1,313 只合计约 +1,183,109.77 万元，方向仍为正。可在完整 JSON 的 `estimate.sensitivity` 复核。阈值是研究筛选规则。[基金产品资料概要](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-11-20/588060_20261120_FMA0.pdf)可核对产品及目标指数，此次份额异动的具体成因仍需查证。

**历史补样和单只报告。** 两日单位净值日表不全时，深市查[深交所净值表](https://www.szse.cn/disclosure/fund/open/index.html)，沪市只对少数单只产品交叉核对。不同来源不得各取一天拼成一组。跨源数值冲突时暂停相关估算。每个所选市场必须具备对应日名录才能按该日事后分组。[成交、净值与规模分解](成交与净值.md)包括单只图文、缺口、精度与取数命令。

## 来源、精度与分组

- [上交所基金规模](https://www.sse.com.cn/assortment/fund/list/etfinfo/scale/)按 `STAT_DATE` 请求 `COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L`，直接取 `TOT_VOL` 的万份原值，按报表元数据翻页。`SEC_CODE` 保留六位。
- [深交所 ETF 规模](https://www.szse.cn/market/fund/volume/etf/index.html)用 `scsj_fund_jjgm`、`jjlb=ETF` 和相同的 `txtStart`、`txtEnd` 请求指定交易日。核对 `size_date`，`fund_code` 只去首尾空格，`current_size` 万份去千分符后精确转换。先取第 1 页的总数、页数和每页条数，逐页确认日期和代码唯一性。
- 最近两日和强制重抓使用完整 JSON 分页。较早深市日期可用同一报表的整表 XLSX，另取第 1 页 JSON 比对总数和首批产品。XLSX 列名为“基金规模(份)”，原始精度留存。根据 12 月 25 日全量逐只核对，向下截断至百份后与网页两位小数万份一致，四舍五入会有 399 只不一致。159770 原表 5,875,087,762 份，网页 587,508.77 万份。数据库按整数份存可比值，明细额外保存原字段及原单位。沪深报表万份不再重复换算。
- [上交所基金名录](https://www.sse.com.cn/assortment/fund/list/)提供跟踪指数代码、名称及上市日期，本身缺少明确的目标日标签。仅在最近统计日的完整代码集合与规模表一致且上市日期有效时归档，此处把它作为匹配到此日的最近快照。[深交所 ETF 列表](https://fund.szse.cn/marketdata/etf/)核对拟合指数、日期、代码和规模，[深交所基金列表](https://fund.szse.cn/marketdata/fundslist/index.html)补充上市日期、交易类型。行业与主题是本地互斥规则 `theme-1.1`，见 [catalog.py](../stock/etf/catalog.py)。行业分类不等于交易所分类。
- 同一指数两地代码只有在名称也符合时才合并。中证红利质量 931468 与中证全指红利质量 932315 独立统计。部分名称来自[中证指数公开资料](../stock/etf/index_names.json)，其余优先使用交易所名称或直接显示拟合指数代码。无明确唯一目标的放入未分类。截止 12 月 25 日有 18 只主动 ETF 未归入行业，30 只产品缺少唯一可核实指数代码，两类有重叠。
- 较早映射有[510300 上交所公告](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2024-03-29/510300_20240329_7DBJ.pdf)和[159770 深交所披露文件](https://disc.static.szse.cn/disc/disk03/finalpage/2023-01-20/021fef1c-d0de-4302-bbd3-664af623c241.PDF)作为历史锚点。已单列 [159895 终止上市公告](https://www.szse.cn/disclosure/notice/fund/t20261217_624452.html)对应的 12 月 22 日变化。其他历史映射与公司行动需要继续补足。
- 本地交易日历按上交所年度休市安排覆盖 [2024](https://www.sse.com.cn/disclosure/announcement/general/c/c_20231226_5733939.shtml)、[2025](https://www.sse.com.cn/disclosure/announcement/general/c/c_20241223_10767108.shtml)、[2026](https://www.sse.com.cn/disclosure/announcement/general/c/c_20251222_10802507.shtml)、[2027](https://www.sse.com.cn/disclosure/announcement/general/c/c_20261223_10841920.shtml)。新年度需要核验公告再扩展，未承诺处理临时休市。

### 早期资料如何使用

完整名录之前，先按下文各期资料找最近可引用的关系。原有九份单只产品资料包括上文的两只验收样本和下表七只。文件的披露日只是本地据此分类的起点。若较晚的交易所名录可用则优先使用名录。代码与原始链接收录在 [mapping_anchors.json](../stock/etf/mapping_anchors.json)。少数可识别样本不具有全市场代表性。

| 代码 | 可核验的目标 | 公开文件 |
|---|---|---|
| 588060 | 000688 上证科创板50成份指数 | [2026-11-20 产品资料](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-11-20/588060_20261120_FMA0.pdf) |
| 510330 | 000300 沪深300指数 | [2026-05-29 招募说明书](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-05-29/510330_20260529_K795.pdf) |
| 588170 | 950125 上证科创板半导体材料设备主题指数 | [2026-08-31 中期报告](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-08-31/588170_20260831_ADJ2.pdf) |
| 159915 | 399006 创业板指 | [2026-08-11 产品资料](https://disc.static.szse.cn/download/disc/disk03/finalpage/2026-08-11/52fd60bf-a827-4ebb-a46e-c7249227855e.PDF) |
| 515180 | 000922 中证红利指数 | [2026-05-19 产品资料](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-05-19/515180_20260519_2IAI.pdf) |
| 159758 | 931468 中证红利质量指数 | [2026-03-23 产品资料](https://www.chinaamc.com/upload/resources/file/2026/03/23/58e628520a0e417791a0d355508e080b.pdf) |
| 515460 | 932315 中证全指红利质量指数 | [2026-04-01 产品资料](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-04-01/515460_20260401_D7QM.pdf) |

### 补入的历史证据

[历史来源与独立验证](../evidence/historical-map/README.md)收录深交所 [10 月](https://www.szse.cn/market/periodical/month/t20261103_623702.html)和 [11 月](https://www.szse.cn/market/periodical/month/t20261203_624236.html)统计月报、[上交所行业报告](https://etf.sse.com.cn/fundtrends/c/10808765/files/31409f49c20a4ca6944fb4cfd387cff8.pdf)以及单只产品文件。只取基金与目标指数关系、公开日期和有据可查的上市日。月报不提供日份额和每日应披露名单。深市两份月报无法独立确认首次刊发时刻，以网页和附件修改日期次日为保守引用起点，即 11 月 4 日、12 月 4 日。沪市行业报告按 2 月 6 日刊发日引用，部分表格注明原数据来自 Wind。

补入 [15 份沪市公告](../evidence/sh-extension/README.md)与 [561630 产品概要](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-07-24/561630_20260724_6V3S.pdf#page=1)，再合并原有九条证据后，12 月 24 日的 951 只沪市产品中有 93 只有独立历史指数关系，786 只深市产品中有 769 只。对照 12 月 25 日名录，399300、399905、399903 分别是 000300、000905、000903 的另一市场代码。已在[构建工具](../tools/dated_indices.py)记录逐项依据，页面保留原码和归并链接。经核实的全称来自[指数资料](../evidence/index-identities/official.json)。运行 `.\.venv\Scripts\python.exe tools\dated_indices.py` 可离线核对生成结果。历史关系没有独立全量名录的效力，也不能保证期间没有换组。

另外单列 [159528 的终止上市](https://www.szse.cn/disclosure/notice/fund/t20261125_624042.html)和 [159538 的拆分](https://disc.static.szse.cn/disc/disk03/finalpage/2026-07-17/8bdac02e-0812-4000-8448-cdfc3218f314.PDF)。公告发生日期和实际生效日分别保留，查询截止日早于公告时不使用结果公告。进入单只产品可点“核查公告”，默认查询已存区间。新查询须主动点“联网核查”。深市目前仅核标题与原文链接。参见[异动核查和申赎单位](异动核查.md)。

## 本地验收与原始证据

[逐日采集表](../evidence/etf/每日采集核对.csv)列出每批状态、报表总数、实得、页数、模式、修订和摘要。[完整清单](../evidence/etf/manifest.json)列出请求地址、原件 SHA-256、字节数和采集时间。数据库位于 `data/etf/shares.sqlite3`。`STOCK_DATA_DIR` 可指定隔离的数据根目录，库将保存在其 `etf` 子目录。原始响应压缩在库内，无需重新联网。备份前先停止工作台，确保没有更新任务仍在写入。

| 检查 | 本次结果 |
|---|---|
| [B1 两市数值](../evidence/etf/B1.json) | 510300 从 6,780,288.77 增至 6,814,668.77 万份，+34,380.00，+0.5071%。159770 从 583,908.77 增至 587,508.77 万份，+3,600.00，+0.6165% |
| 原始页与数据库 | 2026-11-27 至 12-25 共 21 个交易日，沪深活跃记录 36,239 条。首次 42 批加重复重取 2 批，完整原始响应重解析。最近七个交易日深市整套分页，较早 14 个交易日深市原表与首屏交叉核验 |
| 独立 SQL 验算 | 12 月 24、25 日代码交集 1,737 只，增加 355、减少 401、不变 981。合计增量 12,661,898,900 份，与研究计算的 1,266,189.89 万份一致 |
| [隔离空库实采](../evidence/etf/live-recovery.json) | 先取 23、25 日，中间缺 24 日拒绝计算单日差。按区间只补 24 日两批，再执行请求数为零。强制再取 25 日，活跃行和版本各保持 5,209，启动自动补 6 批，暂停、恢复通过 |
| [深市原表](../evidence/etf/2026-12-25-深市对照原表.xlsx) | 12 月 25 日 40 页、786 只，对照原表全部一致。差异试验见隔离实采记录 `export` |
| [独立进程离线重启](../evidence/etf/offline-restart.json) | 重开上述隔离库，复核 10,401 行，主动强制刷新也进入离线状态，Python 网络审计事件 0 次 |
| [次日离线集成回放](../evidence/etf/next-session-replay.json) | 用 7 个交易日已存档的 287 页还原前后两个交易日。只模拟时钟及名录和净值迟发。15:30 取得份额，15:45 等待，15:50 仅补齐名录及净值，随后跳过周末。全程不联网，不能代替实采证据 |
| [趋势与单日重算](../evidence/etf/trend-check.json) | 统一 12 月 25 日期末名录复看 20 日，全部、A 股、宽基、机器人与智能制造、000300 和 H30590 六种视角，比较样本数、两端值、差值和增幅，600 项一致。可运行 `.\.venv\Scripts\python.exe -m stock.etf.proof --trends` 复验 |
| [离线单元测试](../evidence/etf/tests.txt) | 合成隔离输入覆盖迟发、修订、停采、代理失效、分页变化、单位异常、缺市、跨日、净值和名录边界。模拟输入不进实采库 |

~~~powershell
.\.venv\Scripts\python.exe -m stock.etf.proof
.\.venv\Scripts\python.exe -m stock.etf.proof --restart
~~~

第一条离线重算 B1、校验原始页与当前有效行并重写核对表。第二条在单独进程中读取上次实采验收库，需要保留 `.cache/etf/accept-*` 目录。需要重新从空库联网验收时可显式运行 `.\.venv\Scripts\python.exe -m stock.etf.proof --live`，随后另行运行 `--restart`。每次创建新的隔离目录，将有多轮联网请求并更新验收证据，原业务库不受影响。`--live` 中的固定日期和预期数字只用于验收。

可另行运行 `.\.venv\Scripts\python.exe -m stock.etf.replay`，用业务库内保留的原件在临时空库回放次日时钟和辅助来源迟发情况，不会对业务库写入。

在 Python 中读取任意原始页，页码 0 代表整表源文件。相同产品相同日期未变时保留首次版本与当时的原始页，最近一次成功批次另见清单。失败、隔离、中断不覆盖旧版。

~~~python
from stock import etf
from hashlib import sha256

row = etf.detail("159770", end="2026-12-25")["history"][-1]
body = etf.raw_page(row["batch"], row["page"])
assert sha256(body).hexdigest() == row["sha256"]
print(row["date"], row["raw"], row["raw_unit"], row["current"])
~~~

## 开源、费用与适用范围

本模块使用 Python 3.11、SQLite、[openpyxl](https://pypi.org/project/openpyxl/)（MIT）、[et_xmlfile](https://pypi.org/project/et-xmlfile/)（MIT）和 [defusedxml](https://pypi.org/project/defusedxml/)（PSF）。工作台调度依托 [APScheduler](https://pypi.org/project/APScheduler/)（MIT）。项目依赖和版本由根目录 `uv.lock` 管理。对照过 [AKShare 沪市实现](https://github.com/akfamily/akshare/blob/main/akshare/fund/fund_etf_sse.py)、[深市实现](https://github.com/akfamily/akshare/blob/main/akshare/fund/fund_etf_szse.py)及其 [MIT 许可](https://github.com/akfamily/akshare/blob/main/LICENSE)。沪市封装会把万份换成份，深市封装缺少日期参数。这里直接复用交易所公开报表，保留原始字节和日期参数。

本次使用的公开来源无需账号或 API Key，未发生购买或订阅。数据版权与开源组件许可分开。按[上交所网站声明](https://www.sse.com.cn/home/legal/)、[深交所相关声明](https://www.szse.cn/application/laws/index.html)及各补充来源条款，仅在个人本地研究场景使用。外部服务可能变更字段、延迟发布或限制访问，失败会保留本地版本。周更资料只由[单独的周末对照](weekly.md)使用，日度采集、估算、分组和验收均不读取周更文件。
