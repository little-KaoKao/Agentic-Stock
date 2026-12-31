# 沪市七只 ETF 的历史单位净值补样

**2026-11-27 至 12-25 共 21 个交易日，七只各 21 条。** [候选记录](candidates.json)共 147 条，12 月 24、25 日的 14 条与已存日表一致，补充此前 19 日的 133 条。保留重叠记录供核对，合入时同一品种同一天只计一次。此次仅取七只产品的历史曲线，[全市场历史批量表仍未核实](../old-nav-sh/README.md)。

以下单位均为元/份。表中链接指向天天基金公开原件，原件随时间更新，本地快照在 `public/代码.js.gz`，取数日期为北京时间 2026-12-27。

| 代码与名称 | 11 月 27 日 | 12 月 23 日 | 12 月 24 日 | 12 月 25 日 |
| --- | ---: | ---: | ---: | ---: |
| [510300 沪深300ETF华泰柏瑞](https://fund.eastmoney.com/pingzhongdata/510300.js) | 4.1397 | 4.0072 | 4.0073 | 3.9802 |
| [588060 科创50ETF广发](https://fund.eastmoney.com/pingzhongdata/588060.js) | 0.8548 | 0.7911 | 0.8017 | 0.7838 |
| [510500 中证500ETF南方](https://fund.eastmoney.com/pingzhongdata/510500.js) | 6.3512 | 6.4177 | 6.4532 | 6.3597 |
| [510880 红利ETF华泰柏瑞](https://fund.eastmoney.com/pingzhongdata/510880.js) | 3.3967 | 3.4797 | 3.4550 | 3.4668 |
| [515180 红利ETF易方达](https://fund.eastmoney.com/pingzhongdata/515180.js) | 1.3588 | 1.3881 | 1.3804 | 1.3861 |
| [561630 红利质量ETF华泰柏瑞](https://fund.eastmoney.com/pingzhongdata/561630.js) | 0.9679 | 1.0083 | 1.0030 | 1.0083 |
| [588000 科创50ETF华夏](https://fund.eastmoney.com/pingzhongdata/588000.js) | 1.4229 | 1.3197 | 1.3370 | 1.3073 |

## 来源限制和交叉核验

天天基金脚本开头均带有“测试数据”注释，所取数组旁有“单位净值走势”标记。仅作第三方公开曲线补样。数值比对支持局部可靠性，未逐只逐日与基金管理人核对，也不能证明每一个净值在当天已公开。净值日期和本地抓取时间分开保留。

- 代码 `fS_code`、名称 `fS_name` 均与 12 月 25 日上交所名录一致，21 个交易日的份额原件均有对应代码和场内简称。名称及类别供事后核对。未将当前名录当作更早的跟踪指数依据。
- `Data_netWorthTrend[].x` 取北京时间的净值日期，`y` 保留十进制单位净值，排除 `Data_ACWorthTrend` 累计净值、二级市场收盘价和盘中参考净值。12 月 24、25 日与[天天基金日表](https://fund.eastmoney.com/cnjy_dwjz.html)及本地 `nav_batches` 相符。两张表属于同一供应商。
- [华夏基金 588000](https://www.chinaamc.com/product/fundLishijingzhi.do?fundcode=588000) 11 月 30 日至 12 月 25 日 20 条、[广发基金 588060](https://www.gffunds.com.cn/funds/?fundcode=588060) 12 月 21 至 25 日 5 条均相符。[510300](https://www.sse.com.cn/disclosure/fund/etflist/detail.shtml?fundid=510300) 和 [588060](https://www.sse.com.cn/disclosure/fund/etflist/detail.shtml?fundid=588060) 的上交所申赎清单 12 月 25 日公告，净值对应 12 月 24 日，两项均一致。共 27 次外部核对，去重后为 26 个产品日期组合，其余未独立核实。
- 区间内 147 条 `unitMoney` 均为空。每条以相邻净值复算涨跌幅，与 `equityReturn` 差异均在 0.005 个百分点以内。11 月 27 日使用 11 月 26 日作前值。区间外可识别分红和拆分标记，部分原文缺少金额，未尝试据此还原派现金额。无标记不能证明没有公司行动。
- 以上数据不能确认真实资金流、交易者身份或现金分红金额。跨期回放还需逐日披露时间和当时可见的修订版本。

## 离线复核

项目根目录下执行。原件只读，结果只写本证据目录。

```powershell
.\.venv\Scripts\python.exe -X utf8 -B .\evidence\old-nav-focus\verify.py
.\.venv\Scripts\python.exe -X utf8 -B .\evidence\old-nav-focus\check_negative.py
.\.venv\Scripts\python.exe -X utf8 -B .\evidence\old-nav-focus\mapping\verify.py
```

[核验结果](checks.json)含逐品种核对、区间外最近一次事件及独立比对清单。[12 项测试](negative-tests.txt)包含错码、重复日期、联接基金混入、净值列混用等情况。[取数清单](manifest.json)记录原始 URL、时间、字节数、解压后的 SHA-256 和本地路径。[交叉核对清单](references.json)指向项目已有证据。取数脚本 `sample.py` 使用现有本机代理及公开 HTTPS 白名单，每只一次，间隔超过 3 秒。有原件时拒绝重新取数。解析仅读 JSON 字面量，始终不执行远程脚本。

独立的 [561630 跟踪关系证据](mapping/README.md)使用上交所带日期的基金产品资料概要和中证指数原件。
