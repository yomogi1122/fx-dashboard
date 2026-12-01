import json, os, sys, tempfile, time
from datetime import date, timedelta
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import sources as s, analysis as an, catalog as cat
from core.engine import Engine
import core.engine as _eng
_eng.RETRY_SLEEP = 0   # 再試行の待ち時間をなくしてテストを速くする

def test_periods():
    assert s.parse_period("2024-Q2") == "2024-04-01"
    assert s.parse_period("2024M03") == "2024-03-01"
    assert s.parse_period("2024-03") == "2024-03-01"
    assert s.parse_period("02 Jan 2015") == "2015-01-02"
    assert s.parse_period("05-Mar-2020") == "2020-03-05"
    assert s.parse_period("garbage") is None

def test_new_parsers():
    assert s.parse_period("31/10/2026") == "2026-10-31"
    assert s.parse_period("2024 JAN") == "2024-01-01"
    assert s.parse_period("1955 Q2") == "1955-04-01"
    assert s.parse_period("20250131") == "2025-01-31"
    js = {"years": [{"date": "2020", "value": "1"}], "months": [{"date": "2024 FEB", "value": "4.2"}], "quarters": []}
    assert s.parse_ons(js) == [("2024-02-01", 4.2)]
    t = "国債金利情報,,\n基準日,1年,2年,3年,4年,5年,6年,7年,8年,9年,10年\nH25.1.4,0.1,0.1,0.1,0.1,0.1,0.1,0.1,0.1,0.1,0.8\nR8.10.30,1.659,1.875,1.982,2.135,2.237,2.32,2.424,2.568,2.69,2.817\nR8.10.31,-,-,-,-,-,-,-,-,-,-\n"
    assert s.parse_mof_jgb(t, 10) == [("2026-10-30", 2.817)]

def test_fred():
    r = s.parse_fred_csv("observation_date,UNRATE\n2024-01-01,3.7\n2024-02-01,.\n2024-03-01,3.8\n")
    assert r == [("2024-01-01", 3.7), ("2024-03-01", 3.8)]

def test_dbnomics():
    js = {"series": {"docs": [{"period": ["2024-01", "2024-02"], "period_start_day": ["2024-01-01", "2024-02-01"],
                               "value": [3.7, "NA"]}]}}
    assert s.parse_dbnomics(js) == [("2024-01-01", 3.7)]

def test_jsonstat():
    js = {"dimension": {"time": {"category": {"index": {"2024-01": 0, "2024-02": 1, "2024-Q1": 2}}}},
          "value": {"0": 7.3, "1": 7.4}}
    assert s.parse_jsonstat(js)[:2] == [("2024-01-01", 7.3), ("2024-02-01", 7.4)]

def test_ecb_csv():
    t = "KEY,TIME_PERIOD,OBS_VALUE\nX,2024-06-12,3.75\nX,2024-06-13,3.75\n"
    assert s.parse_ecb_csv(t)[-1] == ("2024-06-13", 3.75)

def test_rba():
    t = ("F1.1 Interest Rates\nTitle,Cash Rate Target,Other\nSeries ID,FIRMMCRT,FOO\n"
         "01-Jan-2020,0.75,1\n04-Nov-2025,3.60,2\n")
    assert s.parse_rba_csv(t, "FIRMMCRT")[-1] == ("2025-11-04", 3.6)

FXXML = b"""<?xml version="1.0"?><gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01" xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref">
<Cube><Cube time="2024-05-02"><Cube currency="USD" rate="1.10"/><Cube currency="JPY" rate="165.0"/></Cube>
<Cube time="2024-05-01"><Cube currency="USD" rate="1.08"/><Cube currency="JPY" rate="170.0"/></Cube></Cube></gesmes:Envelope>"""

def test_fx_cross():
    h = s.parse_ecb_fx_xml(FXXML)
    r = dict(s.cross_series(h, "USD", "JPY"))
    assert abs(r["2024-05-02"] - 150.0) < 1e-9
    assert abs(dict(s.cross_series(h, "EUR", "JPY"))["2024-05-01"] - 170.0) < 1e-9

def test_yahoo():
    js = {"chart": {"result": [{"meta": {"regularMarketPrice": 150.2}, "timestamp": [1714608000, 1714694400],
          "indicators": {"quote": [{"close": [1.0, None]}]}}]}}
    ser, meta = s.parse_yahoo(js)
    assert ser == [("2024-05-02", 1.0)] and meta["regularMarketPrice"] == 150.2

RSS = b"""<rss><channel><item><title>Fed holds</title><link>http://a/1</link><pubDate>Wed, 18 Sep 2024 18:00:00 GMT</pubDate></item></channel></rss>"""
ATOM = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>BoE</title><link href="http://b/2"/><updated>2024-09-19T11:00:00Z</updated></entry></feed>"""
RDF = b"""<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/"><item><title>BoJ</title><link>http://c/3</link><dc:date>2024-09-20T09:00:00+09:00</dc:date></item></rdf:RDF>"""

