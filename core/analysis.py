"""時系列の変換・期間切り出し。"""
from __future__ import annotations

from datetime import date, timedelta


def _step(freq: str) -> int:
    return {"M": 12, "Q": 4}.get(freq, 1)


def transform(series, kind, freq):
    """series=[(date, v)] → 変換後。kind: yoy / mom / qoq / diff / None"""
    if not kind or not series:
        return list(series)
    if kind == "ffill_m":
        return ffill_monthly(series)
    out = []
    if kind == "yoy":
        n = _step(freq)
        for i in range(n, len(series)):
            p = series[i - n][1]
            if p:
                out.append((series[i][0], (series[i][1] / p - 1) * 100))
    elif kind in ("mom", "qoq"):
        for i in range(1, len(series)):
            p = series[i - 1][1]
            if p:
                out.append((series[i][0], (series[i][1] / p - 1) * 100))
    elif kind == "diff":
        for i in range(1, len(series)):
            out.append((series[i][0], series[i][1] - series[i - 1][1]))
    return out


def cut_years(series, years: int, ref: date | None = None):
    ref = ref or date.today()
    try:
        start = ref.replace(year=ref.year - years)
    except ValueError:
        start = ref - timedelta(days=365 * years)
    s = start.isoformat()
    return [(d, v) for d, v in series if d >= s]


def summarize(series):
    """最新・前回・2年前・2年レンジ"""
    if not series:
        return {}
    last = series[-1]
    prev = series[-2] if len(series) > 1 else None
    two = cut_years(series, 2)
    vals = [v for _, v in two] or [last[1]]
    ago = two[0] if two else None
    return {
        "date": last[0], "value": last[1],
        "prev": prev[1] if prev else None,
        "change": (last[1] - prev[1]) if prev else None,
        "ago2y": ago[1] if ago else None,
        "min2y": min(vals), "max2y": max(vals),
    }


def downsample(series, max_points: int = 1200):
    if len(series) <= max_points:
        return series
    step = len(series) / max_points
    out = [series[int(i * step)] for i in range(max_points)]
    if out[-1] != series[-1]:
        out.append(series[-1])
    return out


def ffill_monthly(series, today: date | None = None):
    """変更日だけの系列(政策金利など)を、各月末時点の値の月次系列にする(当月まで)。"""
    today = today or date.today()
    if not series:
        return []
    y, m = int(series[0][0][:4]), int(series[0][0][5:7])
    out, i, cur = [], 0, None
    while (y, m) <= (today.year, today.month):
        ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
        end = f"{ny}-{nm:02d}-01"
        while i < len(series) and series[i][0] < end:
            cur = series[i][1]
            i += 1
        if cur is not None:
            out.append((f"{y}-{m:02d}-01", cur))
        y, m = ny, nm
    return out
