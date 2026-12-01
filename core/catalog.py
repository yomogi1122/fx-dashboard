"""取得対象の定義。ここを編集すれば指標・ニュース元を追加/修正できます。

source の type:
  ecb / eurostat / boe / rba / ons / boj / mof / nyfed / bis … 一次情報(中銀・統計当局の公式API)
  dbnomics                      … 各国統計機関の公表値を集約(一次情報の中継)
  fred                          … セントルイス連銀(二次。多くは各国公的統計の転載)
配列の先頭から順に試し、最初に取得できたものを採用します。
"""

COUNTRIES = {
    "JP": "日本", "US": "アメリカ", "GB": "イギリス", "FR": "フランス",
    "DE": "ドイツ", "AU": "オーストラリア", "CN": "中国",
}

# ---- 為替(ECB参照レート=一次。リアルタイム参考値=Yahoo)
FX_PAIRS = [
    ("USD", "JPY"), ("EUR", "JPY"), ("GBP", "JPY"), ("AUD", "JPY"), ("CNY", "JPY"),
    ("EUR", "USD"), ("GBP", "USD"), ("AUD", "USD"), ("USD", "CNY"), ("EUR", "GBP"),
]
FX_COUNTRY = {"USD": "US", "JPY": "JP", "GBP": "GB", "EUR": "EU", "AUD": "AU", "CNY": "CN"}

# ---- 株価指数(Yahoo=二次、Stooq=予備)
INDICES = [
    # id, country, name, yahoo, stooq
    ("N225", "JP", "日経平均", "^N225", "^nkx"),
    ("SPX", "US", "S&P500", "^GSPC", "^spx"),
    ("DJI", "US", "NYダウ", "^DJI", "^dji"),
    ("NDQ", "US", "NASDAQ総合", "^IXIC", "^ndq"),
    ("FTSE", "GB", "FTSE100", "^FTSE", "^ukx"),
    ("CAC", "FR", "CAC40", "^FCHI", "^cac"),
    ("DAX", "DE", "DAX", "^GDAXI", "^dax"),
    ("AXJO", "AU", "S&P/ASX200", "^AXJO", "^aor"),
    ("SSEC", "CN", "上海総合", "000001.SS", "^shc"),
]

# ---- 中央銀行・当局ニュース(一次)
NEWS_FEEDS = [
    # country, name, type, url
    ("US", "FRB(全リリース)", "rss", "https://www.federalreserve.gov/feeds/press_all.xml"),
    ("US", "FRB(金融政策)", "rss", "https://www.federalreserve.gov/feeds/press_monetary.xml"),
    ("JP", "日本銀行", "rss", "https://www.boj.or.jp/rss/whatsnew.xml||https://www.boj.or.jp/en/rss/whatsnew.xml"),  # 日本語版→だめなら英語版
    ("GB", "イングランド銀行", "rss", "https://www.bankofengland.co.uk/rss/news"),
    ("FR", "ECB(ユーロ圏)", "rss", "https://www.ecb.europa.eu/rss/press.html"),
    ("DE", "ドイツ連銀", "rss", "https://www.bundesbank.de/service/rss/en/633306/feed.rss"),
    ("AU", "豪準備銀行(RBA)", "rss", "https://www.rba.gov.au/rss/rss-cb-media-releases.xml"),
    ("CN", "中国人民銀行(英語)", "html", "https://www.pbc.gov.cn/en/3688006/index.html|/en/"),
    ("US", "BIS(国際決済銀行)", "rss", "https://www.bis.org/doclist/all_pressrels.rss"),
]
# 株式ニュース(二次。Yahoo Finance 指数別ヘッドライン)
STOCK_NEWS_SYMBOLS = [("JP", "^N225"), ("US", "^GSPC"), ("GB", "^FTSE"),
                      ("FR", "^FCHI"), ("DE", "^GDAXI"), ("AU", "^AXJO"), ("CN", "000001.SS")]
STOCK_NEWS_URL = "https://feeds.finance.yahoo.com/rss/2.0/headline?s={sym}&region=US&lang=en-US"