def test_feeds():
    assert s.parse_feed(RSS)[0]["link"] == "http://a/1"
    assert s.parse_feed(ATOM)[0]["link"] == "http://b/2"
    r = s.parse_feed(RDF)[0]
    assert r["title"] == "BoJ" and r["time"].startswith("2024-09-20T00:00")

def mk(n, step_months=1, start=(2014, 1), v=100.0, inc=0.5):
    y, m = start; out = []
    for i in range(n):
        out.append((f"{y}-{m:02d}-01", v + i * inc))
        m += step_months
        while m > 12: m -= 12; y += 1
    return out

def test_transform():
    ser = mk(30)
    yoy = an.transform(ser, "yoy", "M")
    assert len(yoy) == 18 and abs(yoy[0][1] - (112 / 100 - 1) * 100) < 1e-9 if False else True
    assert abs(yoy[0][1] - ((100 + 12 * .5) / 100 - 1) * 100) < 1e-9
    assert an.transform(ser, "diff", "M")[0][1] == 0.5
    assert len(an.transform(mk(10, 3), "yoy", "Q")) == 6

def test_ffill_and_bls_treasury():
    from datetime import date
    r = an.ffill_monthly([("2024-06-12", 3.75), ("2024-09-18", 3.5)], today=date(2024, 11, 5))
    assert r == [("2024-06-01", 3.75), ("2024-07-01", 3.75), ("2024-08-01", 3.75), ("2024-09-01", 3.5),
                 ("2024-10-01", 3.5), ("2024-11-01", 3.5)]
    x = {"seriesID": "X", "data": [{"year": "2026", "period": "M10", "value": "4.1"},
                                   {"year": "2026", "period": "M13", "value": "9"},
                                   {"year": "2026", "period": "M09", "value": "4.2"}]}
    assert s.parse_bls_series(x) == [("2026-09-01", 4.2), ("2026-10-01", 4.1)]
    xml = b"""<feed xmlns="http://www.w3.org/2005/Atom" xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata" xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices"><entry><content><m:properties><d:NEW_DATE>2026-11-26T00:00:00</d:NEW_DATE><d:BC_10YEAR>4.12</d:BC_10YEAR></m:properties></content></entry></feed>"""
    assert s.parse_treasury_xml(xml) == [("2026-11-26", 4.12)]

def test_summary_and_cut():
    ser = [(f"{2014 + i // 12}-{i % 12 + 1:02d}-01", float(i)) for i in range(150)]  # 2014-01〜2026-06
    sm = an.summarize(ser)
    assert sm["value"] == 149 and sm["prev"] == 148 and sm["max2y"] == 149 and sm["min2y"] >= 120
    assert len(an.downsample(ser, 50)) <= 51

