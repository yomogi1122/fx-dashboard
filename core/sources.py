"""データ取得層(標準ライブラリのみ)。

各 fetch_* は [(YYYY-MM-DD, float), ...] を日付昇順で返す。失敗時は例外。
一次情報(中銀・統計当局API)→ 二次(FRED / Yahoo など)の順に試すのは catalog 側で定義する。
"""
from __future__ import annotations

import csv
import io
import json
import re
import ssl
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) FXDash/1.0"
TIMEOUT = 30


def http_get(url: str, timeout: int = TIMEOUT, headers: dict | None = None) -> bytes:
    h = {"User-Agent": UA, "Accept": "*/*", "Accept-Encoding": "identity"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        return r.read()


def http_text(url: str, **kw) -> str:
    raw = http_get(url, **kw)
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


# ---------------------------------------------------------------- 日付ユーティリティ
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def parse_period(s: str) -> str | None:
    """'2024' '2024-03' '2024-Q1' '2024M03' '2024-03-15' '15 Mar 2024' '15-Mar-2024' → 'YYYY-MM-DD'"""
    s = str(s).strip()
    if not s:
        return None
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return s
    m = re.fullmatch(r"(\d{4})-?M?(\d{1,2})", s)
    if m and 1 <= int(m.group(2)) <= 12:
        return f"{m.group(1)}-{int(m.group(2)):02d}-01"
    m = re.fullmatch(r"(\d{4})-?Q([1-4])", s, re.I)
    if m:
        return f"{m.group(1)}-{(int(m.group(2)) - 1) * 3 + 1:02d}-01"
    m = re.fullmatch(r"(\d{4})", s)
    if m:
        return f"{s}-01-01"
    m = re.fullmatch(r"(\d{1,2})[ -]([A-Za-z]{3})[a-z]*[ -](\d{4})", s)
    if m and m.group(2).lower() in _MONTHS:
        return f"{m.group(3)}-{_MONTHS[m.group(2).lower()]:02d}-{int(m.group(1)):02d}"
    m = re.fullmatch(r"(\d{4})/(\d{1,2})/(\d{1,2})", s)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)          # RBA: dd/mm/yyyy
    if m:
        return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    m = re.fullmatch(r"(\d{4}) ([A-Za-z]{3})", s)                  # ONS: 2024 JAN
    if m and m.group(2).lower() in _MONTHS:
        return f"{m.group(1)}-{_MONTHS[m.group(2).lower()]:02d}-01"
    m = re.fullmatch(r"(\d{4}) Q([1-4])", s)                       # ONS: 2024 Q1
    if m:
        return f"{m.group(1)}-{(int(m.group(2)) - 1) * 3 + 1:02d}-01"
    m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})", s)                  # BoJ: 20250131
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return None


def _today_jst():
    from core.analysis import today_jst
    return today_jst()


def _num(x):
    try:
        v = float(x)
        if v != v or v in (float("inf"), float("-inf")):  # NaN / inf は JSON を壊すので捨てる
            return None
        return v
    except (TypeError, ValueError):
        return None


def _clean(rows):
    out = {}
    for d, v in rows:
        if d and v is not None:
            out[d] = v
    return sorted(out.items())


# ---------------------------------------------------------------- 統計・金利系
def fetch_fred(series_id: str, since: str = "2014-01-01"):
    """FRED(セントルイス連銀)。APIキー不要のCSVエンドポイント。"""
    url = ("https://fred.stlouisfed.org/graph/fredgraph.csv?id="
           f"{urllib.parse.quote(series_id)}&cosd={since}")
    return parse_fred_csv(http_text(url, timeout=15))


def parse_fred_csv(text: str):
    rows = list(csv.reader(io.StringIO(text)))
    if len(rows) < 2:
        raise ValueError("FRED: empty")
    out = []
    for r in rows[1:]:
        if len(r) >= 2:
            out.append((parse_period(r[0]), _num(r[1])))
    res = _clean(out)
    if not res:
        raise ValueError("FRED: no data")
    return res


