# 沪市 ETF 历史单位净值来源核查

**本次未核实到可按日批量回补 2026-11-27 至 12-23 的沪市 ETF 单位净值来源。** 19 个交易日共 17,906 条已存份额记录。本次接受历史批量净值 0 条，未写入业务库。这个结论仅限本次查到并核对的公开入口。

## 为什么不能直接补

| 公开入口 | 实际核验 | 用途边界 |
| --- | --- | --- |
| [上交所 ETF 规模](https://www.sse.com.cn/assortment/fund/list/etfinfo/scale/) | 逐一读取原有 19 份全市报表，每行只有日期、代码、简称、序号、类型、总份额 | `TOT_VOL` 不能作单位净值 |
| [天天基金场内交易基金单位净值](https://fund.eastmoney.com/cnjy_dwjz.html) | 库内这版的两列日期是 12 月 25 日、24 日，按 `stock/etf/nav.py` 重新解析并核实表头 | 当前快照不包含 12 月 23 日及以前 |
| [上交所 ETF 申购赎回清单](https://www.sse.com.cn/disclosure/fund/etflist/) | 跨市场股票 ETF 类别 03 首屏 25 条，页面报总数 528 条。列表有单位净值及最新公告日，无净值日期列 | 可做近期交叉核对，未验证历史按日回查 |
| [上交所上市开放式基金净值](https://www.sse.com.cn/assortment/fund/lof/netvalue/) | 提交 12 月 23 日，首屏 25 条均返回该估值日期，报总数 112 条。这 25 个代码与当日 948 只沪市 ETF 交集为 0 | 页面实际选项为 LOF，不能据此补 ETF |
| [华夏 ETF 申赎清单](https://www.chinaamc.com/jgb/zszq/etfssqd/?type=new)和[华泰柏瑞清单](https://www.huatai-pb.com/etf-list-search/) | 前者查询要求基金代码与日期，后者页面列出 70 个产品明细入口 | 未发现面向整日全市场的批量表。未遍历产品 |

## 上交所清单有一天的日期差

[510300 清单详情](https://www.sse.com.cn/disclosure/fund/etflist/detail.shtml?fundid=510300)载明 `TRADING_DAY=20261225`，`PRE_TRADING_DAY=20261224`。按[官方显示脚本](https://www.sse.com.cn/xhtml/home/2021public/querySearch/search_fundInformation_2021.js)中 `info1` 的表头，基金份额净值 `NAV=￥4.0073` 属于 12 月 24 日。应排除最小申赎单位的净值 `NAVPERCU`、盘中参考净值 IOPV 和收盘价。

为检验能否取得 12 月 23 日的净值，仅对该类别首屏做一次对照，在公开列表请求中加入返回字段 `TRADING_DAY=20261224`。网页没有提供这个日期筛选项。对照响应与默认响应逐字节相同，25 条均返回 12 月 25 日公告。其 25 个净值与本地天天基金 12 月 24 日的单位净值全部一致，与 12 月 25 日的单位净值一致的有 0 个。仅 510300 另外核了清单详情，不能把样本中的一天差推广至所有产品和日期。见 `sources/pcf-cross.json.gz` 和 `sources/pcf-date-control.json.gz`。

## 单只基金可核查的反例

[华夏基金 588000 历史净值页](https://www.chinaamc.com/product/fundLishijingzhi.do?fundcode=588000)的 12 月 23 日单位净值为 **1.3197**，累计净值为 0.9165，[上交所收盘价](https://www.sse.com.cn/assortment/fund/list/etfinfo/basic/index.shtml?FUNDID=588000)为 1.317。管理人 12 月 24、25 日单位净值分别为 1.3370、1.3073，两天均与本地天天基金快照一致。此处仅验证一个产品的字段含义，不用于批量回填。

## 离线复核

在项目根目录执行以下命令。

```powershell
.\.venv\Scripts\python.exe -X utf8 -B .\evidence\old-nav-sh\verify.py
```

[核验结果](checks.json)区分证据核验通过与是否有可靠历史批量来源。[原件清单](manifest.json)记录公开链接、抓取时间及解压后 SHA-256。新原件在 `sources/`，原有证据复用 `evidence/volume-sh/sources/`、`evidence/disclosures/snapshots/` 和只读的 `data/etf/shares.sqlite3`。核验不会发送网络请求。采集工具 `collect.py` 仅用于记录本次有限的公开采样，经现有本机代理访问白名单 HTTPS，不自动回退直连。
