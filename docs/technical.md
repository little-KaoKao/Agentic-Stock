# 从两个低点到一次可验证的判断

打开 [9 月 16 日示范图](../evidence/technical/2025-09-16.svg)。每根红色空心蜡烛表示收盘高于开盘，绿色实心相反。先找两次局部低点。影线最低价必须严格低于左右各两根，右侧的两根走完才能确认。图上蓝线连接低点，橙线连接高点，虚线按每根相同的价格差延伸。右侧的模拟线可以被下一根推翻。

**先写条件。** 机器人 ETF 159770 的 9 月 4 日低点 0.980 在 9 月 8 日确认，9 月 11 日低点 1.044 到 9 月 15 日才确认。两点相隔 5 个交易间隔，每根抬高 0.0128。9 月 16 日的线值为 1.0824，当日最低 1.080 后收回到 1.118。若约定收盘严格跌破才失效，盘中触线或者收盘恰好相等都不算。把这个条件写下后再打开 [9 月 19 日复盘图](../evidence/technical/2025-09-19.svg)。

**换一种选点会怎样。** 在同一截止日改用实体下沿，按同样的严格极值规则，自动连接的是 8 月 15 日和 8 月 28 日，9 月 2 日已跌破。用收盘选点则连接 8 月 27 日和 9 月 4 日。三组结果保存于 [核算记录](../evidence/technical/calculations.json) 的 `basis_comparison`。记录理由后固定选点，避免事后只挑没跌破的画法。

**技术信号也会失败。** 6 月 3 日与 6 月 10 日的两个低点从 0.852 降到 0.850，同期 DIF 却抬升。6 月 12 日才确认出现底背离候选，之后 5 根的末值相对确认日约跌 1.86%。单个例子不能代表长期表现。相邻事件的观察窗口会重叠，来自同一组价格的信号也会相关。

## 复现

使用项目根目录的 PowerShell 运行 `.\.venv\Scripts\python.exe -m pytest tests/test_technical.py -q --basetemp=.cache/technical/pytest`。可查看 [专项测试记录](../evidence/technical/pytest.txt) 与 [Edge 离线文字边界检查](../evidence/technical/layout.json)。复用 Python 函数的最小示例如下。

```python
import json
from pathlib import Path
from stock.technical import analyze, svg, study

raw = json.loads(Path("个人文件背景/链接资料/专题/01-画线/练习行情.json").read_text("utf-8-sig"))
bars = [dict(zip(("date", "open", "close", "high", "low", "volume"), p)) for p in raw["prices"]]
result = analyze(bars, "2025-09-16", freeze="2025-09-16")
print(result["summary"], result["lines"]["support"]["anchors"])
print(study(result, horizon=5)["rows"])
drawing = svg(result, "159770 机器人 ETF", "腾讯证券 · 本地练习行情", "前复权请求 · 事后重建")
Path("reports/练习复现.svg").write_text(drawing, encoding="utf-8")
```

- `asof` 是上海日期，默认收盘后查看。记录给出 `available_date` 时按该可知日过滤，否则按所属日事后重建。前复权历史不能证明当时确实能取得同一序列。原素材的 447 根行情只覆盖 2024-01-02 至 2025-11-07。
- `period="week"` 以周五为界汇总当时可知的记录，周五结束才接纳当周。周六或周日另发的期末净值归入下一周，避免改写已冻结的周五。长假、迟发或停牌时末条交易日可能早于周五。无法从缺行断定是否漏报，不补造交易日。冻结日期 `freeze` 限制锚点和可见信息，迟发的冻结日前数据不会改变原图。回退到冻结日以前时按更早的截止日重新计算。
- `basis` 可选影线 wick、实体边缘 body 或收盘 close。水平区来自近 120 根中最近一对同类拐点，价差不超过较低价的 `zone_pct` 百分比，默认 1.5%。区域边界直接取两点的价格。支撑失效按收盘严格跌破下沿，压力失效按收盘严格突破上沿，均从第二点确认开始检验。无法从区域得知持有人成本。
- 每日净值只传 `date` 和 `close`，画折线，KDJ 留空。只有点位的指数可传 `price_only=True, price_label="全收益点位"`，仍用折线。图层参数 `layer` 可选 bare、ema、long、boll，副图 `oscillator` 可选 macd、kdj、rsi、none。用 `show_auto=False` 隐藏示范，`show_zones=True` 展开自动区域。手绘参数示例为 `drawings=[{"type":"line","points":[{"date":"2025-09-04","price":0.98},{"date":"2025-09-11","price":1.044}]}]`，区域将 line 换为 zone。任一点尚不可见时整条手绘隐藏。
- `study` 从确认日之后第 1 根数到第 5 根，按确认时该根的收盘或净值与期末值计算涨跌百分比。观察期不足记为 pending，未计入统计。支撑与压力按确认当根起统计失效。价差观察没有成交、费用和交易规则假设。