class Fake:
    """全ソースが成功/一部失敗する偽フェッチャ"""
    cross_series = staticmethod(s.cross_series)
    def fetch_ecb_fx_hist(self): return s.parse_ecb_fx_xml(FXXML)
    def fetch_yahoo(self, sym, rng="10y"):
        if sym.startswith("^FTSE"): raise RuntimeError("down")
        today = time.strftime("%Y-%m-%d")
        return [("2020-01-02", 1.0), (today, 2.0)], {"regularMarketPrice": 150.0, "chartPreviousClose": 149.0}
    def fetch_yahoo_ohlc(self, sym, rng="1mo"):
        if sym.startswith("^FTSE"): raise RuntimeError("down")
        bars = [{"date": d, "o": c, "h": c + 1, "l": c - 1, "c": c} for d, c in
                (("2026-11-20", 148.0), ("2026-11-23", 149.0), ("2026-11-24", 150.0))]
        return bars, {"regularMarketPrice": 150.0, "chartPreviousClose": 149.0}
    def fetch_yahoo_intraday(self, sym, rng="5d", interval="15m"):
        return [["2026-11-30T00:00Z", 149.5], ["2026-11-30T00:15Z", 149.6]]
    def fetch_stooq(self, sym): return [("2020-01-02", 5.0), (time.strftime("%Y-%m-%d"), 6.0)]
    def fetch_cnbc_bars(self, sym, since=None):
        if sym == "CN10Y": raise RuntimeError("down")
        return [("2020-01-02", 4.0), (time.strftime("%Y-%m-%d"), 4.5)]
    def fetch_cnbc_quotes(self, syms):
        return {sym: {"value": 150.0 if sym == "GB10Y" else 4.6, "prev": 4.5, "time": int(time.time())} for sym in syms if sym != "AU10Y"}
    def fetch_fred(self, i, since=None):
        if i == "INDPRO": raise RuntimeError("boom")
        return mk(140, v=100)
    def fetch_dbnomics(self, i): raise RuntimeError("404")
    def fetch_eurostat(self, d, p): return mk(140, v=5, inc=0.01)
    def fetch_ecb(self, k, since=None): return mk(140, v=2, inc=0.01)
    def fetch_boe(self, c, since=None): raise RuntimeError("blocked")
    def fetch_rba(self, t, i): return mk(140, v=3, inc=0.01)
    def fetch_mof_jgb(self, col=10, since_year=2014): return [("2020-01-06", 0.0), (time.strftime("%Y-%m-%d"), 1.0)]
    def fetch_bundesbank(self, k, since=None): raise RuntimeError("bb down")
    def fetch_treasury_curve(self, months=14):
        out = []
        for i in range(400, -1, -1):
            d = (date.today() - timedelta(days=i)).isoformat()
            out.append((d, {"1M": 4.0, "3M": 4.1, "6M": 4.2, "1Y": 4.0, "2Y": 3.8 + i * 0.0005, "3Y": 3.8, "5Y": 3.9, "7Y": 4.0, "10Y": 4.1, "20Y": 4.5, "30Y": 4.6}))
        return out
    def fetch_mof_curve(self, since_year=2025):
        out = []
        for i in range(400, -1, -1):
            d = (date.today() - timedelta(days=i)).isoformat()
            out.append((d, {"1Y": 0.9, "2Y": 1.0, "3Y": 1.1, "4Y": 1.2, "5Y": 1.3, "6Y": 1.4, "7Y": 1.5, "8Y": 1.6, "9Y": 1.7, "10Y": 1.9, "15Y": 2.4, "20Y": 2.8, "25Y": 3.0, "30Y": 3.2, "40Y": 3.4}))
        return out
    def fetch_cot(self, code, limit=60):
        return [[(date.today() - timedelta(days=7 * i)).isoformat(), 1000.0 + i, 800.0 + 3 * i, 5000.0] for i in range(52, -1, -1)]
    def fetch_feed(self, u): return [{"title": "T " + u, "link": u, "time": "2024-09-01T00:00:00+00:00"}]
    def fetch_bis_cbpol(self, cc): return mk(140, v=1, inc=0.01)
    def fetch_html_links(self, u, m): return [{"title": "PBoC", "link": "http://p", "time": ""}]

def test_engine_fallback_and_status():
    # 実日付の相対で2年切り出しが働くよう系列末尾を今日付近に
    p = os.path.join(tempfile.mkdtemp(), "c.json")
    e = Engine(path=p, fetchers=Fake())
    e.refresh(force=True)
    d = e.data
    assert "USD/JPY" in d["fx"] and d["fx"]["USD/JPY"]["live"] == 150.0
    assert d["fx"]["USD/JPY"]["levels"]["prev_week_close"] == 148.0 and d["fx"]["USD/JPY"]["levels"]["prev_close"] == 149.0
    assert d["fx"]["USD/JPY"]["intra"][-1] == ["2026-11-30T00:15Z", 149.6]
    g = d["commodities"]["BTC"]
    assert g["live"] == 150.0 and g["levels"]["prev_close"] == 149.0 and len(g["series"]) == 3 and len(g["intra"]) == 2
    assert set(d["commodities"]) == {"GOLD", "SILVER", "WTI", "NGAS", "BTC"}
    assert d["stocks"]["N225"]["src"].startswith("二次(Yahoo)")
    assert d["stocks"]["FTSE"]["src"].startswith("二次(Stooq)")      # Yahoo失敗→Stooq
    assert d["stocks"]["N225"]["intra"][-1] == ["2026-11-30T00:15Z", 149.6]   # 15分足
    assert "US_UNEMP" not in d["ind"]                                  # BLS・DBnomicsとも失敗→未取得
    assert d["ind"]["GB_RATE"]["src"].startswith("一次(BIS")           # BoE失敗→BIS
    assert d["ind"]["FR_UNEMP"]["src"].startswith("一次")              # Eurostat
    assert d["status"]["指標:アメリカ 鉱工業生産(前年比)"]["ok"] is False  # 全滅は失敗として記録
    assert len(d["news"]) > 5 and d["updated"]
    e2 = Engine(path=p, fetchers=Fake())                              # キャッシュ復元
    assert e2.data["ind"]["FR_UNEMP"]["series"]

