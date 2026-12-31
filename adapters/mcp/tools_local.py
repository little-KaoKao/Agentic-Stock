"""MCP schemas and callbacks. The official SDK handles transport and protocol negotiation."""

import asyncio
import sqlite3
from typing import Annotated, Literal

from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError
from stock import base

import market


def valid_day(value):
    if base.iso(value) > base.today():
        raise ValueError
    return value


Day = Annotated[str, Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"), AfterValidator(valid_day)]
Symbol = Literal[*market.SYMBOLS]
Investable = Literal[*(uid for uid, source in market.SYMBOLS.items() if source != "csi")]


class Inputs(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, allow_inf_nan=False, hide_input_in_errors=True
    )


class Chart(Inputs):
    asof: Day
    symbol: Symbol = base.SAMPLE
    period: Literal["day", "week"] = "day"
    freeze: Day | None = None
    basis: Literal["wick", "body", "close"] = "wick"
    radius: int = Field(2, ge=1, le=30)
    with_svg: bool = False


class Daily(Inputs):
    end: Day | None = None
    days: int = Field(1, ge=1, le=20)
    market: Literal["SH", "SZ"] | None = None
    scope: Literal["all", "a"] = "all"
    code: str | None = Field(None, pattern=r"^[0-9]{6}$")
    limit: int = Field(3, ge=1, le=5)


class Experiment(Inputs):
    start: Day
    end: Day
    symbol: Investable = base.SAMPLE
    budget: float = Field(1000, ge=0.01, le=1e8)
    threshold: float = Field(8, ge=0.0001, le=100)
    window: int = Field(20, ge=1, le=5000)
    reserve: float = Field(30, ge=0, le=100)
    fee: float = Field(0.05, ge=0, le=100)
    lot: int = Field(100, ge=1, le=1_000_000)


TOOLS = {
    "market_symbols": (
        Inputs,
        market.symbols,
        "列出本地已存的白名单标的。调用图表和实验请使用完整 id。",
    ),
    "market_chart": (
        Chart,
        market.chart,
        (
            "截至 asof 的日线或已完成周线分析。freeze 冻结选点，with_svg 可附独立 SVG 图。"
            "默认 SZ.ETF.159770.CASE 教学快照，SZ.ETF.159770 为市场原价。"
        ),
    ),
    "etf_daily": (
        Daily,
        market.shares,
        (
            "交易所 ETF 份额变动、实际可比日、覆盖、行业增减榜及每组绝对贡献前三只。"
            "可按六位 code 附单只明细。默认两市最近公共可比日，scope=a 只看已识别 A 股股票型。"
        ),
    ),
    "market_strategy": (
        Experiment,
        market.strategy,
        (
            "历史同预算定投和回撤加仓教学实验，默认教学快照。起止日必填，预算为元，"
            "threshold、reserve、fee 均为百分数，window 为样本根数，lot 为原价交易单位。无账户操作。"
        ),
    ),
}
ANNOTATIONS = types.ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)


async def list_tools(_context, _params):
    return types.ListToolsResult(
        tools=[
            types.Tool(
                name=name,
                description=description,
                annotations=ANNOTATIONS,
                inputSchema=schema.model_json_schema(),
            )
            for name, (schema, _, description) in TOOLS.items()
        ]
    )


def error(message):
    return types.CallToolResult(isError=True, content=[types.TextContent(type="text", text=message)])


async def call_tool(_context, params):
    if params.name not in TOOLS:
        return error("未开放该工具。请先调用 tools/list。")
    schema, fn, _ = TOOLS[params.name]
    try:
        request = schema.model_validate(params.arguments or {})
        if isinstance(request, Chart) and request.freeze and request.freeze > request.asof:
            return error("冻结日不得晚于截至日。")
        if isinstance(request, Experiment) and request.start > request.end:
            return error("实验起始日不得晚于结束日。")
        data = await asyncio.to_thread(fn, **request.model_dump())
        svg = None
        if isinstance(request, Chart):
            data, svg = data
        content = [types.TextContent(type="text", text=base.dumps(data))]
        if svg:
            resource = types.TextResourceContents(
                uri="stock-chart://local/" + base.digest(svg.encode()) + ".svg",
                mimeType="image/svg+xml",
                text=svg,
            )
            content.append(types.EmbeddedResource(type="resource", resource=resource))
        return types.CallToolResult(content=content, structuredContent=data, isError=False)
    except ValidationError as exc:
        names = sorted(
            {
                e["loc"][0]
                for e in exc.errors(include_input=False)
                if e["loc"] and e["loc"][0] in schema.model_fields
            }
        )
        fields = "、".join(names) or "未声明字段"
        return error(
            f"请核对{fields}。只接受工具列出的参数和完整标的 ID，日期用 YYYY-MM-DD 且不晚于今天。"
        )
    except (sqlite3.Error, OSError):
        return error("本地快照缺失、更新中或不可读。请稍后重试。适配器不会下载、建库或修复。")
    except ValueError:
        return error(
            "请核对本地数据覆盖、交易日和参数范围。缺少可见记录或存在未处理的分红、折算时无法计算。"
        )
    except Exception:  # noqa: BLE001 - never emit exception details or local paths over the protocol.
        return error("本次本地分析未完成。请在工作台核对数据与程序版本。")


async def serve():
    market.install_readers()
    server = Server(
        "agentic-stock-local",
        version="1.0.0",
        instructions="仅对本地公开市场快照作只读研究。请明确实际日期与缺口，勿将教学模拟解释为真实交易。",
        on_list_tools=list_tools,
        on_call_tool=call_tool,
    )
    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())
