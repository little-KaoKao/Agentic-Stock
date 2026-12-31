"""Fetch the pinned teaching series for a new checkout. Never replace local files."""

import json
import sys

from stock import base, network, quotes

URL = (
    "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sz159770,day,2024-01-01,2025-11-07,600,qfq"
)
EXPECTED = "59e7eeebc985346a2ae3a2554f52b4096165d1e976b2c74ca1987b1932897e3a"


def prepare():
    target = quotes.LOCAL_SERIES
    if target.exists():
        return "本地练习文件已存在，保持原样。"
    data = json.loads(network.fetch(URL, limit=2_000_000))
    instrument = data["data"]["sz159770"]
    prices = [r[:6] for r in (instrument.get("qfqday") or instrument["day"])]
    if data["code"] != 0 or base.digest([quotes.row(*x) for x in prices]) != EXPECTED:
        raise ValueError("行情与固定练习版本不一致，未写入。请从本机备份恢复原有练习文件。")
    payload = base.dumps(
        {
            "url": URL,
            "symbol": "159770",
            "fields": ["日期", "开", "收", "高", "低", "量"],
            "prices": prices,
        }
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf8") as stream:
        stream.write(payload)
    return f"已核对并保存 {len(prices)} 条 159770 练习行情。"


if __name__ == "__main__":
    try:
        print(prepare())
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(
            str(exc)
            if isinstance(exc, network.OfflineError)
            else "准备练习行情失败，请核对数据源或本地文件。",
            file=sys.stderr,
        )
        sys.exit(1)