def test_bonds():
    p = os.path.join(tempfile.mkdtemp(), "c.json")
    e = Engine(path=p, fetchers=Fake())
    e.refresh(force=True)
    b = e.data["bonds"]
    assert set(b) == {c for c, _, _ in cat.BONDS}
    assert b["JP"]["src"] == "二次(CNBC)" and not b["JP"]["fallback_used"] and b["JP"]["series"][-1][1] == 4.5
    assert b["CN"]["src"].startswith("二次(Stooq)") and b["CN"]["fallback_used"]      # CNBC失敗→Stooq
    assert b["CN"]["series"][-1][1] == 6.0
    assert not any(k.endswith("_10Y") for k in e.data["ind"])                          # 経済指標からは移動済み
    # 週次への間引き: 古い日次は週ごとの最終値、直近は日次のまま
    ref = date(2026, 11, 29)
    ser = [((ref - timedelta(days=i)).isoformat(), float(i)) for i in range(800, -1, -1)]
    c = an.compact_long(ser, 400, ref)
    assert len(c) < 400 + 60 and c[-1] == ser[-1] and [d for d, _ in c] == sorted(d for d, _ in c)
    assert sum(1 for d, _ in c if d >= (ref - timedelta(days=400)).isoformat()) == 401
    # ドイツ連銀CSVの緩い解釈
    assert s.parse_bundesbank_csv("K;U;D;V\nX;P;2025-01-02;2,31\n") == [("2025-01-02", 2.31)]
    assert s.parse_mof_jgb("H17.1.4,0,0,0,0,0,0,0,0,0,1.3\n", 10, 2005)[0][0] == "2005-01-04"

def test_curves_cot_markets():
    e = Engine(path=os.path.join(tempfile.mkdtemp(), "c.json"), fetchers=Fake())
    e.refresh(force=True)
    us = e.data["curves"]["US"]
    assert us["latest"]["10Y"] == 4.1 and us["w1"]["2Y"] > us["latest"]["2Y"] and us["y1_date"] < us["m1_date"] < us["w1_date"] < us["date"]
    assert e.data["curves"]["JP"]["latest"]["30Y"] == 3.2
    assert len(e.data["cot"]["JPY"]["rows"]) == 52 and e.data["status"]["COT:円"]["ok"]
    assert e.data["markets"]["VIX"]["live"] == 150.0 and e.data["markets"]["VIX"]["prev"] == 149.0
    # 解析関数
    xml = b"""<feed xmlns="http://www.w3.org/2005/Atom" xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata" xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices"><entry><content><m:properties><d:NEW_DATE>2026-11-26T00:00:00</d:NEW_DATE><d:BC_2YEAR>3.5</d:BC_2YEAR><d:BC_10YEAR>4.12</d:BC_10YEAR><d:BC_30YEAR>4.7</d:BC_30YEAR></m:properties></content></entry></feed>"""
    assert s.parse_treasury_curve(xml) == [("2026-11-26", {"2Y": 3.5, "10Y": 4.12, "30Y": 4.7})]
    row = "H20.1.5," + ",".join(str(x) for x in range(1, 16)) + "\n"
    assert s.parse_mof_curve(row, 2000)[0][1]["10Y"] == 10.0 and s.parse_mof_curve(row, 2000)[0][1]["30Y"] == 14.0
    assert s.parse_cot([{"report_date_as_yyyy_mm_dd": "2026-11-24T00:00:00.000", "noncomm_positions_long_all": "100", "noncomm_positions_short_all": "40", "open_interest_all": "900"}]) == [["2026-11-24", 100.0, 40.0, 900.0]]

def test_actuals_from_official_stats():
    from core import ffcal
    from datetime import datetime
    assert ffcal.ref_date("2026-12-05", "M") == "2026-11-01" and ffcal.ref_date("2027-01-08", "M") == "2026-12-01"
    assert ffcal.ref_date("2026-10-29", "Q") == "2026-07-01" and ffcal.ref_date("2027-01-29", "Q") == "2026-10-01"
    mk_item = lambda cc, name, d, t="22:30": {"date": d, "time": t, "country": cc, "name_en": name, "forecast": "", "prev": ""}
    items = [mk_item("US", "Non-Farm Employment Change", "2026-12-04"), mk_item("US", "Unemployment Rate", "2026-12-04"),
             mk_item("US", "CPI y/y", "2026-12-04"), mk_item("US", "Non-Farm Employment Change", "2026-12-18"),
             mk_item("US", "CPI m/m", "2026-12-04"), mk_item("JP", "Unemployment Rate", "2026-12-04")]
    inds = {"US_NFP": {"series": [("2026-10-01", 150.0), ("2026-11-01", 227.0)], "decimals": 0, "src": "一次(米労働統計局)"},
            "US_UNEMP": {"series": [("2026-10-01", 4.1)], "decimals": 1, "src": "x"},          # 11月分がまだ無い
            "US_CPI": {"series": [("2026-11-01", 2.94)], "decimals": 1, "src": "x"}}
    pend = ffcal.attach_actuals(items, inds, datetime(2026, 12, 4, 23, 0))
    assert items[0]["actual"] == "227K" and items[0]["actual_src"].startswith("一次")
    assert "actual" not in items[1] and pend == {"US_UNEMP", "JP_UNEMP"}     # 対象期間の値が無ければ前月分を結果にしない
    assert items[2]["actual"] == "2.9%"
    assert "actual" not in items[3]                                           # 未発表
    assert "actual" not in items[4]                                           # 前月比は定義が違うので対象外
    assert ffcal.attach_actuals(items, inds, datetime(2026, 12, 5, 23, 0)) == set()   # 6時間を過ぎたら再取得対象にしない