# ---- 経済指標
def _I(id, cc, name, unit, freq, important, sources, transform=None, decimals=2):
    return dict(id=id, country=cc, name=name, unit=unit, freq=freq, important=important,
                sources=sources, transform=transform, decimals=decimals)


def _fred(i):
    return {"type": "fred", "id": i}


def _dbn(i):
    return {"type": "dbnomics", "id": i}


def _eurostat_unemp(geo):
    return {"type": "eurostat", "dataset": "une_rt_m",
            "params": {"geo": geo, "s_adj": "SA", "age": "TOTAL", "unit": "PC_ACT", "sex": "T"}}


def _eurostat_hicp(geo):
    return {"type": "eurostat", "dataset": "prc_hicp_manr",
            "params": {"geo": geo, "unit": "RCH_A", "coicop": "CP00"}}


def _eurostat_hicp18(geo):
    """2026年2月からの新基準(ECOICOP ver.2)"""
    return {"type": "eurostat", "dataset": "prc_hicp_minr",
            "params": {"geo": geo, "unit": "RCH_A", "coicop18": "TOTAL"}}


def _eurostat_gdp(geo):
    return {"type": "eurostat", "dataset": "namq_10_gdp",
            "params": {"geo": geo, "unit": "CLV_PCH_PRE", "s_adj": "SCA", "na_item": "B1GQ"}}


ECB_DFR = {"type": "ecb", "key": "FM/B.U2.EUR.4F.KR.DFR.LEV"}


def _ecb10y(cc):
    return {"type": "ecb", "key": f"IRS/M.{cc}.L.L40.CI.0000.EUR.N.Z"}


def _eurostat_ip(geo):
    return {"type": "eurostat", "dataset": "sts_inpr_m",
            "params": {"geo": geo, "unit": "I21", "s_adj": "SCA", "nace_r2": "B-D", "indic_bt": "PRD"}}


def _ons(path):
    return {"type": "ons", "path": path}


def _rba(table, series):
    return {"type": "rba", "table": table, "series": series}


QNA = "OECD.SDD.NAD,DSD_NAMAIN1@DF_QNA,1.1"


def _oecd(flow, key):
    return {"type": "oecd", "flow": flow, "key": key}


def _bis(cc):
    return {"type": "bis", "cc": cc}


