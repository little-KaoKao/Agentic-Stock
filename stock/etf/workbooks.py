"""Validated SZSE XLSX exports, with both original units and web-comparable precision."""

import json
import re
import warnings
from decimal import Decimal
from io import BytesIO
from zipfile import ZipFile

from .sources import InvalidReport, Page


def read_xlsx(body: bytes, columns: tuple[str, ...], expected: int) -> list[tuple[str, ...]]:
    # A read-only workbook still needs its cached dimensions reset: SZSE declares A1 only.
    from openpyxl import load_workbook
    from openpyxl.xml import DEFUSEDXML

    if not DEFUSEDXML:
        raise InvalidReport("未启用安全 XML 解析，已跳过深交所 Excel。")

    try:
        with ZipFile(BytesIO(body)) as z:
            files = z.infolist()
            if (
                len(files) > 80
                or sum(f.file_size for f in files) > 16_000_000
                or any(f.flag_bits & 1 for f in files)
            ):
                raise InvalidReport("深交所 Excel 压缩包异常。")
        with warnings.catch_warnings():
            warnings.filterwarnings(
                "ignore", message="Workbook contains no default style.*", category=UserWarning
            )
            book = load_workbook(BytesIO(body), read_only=True, keep_links=False, data_only=True)
        try:
            if len(book.worksheets) != 1:
                raise InvalidReport("深交所 Excel 应只有一张表。")
            sheet = book.worksheets[0]
            sheet.reset_dimensions()
            it = sheet.iter_rows(values_only=True, max_row=expected + 2, max_col=len(columns))
            if tuple(next(it)) != columns:
                raise InvalidReport("深交所 Excel 表头或原始单位已变化。")
            rows = [
                tuple("" if c is None else str(c) for c in row)
                for row in it
                if any(c is not None for c in row)
            ]
            if len(rows) != expected:
                raise InvalidReport("Excel 实得与报表元数据不符。")
            return rows
        finally:
            book.close()
    except InvalidReport:
        raise
    except Exception as exc:
        raise InvalidReport("无法读取交易所原始 Excel，保留已有快照。") from exc


def displayed_shares(text: str) -> int:
    """SZSE UI truncates individual holdings to 0.01 万份. Never round to nearest."""
    raw = text.strip()
    if not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.0+)?", raw):
        raise InvalidReport("深交所 Excel 原单位不是整数份。")
    value = int(Decimal(raw.replace(",", "")))
    if value > 10**14:
        raise InvalidReport("深交所 Excel 份额量级异常。")
    return value // 100 * 100


def sz_export(day: str, body: bytes, first: Page) -> dict[str, dict]:
    cols = ("日期", "基金代码", "基金简称", "基金规模(份)")
    rows = read_xlsx(body, cols, first.total)
    result = {}
    for row in rows:
        date, code, name, amount = (v.strip() for v in row)
        if (
            date != day
            or not re.fullmatch(r"[0-9]{6}", code)
            or not name
            or len(name) > 100
            or code in result
        ):
            raise InvalidReport("深交所 Excel 行日期、代码、名称或去重异常。")
        result[code] = {
            "code": code,
            "name": name,
            "shares": displayed_shares(amount),
            "page": 0,
            "category": None,
            "raw": json.dumps(dict(zip(cols, row)), ensure_ascii=False, separators=(",", ":")),
        }
    for sample in first.rows:
        x = result.get(sample["code"])
        if not x or (x["name"], x["shares"]) != (sample["name"], sample["shares"]):
            raise InvalidReport("深交所 Excel 与 JSON 首页面值不符，检查来源、日期和份额单位。")
    return result