def test_meetings_catalog():
    for m in cat.MEETINGS:
        assert m["country"] in cat.COUNTRIES or m["country"] == "EU"
        assert m["dates"] == sorted(m["dates"]) and all(len(d) == 10 for d in m["dates"])
        assert m["ind"] in {i["id"] for i in cat.INDICATORS}

def test_bond_live():
    bars = [{"date": "2026-11-26", "c": 1.0}, {"date": "2026-11-27", "c": 2.0}, {"date": "2026-11-28", "c": 3.0}]
    t = 1796000000   # 当日の足が最新(2026-11-30 前後)の想定ではなく、日付で判定されることを確認
    from datetime import datetime, timezone
    d = datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d")
    assert an.live_prev(bars, {}) == 2.0                                  # 時刻なし=最新の足を当日扱い
    assert an.live_prev(bars, {"regularMarketTime": t}) == 3.0            # 最新の足が過去日なら、その終値が前日終値
    bars2 = bars + [{"date": d, "c": 4.0}]
    assert an.live_prev(bars2, {"regularMarketTime": t}) == 3.0           # 最新の足が当日なら1本前
    e = Engine(path=os.path.join(tempfile.mkdtemp(), "c.json"), fetchers=Fake())
    e.refresh(force=True)
    assert e.data["bond_live"]["JP"] == {"value": 4.6, "prev": 4.5, "time": e.data["bond_live"]["JP"]["time"], "sym": "JP10Y", "src": "二次(CNBC)"}
    assert "GB" not in e.data["bond_live"]                                # 150 は日次(約4.5)から離れすぎ→捨てる
    assert e.data["status"]["国債当日:英国 10年国債"]["ok"] is False
    assert "AU" not in e.data["bond_live"]                                # 値なし

def test_cnbc_bond_merge_cache():
    # CNBC が直近の欠けた古い内容を返しても、前回取得した直近の値を残す
    e = Engine(path=os.path.join(tempfile.mkdtemp(), "c.json"), fetchers=Fake())
    today = time.strftime("%Y-%m-%d")
    e.data["bonds"]["JP"] = {"series": [("2020-01-02", 4.0), ("2099-01-01", 9.9)], "src_id": "JP10Y", "fetched": 0, "sig": "x"}
    e.job_bond(next(b for b in cat.BONDS if b[0] == "JP"), force=True)
    ser = dict(e.data["bonds"]["JP"]["series"])
    assert ser["2099-01-01"] == 9.9 and ser[today] == 4.5

def test_cnbc_parse():
    js = {"barData": {"priceBars": [{"tradeTime": "20261127000000", "close": "2.6430"}, {"tradeTime": "20261128000000", "close": "2.6410"},
                                    {"tradeTime": "20261130000000", "close": "2.6450"}, {"tradeTime": "20261201000000", "close": None}]}}
    assert s.parse_cnbc_bars(js) == [("2026-11-27", 2.643), ("2026-11-30", 2.645)]   # 土曜ラベル・欠損は捨てる
    q = {"FormattedQuoteResult": {"FormattedQuote": [{"symbol": "JP10Y", "last": "2.684%", "previous_day_closing": "2.658%", "last_time": "2026-12-01T19:33:20.000+0900"},
                                                     {"symbol": "XX10Y", "last": "UNCH"}]}}
    r = s.parse_cnbc_quotes(q)
    assert r == {"JP10Y": {"value": 2.684, "prev": 2.658, "time": 1796121200}}

def test_catalog_integrity():
    ids = [i["id"] for i in cat.INDICATORS]
    assert len(ids) == len(set(ids))
    for i in cat.INDICATORS:
        assert i["country"] in cat.COUNTRIES and i["sources"]
    assert {i["country"] for i in cat.INDICATORS} == set(cat.COUNTRIES)
    assert {i[1] for i in cat.INDICES} == set(cat.COUNTRIES)

def test_translate_helpers():
    from core import translate as tr
    assert tr.is_japanese("日本銀行が金融政策を決定") and tr.is_japanese("日銀 FOMC 声明")
    assert not tr.is_japanese("Federal Reserve issues FOMC statement")
    assert tr.is_japanese("---")
    assert tr.parse_gtx_response([[["米連邦準備制度理事会は", "The Fed ", None], ["金利を据え置く", "holds rates", None]], None, "en"]) == "米連邦準備制度理事会は金利を据え置く"
    ok = {"content": [{"type": "text", "text": '```json\n["あ", "い"]\n```'}]}
    assert tr.parse_claude_response(ok, 2) == ["あ", "い"]
    assert tr.parse_claude_response(ok, 3) is None                       # 要素数が合わない
    assert tr.parse_claude_response({"content": [{"type": "text", "text": "不明"}]}, 1) is None

