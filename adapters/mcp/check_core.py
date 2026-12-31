"""Independent CLI + Flask comparison. Run by check.py using the workbench environment."""

import contextlib
import io
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def compare():
    # Unlike a normal launch, validation must never initialize or migrate the user's databases.
    os.environ["STOCK_OFFLINE"] = "1"
    sys.path[:0] = [str(HERE), str(ROOT)]
    from stdio import no_network

    sys.addaudithook(no_network)
    from stock import api, base, research
    from stock.__main__ import main

    import market

    market.install_readers()

    def cli(*args):
        output = io.StringIO()
        with patch.object(sys, "argv", ["stock", *args, "--brief"]), contextlib.redirect_stdout(output):
            assert main() == 0
        return json.loads(output.getvalue())

    with patch.object(research, "prepare", return_value=None):
        client = api.build_app().test_client()

        def post(name, **args):
            response = client.post(f"/api/{name}", headers={"X-Stock": "local"}, json=args)
            assert response.status_code == 200
            return response.get_json()

        observed = {}
        for day in ("2025-09-16", "2025-09-19"):
            params = {"symbol": base.SAMPLE, "asof": day, "freeze": "2025-09-16"}
            web = post("chart", **params)
            command = cli("chart", base.SAMPLE, "--asof", day, "--freeze", params["freeze"])
            assert web["lines"] == command["lines"] and web["latest"] == command["latest"]
            # Export uses the pre-serialization analysis. Sorted API JSON reverses SVG layer order.
            export_chart = api.compute("chart", params)
            assert export_chart["lines"] == web["lines"]
            observed[day] = {
                "lines": command["lines"],
                "latest": command["latest"],
                "summary": command["summary"],
                "version": web["instrument"]["data_version"],
                "svg_hash": base.digest(research.render(export_chart).encode()),
            }
        start, end = "2025-01-01", "2025-09-16"
        web = post("strategy", symbol=base.SAMPLE, start=start, end=end)
        command = cli("strategy", base.SAMPLE, "--start", start, "--end", end)
        for key in ("fixed", "timing"):
            assert {k: v for k, v in web[key].items() if k != "ledger"} == command[key]
        observed["strategy"] = {
            k: command[k] for k in ("fixed", "timing", "delta", "params", "invested")
        }
        end = "2026-12-25"
        web = post("etf", end=end)
        command = cli("etf", "daily", "--end", end)
        assert web["total"] == command["total"]
        assert web["industries"][0] == command["leaders"][0]
        observed["etf"] = {
            "total": command["total"],
            "leaders": command["leaders"][:3],
            "decliners": command["decliners"][:3],
            "products": {
                p["code"]: p["delta"] for p in web["products"] if p["code"] in {"159770", "510300"}
            },
        }
    print(base.dumps(observed))


if __name__ == "__main__":
    compare()
