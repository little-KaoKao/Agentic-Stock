# 沪市 ETF 成交核验

2026-11-27 至 2026-12-25，取本地份额库有记录的 21 个交易日，逐日核验 510300、510500、510880、515180、561630、588000。共 126 项，覆盖这一固定样本。其他产品或日期未采集时保持空白。

## 510300 的两个交易日

下表前两列数据来自[上交所 ETF 基本信息页的成交统计](https://www.sse.com.cn/assortment/fund/list/etfinfo/basic/index.shtml?FUNDID=510300)。期末份额来自另行采集的上交所 ETF 份额表。

| 交易日 | 当日成交量（万份） | 当日成交金额（万元） | 期末份额（万份） | 腾讯不复权日线原值 | 交易所成交量减去腾讯原值 × 100（份） |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2026-12-24 | 208217.54 | 833964.32 | 6780288.77 | 20809346 | +1240800 |
| 2026-12-25 | 93718.43 | 374646.58 | 6814668.77 | 9364673 | +717000 |

12 月 25 日份额比前一交易日增加 34380 万份，同日买卖共成交 93718.43 万份。二级市场交易可反复转手，不能从成交量倒推出份额增减，也不能将成交金额视为资金净流入。

腾讯 `day[5]` 乘 100 仅用于比较数量级。在 126 项对照中，561630 的 21 天相等，另 5 只的 105 项均小于上交所换算值。最大差额出现在 12 月 24 日的 588000，达 160331700 份。 成交口径差异的具体原因没有验证，保留差额，不将这个比例用于填空、统一换算或判定哪一方错误。

## 字段和原件

- [页面加载的上交所脚本](https://www.sse.com.cn/xhtml/home/2021public/querySearch/search_fund_2021.js) 在 `filtersArrDate` 筛选日表。核对 `DATE_TYPE=D`、`SEC_CODE`、`TX_DATE` 和单日极值字段。原始 `TRADE_VOL` 为万份，`TRADE_AMT` 为万元。用十进制各乘 10000 得到份和元，原表至多两位小数，换算后不能声称精确到个位。
- [candidates.json](candidates.json) 提供逐日成交数据、原始字符串、单位、链接、抓取时间和 SHA-256。[manifest.json](manifest.json) 固定全部文件摘要。原件在 `sources/d-代码-日期.json.gz`，摘要针对解压后的响应内容。
- [tencent.json](tencent.json) 锁定本地腾讯不复权日线版本及原件摘要。[comparison.json](comparison.json) 可逐日查看两种原值、差额、收盘价和期末份额。

## 排除的来源

- [旧版成交概况](https://www.sse.com.cn/assortment/fund/list/etfinfo/turnover/index.shtml?FUNDID=510300) 的 510300 两个交易日日表均无 id，量额为零，历史信息末日仍为 2022-02-25。见 `sources/510300-日期.json.gz`。不能据此认定当日零成交。
- [每日基金情况](https://www.sse.com.cn/market/funddata/overview/day/) 按基金类别汇总，无法拆分至每只 ETF。在基本信息成交统计接口试查 12 月 24 日，代码留空返回错误，六个代码合并返回空表。见 `sources/daily-test.json.gz` 和 `sources/six-test.json.gz`。
- 上交所 `fund.js` 的 `etfprice` 使用实时行情列表，未提供历史日期选项，其服务主机和端口超出本次许可范围，未访问。尚无经核实能批量取回全沪市逐只历史成交量额的来源。

## 离线复核

在项目根目录执行，仅读取项目内的两份 SQLite 数据库和本地原件。脚本会重建本目录中的核验结果和候选记录，不写业务库。

```powershell
.\.venv\Scripts\python.exe -X utf8 -B .\evidence\volume-sh\verify.py
.\.venv\Scripts\python.exe -X utf8 -B .\evidence\volume-sh\check_negative.py
```

[checks.json](checks.json) 记录主流程结果。核验包含逐条核对腾讯收盘价、成交金额与高低价的数量级相容性及原件摘要。[negative-tests.txt](negative-tests.txt) 记录另 13 项测试，包括错日期、重复、空量、月表混入和摘要不符。测试只在内存中改动副本。采集辅助脚本 `grab.py` 限于固定窗口，经 `stock.network` 代理访问上交所 HTTPS，已存原件不会覆盖，离线复核无需运行。仅供本地个人查证。