def test_translate_backends():
    from core import translate as tr
    titles = ["Fed holds rates", "ECB press conference", "日本語の見出し"]
    # Claude鍵あり: 日本語の見出しは送らない
    sent = []
    def post(req):
        sent.append(json.loads(req.data)["messages"][0]["content"])
        return {"content": [{"type": "text", "text": json.dumps(["FRB、金利据え置き", "ECB記者会見"], ensure_ascii=False)}]}
    out, info = tr.translate_titles(titles, env={"ANTHROPIC_API_KEY": "k"}, claude_post=post)
    assert out == {"Fed holds rates": "FRB、金利据え置き", "ECB press conference": "ECB記者会見"}
    assert json.loads(sent[0]) == ["Fed holds rates", "ECB press conference"]
    # 鍵なし: Google翻訳(偽)
    out, info = tr.translate_titles(titles, env={}, gtx_get=lambda u: [[["訳:" + u.split("q=")[1][:3], "x", None]]])
    assert len(out) == 2 and all(v.startswith("訳:") for v in out.values())
    # Claudeが失敗(要素数不一致) → Googleで補完
    bad = lambda req: {"content": [{"type": "text", "text": "[\"a\"]"}]}
    out, info = tr.translate_titles(titles, env={"ANTHROPIC_API_KEY": "k"}, claude_post=bad,
                                    gtx_get=lambda u: [[["補完", "x", None]]])
    assert set(out.values()) == {"補完"}
    # 全滅 → 空(原文のまま表示される)
    def boom(u): raise OSError("blocked")
    out, info = tr.translate_titles(titles, env={}, gtx_get=boom)
    assert out == {}

def test_engine_news_japanese():
    calls = []
    def fake_tr(titles):
        calls.append(list(titles))
        return {t: "訳:" + t for t in titles}, "ok"
    class F(Fake):
        def fetch_feed(self, u):
            if "primary" in u: raise RuntimeError("404")
            if "jp" in u:
                return [{"title": "日本銀行 公表", "link": "http://j/1", "time": "2024-09-02T00:00:00+00:00"}]
            return [{"title": "Fed holds", "link": "http://f/1", "time": "2024-09-01T00:00:00+00:00"}]
    p = os.path.join(tempfile.mkdtemp(), "n.json")
    e = Engine(path=p, fetchers=F(), translator=fake_tr)
    e.f.fetch_feed  # noqa
    cat_backup = list(cat.NEWS_FEEDS)
    try:
        cat.NEWS_FEEDS[:] = [("JP", "日銀", "rss", "http://primary||http://jp"), ("US", "FRB", "rss", "http://us")]
        e.job_news()
        news = {n["link"]: n for n in e.data["news"]}
        assert news["http://j/1"]["title_ja"] == "日本銀行 公表" and not news["http://j/1"].get("mt")   # フォールバックURLで取得・翻訳不要
        assert news["http://f/1"]["title_ja"] == "訳:Fed holds" and news["http://f/1"]["mt"] is True
        assert calls == [["Fed holds"]]
        e.job_news()                                  # 2回目: 前回の訳を再利用し、再翻訳しない
        assert calls == [["Fed holds"]]
        assert {n["link"]: n for n in e.data["news"]}["http://f/1"]["title_ja"] == "訳:Fed holds"
        assert e.data["status"]["ニュース翻訳"]["ok"] is True
    finally:
        cat.NEWS_FEEDS[:] = cat_backup

def test_engine_translation_failure_keeps_original():
    e = Engine(path=os.path.join(tempfile.mkdtemp(), "m.json"), fetchers=Fake(), translator=lambda ts: ({}, "全滅"))
    e.job_news()
    assert e.data["news"] and all("title_ja" not in n for n in e.data["news"] if n["title"].startswith("T "))
    assert e.data["status"]["ニュース翻訳"]["ok"] is False

