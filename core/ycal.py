"""Yahoo!ファイナンス「経済指標カレンダー」の読み取り(重要度★の指定数以上のみ)。

https://info.finance.yahoo.co.jp/fx/marketcalendar/  (データ提供: LINE FX・ミンカブ。★はミンカブの判断)
APIが無いのでHTMLの表を読む。実ページの構造を事前に確認できていないため、見出し行から列を判定し、
★は「★の文字 / 画像のalt・src / クラス名」のいずれからも数えられるようにしてある。
読み取れなかった場合は、原因の手掛かり(表の有無・行数など)を付けた例外にして、サイトの
「データ取得状況」タブに出す(0件の表示で誤魔化さない)。
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser

JST = timezone(timedelta(hours=9))
URL = "https://info.finance.yahoo.co.jp/fx/marketcalendar/?c=ALL&i=3"
MIN_STARS = 3

_TIME = re.compile(r"^\s*(\d{1,2}):(\d{2})")
_DATE = re.compile(r"(\d{1,2})\s*/\s*(\d{1,2})\s*[（(]\s*([月火水木金土日])\s*[）)]")
_WS = re.compile(r"\s+")

COUNTRY_WORDS = [  # 長い語を先に
    ("中華人民共和国", "CN"), ("オーストラリア", "AU"), ("アメリカ", "US"), ("イギリス", "GB"),
    ("欧州連合", "EU"), ("ユーロ圏", "EU"), ("フランス", "FR"), ("ドイツ", "DE"), ("日本", "JP"),
    ("米国", "US"), ("英国", "GB"), ("中国", "CN"), ("ユーロ", "EU"), ("豪", "AU"), ("米", "US"),
]
_FLAG_CODES = {"jp": "JP", "us": "US", "gb": "GB", "uk": "GB", "fr": "FR", "de": "DE", "au": "AU", "cn": "CN", "eu": "EU"}


class _Cell:
    def __init__(self, th=False):
        self.th = th
        self.parts, self.alts, self.srcs, self.classes = [], [], [], []

    @property
    def text(self):
        return _WS.sub(" ", " ".join(self.parts)).strip()


class _Parser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.events = []     # ("row", [cells]) または ("text", 文字列)
        self.n_tables = 0
        self._row = None
        self._cell = None
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style"):
            self._skip += 1
        if tag == "table":
            self.n_tables += 1
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = _Cell(th=(tag == "th"))
        if self._cell is not None:
            if a.get("class"):
                self._cell.classes.append(a["class"])
            for k in ("alt", "title", "aria-label"):
                if a.get(k):
                    self._cell.alts.append(a[k])
            for k in ("src", "data-src", "href"):
                if a.get(k):
                    self._cell.srcs.append(a[k])

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(self._cell)
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.events.append(("row", self._row))
            self._row = None

    def handle_data(self, data):
        if self._skip:
            return
        s = data.strip()
        if not s:
            return
        if self._cell is not None:
            self._cell.parts.append(s)
        elif self._row is None:
            self.events.append(("text", _WS.sub(" ", s)))


def _date_in(text, today):
    """'1/10 (月)' を含む文字列 -> date。年は今日に最も近くなるものを採用"""
    m = _DATE.search(text or "")
    if not m:
        return None
    mo, d = int(m.group(1)), int(m.group(2))
    best = None
    for y in (today.year - 1, today.year, today.year + 1):
        try:
            c = date(y, mo, d)
        except ValueError:
            continue
        if best is None or abs((c - today).days) < abs((best - today).days):
            best = c
    return best


def count_stars(cell):
    """重要度セルから★の数を返す。判定できなければ None"""
    n = cell.text.count("★")
    if n:
        return n
    for a in cell.alts:
        if "★" in a:
            return a.count("★")
        m = re.search(r"(?:重要度|星|star)\D{0,3}(\d)", a, re.I)
        if m:
            return int(m.group(1))
    for s in cell.srcs:
        m = re.search(r"star\D{0,3}(\d)", s, re.I)
        if m:
            return int(m.group(1))
    cls = [c for c in cell.classes if re.search(r"star|important|level|rank", c, re.I)]
    for c in cls:
        m = re.search(r"(?:star|important\w*|level|rank)\D{0,3}(\d)", c, re.I)
        if m:
            return int(m.group(1))
    on = [c for c in cls if re.search(r"star", c, re.I) and not re.search(r"off|blank|empty|gray|grey|none", c, re.I)]
    if on:
        return len(on)
    return None


def _country(cells, name):
    blob = " ".join(a for c in cells for a in c.alts + c.classes + c.srcs)
    for w, code in COUNTRY_WORDS:
        if w in blob:
            return code, w, name
    m = re.search(r"(?:flag|country|nation)[-_ /]*([a-z]{2})\b", blob, re.I) or re.search(r"/([a-z]{2})\.(?:png|gif|svg)", blob, re.I)
    if m and m.group(1).lower() in _FLAG_CODES:
        return _FLAG_CODES[m.group(1).lower()], m.group(1).upper(), name
    for w, code in COUNTRY_WORDS:  # 指標名の先頭に国名が付いている場合
        if name.startswith(w):
            return code, w, name[len(w):].lstrip(" ・")
    return "", "", name


_KEYS = (("発表", "time"), ("経済指標", "name"), ("重要度", "imp"), ("前回", "prev"), ("予想", "fc"), ("結果", "act"))


def parse_calendar(html, today=None, min_stars=MIN_STARS):
    """HTML -> (items, diag)。items は min_stars 以上のみ。diag は件数の内訳(診断用)"""
    today = today or datetime.now(JST).date()
    p = _Parser()
    p.feed(html)
    cols, cur_date, last_time = None, None, ""
    diag = {"tables": p.n_tables, "rows": 0, "headers": 0, "data_rows": 0, "with_stars": 0, "dates": set()}
    items, seen = [], set()
    for ev in p.events:
        if ev[0] == "text":
            d = _date_in(ev[1], today)
            if d:
                cur_date = d
                diag["dates"].add(d)
            continue
        cells = ev[1]
        diag["rows"] += 1
        texts = [c.text for c in cells]
        if any("経済指標" in t for t in texts) and any("重要度" in t for t in texts):  # 見出し行
            cols = {}
            for i, t in enumerate(texts):
                for key, nm in _KEYS:
                    if key in t and nm not in cols:
                        cols[nm] = i
                        break
                d = _date_in(t, today)
                if d:
                    cur_date = d
                    diag["dates"].add(d)
            cols["_n"] = len(cells)
            diag["headers"] += 1
            continue
        if len(cells) <= 2:  # 日付だけの行
            for t in texts:
                d = _date_in(t, today)
                if d:
                    cur_date = d
                    diag["dates"].add(d)
            continue
        c = cols or {"time": 0, "name": 1, "imp": 2, "prev": 3, "fc": 4, "act": 5, "_n": 6}
        shift = 0
        if not _TIME.match(texts[c["time"]] if c["time"] < len(texts) else ""):
            if len(cells) == c["_n"] - 1 and last_time:    # 同時刻の行で時刻セルが省略されている場合
                shift = -1
            else:
                continue
        try:
            time_s = last_time if shift else _TIME.match(texts[c["time"]]).group(0).strip()
            idx = lambda k: c[k] + shift if k in c else None
            name_cell = cells[idx("name")]
            imp_cell = cells[idx("imp")]
        except (IndexError, KeyError, TypeError):
            continue
        last_time = time_s
        diag["data_rows"] += 1
        stars = count_stars(imp_cell)
        if stars is None or cur_date is None:
            continue
        diag["with_stars"] += 1
        get = lambda k: (texts[idx(k)] if idx(k) is not None and idx(k) < len(texts) else "")
        cc, cname, name = _country([x for i, x in enumerate(cells) if i != idx("imp")], name_cell.text)
        if stars < min_stars or not name:
            continue
        hh, mm = time_s.split(":")
        key = (cur_date, time_s, name)
        if key in seen:
            continue
        seen.add(key)
        items.append({"date": cur_date.isoformat(), "time": f"{int(hh):02d}:{mm}", "country": cc, "country_name": cname,
                      "name": name, "stars": stars, "prev": get("prev"), "forecast": get("fc"), "actual": get("act")})
    items.sort(key=lambda x: (x["date"], x["time"]))
    return items, diag


def diag_text(diag, html_len):
    return (f"表={diag['tables']} 行={diag['rows']} 見出し行={diag['headers']} 指標行={diag['data_rows']} "
            f"★判定できた行={diag['with_stars']} 日付={len(diag['dates'])} HTML={html_len}字")


def fetch(http_get, today=None):
    raw = http_get(URL, headers={"Accept-Language": "ja,en;q=0.8"})
    html = raw.decode("utf-8", "replace")
    items, diag = parse_calendar(html, today)
    if diag["with_stars"] == 0:
        hint = "(ページに表が無い=JavaScriptで描画されている可能性)" if diag["tables"] == 0 else ""
        raise ValueError("経済指標カレンダーを読み取れませんでした: " + diag_text(diag, len(html)) + hint)
    return items
