---
name: etf-daily
description: 研究沪深 ETF 每日份额、缺报、行业和指数增减、单只产品贡献，按需更新、补采或生成日报。适用于“最近一天哪些行业份额增加最多，拆到 ETF，告诉我漏了哪些”等问题。
---

# 两市 ETF 份额研究

在本文件向上两层的项目根运行。PowerShell 使用 UTF-8，命令返回 JSON。默认读取本地最近两市公共可比日。除非用户要求更新，不发网络请求。

1. 用 ` .\stock.cmd etf daily --brief --export ` 取得结果及离线包路径。完整计算在包内 `data.json` 的 `result`，产品位于 `products`，按 `code` 保留前导零。需要具体日期时加 `--end YYYY-MM-DD`，五日用 `--days 5`，区间用 `--start YYYY-MM-DD --end YYYY-MM-DD`。仅 A 股股票型加 `--scope a`。
2. 报告实际起止日、单位万份、两市各自披露日与实得/应有/可比/待披露/未分类。若 `scope_known=false`，应有和待披露均写未知。列出 `unpaired` 和 `warnings`，区分新上市、缺报和未分类。没有基期时停止排名，说明缺口。
3. 从正变化的 `leaders` 取行业，再从对应 `contributors` 区分拉动与抵消。按需从完整 JSON 中按 `industry` 或 `index_code` 过滤后复核。用 ` .\stock.cmd etf detail 159770 --end 2026-12-25 ` 按实际代码和日期追到 `history` 中原始字段、单位、页次和交易所链接。说明名录日期与事后重建局限。
4. 只在明确要求时调用 ` .\stock.cmd etf refresh `，补漏用 ` .\stock.cmd etf refresh --start 2026-12-24 --end 2026-12-25 `。按返回状态区分成功、部分更新、跳过与失败，失败只读已有记录，禁止直连重试。用 ` .\stock.cmd etf status ` 核对。不要把旧快照当成本次实采。
5. 给出报告路径及至少一条可能改变解读的条件。份额不能当作金额、成交量或可识别的机构买卖。周更参考单列，不得覆盖日表。不需要个人账本、凭证或联网模型。

调用示例与输出结构见 [跨 Agent 使用](../../docs/跨Agent使用.md)。工作流参考开源 A-Stock-Skills 的数据与报告分工，已换成本项目的逐产品交易所口径。许可见 [来源说明](../NOTICE.md)。