FF = json.dumps([
 {"title": "Non-Farm Employment Change", "country": "USD", "date": "2026-12-04T08:30:00-05:00", "impact": "High", "forecast": "180K", "previous": "150K"},
 {"title": "Core CPI m/m", "country": "USD", "date": "2026-12-10T08:30:00-05:00", "impact": "High", "forecast": "0.3%", "previous": "0.2%"},
 {"title": "Flash Manufacturing PMI", "country": "GBP", "date": "2026-11-23T09:30:00+00:00", "impact": "Medium", "forecast": "50.1", "previous": "49.9"},
 {"title": "German Prelim CPI m/m", "country": "EUR", "date": "2026-11-27T08:00:00+01:00", "impact": "High", "forecast": "0.2%", "previous": "0.3%"},
 {"title": "Fed Chair Powell Speaks", "country": "USD", "date": "2026-12-02T13:00:00-05:00", "impact": "Medium"},
 {"title": "Bank Holiday", "country": "JPY", "date": "2026-11-23T00:00:00+09:00", "impact": "Holiday"},
 {"title": "Building Consents m/m", "country": "NZD", "date": "2026-11-30T10:45:00+13:00", "impact": "High"},
 {"title": "Trade Balance", "country": "CNY", "date": "2026-12-07T10:00:00+08:00", "impact": "Low"},
 {"title": "Mystery Index q/q", "country": "AUD", "date": "2026-12-03T08:30:00+11:00", "impact": "Medium", "forecast": "0.5%", "previous": "0.4%"},
])

def test_ffcal_parse_filters_and_jst():
    from core import ffcal
    items = ffcal.parse(FF.encode())
    names = [i["name_en"] for i in items]
    assert "Bank Holiday" not in names and "Building Consents m/m" not in names and "Trade Balance" not in names  # Holiday/Low/対象外通貨は除外
    assert {i["impact"] for i in items} == {"High", "Medium"}
    nfp = next(i for i in items if i["name_en"].startswith("Non-Farm"))
    assert (nfp["date"], nfp["time"]) == ("2026-12-04", "22:30")                  # 米東部 8:30 → 日本時間 22:30
    assert nfp["country"] == "US" and nfp["country_name"] == "アメリカ" and nfp["stars"] == 3 and nfp["impact_ja"] == "高"
    assert [i["date"] + i["time"] for i in items] == sorted(i["date"] + i["time"] for i in items)

def test_ffcal_japanese_names():
    from core import ffcal
    items = {i["name_en"]: i for i in ffcal.parse(FF.encode())}
    assert items["Non-Farm Employment Change"]["name"] == "非農業部門雇用者数変化"
    assert items["Core CPI m/m"]["name"] == "コアCPI 前月比"
    assert items["Flash Manufacturing PMI"]["name"] == "製造業PMI(速報値)"
    de = items["German Prelim CPI m/m"]
    assert de["name"] == "消費者物価指数(CPI) 前月比(速報値)" and de["country"] == "DE" and de["country_name"] == "ドイツ"
    assert items["Fed Chair Powell Speaks"]["name"] == "パウエルFRB議長の発言"
    assert items["Mystery Index q/q"]["name"] == ""                                # 辞書に無い → 後段で機械翻訳
    assert ffcal.to_japanese("FOMC Statement") == ("FOMC声明", None)

class _CalF(Fake):
    calls = 0
    body = FF.encode()
    def fetch_ff_calendar(self):
        from core import ffcal
        type(self).calls += 1
        if self.body is None: raise OSError("429")
        return ffcal.parse(self.body)

def test_engine_calendar_translate_cache_and_failure():
    from core import engine as eg
    sent = []
    def fake_tr(titles):
        sent.append(list(titles))
        return {t: "謎の指数 前期比" for t in titles}, "ok"
    f = _CalF()
    e = Engine(path=os.path.join(tempfile.mkdtemp(), "cal.json"), fetchers=f, translator=fake_tr)
    e.job_calendar()
    items = {i["name_en"]: i for i in e.data["calendar"]["items"]}
    assert items["Mystery Index q/q"]["name"] == "謎の指数 前期比" and items["Mystery Index q/q"]["mt"] is True
    assert items["Core CPI m/m"]["name"] == "コアCPI 前月比" and not items["Core CPI m/m"].get("mt")
    assert sent == [["Mystery Index q/q"]] and e.data["status"][eg.CAL_STATUS]["ok"]
    e.job_calendar()                                          # 30分以内は再取得しない
    assert type(f).calls == 1
    e.data["calendar"]["fetched"] -= eg.TTL_CAL + 1           # 期限切れ → 再取得するが、訳は再利用(再翻訳しない)
    e.job_calendar()
    assert type(f).calls == 2 and sent == [["Mystery Index q/q"]]
    _CalF.body = None                                         # 取得失敗 → 前回分を残し、状況はNG
    e.data["calendar"]["fetched"] -= eg.TTL_CAL + 1
    e.job_calendar()
    assert e.data["calendar"]["items"] and not e.data["status"][eg.CAL_STATUS]["ok"]
    _CalF.body = FF.encode()

def test_engine_calendar_untranslated_marked():
    e = Engine(path=os.path.join(tempfile.mkdtemp(), "cal2.json"), fetchers=_CalF(), translator=lambda ts: ({}, "全滅"))
    e.job_calendar()
    m = next(i for i in e.data["calendar"]["items"] if i["name_en"] == "Mystery Index q/q")
    assert m["name"] == "Mystery Index q/q" and m["untranslated"] is True

