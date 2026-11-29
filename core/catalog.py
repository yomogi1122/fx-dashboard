"""取得対象の定義。ここを編集すれば指標・ニュース元を追加/修正できます。

source の type:
  ecb / eurostat / boe / rba   … 一次情報(中銀・統計当局の公式API)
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
    ("US", "BLS(最新統計)", "rss", "https://www.bls.gov/feed/bls_latest.rss"),
    ("JP", "日本銀行", "rss", "https://www.boj.or.jp/en/rss/whatsnew.xml"),
    ("GB", "イングランド銀行", "rss", "https://www.bankofengland.co.uk/rss/news"),
    ("FR", "ECB(ユーロ圏)", "rss", "https://www.ecb.europa.eu/rss/press.html"),
    ("DE", "ドイツ連銀", "rss", "https://www.bundesbank.de/service/rss/en/633306/feed.rss"),
    ("FR", "フランス銀行", "rss", "https://www.banque-france.fr/en/rss.xml"),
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


def _eurostat_gdp(geo):
    return {"type": "eurostat", "dataset": "namq_10_gdp",
            "params": {"geo": geo, "unit": "CLV_PCH_PRE", "s_adj": "SCA", "na_item": "B1GQ"}}


ECB_DFR = {"type": "ecb", "key": "FM/B.U2.EUR.4F.KR.DFR.LEV"}

INDICATORS = [
    # ---------------- アメリカ
    _I("US_UNEMP", "US", "失業率", "%", "M", True, [_dbn("BLS/ln/LNS14000000"), _fred("UNRATE")]),
    _I("US_NFP", "US", "非農業部門雇用者数(前月差)", "千人", "M", True,
       [_dbn("BLS/ce/CES0000000001"), _fred("PAYEMS")], "diff", 0),
    _I("US_CPI", "US", "消費者物価指数(前年比)", "%", "M", True,
       [_dbn("BLS/cu/CUSR0000SA0"), _fred("CPIAUCSL")], "yoy"),
    _I("US_CORECPI", "US", "コアCPI(前年比)", "%", "M", True, [_fred("CPILFESL")], "yoy"),
    _I("US_GDP", "US", "実質GDP(前期比年率)", "%", "Q", True, [_fred("A191RL1Q225SBEA")]),
    _I("US_RETAIL", "US", "小売売上高(前月比)", "%", "M", False, [_fred("RSAFS")], "mom"),
    _I("US_INDPRO", "US", "鉱工業生産(前年比)", "%", "M", False, [_fred("INDPRO")], "yoy"),
    _I("US_RATE", "US", "FF金利(実効)", "%", "M", True, [_fred("FEDFUNDS")]),
    _I("US_10Y", "US", "10年国債利回り", "%", "D", False, [_fred("DGS10")]),
    # ---------------- 日本
    _I("JP_UNEMP", "JP", "失業率", "%", "M", True, [_fred("LRUNTTTTJPM156S")]),
    _I("JP_CPI", "JP", "消費者物価指数(前年比)", "%", "M", True,
       [_fred("CPALTT01JPM659N"), _fred("JPNCPIALLMINMEI")], None),
    _I("JP_GDP", "JP", "実質GDP(前期比)", "%", "Q", True, [_fred("JPNRGDPEXP")], "qoq"),
    _I("JP_INDPRO", "JP", "鉱工業生産(前年比)", "%", "M", False, [_fred("JPNPROINDMISMEI")], "yoy"),
    _I("JP_RATE", "JP", "政策金利(無担保コール翌日物)", "%", "M", True,
       [_fred("IRSTCI01JPM156N"), _fred("INTDSRJPM193N")], None, 3),
    _I("JP_10Y", "JP", "10年国債利回り", "%", "M", False, [_fred("IRLTLT01JPM156N")]),
    # ---------------- イギリス
    _I("GB_UNEMP", "GB", "失業率", "%", "M", True, [_dbn("ONS/lms/MGSX"), _fred("LRHUTTTTGBM156S")]),
    _I("GB_CPI", "GB", "消費者物価指数(前年比)", "%", "M", True,
       [_dbn("ONS/mm23/D7G7"), _fred("GBRCPIALLMINMEI")]),
    _I("GB_GDP", "GB", "実質GDP(前期比)", "%", "Q", True, [_fred("CLVMNACSCAB1GQUK")], "qoq"),
    _I("GB_INDPRO", "GB", "鉱工業生産(前年比)", "%", "M", False, [_fred("GBRPROINDMISMEI")], "yoy"),
    _I("GB_RATE", "GB", "政策金利(Bank Rate)", "%", "D", True,
       [{"type": "boe", "code": "IUDBEDR"}, _fred("BOERUKM")], None, 2),
    _I("GB_10Y", "GB", "10年国債利回り", "%", "M", False, [_fred("IRLTLT01GBM156N")]),
    # ---------------- フランス
    _I("FR_UNEMP", "FR", "失業率", "%", "M", True, [_eurostat_unemp("FR"), _fred("LRHUTTTTFRM156S")]),
    _I("FR_CPI", "FR", "HICP(前年比)", "%", "M", True, [_eurostat_hicp("FR")]),
    _I("FR_GDP", "FR", "実質GDP(前期比)", "%", "Q", True, [_eurostat_gdp("FR")]),
    _I("FR_INDPRO", "FR", "鉱工業生産(前年比)", "%", "M", False, [_fred("FRAPROINDMISMEI")], "yoy"),
    _I("FR_RATE", "FR", "ECB預金ファシリティ金利", "%", "D", True, [ECB_DFR]),
    _I("FR_10Y", "FR", "10年国債利回り", "%", "M", False, [_fred("IRLTLT01FRM156N")]),
    # ---------------- ドイツ
    _I("DE_UNEMP", "DE", "失業率", "%", "M", True, [_eurostat_unemp("DE"), _fred("LRHUTTTTDEM156S")]),
    _I("DE_CPI", "DE", "HICP(前年比)", "%", "M", True, [_eurostat_hicp("DE")]),
    _I("DE_GDP", "DE", "実質GDP(前期比)", "%", "Q", True, [_eurostat_gdp("DE")]),
    _I("DE_INDPRO", "DE", "鉱工業生産(前年比)", "%", "M", False, [_fred("DEUPROINDMISMEI")], "yoy"),
    _I("DE_RATE", "DE", "ECB預金ファシリティ金利", "%", "D", True, [ECB_DFR]),
    _I("DE_10Y", "DE", "10年国債利回り", "%", "M", False, [_fred("IRLTLT01DEM156N")]),
    # ---------------- オーストラリア
    _I("AU_UNEMP", "AU", "失業率", "%", "M", True, [_fred("LRUNTTTTAUM156S")]),
    _I("AU_CPI", "AU", "消費者物価指数(前年比)", "%", "Q", True, [_fred("CPALTT01AUQ659N")]),
    _I("AU_GDP", "AU", "実質GDP(前期比)", "%", "Q", True, [_fred("AUSGDPRQPSMEI")], "qoq"),
    _I("AU_RATE", "AU", "政策金利(キャッシュレート目標)", "%", "D", True,
       [{"type": "rba", "table": "f1.1-data", "series": "FIRMMCRT"}, _fred("IRSTCB01AUM156N")], None, 2),
    _I("AU_10Y", "AU", "10年国債利回り", "%", "M", False, [_fred("IRLTLT01AUM156N")]),
    # ---------------- 中国(公式統計の安定したAPIが無いためFRED/OECD経由が中心)
    _I("CN_CPI", "CN", "消費者物価指数(前年比)", "%", "M", True,
       [_fred("CHNCPIALLMINMEI")], "yoy"),
    _I("CN_GDP", "CN", "実質GDP(前年比)", "%", "Q", True, [_fred("CHNGDPRAPCHPT"), _fred("CHNLORSGPNOSTSAM")]),
    _I("CN_INDPRO", "CN", "鉱工業生産(前年比)", "%", "M", False, [_fred("CHNPROINDMISMEI")], "yoy"),
    _I("CN_RATE", "CN", "政策金利(割引率)", "%", "M", True, [_fred("INTDSRCNM193N")]),
]
