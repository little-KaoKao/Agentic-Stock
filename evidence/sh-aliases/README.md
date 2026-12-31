# 510500 和 510880 的简称、跟踪指数与除息记录

**两组名称均可确认属于同一交易代码下的同一只 ETF。** 在本地 2026-11-27 至 12-25 的 21 个交易日，按代码核对上交所份额表简称和净值曲线名称，两只共 42 个产品日均匹配。两家公司变更的字段是扩位证券简称，基金简称、场内简称和扩位证券简称应分别保存。

| 核验字段 | 510500 | 510880 |
| --- | --- | --- |
| 基金全称 | 中证500交易型开放式指数证券投资基金 | 上证红利交易型开放式指数证券投资基金 |
| 基金简称 | 南方中证500ETF | 华泰柏瑞上证红利ETF |
| 上交所份额表简称 | 500ETF | 红利ETF |
| 原扩位证券简称 | 中证500ETF | 红利ETF |
| 新扩位证券简称与天天基金曲线名 | 中证500ETF南方 | 红利ETF华泰柏瑞 |
| 更名公告及生效日 | [3 月 20 日公告，3 月 23 日起生效](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-03-20/510500_20260320_7GN7.pdf#page=1) | [1 月 27 日公告，1 月 28 日起生效](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-01-27/510880_20260127_MB6M.pdf#page=1) |
| 产品资料概要 | [7 月 29 日更新第 1 页](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-07-29/510500_20260729_2H5C.pdf#page=1) | [6 月 19 日更新第 1 页](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-06-19/510880_20260619_Q8N2.pdf#page=1) |
| 上交所原件的标的指数 | [概要第 2 页，中证500指数](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-07-29/510500_20260729_2H5C.pdf#page=2) | [基金合同第 41 页，上证红利指数](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-02-06/510880_20260206_56VB.pdf#page=41) |
| 中证指数公司全名及代码 | [000905 中证小盘500指数，简称中证500](https://www.csindex.com.cn/csindex-home/indexInfo/index-basic-info/000905) | [000015 上证红利指数](https://www.csindex.com.cn/csindex-home/indexInfo/index-basic-info/000015) |
| 本组资料最早可核对日 | 2026-07-29 | 2026-06-19 |

[候选记录](candidates.json)的 `name_effective` 是公告规定变更日，`effective` 是本组资料最早可核对日。建议仅在代码、市场、当时有效的跟踪关系、基金简称、份额表简称和净值曲线名均匹配时使用，避免对其他同类产品放宽名称校验。

## 11 月 27 日至 12 月 25 日的公司行动

**在这段窗口未查到两只产品分红除息、份额拆分或折算的记录。** 核验了[上交所基金公告](https://www.sse.com.cn/disclosure/fund/announcement/)自 2026-01-01 至 12-25 返回的 45 个标题。基金代码 510500 有 28 个，510880 有 17 个。逐一核实其中 3 份分红公告第 2 页，与[已存原始曲线](../old-nav-focus/README.md)年内非空 `unitMoney` 标记日期全部相符。按公告中的每十份金额除以 10，得到每份现金红利。

| 产品及公告 | 权益登记日 | 除息日 | 发放日 | 元/10 份 | 元/份 |
| --- | --- | --- | --- | ---: | ---: |
| [510500 · 1 月 9 日](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-01-09/510500_20260109_5K7U.pdf#page=2) | 01-15 | 01-16 | 01-21 | 0.6200 | 0.0620 |
| [510500 · 7 月 8 日](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-07-08/510500_20260708_0561.pdf#page=2) | 07-14 | 07-15 | 07-20 | 1.4900 | 0.1490 |
| [510880 · 1 月 16 日](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-01-16/510880_20260116_DSHH.pdf#page=2) | 01-20 | 01-21 | 01-26 | 1.4300 | 0.1430 |

窗口内 510500 有 1 份关联交易公告。510880 有 2 份关于标的指数编制方案修订的文件。[12 月 9 日公告](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-12-09/510880_20261209_XNRR.pdf#page=1)说明 12 月 14 日起调整上证红利指数成份权重上限规则，标的指数仍为上证红利指数。这项修订不应记为分红或更换标的指数。

上交所基金基本信息中的历年分红查询对两只均返回空表，与已披露分红公告矛盾，已排除该空表。标题检索和第三方曲线可能有遗漏，未对所有公告逐页审计。结论只适用于已核验窗口，不能取代对其他期间的公司行动复查。

## 离线复核

在项目根目录执行以下命令。

```powershell
.\.venv\Scripts\python.exe -X utf8 -B .\evidence\sh-aliases\verify.py
```

[检查结果](checks.json)记录每份分红公告、除息日期、窗口内公告及排除原因。[新原件清单](manifest.json)包括来源、抓取时间、字节数和原始响应 SHA-256，文件存于 `public/`。[复用原件清单](references.json)固定已有中证指数、上交所份额、上交所显示脚本和净值曲线版本。核验仅读取数据库中指定摘要的原件，不执行远程脚本。PDF 解析只用于摘要固定的文件。
