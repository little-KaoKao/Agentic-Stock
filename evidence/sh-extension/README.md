# 补查沪市历史 ETF 跟踪关系

**截至 2026-12-24，沪市日表的 951 只 ETF 中，能核对历史跟踪关系的从 77 只增至 92 只。还有 859 只没有这类依据。** 本批补入 15 只，涉及 13 个指数。工作台另有 12 月 25 日的完整市场名录，未用它补写更早日期。

[逐只核验结果](candidates.json) · [逐日覆盖及新增产品的份额差](coverage.json) · [取证清单](manifest.json) · [离线复算结果](checks.json) · [8 项反例测试](negative-results.txt) · [上一批资料](../historical-map/README.md)

## 为什么先查这 15 只

我先看沪市相邻两天同一产品的份额相差多少，优先查变动幅度较大的产品，再核对红利、通信和半导体等容易混淆的名称。2026 年 11 月 27 日至 12 月 24 日共 20 个交易日，形成 19 对相邻交易日、17,906 个两端都有原始数的产品日差。先逐只取差额的绝对值再相加，得到 3,183.07534 亿份。只把两端都有历史跟踪关系的产品计入覆盖量。

| 可核对的范围 | 12 月 24 日产品数 | 区间日差绝对值合计 | 占同口径沪市总和 |
|---|---:|---:|---:|
| 补查前 | 77 | 1,246.395 亿份 | 39.16% |
| 补查后 | 92 | 1,953.351 亿份 | 61.37% |

这里每一笔减少也作正数，同一产品可跨日重复出现。这个量只衡量历史资料覆盖了多大的份额变动幅度。它不能用于计算净增、资金流或资金身份。先看异动再选样会偏向这一段历史的大变化，样本内结果不能推算今后覆盖率。未据此确认全部产品在整个期间未换标、折算或拆分。

### 可直接核对的例子

- 12 月 24 日，563360 与 563800 分别减少 16,800 万份和 32,100 万份。两份公告都明确指向中证 A500。仅这两只合计减少 4.89 亿份，不能代表该指数的全部产品。
- 588710 与 589020 合计增加 1.04 亿份，均明确指向上证科创板半导体材料设备主题指数 950125。588200 减少 0.63 亿份，跟踪的是上证科创板芯片指数 000685。产业主题相近，在跟踪指数层面要分开统计。
- 515880 的通信设备指数与 515050 的 5G 通信主题指数也不同。两份公告里的扩位简称都带有“通信”，仅凭简称容易误并。

## 同代码跨市合并回归

[最初的异常](same-code-before.json)发生在两市拥有同一个指数代码、只有一边披露了可校验全名时。12 月 24 日有 10 个代码同时显示为两组。当前版本按代码聚合，当日能找到唯一名称依据时才补全占位名，保留原标签和名称的独立证据。

| 12 月 24 日 | 原沪市子集 · 万份 | 原深市子集 · 万份 | 合并后可比只数 | 跨市日差 · 万份 |
|---|---:|---:|---:|---:|
| 000510 中证 A500 | −48,900 | −8,400 | 22 | −57,300 |
| 000852 中证 1000 | −63,200 | +107,000 | 9 | +43,800 |
| 932315 中证全指红利质量 | −200 | +100 | 2 | −100 |

上表只反映已核到的两市产品，缺少历史关系的部分可能改变结论。这里的测试范围扩展到 12 月 25 日，以验证正式名录到来时优先采用当日记录。[复验结果](integration.json)覆盖 21 日中的 309 次产品日期匹配、1,103 次同代码名称引用和 20 对相邻日期的 6,207 个指数分组。逐项检查了样本数和日差，未再发现同代码拆组。通过 159202 另验名称时点，12 月 4 日保留占位名，12 月 7 日才显示恒生互联网科技业指数。

## 公告与可用时点

第一列跳到基金管理人在上交所披露的 PDF 目标页。最后一列可核对指数代码。表中采用当时文件中的简称，后来更名的产品现在可能显示不同名称。