def fetch_dbnomics_multi(series_ids, offset: float = 0.0):
    """年代ごとに分かれた系列(中国国家統計局など)を連結。offset は値から引く数(前年同月=100 → 前年比%)。"""
    merged = {}
    errs = []
    for sid in series_ids:
        try:
            for d, v in fetch_dbnomics(sid):
                merged[d] = v - offset
        except Exception as e:  # noqa: BLE001
            errs.append(f"{sid}:{e!r}")
    if not merged:
        raise ValueError("DBnomics multi: " + " | ".join(errs))
    return sorted(merged.items())


def fetch_ons(path: str):
    """英国統計局(ONS)時系列JSON。例 path='employmentandlabourmarket/peoplenotinwork/unemployment/timeseries/mgsx/lms'"""
    js = json.loads(http_text(f"https://www.ons.gov.uk/{path}/data"))
    return parse_ons(js)


def parse_ons(js: dict):
    rows = js.get("months") or js.get("quarters") or js.get("years") or []
    res = _clean([(parse_period(r.get("date", "")), _num(r.get("value"))) for r in rows])
    if not res:
        raise ValueError("ONS: no data")
    return res


def fetch_boj(db: str, code: str, since: str = "201401"):
    """日本銀行 時系列統計データ検索サイト API。例 db='FM01', code='STRDCLUCON'(無担保コール翌日物)"""
    url = ("https://www.stat-search.boj.or.jp/api/v1/getDataCode?format=json&lang=en"
           f"&db={db}&code={urllib.parse.quote(code)}&startDate={since}")
    out = {}
    pos = None
    for _ in range(20):
        js = json.loads(http_text(url + (f"&startPosition={pos}" if pos else "")))
        if js.get("STATUS") != 200:
            raise ValueError(f"BoJ: {js.get('MESSAGE')}")
        for rs in js.get("RESULTSET", []):
            vals = rs.get("VALUES", {})
            for d, v in zip(vals.get("SURVEY_DATES", []), vals.get("VALUES", [])):
                out[parse_period(str(d))] = _num(v)
        pos = js.get("NEXTPOSITION")
        if not pos:
            break
    res = _clean(out.items())
    if not res:
        raise ValueError("BoJ: no data")
    return res


_ERA = {"M": 1867, "T": 1911, "S": 1925, "H": 1988, "R": 2018}


def fetch_mof_jgb(col: int = 10, since_year: int = 2014):
    """財務省 国債金利情報(全期間CSV)。和暦日付。col=10 は10年。"""
    raw = http_get("https://www.mof.go.jp/jgbs/reference/interest_rate/data/jgbcm_all.csv", timeout=60)
    return parse_mof_jgb(raw.decode("cp932", "replace"), col, since_year)


def parse_mof_jgb(text: str, col: int = 10, since_year: int = 2014):
    out = []
    for r in csv.reader(io.StringIO(text)):
        if len(r) <= col:
            continue
        m = re.fullmatch(r"([MTSHR])(\d+)\.(\d+)\.(\d+)", r[0].strip())
        if not m:
            continue
        y = _ERA[m.group(1)] + int(m.group(2))
        if y < since_year:
            continue
        out.append((f"{y}-{int(m.group(3)):02d}-{int(m.group(4)):02d}", _num(r[col])))
    res = _clean(out)
    if not res:
        raise ValueError("MOF: no data")
    return res


def fetch_nyfed_effr(since: str = "2014-01-01"):
    """ニューヨーク連銀 実効FF金利(EFFR)。"""
    url = ("https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json?"
           f"startDate={since}&endDate={_today_jst().isoformat()}")
    js = json.loads(http_text(url, timeout=60))
    res = _clean([(r.get("effectiveDate"), _num(r.get("percentRate"))) for r in js.get("refRates", [])])
    if not res:
        raise ValueError("NYFed: no data")
    return res


