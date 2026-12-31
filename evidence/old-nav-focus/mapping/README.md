# 561630 与中证全指红利质量指数

**本地可核对日期从 2026-07-24 起。** [上交所披露的基金产品资料概要更新第 1 页](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-07-24/561630_20260724_6V3S.pdf#page=1)给出代码 561630、合同生效日 2026-07-13、上海证券交易所上市日 2026-07-22、场内简称“华泰质量”、扩位证券简称“红利质量ETF华泰柏瑞”。该页投资范围明确写出标的指数“中证全指红利质量指数”。

[中证指数基本信息](https://www.csindex.com.cn/csindex-home/indexInfo/index-basic-info/932315)的 `indexFullNameCn` 与上述全名一致，`indexCode` 为 **932315**，`publishDate` 为 2024-07-08。932315 与 931468 不能按相似简称合并。

取概要送出日、原件最后修改日和指数发布日期中的最晚日期作为本次证据可用下限。未根据上市后的 12 月 25 日名录回填。上交所该基金 2026-06-22 至 11-26 共返回 15 条公告标题，本次未发现明确提示调整标的的标题。仅凭标题无法排除后续变更，未据此确认永久有效。

[候选记录](candidates.json)沿用 [sh-extension](../../sh-extension/README.md) 的字段。[原件清单](manifest.json)含上交所公告列表、PDF 和已在本地归档的中证指数原件，均在 `sources/`。SHA-256 针对解压后的原件。项目根目录运行下列命令可复核 [检查结果](checks.json)。

```powershell
.\.venv\Scripts\python.exe -X utf8 -B .\evidence\old-nav-focus\mapping\verify.py
```
