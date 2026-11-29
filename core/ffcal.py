"""Forex Factory の無料カレンダーJSON(Fair Economy提供)から、重要度 High・Medium の指標を取得する。

- 今週(日曜〜土曜)の分のみ。無料フィードには「結果(発表値)」は含まれない(予想・前回のみ)
- 日時はオフセット付きISO形式 → 日本時間に変換
- 指標名は英語なので、よく出る名称は下の辞書で日本語化し、辞書に無いものだけ機械翻訳に回す
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))
URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
SOURCE = "Forex Factory"
IMPACT = {"High": 3, "Medium": 2}          # 表示するのは High・Medium のみ
IMPACT_JA = {"High": "高", "Medium": "中"}
CUR = {"USD": ("US", "アメリカ"), "EUR": ("EU", "ユーロ圏"), "GBP": ("GB", "イギリス"),
       "JPY": ("JP", "日本"), "AUD": ("AU", "オーストラリア"), "CNY": ("CN", "中国")}   # ダッシュボード対象国のみ

PERIOD = {"m/m": "前月比", "y/y": "前年比", "q/q": "前期比", "3m/y": "3カ月平均前年比",
          "3m/3m": "3カ月前比", "ytd/y": "年初来前年比", "w/w": "前週比"}
MODS = [("second estimate", "改定値"), ("third estimate", "確報値"), ("preliminary", "速報値"), ("prelim", "速報値"),
        ("flash", "速報値"), ("advance", "速報値"), ("final", "確報値"), ("revised", "改定値")]
PREFIX_COUNTRY = {"german": ("DE", "ドイツ"), "french": ("FR", "フランス"), "italian": ("", "イタリア"),
                  "spanish": ("", "スペイン"), "chinese": ("", "中国"), "japanese": ("", "日本"), "australian": ("", "オーストラリア")}

# 完全一致(小文字)で日本語名にするもの。中央銀行イベントなど
EXACT = {
    "federal funds rate": "FF金利(政策金利)", "fomc statement": "FOMC声明", "fomc meeting minutes": "FOMC議事要旨",
    "fomc press conference": "FOMC後の議長記者会見", "fomc economic projections": "FOMC経済見通し", "beige book": "地区連銀経済報告(ベージュブック)",
    "official bank rate": "政策金利(Bank Rate)", "mpc official bank rate votes": "MPCの政策金利投票結果",
    "monetary policy summary": "金融政策サマリー(BOE)", "monetary policy report hearings": "金融政策報告の議会公聴会",
    "main refinancing rate": "主要リファイナンス金利(ECB政策金利)", "deposit facility rate": "預金ファシリティ金利(ECB)",
    "ecb press conference": "ECB理事会後の記者会見", "monetary policy statement": "金融政策声明",
    "ecb monetary policy meeting accounts": "ECB金融政策会合の議事要旨",
    "boj policy rate": "日銀政策金利", "boj press conference": "日銀総裁の記者会見", "boj outlook report": "日銀展望レポート",
    "monetary policy meeting minutes": "金融政策会合議事要旨", "boj monetary policy meeting minutes": "日銀金融政策決定会合の主な意見",
    "cash rate": "政策金利(キャッシュレート)", "rba rate statement": "RBA政策金利声明", "rba press conference": "RBA総裁の記者会見",
    "rba monetary policy meeting minutes": "RBA金融政策会合議事要旨", "statement on monetary policy": "RBA金融政策報告",
    "1-year lpr": "1年物ローンプライムレート(LPR)", "5-year lpr": "5年物ローンプライムレート(LPR)",
    "cpi flash estimate y/y": "CPI 前年比(速報推計)", "core cpi flash estimate y/y": "コアCPI 前年比(速報推計)",
    "tokyo core cpi y/y": "東京都区部コアCPI 前年比", "national core cpi y/y": "全国コアCPI 前年比",
    "tankan large manufacturers index": "日銀短観 大企業製造業の業況判断DI", "tankan large non-manufacturing index": "日銀短観 大企業非製造業の業況判断DI",
    "tankan large manufacturers outlook": "日銀短観 大企業製造業の先行き", "tankan non-manufacturing index": "日銀短観 非製造業の業況判断DI",
    "german ifo business climate": "ドイツIfo景況感指数", "ifo business climate": "ドイツIfo景況感指数",
    "zew economic sentiment": "ZEW景況感指数", "german zew economic sentiment": "ドイツZEW景況感指数",
    "sentix investor confidence": "センティックス投資家信頼感指数", "cb consumer confidence": "消費者信頼感指数(コンファレンスボード)",
    "prelim uom consumer sentiment": "ミシガン大学消費者信頼感指数(速報値)", "revised uom consumer sentiment": "ミシガン大学消費者信頼感指数(改定値)",
    "prelim uom inflation expectations": "ミシガン大学インフレ期待(速報値)", "revised uom inflation expectations": "ミシガン大学インフレ期待(改定値)",
    "ism manufacturing pmi": "ISM製造業景況指数", "ism services pmi": "ISM非製造業景況指数",
    "empire state manufacturing index": "ニューヨーク連銀製造業景況指数", "philly fed manufacturing index": "フィラデルフィア連銀製造業景況指数",
    "crude oil inventories": "原油在庫", "unemployment claims": "新規失業保険申請件数", "jolts job openings": "JOLTS求人件数",
    "non-farm employment change": "非農業部門雇用者数変化", "adp non-farm employment change": "ADP民間雇用者数変化",
    "caixin manufacturing pmi": "財新製造業PMI", "caixin services pmi": "財新サービス業PMI", "caixin composite pmi": "財新総合PMI",
    "non-manufacturing pmi": "非製造業PMI(国家統計局)", "westpac consumer sentiment": "ウエストパック消費者信頼感指数",
    "monthly cpi indicator y/y": "月次CPI指標 前年比", "trimmed mean cpi q/q": "トリム平均CPI 前期比", "trimmed mean cpi y/y": "トリム平均CPI 前年比",
    "average earnings index 3m/y": "平均賃金指数(ボーナス込み) 3カ月平均前年比", "claimant count change": "失業保険申請件数変化",
    "wage price index q/q": "賃金物価指数 前期比", "employment change": "雇用者数変化", "unemployment rate": "失業率",
}
# 接頭語(Core・国名・速報等)と期間(m/m 等)を取り除いた基本名
BASE = {
    "cpi": "消費者物価指数(CPI)", "core cpi": "コアCPI", "ppi": "生産者物価指数(PPI)", "core ppi": "コアPPI",
    "core pce price index": "コアPCE価格指数", "pce price index": "PCE価格指数",
    "gdp": "GDP", "gdp price index": "GDP価格指数(デフレーター)", "retail sales": "小売売上高", "core retail sales": "コア小売売上高",
    "industrial production": "鉱工業生産", "manufacturing pmi": "製造業PMI", "services pmi": "サービス業PMI", "composite pmi": "総合PMI",
    "manufacturing production": "製造業生産", "trade balance": "貿易収支", "current account": "経常収支",
    "building permits": "建設許可件数", "housing starts": "住宅着工件数", "existing home sales": "中古住宅販売件数",
    "new home sales": "新築住宅販売件数", "pending home sales": "中古住宅販売成約指数", "durable goods orders": "耐久財受注",
    "core durable goods orders": "コア耐久財受注", "factory orders": "製造業受注", "average hourly earnings": "平均時給",
    "employment cost index": "雇用コスト指数", "unemployment rate": "失業率", "inflation rate": "インフレ率", "core inflation rate": "コアインフレ率",
    "fixed asset investment": "固定資産投資", "household spending": "家計支出", "consumer confidence": "消費者信頼感指数",
    "ifo business climate": "Ifo景況感指数", "business confidence": "企業信頼感指数",
    "wholesale sales": "卸売売上高", "construction output": "建設生産", "labor cost index": "人件費指数",
    "capital goods orders": "資本財受注", "core machinery orders": "コア機械受注", "machinery orders": "機械受注",
    "retail sales ex-fuel": "小売売上高(燃料除く)",
}
ROLES = [("fed vice chair for supervision", "FRB副議長(銀行監督担当)"), ("fed vice chair", "FRB副議長"), ("fed chair", "FRB議長"),
         ("fomc member", "FOMCメンバー"), ("boj gov", "日銀総裁"), ("boj board member", "日銀審議委員"), ("boj deputy gov", "日銀副総裁"),
         ("ecb vice president", "ECB副総裁"), ("ecb president", "ECB総裁"),
         ("boe gov", "BOE総裁"), ("mpc member", "MPCメンバー"), ("rba gov", "RBA総裁"), ("treasury secretary", "財務長官")]
NAMES = {"powell": "パウエル", "waller": "ウォラー", "williams": "ウィリアムズ", "jefferson": "ジェファーソン", "barr": "バー",
         "cook": "クック", "bowman": "ボウマン", "logan": "ローガン", "hammack": "ハマック", "goolsbee": "グールズビー",
         "kashkari": "カシュカリ", "musalem": "ムサレム", "schmid": "シュミッド", "daly": "デイリー", "bostic": "ボスティック",
         "barkin": "バーキン", "harker": "ハーカー", "collins": "コリンズ", "miran": "ミラン", "paulson": "ポールソン",
         "lagarde": "ラガルド", "de guindos": "デギンドス", "lane": "レーン", "schnabel": "シュナーベル", "nagel": "ナーゲル",
         "bailey": "ベイリー", "pill": "ピル", "ueda": "植田", "himino": "氷見野", "uchida": "内田", "bullock": "ブロック",
         "bessent": "ベッセント", "yellen": "イエレン", "broadbent": "ブロードベント", "greene": "グリーン", "mann": "マン"}


def _speech(t):
    m = re.match(r"^(?P<who>.+?)\s+(?P<act>Speaks|Testifies)$", t, re.I)
    if not m:
        return None
    who = m.group("who").lower()
    role = next((ja for k, ja in ROLES if who.startswith(k + " ")), None)
    rest = who
    for k, _ in ROLES:
        if who.startswith(k + " "):
            rest = who[len(k) + 1:]
            break
    name = NAMES.get(rest.strip())
    if not name:
        return None
    act = "の発言" if m.group("act").lower() == "speaks" else "の議会証言"
    return f"{name}{role or ''}{act}"


def to_japanese(title):
    """英語の指標名 -> (日本語名, (国コード, 国名)または None)。辞書で訳せなければ (None, None)"""
    t = re.sub(r"\s+", " ", title or "").strip()
    if not t:
        return None, None
    if t.lower() in EXACT:
        return EXACT[t.lower()], None
    sp = _speech(t)
    if sp:
        return sp, None
    period = ""
    m = re.search(r"\s(m/m|y/y|q/q|3m/y|3m/3m|ytd/y|w/w)$", t, re.I)
    if m:
        period = PERIOD[m.group(1).lower()]
        t = t[:m.start()]
    if t.lower() in EXACT:
        return EXACT[t.lower()] + (" " + period if period else ""), None
    cc, pre = None, ""
    for k, (code, name) in PREFIX_COUNTRY.items():
        if t.lower().startswith(k + " "):
            t = t[len(k) + 1:]
            if code:
                cc = (code, name)
            else:
                pre = name + " "
            break
    mod = ""
    for k, v in MODS:
        if t.lower().startswith(k + " "):
            mod, t = v, t[len(k) + 1:]
            break
    base = BASE.get(t.lower())
    if base is None:
        return None, None
    return pre + base + (" " + period if period else "") + (f"({mod})" if mod else ""), cc


def parse(raw):
    """JSONバイト列 -> 項目リスト(High/Mediumのみ・日本時間)。名称は name_en に英語、name に辞書訳(無ければ空)"""
    data = json.loads(raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw)
    if not isinstance(data, list):
        raise ValueError("想定外のJSON形式(配列ではありません)")
    items, seen = [], set()
    for e in data:
        imp, cur = e.get("impact"), e.get("country")
        if imp not in IMPACT or cur not in CUR:
            continue
        try:
            dt = datetime.fromisoformat(str(e["date"]).replace("Z", "+00:00")).astimezone(JST)
        except (KeyError, ValueError):
            continue
        title = re.sub(r"\s+", " ", str(e.get("title", ""))).strip()
        if not title:
            continue
        code, cname = CUR[cur]
        ja, ov = to_japanese(title)
        if ov:
            code, cname = ov
        key = (dt.isoformat(), title, cur)
        if key in seen:
            continue
        seen.add(key)
        items.append({"date": dt.strftime("%Y-%m-%d"), "time": dt.strftime("%H:%M"), "country": code, "country_name": cname,
                      "name": ja or "", "name_en": title, "impact": imp, "impact_ja": IMPACT_JA[imp], "stars": IMPACT[imp],
                      "prev": str(e.get("previous") or ""), "forecast": str(e.get("forecast") or "")})
    items.sort(key=lambda x: (x["date"], x["time"], -x["stars"]))
    return items


def fetch(http_get):
    raw = http_get(URL, headers={"Accept": "application/json"})
    items = parse(raw)
    return items


# ---- 発表後の結果(実績値): 無料の Forex Factory フィードには実績が含まれないため、
#   各国の公式統計(取得済みの経済指標データ)から、同じ指標・同じ対象期間の値が公表されていれば反映する。
#   定義が一致する指標だけを対象にする(前月比と前年比の取り違えなどを避けるため)。
#   (国コード, 英語名の正規表現(小文字), 指標ID, 周期 M=月次/Q=四半期, 表示形式 pct=%/k=千人)
ACTUAL_MAP = [
    ("US", r"non-farm employment change", "US_NFP", "M", "k"),
    ("US", r"unemployment rate", "US_UNEMP", "M", "pct"),
    ("US", r"cpi y/y", "US_CPI", "M", "pct"),
    ("US", r"core cpi y/y", "US_CORECPI", "M", "pct"),
    ("US", r"(?:advance |prelim |preliminary |second |final |revised )?gdp q/q", "US_GDP", "Q", "pct"),
    ("JP", r"unemployment rate", "JP_UNEMP", "M", "pct"),
    ("JP", r"national core cpi y/y", "JP_CORECPI", "M", "pct"),
    ("JP", r"(?:prelim |preliminary |revised |final )?gdp q/q", "JP_GDP", "Q", "pct"),
    ("GB", r"cpi y/y", "GB_CPI", "M", "pct"),
    ("GB", r"(?:prelim |preliminary |revised |final )?gdp q/q", "GB_GDP", "Q", "pct"),
    ("AU", r"unemployment rate", "AU_UNEMP", "M", "pct"),
    ("AU", r"gdp q/q", "AU_GDP", "Q", "pct"),
    ("CN", r"cpi y/y", "CN_CPI", "M", "pct"),
    ("CN", r"gdp q/y", "CN_GDP", "Q", "pct"),
    ("CN", r"industrial production y/y", "CN_INDPRO", "M", "pct"),
]


def ref_date(event_date: str, per: str) -> str:
    """発表日から見た「対象期間」の先頭日。月次=前月、四半期=前四半期"""
    y, m = int(event_date[:4]), int(event_date[5:7])
    if per == "M":
        m -= 1
    else:
        m = ((m - 1) // 3) * 3 + 1 - 3
    if m <= 0:
        y, m = y - 1, m + 12
    return f"{y}-{m:02d}-01"


def _fmt_actual(v: float, kind: str, dec: int) -> str:
    return f"{v:,.0f}K" if kind == "k" else f"{v:.{dec}f}%"


def attach_actuals(items, inds, now, pending_hours: int = 6):
    """発表済みの項目に結果(actual)を付ける。inds={指標ID: {"series":[(日付,値)], "decimals":桁, "src":出所}}。
    戻り値: 発表から pending_hours 時間以内なのに公式統計がまだ更新されていない指標IDの集合(再取得の対象)"""
    pending = set()
    now_s = now.strftime("%Y-%m-%d %H:%M")
    for it in items:
        if f"{it['date']} {it['time']}" > now_s:
            continue
        title = it["name_en"].strip().lower()
        if re.search(r"\b(revised|final|prelim(inary)?|second|third)\b", title):
            it.pop("actual", None)   # 改定値は系列に反映済みの旧推計を誤って出さないよう対象外
            continue
        for cc, rx, iid, per, kind in ACTUAL_MAP:
            if it["country"] != cc or not re.fullmatch(rx, title):
                continue
            ind = inds.get(iid) or {}
            val = dict(ind.get("series") or []).get(ref_date(it["date"], per))
            if val is not None:
                it["actual"] = _fmt_actual(val, kind, ind.get("decimals", 1))
                it["actual_src"] = ind.get("src", "")
            else:
                it.pop("actual", None)
                if (datetime.strptime(now_s, "%Y-%m-%d %H:%M") - datetime.strptime(f"{it['date']} {it['time']}", "%Y-%m-%d %H:%M")).total_seconds() <= pending_hours * 3600:
                    pending.add(iid)
            break
    return pending
