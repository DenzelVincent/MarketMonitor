from __future__ import annotations

from typing import Sequence


def ratio_change(current: float | None, previous: float | None) -> float | None:
    if current is None or previous is None or previous == 0:
        return None
    return current / previous - 1


def return_over(closes: Sequence[float | None], idx: int, n: int) -> float | None:
    if idx < n or idx >= len(closes):
        return None
    return ratio_change(closes[idx], closes[idx - n])


def mean_last(values: Sequence[float | None], idx: int, n: int) -> float | None:
    if idx + 1 < n or idx >= len(values):
        return None
    window = [v for v in values[idx - n + 1: idx + 1] if v is not None]
    if not window:
        return None
    return sum(window) / len(window)


def above_ma(close: float | None, ma: float | None) -> bool | None:
    if close is None or ma is None:
        return None
    return close > ma


def volume_multiple(volumes: Sequence[float | None], idx: int, n: int) -> float | None:
    if idx >= len(volumes):
        return None
    current = volumes[idx]
    avg = mean_last(volumes, idx, n)
    if current is None or avg is None or avg == 0:
        return None
    return current / avg
