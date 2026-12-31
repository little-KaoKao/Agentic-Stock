"""Enable the new historical view from four locally archived original CSI price files, offline."""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
os.environ["STOCK_OFFLINE"] = "1"
from stock import base, dividend, index_history, quotes


def main():
    with base.db(True) as conn:
        for code in dividend.PAIRS:
            meta, bars, rev = quotes.load("CSI.INDEX." + code)
            path = base.data_path() / "sources" / "csi" / meta["raw_hash"]
            assert path.parent.resolve() == (base.data_path() / "sources" / "csi").resolve()
            history = index_history.parse(meta, path.read_bytes(), bars[-1]["date"])
            index_history.commit(conn, meta, bars, history, rev)
            print(
                code,
                "close only",
                sum(x["close_only"] for x in history["rows"]),
                "total",
                len(history["rows"]),
            )
    timelines = index_history.read_all(dividend.PAIRS, base.today())
    for k, v in timelines.items():
        r = index_history.reference(k, dividend.PAIRS[k][1], v)
        print(k, v["version"], r["current"], r["le"], r["count"], round(r["percentile"], 3))


if __name__ == "__main__":
    main()
