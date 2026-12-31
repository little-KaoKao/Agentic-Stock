"""Reproduce the local 画线练习 classroom formulas using chronological inputs only."""

from __future__ import annotations

from math import sqrt
from statistics import fmean

EMAS = (8, 13, 21, 144, 169, 288, 338)


def _ema(values: list[float], n: int) -> list[float]:
    """First observation seeds the recursion, as in the local exercise."""
    out = []
    for value in values:
        out.append((2 * value + (n - 1) * out[-1]) / (n + 1) if out else value)
    return out


def _warmed(values, n):
    return [v if i + 1 >= n else None for i, v in enumerate(values)]


def _rsi(closes, n=14):
    """Wilder smoothing, seeded from the first n differences."""
    out = [None] * len(closes)
    up = down = 0.0
    for i in range(1, len(closes)):
        change = closes[i] - closes[i - 1]
        gain, loss = max(0, change), max(0, -change)
        if i <= n:
            up += gain / n
            down += loss / n
        else:
            up = ((n - 1) * up + gain) / n
            down = ((n - 1) * down + loss) / n
        if i >= n and up + down > 0:
            out[i] = 100 * up / (up + down)
    return out


def _kdj(bars, n=9):
    out = {key: [None] * len(bars) for key in "kdj"}
    if not bars or bars[0]["high"] is None:
        return out
    k = d = 50.0
    for i in range(n - 1, len(bars)):
        window = bars[i + 1 - n : i + 1]
        high = max(b["high"] for b in window)
        low = min(b["low"] for b in window)
        if high == low:
            continue  # A flat range has no well-defined position.
        rsv = (bars[i]["close"] - low) / (high - low) * 100
        k = (2 * k + rsv) / 3
        d = (2 * d + k) / 3
        out["k"][i], out["d"][i], out["j"][i] = k, d, 3 * k - 2 * d
    return out


def calculate(bars: list[dict], boll_n: int, boll_k: float) -> dict[str, list]:
    """Values always align with bars. None is a deliberate gap, never a zero."""
    closes = [b["close"] for b in bars]
    out = {"ema" + str(n): _warmed(_ema(closes, n), n) for n in EMAS}
    dif = [a - b for a, b in zip(_ema(closes, 12), _ema(closes, 26))]
    dea = _ema(dif, 9)
    out["dif"] = _warmed(dif, 26)
    out["dea"] = _warmed(dea, 34)
    out["macd"] = _warmed([2 * (a - b) for a, b in zip(dif, dea)], 34)
    for key in ("boll_mid", "boll_upper", "boll_lower", "boll_std"):
        out[key] = [None] * len(closes)
    for i in range(boll_n - 1, len(closes)):
        sample = closes[i + 1 - boll_n : i + 1]
        mid = fmean(sample)
        # Population SD, not sample SD. Centre before squaring for stability.
        std = sqrt(fmean((v - mid) ** 2 for v in sample))
        out["boll_mid"][i] = mid
        out["boll_std"][i] = std
        out["boll_upper"][i] = mid + boll_k * std
        out["boll_lower"][i] = mid - boll_k * std
    out["rsi"] = _rsi(closes)
    out.update(_kdj(bars))
    return out