| 交易代码与公告中的名称 | 公告送出日 | 本地使用下限 | 核对后的指数名称 | 指数代码 |
|---|---|---|---|---|
| [510310 · 沪深300ETF易方达](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-05-19/510310_20260519_8PKW.pdf#page=2) | 2026-05-19 | 2026-05-19 | 沪深300指数 | [000300](https://www.csindex.com.cn/csindex-home/indexInfo/index-basic-info/000300) |
| [510500 · 南方中证500ETF](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-02-25/510500_20260225_QHSZ.pdf#page=2) | 2026-02-25 | 2026-02-25 | 中证小盘500指数 | [000905](https://www.csindex.com.cn/csindex-home/indexInfo/index-basic-info/000905) |
| [512480 · 半导体ETF国联安](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-05-15/512480_20260515_7GY6.pdf#page=2) | 2026-05-15 | 2026-05-15 | 中证全指半导体产品与设备指数 | [H30184](https://www.csindex.com.cn/csindex-home/indexInfo/index-basic-info/H30184) |
| [512800 · 华宝中证银行ETF](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2025-07-05/512800_20250705_C0UK.pdf#page=1) | 2025-07-05 | 2025-07-19 | 中证银行指数 | [399986](https://www.csindex.com.cn/csindex-home/indexInfo/index-basic-info/399986) |
| [513330 · 恒生互联网ETF](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-03-31/513330_20260331_T3DD.pdf#page=11) | 2026-03-31 | 2026-12-05 | 恒生互联网科技业指数 | [HSIII](https://www.hsi.com.hk/content/dam/wpb/hsil/index/index_catalogue_sc.pdf#page=10) |
| [515050 · 通信ETF华夏](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-01-12/515050_20260112_2B1L.pdf#page=1) | 2026-01-12 | 2026-01-12 | 中证5G通信主题指数 | [931079](https://www.csindex.com.cn/csindex-home/indexInfo/index-basic-info/931079) |
| [515450 · 红利低波50ETF南方](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-11-27/515450_20261127_N6H9.pdf#page=2) | 2026-11-27 | 2026-11-27 | 标普中国A股大盘红利低波50指数 | [SPCLLHCP](https://www.spglobal.com/spdji/zh/documents/methodologies/methodology-sp-low-volatility-high-dividend-indices-chinese.pdf#page=22) |
| [515880 · 通信ETF国泰](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-03-19/515880_20260319_6M3M.pdf#page=2) | 2026-03-19 | 2026-03-19 | 中证全指通信设备指数 | [931160](https://www.csindex.com.cn/csindex-home/indexInfo/index-basic-info/931160) |
| [560010 · 中证1000ETF广发](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-01-06/560010_20260106_R26Y.pdf#page=1) | 2026-01-06 | 2026-01-06 | 中证1000指数 | [000852](https://www.csindex.com.cn/csindex-home/indexInfo/index-basic-info/000852) |
| [563300 · 中证2000](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2023-09-18/563300_20230918_6HSS.pdf#page=1) | 2023-09-18 | 2025-07-19 | 中证2000指数 | [932000](https://www.csindex.com.cn/csindex-home/indexInfo/index-basic-info/932000) |
| [563360 · A500ETF华泰柏瑞](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-03-18/563360_20260318_PU23.pdf#page=2) | 2026-03-18 | 2026-03-18 | 中证A500指数 | [000510](https://www.csindex.com.cn/csindex-home/indexInfo/index-basic-info/000510) |
| [563800 · 中证A500ETF龙头](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2025-06-24/563800_20250624_DOE8.pdf#page=2) | 2025-06-24 | 2025-07-19 | 中证A500指数 | [000510](https://www.csindex.com.cn/csindex-home/indexInfo/index-basic-info/000510) |
| [588200 · 科创芯片ETF嘉实](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-08-31/588200_20260831_JVNH.pdf#page=10) | 2026-08-31 | 2026-08-31 | 上证科创板芯片指数 | [000685](https://www.csindex.com.cn/csindex-home/indexInfo/index-basic-info/000685) |
| [588710 · 科半导体](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2025-06-05/588710_20250605_UEJH.pdf#page=2) | 2025-06-05 | 2025-07-19 | 上证科创板半导体材料设备主题指数 | [950125](https://www.csindex.com.cn/csindex-home/indexInfo/index-basic-info/950125) |
| [589020 · 科创半导体设备ETF鹏华](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-08-28/589020_20260828_Q9LD.pdf#page=13) | 2026-08-28 | 2026-08-28 | 上证科创板半导体材料设备主题指数 | [950125](https://www.csindex.com.cn/csindex-home/indexInfo/index-basic-info/950125) |

程序从原始 PDF 核对基金代码、简称、上市交易所、上市日、送出日和明确跟踪目标。基金名称与业绩比较基准单独出现时，不足以确定目标。12 只采用产品资料概要，513330 采用 2025 年年报，588200 和 589020 采用 2026 年中报。PDF 页数从文件首页算起。

- 以送出日、原件服务器最后修改次日和指数标识资料的可用日期中较晚者为下限。部分旧公告在服务器重新上传，故本地采用日会比送出日晚。这个下限只为保守重建历史，并非首次跟踪日，也不能证明当年交易时点已经取得过文件。
- 中证指数基本信息为本次保存的官方接口响应，核对同名目标代码及指数发布日期。基金与指数的对应关系始终取自有日期的公告。历史名称与代码是否历次变更仍可能需要补查。510500 公告写“中证500指数”，接口给出简称“中证500”、全称“中证小盘500指数”。
- 513330 年报写香港恒生互联网科技业指数，业绩比较基准中也出现恒生互联网科技业指数。恒生指数目录第 10 页为 2026 年 11 月 30 日版，服务器最后修改于 12 月 4 日。本地取 12 月 5 日为下限。12 月 7 日与 4 日的比较不计入该产品，12 月 8 日与 7 日的比较才计入。
- 515450 公告第 2 页明确给出跟踪目标。标普道琼斯 2026 年 3 月中文版编制方法第 22 页列明人民币价格代码 SPCLLHCP、总收益代码 SPCLLHCT。已通过检索工具查读[标普原文](https://www.spglobal.com/spdji/zh/documents/methodologies/methodology-sp-low-volatility-high-dividend-indices-chinese.pdf#page=22)。项目代理下载该文件返回 HTTP 403，保留[必要字段与页码](sp-reference.json)。离线可重读基金原件，无法独立重读标普原件。

## 来源排除和离线复验

[上交所基金列表](https://etf.sse.com.cn/fundlist/)的另一组报表 `COMMON_JJZWZ_JJLB_L` 返回上市日和指数名，测试页没有对应统计日。[市场数据](https://etf.sse.com.cn/marketdata/)的 `COMMON_JJZWZ_SCSJ_CJGK_JJCPMXB_L` 本次没有返回产品记录。两次均请求 12 月 24 日，未将其用作历史跟踪证据。此处只说明这两次查询结果，不排除交易所另有历史接口。

在项目根目录运行以下命令，无需额外依赖。校验程序只读正式日表，结果写在本目录。前两条复核原件和反例，第三条复核工作台合并结果。若以后缺失或修订了这些数据，复算值可能改变。

~~~powershell
.\.venv\Scripts\python.exe -B .\evidence\sh-extension\verify.py
.\.venv\Scripts\python.exe -B .\evidence\sh-extension\check_negative.py
.\.venv\Scripts\python.exe -B .\evidence\sh-extension\integration.py
~~~

[integration.py](integration.py) 让工作台仅访问只读数据库。在应用判定为可比的逐只明细上，按指数代码对交易所两端的整数份额独立求差汇总，核对工作台返回的万份日差。原始 77 只的对照取自此前的基金公告、行业发展报告与原始锚点。这个对照不读取新增的 15 条记录，也不使用 12 月 25 日名录。

[verify.py](verify.py) 先核对 [manifest.json](manifest.json) 并校验本地原件摘要，再调用 [extract.py](extract.py) 定位已核对版本的关键原文。该读法只针对本批原件，不处理任意上传文件。[反例测试](check_negative.py) 覆盖相似指数混用、以业绩基准页代替实际跟踪说明、错送出日、跨越使用时点、混用总收益代码、基金代码错配、指数来源错配和清单被改。

`sources/` 中以 `.gz` 留存的公开资料仅供本人本地复核。不自动更新，不上传，不建议随报告转发。分享研究时请使用原链接、页码和必要的事实数据。