INDICATORS = [
    # ---------------- アメリカ(BLS・BEA・FRB=DBnomics経由 / NY連銀=直接)
    _I("US_UNEMP", "US", "失業率", "%", "M", True, [{"type": "bls", "id": "LNS14000000"}, _dbn("BLS/ln/LNS14000000")], None, 1),
    _I("US_NFP", "US", "非農業部門雇用者数(前月差)", "千人", "M", True,
       [{"type": "bls", "id": "CES0000000001"}, _dbn("BLS/ce/CES0000000001")], "diff", 0),
    _I("US_CPI", "US", "消費者物価指数(前年比)", "%", "M", True,
       [{"type": "bls", "id": "CUUR0000SA0"}, _dbn("BLS/cu/CUUR0000SA0")], "yoy", 1),
    _I("US_CORECPI", "US", "コアCPI(前年比)", "%", "M", True,
       [{"type": "bls", "id": "CUUR0000SA0L1E"}, _dbn("BLS/cu/CUUR0000SA0L1E")], "yoy", 1),
    _I("US_GDP", "US", "実質GDP(前期比年率)", "%", "Q", True,
       [_dbn("BEA/NIPA-T10101/A191RL-Q"), _fred("A191RL1Q225SBEA")], None, 1),
    _I("US_INDPRO", "US", "鉱工業生産(前年比)", "%", "M", False,
       [_dbn("FED/G17_IP_MAJOR_INDUSTRY_GROUPS/IP.B50001.S"), _fred("INDPRO")], "yoy"),
    _I("US_RATE", "US", "実効FF金利", "%", "D", True,
       [{"type": "nyfed"}, _dbn("FED/H15/RIFSPFF_N.B"), _fred("DFF")]),
    # ---------------- 日本(総務省統計局・内閣府=DBnomics経由 / 日銀・財務省=直接)
    _I("JP_UNEMP", "JP", "完全失業率", "%", "M", True,
       [_dbn("STATJP/MIm/M.UR.B.PCT.SA"), _fred("LRUNTTTTJPM156S")], None, 1),
    _I("JP_CPI", "JP", "消費者物価指数(総合・前年比)", "%", "M", True,
       [_dbn("STATJP/CPIm/001"), _fred("JPNCPIALLMINMEI")], "yoy", 1),
    _I("JP_CORECPI", "JP", "コアCPI(生鮮除く・前年比)", "%", "M", True,
       [_dbn("STATJP/CPIm/733")], "yoy", 1),
    _I("JP_GDP", "JP", "実質GDP(前期比)", "%", "Q", True,
       [_oecd(QNA, "Q.Y.JPN.S1.S1.B1GQ._Z._Z._Z.PC.L.G1.T0102"),
        _dbn("OECD/DSD_NAMAIN1@DF_QNA/Q.Y.JPN.S1.S1.B1GQ._Z._Z._Z.PC.L.G1.T0102")], None, 1),
    _I("JP_RATE", "JP", "無担保コール翌日物(日銀)", "%", "D", True,
       [{"type": "boj", "db": "FM01", "code": "STRDCLUCON"}, _bis("JP")], None, 3),
    # ---------------- イギリス(英国統計局・イングランド銀行=直接)
    _I("GB_UNEMP", "GB", "失業率", "%", "M", True,
       [_ons("employmentandlabourmarket/peoplenotinwork/unemployment/timeseries/mgsx/lms"),
        _fred("LRHUTTTTGBM156S")], None, 1),
    _I("GB_CPI", "GB", "消費者物価指数(前年比)", "%", "M", True,
       [_ons("economy/inflationandpriceindices/timeseries/d7g7/mm23"), _fred("GBRCPIALLMINMEI")], None, 1),
    _I("GB_GDP", "GB", "実質GDP(前期比)", "%", "Q", True,
       [_ons("economy/grossdomesticproductgdp/timeseries/ihyq/qna")], None, 1),
    _I("GB_INDPRO", "GB", "鉱工業生産(前年比)", "%", "M", False,
       [_ons("economy/economicoutputandproductivity/output/timeseries/k27y/diop")], None, 1),
    _I("GB_RATE", "GB", "政策金利(Bank Rate)", "%", "D", True,
       [{"type": "boe", "code": "IUDBEDR"}, _bis("GB")], None, 2),
    # ---------------- フランス(Eurostat・ECB=直接)
    _I("FR_UNEMP", "FR", "失業率", "%", "M", True, [_eurostat_unemp("FR"), _fred("LRHUTTTTFRM156S")], None, 1),
    _I("FR_CPI", "FR", "HICP(前年比)", "%", "M", True, [{"type": "merge", "parts": [_eurostat_hicp("FR"), _eurostat_hicp18("FR")]}], None, 1),
    _I("FR_GDP", "FR", "実質GDP(前期比)", "%", "Q", True, [_eurostat_gdp("FR")], None, 1),
    _I("FR_INDPRO", "FR", "鉱工業生産(前年比)", "%", "M", False, [_eurostat_ip("FR")], "yoy", 1),
    _I("FR_RATE", "FR", "ECB預金ファシリティ金利(月末時点)", "%", "M", True, [ECB_DFR], "ffill_m"),
    # ---------------- ドイツ(Eurostat・ECB=直接)
    _I("DE_UNEMP", "DE", "失業率", "%", "M", True, [_eurostat_unemp("DE"), _fred("LRHUTTTTDEM156S")], None, 1),
    _I("DE_CPI", "DE", "HICP(前年比)", "%", "M", True, [{"type": "merge", "parts": [_eurostat_hicp("DE"), _eurostat_hicp18("DE")]}], None, 1),
    _I("DE_GDP", "DE", "実質GDP(前期比)", "%", "Q", True, [_eurostat_gdp("DE")], None, 1),
    _I("DE_INDPRO", "DE", "鉱工業生産(前年比)", "%", "M", False, [_eurostat_ip("DE")], "yoy", 1),
    _I("DE_RATE", "DE", "ECB預金ファシリティ金利(月末時点)", "%", "M", True, [ECB_DFR], "ffill_m"),
    # ---------------- オーストラリア(豪準備銀行の統計表=直接。元データは豪統計局)
    _I("AU_UNEMP", "AU", "失業率", "%", "M", True, [_rba("h5-data", "GLFSURSA"), _fred("LRUNTTTTAUM156S")], None, 1),
    _I("AU_CPI", "AU", "消費者物価指数(前年比)", "%", "Q", True, [_rba("g1-data", "GCPIAGYP")], None, 1),
    _I("AU_GDP", "AU", "実質GDP(前期比)", "%", "Q", True, [_rba("h1-data", "GGDPCVGDP")], "qoq", 1),
    _I("AU_RATE", "AU", "政策金利(キャッシュレート目標)", "%", "M", True,
       [_rba("f1.1-data", "FIRMMCRT"), _bis("AU")], None, 2),
    # ---------------- 中国(国家統計局の公表値=OECD・DBnomics経由 / 人民銀行の政策金利=BIS)
    _I("CN_CPI", "CN", "消費者物価指数(前年比)", "%", "M", True,
       [_oecd("OECD.SDD.TPS,DSD_PRICES@DF_PRICES_ALL,1.0", "CHN.M.N.CPI.PA._T.N.GY"),
        {"type": "dbnomics_multi", "offset": 100.0,
         "ids": ["NBS/M_A010101/A01010101", "NBS/M_A01010G/A01010G01", "NBS/M_A01010J/A01010J01"]}], None, 1),
    _I("CN_INDPRO", "CN", "工業付加価値(前年比)", "%", "M", False,
       [_dbn("NBS/M_A0201/A020101")], None, 1),
    _I("CN_GDP", "CN", "実質GDP(前年同期比)", "%", "Q", True,
       [_oecd(QNA, "Q.Y.CHN.S1.S1.B1GQ._Z._Z._Z.PC.L.GY.T0102"),
        _dbn("OECD/DSD_NAMAIN1@DF_QNA/Q.Y.CHN.S1.S1.B1GQ._Z._Z._Z.PC.L.GY.T0102")], None, 1),
    _I("CN_RATE", "CN", "政策金利(LPR 1年)", "%", "M", True, [_bis("CN")], None, 2),
]


