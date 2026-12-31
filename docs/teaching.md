# 历史检验 · 学会区分画线、价格与模拟收益

图表里的「历史检验」按**信号确认日**统计。选一行，查看最近的例子，点「从确认日回放」回到当时的图。重新进入案例会固定行情版本、日周周期、锚点口径和确认日。先写下预计会发生什么、什么情况算看错，再逐根验证。所有例子取自本地历史，未联网调用模型。

## 第一次练习

先打开 [159770 在 9 月 15 日的图](../evidence/teaching/line-on-confirmation.svg)。9 月 4 日的 0.980 和 9 月 11 日的 1.044 分别在 9 月 8 日、9 月 15 日确认。第二点确认时，支撑线为 1.0696，当日收盘 1.078。两个点相隔 5 个交易间隔，向右每根加 0.0128。约定收盘严格低于线值才算失效。

[查看之后 5 根的复盘图](../evidence/teaching/line-after-failure.svg) · [逐日线值和收盘核算](../evidence/teaching/line-after-failure.json)

| 日期 | 收盘 | 当日线值 | 可以确认的事实 |
| --- | ---: | ---: | --- |
| 09-16 | 1.118 | 1.0824 | 最低 1.080，盘中越线后收回 |
| 09-17 | 1.137 | 1.0952 | 收在线上方 |
| 09-18 | 1.138 | 1.1080 | 收在线上方 |
| 09-19 | 1.106 | 1.1208 | 首次收盘跌破，原线保留 |
| 09-22 | 1.126 | 1.1336 | 走满 5 根，相对确认日收盘仍上涨约 4.45% |

“这条线能否守住”和“第五根相对起点涨没涨”是两个问题。9 月 19 日可以知道线已经失效，但当时不能知道第五根的收盘。该日案例会列出失效记录，完整观察的总数仍不包含它。固定日期练习入口从 9 月 16 日开始，案例入口回到更早的第二点确认日。

## 比较三个指标

- [EMA 13 上穿 21](../evidence/teaching/ema-cross.svg) 的例子出现在 7 月 14 日。前一根两线之差约 −0.000150，本根变为 +0.001028。随后 5 根末值变化约 +3.72%。[两根的实际读数](../evidence/teaching/ema-cross.json)可用于逐项核对。
- [MACD 的 DIF 底背离](../evidence/teaching/dif-divergence.svg)和 [RSI 14 底背离](../evidence/teaching/rsi-divergence.svg)同时出现过。6 月 3 日至 10 日的两个同类低点从 0.852 降到 0.850，两个日期的 DIF 升高，RSI 也从 40.236 升到 43.097。这两个读数取自相同价格拐点，不另挑指标的局部最低点。6 月 12 日才确认，随后 5 根末值约下跌 1.86%。[DIF 读数](../evidence/teaching/dif-divergence.json)和 [RSI 读数](../evidence/teaching/rsi-divergence.json)来自同一段价格，不能当成两份独立证据。

## 哪些样本进入分母

默认观察确认日后 5 根，日线按观测日、周线按已结束周计。日期有明确可知日时必须等到披露，缺失披露证据的历史按事后重建处理。周末净值归入下一个周五结束的窗口，不改变刚结束的周线。集中补录时无法在确认日单独复现的旧候选记为 `excluded`。回看起日只过滤确认日，之前的行情仍为指标预热和锚点选择提供依据。

- `count` 为已确认且可按原日重看的候选，分为完整 `complete` 与未满窗口 `pending`。涨跌和平盘、中位变化按整段完整样本计算。
- `invalidated` 包含完整样本中从确认当根起观察到的首次失效。确认当根已经失效的 `immediate` 无法再作为有效候选跟踪，因此 `eligible = complete − immediate`，`failed = invalidated − immediate`。后续失效率为 `100 × failed / eligible`，分母为零时留空。
- `nonoverlap` 先保留最早的有效完整样本，再保留下一个确认日晚于上一窗口末值可知日的样本。该检查能减少观测重叠，不能消除同一市场与指标之间的相关性。
- [447 根练习行情](../evidence/teaching/all-demo.json)截至 2025-11-07 有 52 条已确认支撑线，其中 51 条走满窗口，1 条确认当根已失效，其余 50 条中的 21 条在之后 5 根内失效。去除重叠窗口后为 16 / 38。[723 根未复权日线](../evidence/teaching/all-159770.json)截至 2026-12-25 对应结果为 34 / 87，去重叠后为 23 / 63。区间和序列口径不同，比例不能直接用于预测下一次，也不能代替计费和处理分红后的策略实验。

## 复现与跨 Agent 调用

在项目根目录打开 PowerShell。命令中的 `--limit` 仅限制展示案例数，统计始终包含所选范围的全部适用样本。

```powershell
.\stock.cmd examples SZ.ETF.159770.CASE --asof 2025-09-15 --key support --limit 1
.\stock.cmd examples SZ.ETF.159770.CASE --asof 2025-09-22 --key support --limit 1
.\stock.cmd examples SZ.ETF.159770.CASE --asof 2025-06-19 --key rsi_bull_divergence --limit 1
.\stock.cmd examples SZ.ETF.159770 --asof 2026-12-25 --period week --basis body --limit 1
.\.venv\Scripts\python.exe -m pytest tests/test_teaching.py -q
.\.venv\Scripts\python.exe -B evidence\teaching\recheck.py
```

使用 Python 时可以只把 `replay` 交给练习端。它不含观察结果，回到图表后需另行前进才会看见后续行情。

```python
from stock import research, teaching

lab = teaching.examples("SZ.ETF.159770.CASE", "2025-09-22", key="support", limit=1)
request = lab["rows"][0]["cases"][0]["replay"]
blind = research.chart(**request)
print(blind["actual"], blind["lines"]["support"]["value"])
```

可选键有 `support`、`resistance`、`ema_up`、`ema_down`、`macd_up`、`macd_down`、`bull_divergence`、`bear_divergence`、`rsi_bull_divergence` 和 `rsi_bear_divergence`。观察长度为 1 至 60 根，最近案例为每类 1 至 20 条。选点 `wick` 使用影线，`body` 使用实体边缘，`close` 使用收盘。净值或只有点位的序列自动使用末值。

[30 项专项测试](../evidence/teaching/pytest.txt) · [八组 CLI、Python 与接口一致性](../evidence/teaching/api-vs-cli.json) · [四个本地标的日周复盘及耗时](../evidence/teaching/replay-check.json) · [209 次重放核验](../evidence/teaching/recheck.json) · [五张离线图形边界检查](../evidence/teaching/layout.json)

验收分别使用隔离冷启动库和本地行情库。隔离库只装入真实教学快照和核对过的 159770 未复权行情，未复制个人笔记或交易记录。重测脚本按本地库保存的行情版本核验。若重建了全部数据或改变了算法，需先核对相应数据版本与规则。