## 自己先画，再复核

在图表中选择“两点线”或“水平区”。完成后点“核对手绘”，切换支撑、压力，查看锚点与当日高低点是否一致、作画时有无确认依据、首次盘中越过和首次收盘越界。可以只按自己的价格画。观察日不详，或迟报数据使当时的点间距无法确认时，只给几何位置。趋势线外推到非正价格时停止价格检验。

[两点线与水平区模板](../templates/annotations-159770.json)里，两条手绘都以 9 月 16 日为作画观察日。回退到 15 日整条隐藏。19 日核对支撑时，第一次越界的收盘为 1.106，线值为 1.1208。把相同线当压力看，作画时已经越界，不能再把它当成后来首次突破。水平区取两个价格的较小值为支撑下沿，较大值为压力上沿。图上的作画日是练习设定，不代表当日作出过真实判断。

在项目根目录的 PowerShell 执行。第一条使用模板导出，第二条用[现成手绘报告](../reports/chart-2025-09-19-73d1fc3b45/index.html)中的数据重算，比对 `manual_checks`。只接受项目内的 JSON，标的、份额类别、周期必须一致。使用已有报告还会锁定行情版本。[接口、CLI 和报告交叉复验](../evidence/delivery/manual.json)

```powershell
.\stock.cmd chart SZ.ETF.159770.CASE --asof 2025-09-19 --freeze 2025-09-16 --side support --window 65 --annotations templates/annotations-159770.json --brief --export
.\stock.cmd chart SZ.ETF.159770.CASE --asof 2025-09-19 --freeze 2025-09-16 --side support --window 65 --annotations reports/chart-2025-09-19-73d1fc3b45/data.json --brief
```

缩放或平移图表只改变显示范围。`--viewport-end` 可以指定图形窗口的末条日期，必须在可见记录内。需要隐藏未来时更改 `--asof`，而非仅平移图表。切回图表或刷新后，草稿保留最近一次已保存的视窗。要永久留存判断，使用“记录判断”。

## 计算依据

沿用项目内[画线练习](../个人文件背景/链接资料/专题/01-画线/画线练习.html)与[读图笔记](../个人文件背景/链接资料/专题/01-画线/读图笔记.md)的 EMA、MACD 和布林带口径。EMA 由首个收盘初始化，短线 8、13、21，长隧道 144/169 与 288/338。DIF 为 EMA12 减 EMA26，DEA 是 DIF 的 EMA9，柱高取两者之差的两倍。未满窗口时留空，DIF 要求 26 根，DEA 和柱要求 34 根。RSI 使用前 14 个价差种子及 Wilder 平滑。KDJ 取 9 根高低点，K 与 D 从 50 起按三分之一递推。无波动导致分母零时不强塞读数。布林带采用 21 根收盘均值及 1.382 倍总体标准差，可核对 [11 月 7 日图](../evidence/technical/2025-11-07.svg)。

本模块只用 Python 标准库和项目原有练习公式。核对了 [Python 总体标准差](https://docs.python.org/3/library/statistics.html#statistics.pstdev)、[pandas 非调整递推](https://pandas.pydata.org/pandas-docs/stable/reference/api/pandas.DataFrame.ewm.html)、[ta 的 MACD 实现](https://github.com/bukosabino/ta/blob/master/ta/trend.py)及其 [MIT 许可](https://github.com/bukosabino/ta/blob/master/LICENSE)。ta 的 MACD 差值默认未翻倍。为与本地教材保持一致，未引入该包或复制其源码。静态图按本项目的锚点确认和信息隔离规则输出纯 SVG，无外链资源，数据权利仍归原来源，仅供本地学习。