_BLS_CACHE = {"t": 0.0, "data": {}}
_BLS_LOCK = __import__("threading").Lock()
BLS_SERIES = ["LNS14000000", "CES0000000001", "CUUR0000SA0", "CUUR0000SA0L1E"]


def fetch_bls(series_id: str):
    """米労働統計局(BLS)公式API v1(キー不要。1日の回数制限があるため全系列を1回でまとめて取得)。"""
    import time as _t
    with _BLS_LOCK:   # 4指標が同時に走っても1回しか POST しない(1日の回数制限対策)
        if _t.time() - _BLS_CACHE["t"] > 600 or series_id not in _BLS_CACHE["data"]:
            ids = sorted(set(BLS_SERIES + [series_id]))
            end = _today_jst().year
            body = json.dumps({"seriesid": ids, "startyear": str(end - 9), "endyear": str(end)}).encode()
            req = urllib.request.Request("https://api.bls.gov/publicAPI/v1/timeseries/data/", data=body,
                                         headers={"User-Agent": UA, "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=TIMEOUT, context=ssl.create_default_context()) as r:
                js = json.loads(r.read().decode("utf-8"))
            if js.get("status") != "REQUEST_SUCCEEDED":
                raise ValueError(f"BLS: {js.get('status')} {js.get('message')}")
            _BLS_CACHE["data"] = {x["seriesID"]: parse_bls_series(x) for x in js["Results"]["series"]}
            _BLS_CACHE["t"] = _t.time()
    res = _BLS_CACHE["data"].get(series_id) or []
    if not res:
        raise ValueError("BLS: no data")
    return res


def parse_bls_series(x: dict):
    out = []
    for o in x.get("data", []):
        per = o.get("period", "")
        if per.startswith("M") and per != "M13":
            out.append((f"{o['year']}-{int(per[1:]):02d}-01", _num(o.get("value"))))
    return _clean(out)


def fetch_treasury_10y(months: int = 3):
    """米財務省 日次イールドカーブ(直近数か月)。長期履歴はFRB H.15と連結して使う。"""
    out = []
    d = _today_jst().replace(day=1)
    for _ in range(months):
        url = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml?"
               f"data=daily_treasury_yield_curve&field_tdr_date_value_month={d.year}{d.month:02d}")
        out += parse_treasury_xml(http_get(url))
        d = (d.replace(day=1) - __import__("datetime").timedelta(days=1)).replace(day=1)
    res = _clean(out)
    if not res:
        raise ValueError("Treasury: no data")
    return res


def parse_treasury_xml(xml: bytes, field: str = "BC_10YEAR"):
    out = []
    root = ET.fromstring(xml)
    for el in root.iter():
        if _ltag(el) != "properties":
            continue
        dt = val = None
        for c in el:
            t = _ltag(c)
            if t == "new_date":
                dt = (c.text or "")[:10]
            elif t == field.lower():
                val = _num(c.text)
        if dt:
            out.append((dt, val))
    return out


def fetch_oecd(flow: str, key: str, since: str = "2014-01"):
    """OECD データAPI(SDMX)。各国統計局の公表値を収録。"""
    url = f"https://sdmx.oecd.org/public/rest/data/{flow}/{key}?startPeriod={since}&format=csv"
    rd = csv.DictReader(io.StringIO(http_text(url, timeout=60)))
    res = _clean([(parse_period(r.get("TIME_PERIOD", "")), _num(r.get("OBS_VALUE"))) for r in rd])
    if not res:
        raise ValueError("OECD: no data")
    return res


def fetch_bis_cbpol(cc: str, freq: str = "M"):
    """BIS 各国中銀の政策金利(各中銀の公表値を収録)。"""
    url = f"https://stats.bis.org/api/v2/data/dataflow/BIS/WS_CBPOL/1.0/{freq}.{cc}?format=csv&startPeriod=2014-01"
    rd = csv.DictReader(io.StringIO(http_text(url)))
    res = _clean([(parse_period(r.get("TIME_PERIOD", "")), _num(r.get("OBS_VALUE"))) for r in rd])
    if not res:
        raise ValueError("BIS: no data")
    return res


def fetch_dbnomics(series_id: str):
    """DBnomics(各国統計機関・中銀の公表データを集約。APIキー不要)。"""
    url = f"https://api.db.nomics.world/v22/series/{series_id}?observations=1&format=json"
    return parse_dbnomics(json.loads(http_text(url)))


def parse_dbnomics(js: dict):
    docs = js["series"]["docs"]
    if not docs:
        raise ValueError("DBnomics: series not found")
    d = docs[0]
    periods = d.get("period_start_day") or d["period"]
    out = [(parse_period(p), _num(v)) for p, v in zip(periods, d["value"])]
    res = _clean(out)
    if not res:
        raise ValueError("DBnomics: no data")
    return res


def fetch_eurostat(dataset: str, params: dict, since: str = "2014-01"):
    """Eurostat 公式API(JSON-stat)。"""
    q = dict(params)
    q.update({"format": "JSON", "lang": "EN", "sinceTimePeriod": since})
    url = ("https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/"
           f"{dataset}?{urllib.parse.urlencode(q)}")
    return parse_jsonstat(json.loads(http_text(url, timeout=90)))


def parse_jsonstat(js: dict):
    tdim = js["dimension"]["time"]["category"]["index"]
    if isinstance(tdim, list):
        tdim = {k: i for i, k in enumerate(tdim)}
    vals = js["value"]
    if isinstance(vals, list):
        vals = {str(i): v for i, v in enumerate(vals)}
    out = [(parse_period(lbl), _num(vals.get(str(idx)))) for lbl, idx in tdim.items()]
    res = _clean(out)
    if not res:
        raise ValueError("Eurostat: no data")
    return res


def fetch_ecb(key: str, since: str = "2014-01-01"):
    """ECB Data Portal(SDMX)。例 key='FM/B.U2.EUR.4F.KR.DFR.LEV'"""
    url = f"https://data-api.ecb.europa.eu/service/data/{key}?format=csvdata&startPeriod={since}"
    return parse_ecb_csv(http_text(url))


def parse_ecb_csv(text: str):
    rd = csv.DictReader(io.StringIO(text))
    out = [(parse_period(r.get("TIME_PERIOD", "")), _num(r.get("OBS_VALUE"))) for r in rd]
    res = _clean(out)
    if not res:
        raise ValueError("ECB: no data")
    return res


def fetch_boe(code: str, since: str = "01/Jan/2014"):
    """Bank of England Statistical Interactive Database(CSV)。例 IUDBEDR=Bank Rate"""
    url = ("https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp?"
           f"csv.x=yes&Datefrom={since}&Dateto=now&SeriesCodes={code}&CSVF=TN&UsingCodes=Y&VPD=Y&VFD=N")
    rows = list(csv.reader(io.StringIO(http_text(url))))
    out = [(parse_period(r[0]), _num(r[1])) for r in rows[1:] if len(r) >= 2]
    res = _clean(out)
    if not res:
        raise ValueError("BoE: no data")
    return res


def fetch_rba(table: str, series_id: str):
    """RBA 統計表CSV。例 table='f1.1-data', series_id='FIRMMCRT'(キャッシュレート目標)"""
    url = f"https://www.rba.gov.au/statistics/tables/csv/{table}.csv"
    return parse_rba_csv(http_text(url), series_id)


def parse_rba_csv(text: str, series_id: str):
    rows = list(csv.reader(io.StringIO(text)))
    col = None
    start = 0
    for i, r in enumerate(rows):
        if r and r[0].strip().lower() == "series id":
            if series_id in r:
                col = r.index(series_id)
            start = i + 1
            break
    if col is None:
        raise ValueError(f"RBA: series {series_id} not found")
    out = []
    for r in rows[start:]:
        if len(r) > col:
            out.append((parse_period(r[0]), _num(r[col])))
    res = _clean(out)
    if not res:
        raise ValueError("RBA: no data")
    return res


# ---------------------------------------------------------------- 為替・株価
def fetch_ecb_fx_hist():
    """ECB 参照為替レート(1999年〜、日次、EUR基準)。戻り値 {date: {ccy: rate}}"""
    xml = http_get("https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.xml", timeout=60)
    return parse_ecb_fx_xml(xml)


def fetch_ecb_fx_daily():
    xml = http_get("https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml")
    return parse_ecb_fx_xml(xml)


def parse_ecb_fx_xml(xml: bytes):
    out = {}
    day = None
    for _, el in ET.iterparse(io.BytesIO(xml), events=("start",)):
        tag = el.tag.split("}")[-1]
        if tag == "Cube":
            if "time" in el.attrib:
                day = el.attrib["time"]
                out[day] = {"EUR": 1.0}
            elif "currency" in el.attrib and day:
                v = _num(el.attrib.get("rate"))
                if v:
                    out[day][el.attrib["currency"]] = v
    if not out:
        raise ValueError("ECB FX: no data")
    return out


def cross_series(hist: dict, base: str, quote: str):
    """EUR基準レートから base/quote(1 base = x quote)の時系列を作る"""
    rows = []
    for d, r in hist.items():
        if base in r and quote in r:
            rows.append((d, r[quote] / r[base]))
    return sorted(rows)


def fetch_yahoo(symbol: str, rng: str = "10y"):
    """Yahoo Finance chart API(二次)。戻り値 (series, meta)"""
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           f"{urllib.parse.quote(symbol)}?range={rng}&interval=1d")
    return parse_yahoo(json.loads(http_text(url)))