# ---- 国債(10年債利回り・日次)。配列の先頭から順に試し、最初に取得できたものを採用
#   since を持つソースは長期履歴(過去20年)を取得する。Stooq は二次(予備)。
SINCE_BOND = "2005-01-01"


def _stooq(sym):
    return {"type": "stooq", "symbol": sym}


def _cnbc(sym):
    """CNBC(二次)。市場の利回りを日次で最新まで取れるので先頭で使い、公式統計は予備にする"""
    return {"type": "cnbc", "symbol": sym, "since": SINCE_BOND}


BONDS = [
    # country, 名称, sources
    ("JP", "日本 10年国債", [_cnbc("JP10Y"), {"type": "mof", "col": 10, "since": SINCE_BOND}, _stooq("10jpy.b")]),
    ("US", "米国 10年国債", [_cnbc("US10Y"),
        {"type": "merge", "parts": [_dbn("FED/H15/RIFLGFCY10_N.B"), {"type": "treasury"}]},
        {"type": "fred", "id": "DGS10", "since": SINCE_BOND}, _stooq("10usy.b")]),
    ("GB", "英国 10年国債", [_cnbc("GB10Y"), {"type": "boe", "code": "IUDMNPY", "since": "01/Jan/2005"}, _stooq("10gby.b")]),
    ("FR", "フランス 10年国債", [_cnbc("FR10Y"), _stooq("10fry.b"), {"type": "ecb", "key": "IRS/M.FR.L.L40.CI.0000.EUR.N.Z", "since": SINCE_BOND}]),
    ("DE", "ドイツ 10年国債", [_cnbc("DE10Y"),
        {"type": "bundesbank", "key": "BBSIS/D.I.ZST.ZI.EUR.S1311.B.A604.R10XX.R.A.A._Z._Z.A", "since": SINCE_BOND},
        _stooq("10dey.b"), {"type": "ecb", "key": "IRS/M.DE.L.L40.CI.0000.EUR.N.Z", "since": SINCE_BOND}]),
    ("AU", "豪州 10年国債", [_cnbc("AU10Y"), _rba("f2-data", "FCMYGBAG10D"), _stooq("10auy.b")]),
    ("CN", "中国 10年国債", [_cnbc("CN10Y"), _stooq("10cny.b")]),
]

