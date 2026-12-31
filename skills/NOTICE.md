# 工作流参考与上游许可

- [A-Stock-Skills](https://github.com/ZICXR/A-Stock-Skills) 的数据获取和日报分层启发了 etf-daily。现有资金流口径不能直接回答逐只交易所份额问题，保留工作流分工，改为调用本地数据库。
- [TraderMonty Technical Analyst](https://github.com/tradermonty/claude-trading-skills/blob/main/docs/en/skills/technical-analyst.md) 的图表分析和证伪流程启发了 chart-review。这里使用可审计的价格序列和确认日，未引入看图猜测或模型概率。
- plan-compare 使用本项目的共同预算、交易日期和账本计算，中文操作流程为本项目编写。
- 三个 Skill 均按 [Agent Skills 规范](https://agentskills.io/specification) 编写，中文指令和实现随工作台维护。没有安装上游脚本、联网模型或全局插件。下列 MIT 许可保留两项上游声明，不涉及第三方行情数据再分发。

MIT License

Copyright (c) 2024 A-Stock-Skills  
Copyright (c) 2026 TraderMonty

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