def parse_yahoo(js: dict):
    res = js["chart"]["result"][0]
    ts = res.get("timestamp") or []
    closes = res["indicators"]["quote"][0].get("close") or []
    out = []
    off = (res.get("meta") or {}).get("gmtoffset") or 0   # 取引所の現地日付(夏時間でも日付がずれない)
    for t, c in zip(ts, closes):
        out.append((datetime.fromtimestamp(t + off, timezone.utc).strftime("%Y-%m-%d"), _num(c)))
    series = _clean(out)
    if not series:
        raise ValueError("Yahoo: no data")
    return series, res.get("meta", {})


def parse_yahoo_ohlc(js: dict):
    """日足の始値・高値・安値・終値。日付は取引所の現地日付(gmtoffset反映)。戻り値 (bars, meta)"""
    res = js["chart"]["result"][0]
    meta = res.get("meta", {})
    off = int(meta.get("gmtoffset") or 0)
    q = (res.get("indicators", {}).get("quote") or [{}])[0]

    def col(name, i):
        arr = q.get(name) or []
        return _num(arr[i]) if i < len(arr) else None

    bars = {}
    for i, t in enumerate(res.get("timestamp") or []):
        o, h, l, c = col("open", i), col("high", i), col("low", i), col("close", i)
        if h is None or l is None or c is None:
            continue
        d = datetime.fromtimestamp(t + off, timezone.utc).strftime("%Y-%m-%d")
        bars[d] = {"date": d, "o": o, "h": h, "l": l, "c": c}     # 同じ日付は後の足を採用
    if not bars:
        raise ValueError("Yahoo: no OHLC data")
    return [bars[d] for d in sorted(bars)], meta