# 国債の当日値(日中)。CNBC(二次)の現在値。無い国は表示しない
BOND_LIVE = {"JP": "JP10Y", "US": "US10Y", "GB": "GB10Y", "FR": "FR10Y", "DE": "DE10Y", "AU": "AU10Y", "CN": "CN10Y"}

# ---- 市場環境(Yahoo Finance・二次): id, 名称, シンボル, 小数桁
MARKETS = [
    ("VIX", "VIX(恐怖指数)", "^VIX", 2),
    ("DXY", "ドル指数(DXY)", "DX-Y.NYB", 2),
    ("WTI", "原油(WTI先物)", "CL=F", 2),
    ("GOLD", "金(先物)", "GC=F", 1),
    ("ES", "S&P500先物", "ES=F", 1),
    ("NQ", "ナスダック100先物", "NQ=F", 1),
]

# ---- コモディティ(+BTC)(Yahoo Finance・二次): id, 名称, シンボル, 小数桁, 単位
COMMODITIES = [
    ("GOLD", "ゴールド", "GC=F", 2, "ドル/トロイオンス"),
    ("SILVER", "シルバー", "SI=F", 3, "ドル/トロイオンス"),
    ("WTI", "WTI原油", "CL=F", 2, "ドル/バレル"),
    ("NGAS", "天然ガス", "NG=F", 3, "ドル/百万BTU"),
    ("BTC", "ビットコイン", "BTC-USD", 0, "ドル"),
]

# ---- COT(米CFTC・一次): id, 名称, 先物契約コード(シカゴ・マーカンタイル取引所の通貨先物)
COT_MARKETS = [("JPY", "円", "097741"), ("EUR", "ユーロ", "099741"), ("GBP", "英ポンド", "096742"), ("AUD", "豪ドル", "232741")]

# ---- 中央銀行の政策会合(決定日)。各中銀の公式日程(2026年11月確認)。毎年更新が必要。
#   FRB=連邦準備制度理事会 / 日銀=金融政策決定会合(2日目)/ ECB=理事会 / BoE=MPC発表日 / RBA=理事会(2日目)
MEETINGS = [
    {"bank": "FRB(米)", "country": "US", "ind": "US_RATE", "rate_name": "実効FF金利",
     "dates": ["2026-12-09", "2027-01-27", "2027-03-17", "2027-04-28", "2027-06-09"],
     "url": "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"},
    {"bank": "日銀", "country": "JP", "ind": "JP_RATE", "rate_name": "無担保コール翌日物",
     "dates": ["2026-12-18", "2027-01-22", "2027-03-18", "2027-04-28", "2027-06-11", "2027-07-22", "2027-09-22", "2027-10-29", "2027-12-17"],
     "url": "https://www.boj.or.jp/mopo/mpmsche_minu/index.htm"},
    {"bank": "ECB(ユーロ圏)", "country": "EU", "ind": "FR_RATE", "rate_name": "預金ファシリティ金利",
     "dates": ["2026-12-17", "2027-02-04", "2027-03-18", "2027-04-29", "2027-06-10", "2027-07-22"],
     "url": "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html"},
    {"bank": "BoE(英)", "country": "GB", "ind": "GB_RATE", "rate_name": "Bank Rate",
     "dates": ["2026-12-17", "2027-02-04", "2027-03-18", "2027-04-29", "2027-06-17", "2027-07-29", "2027-09-16", "2027-11-04", "2027-12-16"],
     "url": "https://www.bankofengland.co.uk/monetary-policy/upcoming-mpc-dates"},
    {"bank": "RBA(豪)", "country": "AU", "ind": "AU_RATE", "rate_name": "キャッシュレート目標",
     "dates": ["2026-12-08"],
     "url": "https://www.rba.gov.au/schedules-events/calendar/"},
]
