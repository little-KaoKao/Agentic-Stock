"""Score synthetic inputs against the original sample closes in an isolated journal."""

import json
import os
from decimal import Decimal

from check_env import ROOT, base, cli, isolated

from stock import api, research

OUT = ROOT / "evidence/delivery/calibration.json"
SOURCE = base.MATERIAL / "专题/01-画线/练习行情.json"


def main():
    os.environ["STOCK_OFFLINE"] = "1"
    prices = json.loads(SOURCE.read_bytes())
    assert prices["fields"][2] == "收"
    rows = prices["prices"]
    pairs = []
    with isolated(shares=False):
        research.prepare()
        client = api.build_app().test_client()
        # Nine choices twice, three sessions apart. Inputs are arbitrary, never trading signals.
        for i in range(18):
            start = 380 + i * 3
            day, _, initial, *_ = rows[start]
            target, _, close, *_ = rows[start + 2]
            p = (i % 9 + 1) * 10
            uid = research.decide({"asof": day}, "测试判断", "测试理由", "测试反证", target, p)["id"]
            if i == 0:
                research.review(uid, target)
                summary = cli("calibration")
                assert summary["registered"] == 1 and summary["reviewed"] == 0
            seen = research.review(uid, target, "已复查")
            above = int(Decimal(close) > Decimal(initial))
            error = (Decimal(p) / 100 - above) ** 2
            assert seen["actual"] == target and Decimal(str(seen["brier"])) == error
            if i == 0:
                research.review(uid, target, "复查两次")
                again = research.decide({"asof": day}, "第二判断", "测试理由", "测试反证", target, 90)[
                    "id"
                ]
                research.review(again, target, "忽略重复")
            pairs.append(
                {
                    "day": day,
                    "due": target,
                    "initial": initial,
                    "close": close,
                    "probability": p,
                    "above": above,
                    "squared": float(error),
                }
            )
        forecast = cli("calibration", "--symbol", base.SAMPLE)
        reply = client.post(
            "/api/calibration", json={"symbol": base.SAMPLE}, headers={"X-Stock": "local"}
        )
        assert reply.status_code == 200 and reply.json == forecast
        assert forecast["duplicates"] == 1 and forecast["registered"] == forecast["reviewed"] == 18
        assert forecast["prior"]["registered"] == 0
        result = forecast["practice"]
        assert len(result["bins"]) == 9
        for row in [*result["bins"], result]:
            sample = [x for x in pairs if x["probability"] == row.get("probability", x["probability"])]
            n = len(sample)
            assert n == row["reviewed"] in (2, 18)
            assert sum(x["above"] for x in sample) == row["above"]
            assert round(100 * row["above"] / n, 2) == row["observed_pct"]
            assert round(sum(x["squared"] for x in sample) / n, 6) == row["brier"]
        assert "测试判断" not in reply.get_data(as_text=True)
        proof = {
            "checked": base.now(),
            "source_sha256": base.digest(SOURCE.read_bytes()),
            "method": "隔离测试。18 组收盘价取自本地 159770 练习行情，概率按 10% 至 90% 循环输入，不能代表用户判断、收益或模型效果。",
            "observations": pairs,
            "summary": result,
            "duplicate_judgments": forecast["duplicates"],
            "preview_skipped": True,
            "cli_equals_gui": True,
            "ok": True,
        }
        OUT.write_text(base.dumps(proof, True), encoding="utf8")
        print("PASS", len(pairs), "pairs", len(result["bins"]), "groups", result["brier"])


if __name__ == "__main__":
    main()