def fetch_yahoo_ohlc(symbol: str, rng: str = "1mo"):
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           f"{urllib.parse.quote(symbol)}?range={rng}&interval=1d")
    return parse_yahoo_ohlc(json.loads(http_text(url)))


def parse_cnbc_bars(js: dict):
    """CNBC の日足(終値)。日付は CNBC の取引日ラベル。土日のラベル(時間外の値)は捨てる"""
    out = []
    for b in (js.get("barData") or {}).get("priceBars") or []:
        t = str(b.get("tradeTime") or "")[:8]
        if len(t) != 8:
            continue
        d = f"{t[:4]}-{t[4:6]}-{t[6:]}"
        if date.fromisoformat(d).weekday() >= 5:
            continue
        out.append((d, _num(b.get("close"))))
    series = _clean(out)
    if not series:
        raise ValueError("CNBC: no data")
    return series


def fetch_cnbc_bars(symbol: str, since: str = "2005-01-01"):
    """CNBC の日足(二次)。例: JP10Y / US10Y / GB10Y / DE10Y / FR10Y / AU10Y / CN10Y"""
    # 配信側の一部が古い内容(直近数日が欠けた日足)を返すことがあるため、終了時刻を変えた別URLで4回取得して
    # 日付ごとに合わせる(どれかが最新なら欠けない)。全部失敗した時だけ例外
    day = (_today_jst() + timedelta(days=1)).strftime("%Y%m%d")
    merged, last_err = [], None
    for i in range(4):
        end = day + (datetime.now(timezone.utc) + timedelta(seconds=i)).strftime("%H%M%S")
        url = (f"https://ts-api.cnbc.com/harmony/app/bars/{urllib.parse.quote(symbol)}/1D/"
               f"{since.replace('-', '')}000000/{end}/adjusted/EST5EDT.json")
        try:
            merged += parse_cnbc_bars(json.loads(http_text(url)))
        except Exception as e:  # noqa: BLE001
            last_err = e
    if not merged:
        raise last_err or ValueError("CNBC: no data")
    return _clean(merged)


