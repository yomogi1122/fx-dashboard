"""時系列の変換・期間切り出し。"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone


def today_jst() -> date:
    """実行環境(UTC)に依らず日本時間の今日を返す"""
    return datetime.now(timezone(timedelta(hours=9))).date()


def _step(freq: str) -> int:
    return {"M": 12, "Q": 4}.get(freq, 1)


def transform(series, kind, freq):
    """series=[(date, v)] → 変換後。kind: yoy / mom / qoq / diff / None"""
    if not kind or not series:
        return list(series)
    if kind == "ffill_m":
        return ffill_monthly(series)
    out = []
    months = 3 if freq == "Q" else 1

    def back(d, k):   # d(YYYY-MM-DD) の k か月前の同日
        y, m = int(d[:4]), int(d[5:7])
        t = y * 12 + (m - 1) - k
        return f"{t // 12:04d}-{t % 12 + 1:02d}-{d[8:10]}"

    idx = dict(series)   # 欠測期があっても日付で基準値を引く(添字ずらしによる誤値を防ぐ)
    if kind == "yoy":
        for d, v in series:
            p = idx.get(back(d, 12))
            if p:
                out.append((d, (v / p - 1) * 100))
    elif kind in ("mom", "qoq"):
        for d, v in series:
            p = idx.get(back(d, months))
            if p:
                out.append((d, (v / p - 1) * 100))
    elif kind == "diff":
        for d, v in series:
            p = idx.get(back(d, months))
            if p is not None:
                out.append((d, v - p))
    return out


def cut_years(series, years: int, ref: date | None = None):
    ref = ref or today_jst()
    try:
        start = ref.replace(year=ref.year - years)
    except ValueError:   # 2/29 → 翌3/1
        start = ref.replace(year=ref.year - years, month=3, day=1)
    s = start.isoformat()
    return [(d, v) for d, v in series if d >= s]


def live_prev(bars, meta):
    """日足と Yahoo の meta から「前日終値」を求める。
    meta の chartPreviousClose は『取得範囲の直前』の終値で前日とは限らないため、日足から決める。
    最新の足が現在の取引日なら1本前、そうでなければ最新の足の終値が前日終値。"""
    if not bars:
        return meta.get("previousClose") or meta.get("chartPreviousClose")
    t, off = meta.get("regularMarketTime"), int(meta.get("gmtoffset") or 0)
    today = None
    if t:
        from datetime import datetime, timezone
        today = datetime.fromtimestamp(t + off, timezone.utc).strftime("%Y-%m-%d")
    last_is_today = today is None or bars[-1]["date"] >= today
    if last_is_today:
        return bars[-2]["c"] if len(bars) > 1 else (meta.get("previousClose") or meta.get("chartPreviousClose"))
    return bars[-1]["c"]


def compact_long(series, keep_days: int = 400, ref: date | None = None):
    """長期の日次系列を軽量化する。直近 keep_days 日は日次のまま、それより古い分は週ごとの最終値にする。"""
    ref = ref or today_jst()
    edge = (ref - timedelta(days=keep_days)).isoformat()
    old, weekly = [], {}
    for d, v in series:
        if d >= edge:
            old.append((d, v))
            continue
        try:
            iso = date(int(d[:4]), int(d[5:7]), int(d[8:10])).isocalendar()
        except ValueError:   # 不正な日付は捨てる(1件のために系列全体を失敗させない)
            continue
        weekly[(iso[0], iso[1])] = (d, v)
    return sorted(weekly.values()) + old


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
    today = today or today_jst()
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


def fx_levels(bars, live=None):
    """為替の日足から 当日高安・前日終値/高安・前週終値 を求める。
    当日=最新の日足(週末・休場時は直近の営業日)、前日=その1つ前の日足、
    前週終値=最新の足より前の週(月曜始まり)の最後の営業日の終値。"""
    if not bars or len(bars) < 2:
        return None
    cur, prev = bars[-1], bars[-2]
    d = date.fromisoformat(cur["date"])
    monday = d - timedelta(days=d.weekday())
    pw = [b for b in bars if date.fromisoformat(b["date"]) < monday]
    hi, lo = cur["h"], cur["l"]
    if live:
        hi, lo = max(hi, live), min(lo, live)
    return {"date": cur["date"], "day_high": hi, "day_low": lo, "prev_date": prev["date"],
            "prev_close": prev["c"], "prev_high": prev["h"], "prev_low": prev["l"],
            "prev_week_close": pw[-1]["c"] if pw else None}
