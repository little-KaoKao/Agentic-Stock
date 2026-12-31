"""Opt-in public quote probe. This never reads personal holdings, installs tasks or places real orders."""

import json
import os
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))


def execute():
    if "--online" not in sys.argv:
        raise SystemExit("This optional check uses two public market sources. Add --online to run.")
    from stock import api, base, quotes

    cache = ROOT / ".cache" / "accounts"
    cache.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=cache) as workspace:
        os.environ.update(STOCK_DATA_DIR=str(Path(workspace) / "data"),
                          TEMP=workspace, TMP=workspace, TMPDIR=workspace)
        tempfile.tempdir = workspace
        base.initialize()
        symbol = "SZ.ETF.159770"
        fund = "OF.FUND.460300.A"
        started = api.simulate("run", symbol=symbol, book="clock")
        if started["state"] != "running":
            raise RuntimeError(started["reason"])
        assert started["scheduled"] and not started["ledger"] and started["start"] > base.today()
        _, bars, _ = quotes.load(symbol)
        last = bars[-1]["date"]
        print("ETF checked", len(bars), "last", last, "first eligible", started["start"])
        quotes.refresh(fund)
        _, nav, _ = quotes.load(fund)
        print("Fund checked",len(nav),"last",nav[-1]["date"])
        os.environ["STOCK_OFFLINE"] = "1"
        failed = api.simulate("run", symbol=symbol, book="clock")
        assert failed["state"] == "frozen" and not failed["ledger"]
        history = api.simulate("run", symbol=symbol, book="history",
                               start=bars[-40]["date"], asof=last)
        assert history["state"] == "running" and history["trades"] > 0
        print("Offline: real-time frozen, historical trades", history["trades"])
        clock = {
            "generated":base.now(), "isolated":True, "source":started["source"], "rows":len(bars),
            "last_quote":bars[-1],
            "activation":{k:started[k] for k in ("version","book","asof","last_date","start","state",
                                                 "scheduled","assets","trades","ledger","reason")},
            "offline_recheck":{k:failed[k] for k in ("state","orders_frozen","reason","last_date","trades")},
            "independent_history":{k:history[k] for k in ("book","state","start","last_date","cash",
                                                        "market","assets","trades","params","weekly")},
            "note":"仅完成实时计划登记和断源冻结，未跨越真实交易日，不声称真实时钟已产生成交。",
        }
        # The portfolio below is explicitly synthetic. Only the two prices are real.
        by_code = {s: {r["date"]: r["close"] for r in rows} for s,rows in ((symbol,bars),(fund,nav))}
        buy, value = sorted(set(by_code[symbol]) & set(by_code[fund]))[-2:]
        transactions = ["流水号,日期,类型,标的,名称,份额,金额,费用,净值",
                        f"I0,{buy},入金,,,,10000,,"]
        for i, code in enumerate((symbol,fund),1):
            gross = Decimal(str(by_code[code][buy])) * 1000
            transactions.append(f"I{i},{buy},申购,{code},虚拟持有{i},1000,{gross:.2f},0,")
        text = "\n".join(transactions)
        review = api.portfolio("preview",text=text)
        assert review["ok"]
        prior = api.portfolio("commit",text=text,digest=review["digest"])
        assert prior["assets"] is None
        mark = api.portfolio("marks",asof=value)
        assert mark["ok"] and mark["added"] == 2 and not mark["missing"]
        posted = api.portfolio("commit",text=mark["text"],digest=mark["digest"])
        expected = round(sum(by_code[c][value] * 1000 for c in (symbol,fund)),2)
        assert posted["market"] == expected and prior["cash"] == posted["cash"]
        restored = api.portfolio("undo",batch_id=posted["batch_id"])
        assert restored["assets"] is None and restored["ledger"] == prior["ledger"]
        print("Local marks", value, posted["market"], "undo verified")
        proof = {
            "generated":base.now(), "synthetic_holdings":True, "real_market_prices":True,
            "network_during_position_processing":False, "personal_data_accessed":False,
            "note":"隔离测试假定分别持有 1000 份，不含费，仅核对本地估值计算与撤销。没有真实持仓或交易。",
            "source_rows":mark["sources"], "initial_date":buy, "asof":value, "market":posted["market"],
            "independent_recalculation":expected, "no_cash_change":True, "undo_verified":True,
        }
        for name, evidence in [("clock-live.json",clock), ("portfolio-marks-live.json",proof)]:
            (HERE / name).write_text(json.dumps(evidence,ensure_ascii=False,indent=2,allow_nan=False),"utf-8")


if __name__ == "__main__":
    execute()