def parse_cnbc_quotes(js: dict):
    """CNBC の現在値。戻り値 {symbol: {"value", "prev", "time"(UNIX秒)}}"""
    out = {}
    qs = (js.get("FormattedQuoteResult") or {}).get("FormattedQuote") or []
    for q in qs if isinstance(qs, list) else [qs]:
        v = _num(str(q.get("last", "")).rstrip("%").replace(",", ""))
        if v is None:
            continue
        prev = _num(str(q.get("previous_day_closing", "")).rstrip("%").replace(",", ""))
        t = None
        try:
            t = int(datetime.strptime(q.get("last_time", ""), "%Y-%m-%dT%H:%M:%S.%f%z").timestamp())
        except (TypeError, ValueError):
            pass
        out[q.get("symbol")] = {"value": v, "prev": prev, "time": t}
    return out


def fetch_cnbc_quotes(symbols):
    url = ("https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol?symbols="
           + urllib.parse.quote("|".join(symbols)) + "&requestMethod=itv&noform=1&partnerId=2&fund=1&exthrs=1&output=json")
    return parse_cnbc_quotes(json.loads(http_text(url, headers={"User-Agent": "Mozilla/5.0"})))


def parse_yahoo_intraday(js: dict):
    """日中足の終値。時刻はUTCのISO文字列(例 2026-11-30T12:15Z)。戻り値 [[時刻, 終値], ...]"""
    res = js["chart"]["result"][0]
    q = (res.get("indicators", {}).get("quote") or [{}])[0]
    closes = q.get("close") or []
    rows = {}
    for t, c in zip(res.get("timestamp") or [], closes):
        c = _num(c)
        if c is None:
            continue
        rows[int(t)] = c
    if not rows:
        raise ValueError("Yahoo: no intraday data")
    return [[datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), rows[t]] for t in sorted(rows)]


def fetch_yahoo_intraday(symbol: str, rng: str = "5d", interval: str = "15m"):
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           f"{urllib.parse.quote(symbol)}?range={rng}&interval={interval}")
    return parse_yahoo_intraday(json.loads(http_text(url)))


def fetch_stooq(symbol: str):
    """Stooq 日足CSV(二次の予備)。"""
    text = http_text(f"https://stooq.com/q/d/l/?s={urllib.parse.quote(symbol)}&i=d")
    rd = csv.DictReader(io.StringIO(text))
    res = _clean([(parse_period(r.get("Date", "")), _num(r.get("Close"))) for r in rd])
    if not res:
        raise ValueError("Stooq: no data")
    return res