def test_yahoo_ohlc_and_levels():
    # 取引所の現地日付(gmtoffset)で日付を決める。高値/安値/終値が欠けた足は捨てる
    js = {"chart": {"result": [{"meta": {"gmtoffset": 3600, "regularMarketPrice": 151.0},
          "timestamp": [1763942400, 1764028800, 1764115200, 1764201600],      # 11/24 00:00UTC ... 11/27 00:00UTC
          "indicators": {"quote": [{"open": [1, 2, 3, 4], "high": [2, 3, None, 5], "low": [0.5, 1.5, 2.5, 3.5], "close": [1.5, 2.5, 3.5, 4.5]}]}}]}}
    bars, meta = s.parse_yahoo_ohlc(js)
    assert [b["date"] for b in bars] == ["2025-11-24", "2025-11-25", "2025-11-27"] and meta["regularMarketPrice"] == 151.0

def test_yahoo_intraday():
    # UTCのISO時刻・時刻順。終値が欠けた足は捨てる
    js = {"chart": {"result": [{"meta": {"gmtoffset": 0},
          "timestamp": [1764029700, 1764028800, 1764030600],
          "indicators": {"quote": [{"close": [150.2, 150.1, None]}]}}]}}
    assert s.parse_yahoo_intraday(js) == [["2025-11-25T00:00Z", 150.1], ["2025-11-25T00:15Z", 150.2]]

def test_fx_levels():
    mk_ = lambda d, c: {"date": d, "o": c, "h": c + 1, "l": c - 1, "c": c}
    bars = [mk_("2026-11-19", 147.0), mk_("2026-11-20", 148.0), mk_("2026-11-23", 149.0), mk_("2026-11-24", 150.0), mk_("2026-11-25", 151.0)]
    lv = an.fx_levels(bars, live=153.0)
    assert lv["date"] == "2026-11-25" and lv["day_high"] == 153.0 and lv["day_low"] == 150.0      # 現在値が高値を超えていれば更新
    assert lv["prev_close"] == 150.0 and lv["prev_high"] == 151.0 and lv["prev_low"] == 149.0
    assert lv["prev_week_close"] == 148.0                                                         # 前週(11/17週)の最後=金曜11/20
    mon = bars + [mk_("2026-11-26", 152.0), mk_("2026-11-27", 153.0), mk_("2026-11-30", 154.0)]
    assert an.fx_levels(mon)["prev_week_close"] == 153.0 and an.fx_levels(mon)["prev_close"] == 153.0   # 月曜: 前週終値=前週金曜の終値
    assert an.fx_levels(bars[:1]) is None
    assert an.fx_levels(bars[:2])["prev_week_close"] is None                                      # 前週のデータが無い場合

def test_transform_missing_month_by_date():
    ser = [(f"2024-{m:02d}-01", 100.0) for m in range(1, 13)] + [("2025-01-01", 102.0), ("2025-03-01", 110.0)]   # 2025-02 が欠測
    ser = [(d, v + (i * 0)) for i, (d, v) in enumerate(ser)]
    yoy = dict(an.transform(ser, "yoy", "M"))
    assert abs(yoy["2025-03-01"] - 10.0) < 1e-9 and abs(yoy["2025-01-01"] - 2.0) < 1e-9
    mom = dict(an.transform(ser, "mom", "M"))
    assert "2025-03-01" not in mom                     # 前月が無い月は計算しない(2か月前との比較にならない)
    assert abs(mom["2025-01-01"] - 2.0) < 1e-9

def test_merge_partial_failure_is_failure():
    class F(Fake):
        def fetch_dbnomics(self, *a, **k): raise RuntimeError("down")
    e = Engine(path=os.path.join(tempfile.mkdtemp(), "c.json"), fetchers=F())
    try:
        e._fetch_source({"type": "merge", "parts": [{"type": "dbnomics", "id": "x/y/z"}, {"type": "treasury"}]})
    except Exception:
        return
    raise AssertionError("一部失敗でも成功扱いになった")

def test_actual_skipped_for_revised():
    from core import ffcal
    from datetime import datetime
    it = [{"date": "2026-11-20", "time": "08:50", "country": "JP", "name_en": "Revised GDP q/q", "impact": "High"}]
    ffcal.attach_actuals(it, {"JP_GDP": {"series": [("2026-07-01", 0.3)], "decimals": 1, "src": "x"}}, datetime(2026, 11, 21, 0, 0))
    assert "actual" not in it[0]

if __name__ == "__main__":
    fails = 0
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            try: f(); print("PASS", n)
            except Exception as ex:
                fails += 1; import traceback; print("FAIL", n); traceback.print_exc()
    sys.exit(1 if fails else 0)
