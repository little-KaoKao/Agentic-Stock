# 跨 Agent 使用

在项目根用 PowerShell 打开。核心只依赖随项目准备好的 Python 环境。支持 Skill 的助手可手动指定以下项目文件，支持目录注册的宿主可将 `skills` 作为项目技能来源。手工指向与自动发现是两种不同测试。

| 问题 | 应读取 |
|---|---|
| 最近一天哪些行业份额增加最多？拆到 ETF，告诉我漏了哪些。 | [etf-daily](../skills/etf-daily/SKILL.md) |
| 只看 159770 截至 2025-09-16 的数据，画支撑线，教我怎么选点。 | [chart-review](../skills/chart-review/SKILL.md) |
| 周四定投有优势吗？定投与回撤加仓用同一笔预算，算上现金和费用会怎样？ | [plan-compare](../skills/plan-compare/SKILL.md) |

## 命令行

```powershell
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
.\stock.cmd symbols 机器人
.\stock.cmd status
.\stock.cmd chart SZ.ETF.159770.CASE --asof 2025-09-16 --freeze 2025-09-16 --export --brief
.\stock.cmd chart SZ.ETF.159770.CASE --asof 2025-11-07 --layer boll --brief
.\stock.cmd strategy SZ.ETF.159770.CASE --threshold 8 --budget 1000 --end 2025-11-07 --brief --export
.\stock.cmd weekdays OF.FUND.460300.A --start 2025-10-09 --end 2026-12-25 --budget 500 --fee 1 --weeks 26 --brief --export
.\stock.cmd lessons 固定市值
.\stock.cmd etf status
.\stock.cmd etf search "天弘 机器人" --end 2026-12-25
.\stock.cmd etf daily --end 2026-12-25 --days 1 --brief --export
.\stock.cmd etf trend --industry 机器人与智能制造 --days 5
.\stock.cmd etf detail 159770 --end 2026-12-25
.\stock.cmd etf detail 159770 --market SZ --start 2026-11-27 --end 2026-12-25 --brief --export
.\stock.cmd etf sz-nav --start 2026-11-27 --end 2026-12-24
.\stock.cmd etf sh-nav 510300 --start 2026-11-27 --end 2026-12-25
.\stock.cmd chart SZ.ETF.159770.CASE --asof 2025-09-19 --freeze 2025-09-16 --side support --window 65 --annotations templates/annotations-159770.json --brief --export
.\stock.cmd etf notices 588060 --end 2026-12-25
.\stock.cmd dividend --mode tri --brief --export
.\stock.cmd feeder --start 2026-05-29 --end 2026-12-25 --amount 10000 --discount 10 --brief
.\stock.cmd fundamentals
.\stock.cmd portfolio --sample
.\stock.cmd paper status SZ.ETF.159770.CASE
```

需要更新时运行 ` .\stock.cmd refresh SH.ETF.510300 `、` .\stock.cmd refresh OF.FUND.460300.A `、` .\stock.cmd refresh-research --scope value `、` .\stock.cmd etf refresh ` 或 ` .\stock.cmd etf refresh --start 2026-12-24 --end 2026-12-25 `。份额的已完成日期默认跳过，需复核修订时加 `--force`。不要为重试改用直连。

## 数据契约

命令标准输出为 UTF-8 JSON。失败查看退出码、标准错误及返回的 `ok`、`valid` 或 `all_ok`。带 `--export` 的命令返回 `report` 和 `result`，不带时直接返回结果。使用 `--brief` 可减小标准输出。研究包内的 `data.json` 始终保留完整可见数据与参数，`manifest.json` 列出文件摘要，`index.html` 内含图，不执行脚本。分享前请自行确认所选标的适合分享，不要把项目根、个人库或整份课程发给外部助手。

只读助手直接打开独立目录中的 `report.md`、`chart.svg` 和 `data.json` 即可。运行命令的助手需要用户已授权本地调用。需要在本地留独立意见时，用 ` .\stock.cmd notes ` 取得记录 ID，按用户要求调用 ` .\stock.cmd opinion 记录ID --author "复核助手" --body "独立观点和可证伪条件" `。这只追加关联意见。研究工具没有实盘接入。

[判断统计](判断统计.md)仅由明确获准接触个人复查合计的本机助手调用 `.\stock.cmd calibration`。它排除记录 ID、文字、手绘和未保存的复查结果。市场研究 Skill 与只读 MCP 不需要个人判断数据。

## 用另一位助手复核

**复核一只 ETF。** 把[单只研究包](../reports/detail-2026-12-25-3ad003a8e6/research.zip)放在该助手已有权限的本地目录，要求它只读 `data.json`，分别核对 `result.last_session` 中的份额日差、场内成交、`asset_bridge` 的两项贡献和残差。判断是否方向一致，列出缺口和当时不能知道的事项。看到 `nav_conflicts` 或缺少可比日时不要补零。[复核口径](成交与净值.md)

**复核自己的线。** 将 `--annotations` 后的文件换成画线报告里的 `data.json`，指定同一标的、周期与截至日。让助手先列出 `manual_checks` 的作画日期、锚点与确认日，再看是否触碰失效条件。需要盲测时只交给助手截至当时的图表包，避免把后续答案喂给模型。[核对手绘](technical.md)

PowerShell 5.1 若把标准输出管道交给 `ConvertFrom-Json`，先按上方命令设定当前进程 UTF-8。不要把含有密钥或个人流水的命令粘进聊天或研究报告。