# ---------------------------------------------------------------- ニュース(RSS/Atom/RDF)
def _ltag(el):
    return el.tag.split("}")[-1].lower()


def _child_text(el, name):
    for c in el:
        if _ltag(c) == name:
            return (c.text or "").strip(), c
    return "", None


def _parse_dt(s: str):
    s = (s or "").strip()
    if not s:
        return None
    try:
        dt = parsedate_to_datetime(s)
    except (TypeError, ValueError):
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def parse_feed(xml: bytes, limit: int = 25):
    root = ET.fromstring(xml)
    items = []
    for el in root.iter():
        if _ltag(el) not in ("item", "entry"):
            continue
        title, _ = _child_text(el, "title")
        link, lel = _child_text(el, "link")
        if not link and lel is not None:
            link = lel.attrib.get("href", "")
        if lel is not None and not link:
            link = lel.attrib.get("href", "")
        if not link:  # Atom: 複数linkのうち最初のhref
            for c in el:
                if _ltag(c) == "link" and c.attrib.get("href"):
                    link = c.attrib["href"]
                    break
        pub = ""
        for nm in ("pubdate", "date", "updated", "published"):
            pub, _ = _child_text(el, nm)
            if pub:
                break
        dt = _parse_dt(pub)
        if title:
            if not re.match(r"https?://", link or ""):
                link = ""   # javascript: 等のスキームを持ち込まない
            items.append({"title": re.sub(r"\s+", " ", title), "link": link,
                          "time": dt.isoformat() if dt else ""})
    items.sort(key=lambda x: x["time"], reverse=True)
    return items[:limit]


def fetch_bundesbank(key: str, since: str = "2005-01-01"):
    """ドイツ連銀 時系列DB(CSV)。区切り文字・小数点が仕様で変わっても読めるよう緩く解釈する。"""
    url = f"https://api.statistiken.bundesbank.de/rest/data/{key}?format=csv&startPeriod={since}&lang=en"
    return parse_bundesbank_csv(http_text(url, timeout=60))


def parse_bundesbank_csv(text: str):
    lines = [l for l in text.splitlines() if l.strip()]
    delim = ";" if lines and lines[0].count(";") >= lines[0].count(",") else ","
    out = []
    for cells in csv.reader(lines, delimiter=delim):
        cells = [c.strip() for c in cells]
        for i, c in enumerate(cells):
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", c):
                for v in cells[i + 1:]:
                    n = _num(v.replace(",", ".") if delim == ";" else v)
                    if n is not None:
                        out.append((c, n))
                        break
                break
    res = _clean(out)
    if not res:
        raise ValueError("Bundesbank: no data")
    return res


US_TENORS = [("BC_1MONTH", "1M"), ("BC_3MONTH", "3M"), ("BC_6MONTH", "6M"), ("BC_1YEAR", "1Y"), ("BC_2YEAR", "2Y"),
             ("BC_3YEAR", "3Y"), ("BC_5YEAR", "5Y"), ("BC_7YEAR", "7Y"), ("BC_10YEAR", "10Y"), ("BC_20YEAR", "20Y"),
             ("BC_30YEAR", "30Y")]
JP_TENORS = {1: "1Y", 2: "2Y", 3: "3Y", 4: "4Y", 5: "5Y", 6: "6Y", 7: "7Y", 8: "8Y", 9: "9Y", 10: "10Y",
             11: "15Y", 12: "20Y", 13: "25Y", 14: "30Y", 15: "40Y"}


def parse_treasury_curve(xml: bytes):
    """米財務省の日次イールドカーブ(全年限)。戻り値 [(日付, {年限: 利回り})]"""
    out = []
    names = {f.lower(): t for f, t in US_TENORS}
    for el in ET.fromstring(xml).iter():
        if _ltag(el) != "properties":
            continue
        dt, row = None, {}
        for c in el:
            t = _ltag(c)
            if t == "new_date":
                dt = (c.text or "")[:10]
            elif t in names and _num(c.text) is not None:
                row[names[t]] = _num(c.text)
        if dt and row:
            out.append((dt, row))
    return sorted(dict(out).items())


def fetch_treasury_curve(months: int = 14):
    out = []
    d = _today_jst().replace(day=1)
    for _ in range(months):
        url = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml?"
               f"data=daily_treasury_yield_curve&field_tdr_date_value_month={d.year}{d.month:02d}")
        try:
            out += parse_treasury_curve(http_get(url))
        except Exception:  # noqa: BLE001  一部の月が取れなくても続行
            pass
        d = (d.replace(day=1) - __import__("datetime").timedelta(days=1)).replace(day=1)
    res = sorted(dict(out).items())
    if not res:
        raise ValueError("Treasury curve: no data")
    return res


def parse_mof_curve(text: str, since_year: int = 2025):
    """財務省の国債金利(全年限)。戻り値 [(日付, {年限: 利回り})]"""
    out = {}
    for r in csv.reader(io.StringIO(text)):
        m = re.fullmatch(r"([MTSHR])(\d+)\.(\d+)\.(\d+)", (r[0] if r else "").strip())
        if not m:
            continue
        y = _ERA[m.group(1)] + int(m.group(2))
        if y < since_year:
            continue
        row = {t: _num(r[i]) for i, t in JP_TENORS.items() if i < len(r) and _num(r[i]) is not None}
        if row:
            out[f"{y}-{int(m.group(3)):02d}-{int(m.group(4)):02d}"] = row
    if not out:
        raise ValueError("MOF curve: no data")
    return sorted(out.items())


def fetch_mof_curve(since_year: int | None = None):
    since_year = since_year or (_today_jst().year - 2)
    raw = http_get("https://www.mof.go.jp/jgbs/reference/interest_rate/data/jgbcm_all.csv", timeout=60)
    return parse_mof_curve(raw.decode("cp932", "replace"), since_year)


def parse_cot(rows):
    """CFTC(Socrata)の週次ポジション。非商業(投機筋)の買い・売り・建玉。戻り値 [[日付, 買い, 売り, 建玉]] 古い順"""
    out = []
    for r in rows:
        d = str(r.get("report_date_as_yyyy_mm_dd", ""))[:10]
        lg, sh, oi = _num(r.get("noncomm_positions_long_all")), _num(r.get("noncomm_positions_short_all")), _num(r.get("open_interest_all"))
        if d and lg is not None and sh is not None:
            out.append([d, lg, sh, oi])
    out = sorted(out)
    if not out:
        raise ValueError("COT: no data")
    return out


def fetch_cot(code: str, limit: int = 60):
    url = ("https://publicreporting.cftc.gov/resource/6dca-aqww.json?"
           f"cftc_contract_market_code={urllib.parse.quote(code)}&$order=report_date_as_yyyy_mm_dd%20DESC&$limit={int(limit)}")
    return parse_cot(json.loads(http_text(url, timeout=30)))


def fetch_feed(url: str, limit: int = 25):
    return parse_feed(http_get(url), limit)


def fetch_html_links(url: str, must_contain: str = "", limit: int = 20):
    """RSSの無いサイト向けの簡易リンク抽出(PBoC英語サイトなど)。"""
    html = http_text(url)
    base = url
    items, seen = [], set()
    for href, text in re.findall(r'<a[^>]+href="([^"#]+)"[^>]*>\s*([^<]{20,200}?)\s*</a>', html, re.I):
        if must_contain and must_contain not in href:
            continue
        link = urllib.parse.urljoin(base, href)
        if link in seen:
            continue
        seen.add(link)
        items.append({"title": re.sub(r"\s+", " ", text), "link": link, "time": ""})
        if len(items) >= limit:
            break
    if not items:
        raise ValueError("no links")
    return items


def fetch_ff_calendar():
    """Forex Factory の週間カレンダー(High・Mediumのみ)。core/ffcal.py 参照"""
    from . import ffcal
    return ffcal.fetch(http_get)


def today() -> str:
    return _today_jst().isoformat()
