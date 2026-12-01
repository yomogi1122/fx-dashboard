"""取得ジョブの実行・キャッシュ・フォールバック制御。GUIから独立しており単体テスト可能。"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))

from . import analysis as an
from . import catalog as cat
from . import sources as src
from . import translate as tr
from . import ffcal

TTL_IND = 3 * 3600      # 経済指標は月次/四半期なので3時間キャッシュ
TTL_FXHIST = 6 * 3600   # ECBの長期履歴は6時間キャッシュ
TTL_BOND = 30 * 60      # 国債利回り(日次)は30分キャッシュ
TTL_CAL = 30 * 60       # 経済指標カレンダーは30分キャッシュ(無料フィードへのアクセスを控えめに)
CAL_STATUS = "経済指標カレンダー(Forex Factory)"
KEEP_YEARS = 10
BOND_YEARS = 20

TIER = {"ecb": "一次(ECB)", "eurostat": "一次(Eurostat)", "boe": "一次(イングランド銀行)",
        "rba": "一次(豪準備銀行)", "ons": "一次(英国統計局)", "boj": "一次(日本銀行)", "mof": "一次(財務省)",
        "nyfed": "一次(NY連銀)", "oecd": "一次(OECD・各国統計局公表値)", "bls": "一次(米労働統計局)", "treasury": "一次(米財務省)", "merge": "一次(複数公式統計を連結)", "bis": "一次(BIS・各中銀公表値)",
        "dbnomics": "一次(DBnomics経由)", "dbnomics_multi": "一次(DBnomics経由)", "fred": "二次(FRED)",
        "yahoo": "二次(Yahoo)", "stooq": "二次(Stooq)", "cnbc": "二次(CNBC)", "bundesbank": "一次(ドイツ連銀)"}


def data_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    d = os.path.join(base, "FXDash")
    os.makedirs(d, exist_ok=True)
    return d


RETRY_SLEEP = 1.0   # テストでは 0 にして待ち時間をなくす


class Engine:
    def __init__(self, path: str | None = None, fetchers=None, translator=None):
        self.path = path or os.path.join(data_dir(), "cache.json")
        self.f = fetchers or src          # テスト時に差し替え
        # 本番(fetchers未指定)のみ実際に翻訳する。テストでは外部通信しない
        self.translate = translator or (tr.translate_titles if fetchers is None else (lambda titles: ({}, "翻訳なし")))
        self.lock = threading.Lock()
        self.data = {"fx": {}, "stocks": {}, "ind": {}, "bonds": {}, "bond_live": {}, "curves": {}, "cot": {}, "markets": {}, "commodities": {}, "news": [], "status": {}, "calendar": None,
                     "updated": None, "fx_hist_time": 0}
        self._load()

    # ------------------------------------------------------------ cache
    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as fh:
                self.data.update(json.load(fh))
        except (OSError, ValueError):
            pass

    def save(self):
        tmp = self.path + ".tmp"
        with self.lock:
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self.data, fh, ensure_ascii=False, allow_nan=False)
        os.replace(tmp, self.path)

    def _status(self, name, ok, msg=""):
        with self.lock:
            self.data["status"][name] = {"ok": ok, "msg": msg,
                                         "time": datetime.now(JST).strftime("%m/%d %H:%M")}

    # ------------------------------------------------------------ 個別ジョブ
    def _retry(self, fn, tries=2):
        last = None
        for i in range(tries):
            try:
                return fn()
            except Exception as e:  # noqa: BLE001
                last = e
                if i < tries - 1:
                    time.sleep(RETRY_SLEEP * (i + 1))
        raise last

    def job_fx(self, force=False):
        """為替: ECB参照レート(一次) + Yahooのリアルタイム参考値(二次)"""
        stale = force or (time.time() - self.data.get("fx_hist_time", 0) > TTL_FXHIST) or not self.data["fx"]
        hist = None
        if stale:
            try:
                hist = self._retry(self.f.fetch_ecb_fx_hist)
                self._status("為替:ECB参照レート(履歴)", True, f"{len(hist)}営業日")
            except Exception as e:  # noqa: BLE001
                self._status("為替:ECB参照レート(履歴)", False, repr(e))
        for base, quote in cat.FX_PAIRS:
            name = f"{base}/{quote}"
            ent = self.data["fx"].get(name, {})
            try:
                if hist:
                    s = src.cross_series(hist, base, quote)
                    s = an.cut_years(s, KEEP_YEARS)
                    ent["series"] = s
                    ent["src"] = TIER["ecb"] + "・日次参照レート"
            except Exception as e:  # noqa: BLE001
                self._status(f"為替:{name}", False, repr(e))
            # リアルタイム参考値
            try:
                bars, meta = self._retry(lambda: self.f.fetch_yahoo_ohlc(f"{base}{quote}=X", "1mo"), 2)
                ent["live"] = meta.get("regularMarketPrice")
                lv = an.fx_levels(bars, ent["live"])
                if lv:
                    ent["levels"] = lv
                ent["live_prev"] = an.live_prev(bars, meta)
                ent["live_time"] = meta.get("regularMarketTime")
                self._status(f"為替:{name} 実勢", True, "Yahoo")
            except Exception as e:  # noqa: BLE001
                if time.time() - (ent.get("live_time") or 0) > 7200:   # 古い値を「現在値」として出し続けない
                    for k in ("live", "live_prev", "live_time", "levels"):
                        ent.pop(k, None)
                self._status(f"為替:{name} 実勢", False, repr(e))
            # 当日・1週間チャート用の15分足(直近5営業日)。失敗時は前回分を残す
            try:
                ent["intra"] = self._retry(lambda: self.f.fetch_yahoo_intraday(f"{base}{quote}=X", "5d", "15m"), 2)
                self._status(f"為替:{name} 15分足", True, f"Yahoo {len(ent['intra'])}本")
            except Exception as e:  # noqa: BLE001
                self._status(f"為替:{name} 15分足", False, repr(e))
            if ent.get("series") or ent.get("live"):
                with self.lock:
                    self.data["fx"][name] = ent
        if hist:
            self.data["fx_hist_time"] = time.time()

    def job_stock(self, item):
        sid, cc, name, ysym, ssym = item
        series, tag = None, None
        # 当日・1週間チャート用の15分足(Yahoo・直近5営業日)。失敗時は前回分を残す
        intra = (self.data["stocks"].get(sid) or {}).get("intra") or []
        try:
            intra = self._retry(lambda: self.f.fetch_yahoo_intraday(ysym, "5d", "15m"), 2)
            self._status(f"株価:{name} 15分足", True, f"Yahoo {len(intra)}本")
        except Exception as e:  # noqa: BLE001
            self._status(f"株価:{name} 15分足", False, repr(e))
        if intra:
            with self.lock:
                self.data["stocks"].setdefault(sid, {"series": [], "src": "", "country": cc, "name": name})["intra"] = intra
        try:
            series, _ = self._retry(lambda: self.f.fetch_yahoo(ysym, "10y"))
            tag = "yahoo"
        except Exception as e1:  # noqa: BLE001
            try:
                series = self._retry(lambda: self.f.fetch_stooq(ssym))
                tag = "stooq"
            except Exception as e2:  # noqa: BLE001
                self._status(f"株価:{name}", False, f"yahoo:{e1!r} / stooq:{e2!r}")
                return
        series = an.cut_years(series, KEEP_YEARS)
        with self.lock:
            self.data["stocks"][sid] = {"series": series, "src": TIER[tag], "country": cc, "name": name, "intra": intra}
        self._status(f"株価:{name}", True, TIER[tag])

    def _fetch_source(self, s):
        t = s["type"]
        kw = {"since": s["since"]} if "since" in s else {}      # 長期履歴が必要なソースだけ開始時期を渡す
        if t == "fred":
            return self.f.fetch_fred(s["id"], **kw)
        if t == "dbnomics":
            return self.f.fetch_dbnomics(s["id"])
        if t == "eurostat":
            return self.f.fetch_eurostat(s["dataset"], s["params"])
        if t == "ecb":
            return self.f.fetch_ecb(s["key"], **kw)
        if t == "boe":
            return self.f.fetch_boe(s["code"], **kw)
        if t == "rba":
            return self.f.fetch_rba(s["table"], s["series"])
        if t == "ons":
            return self.f.fetch_ons(s["path"])
        if t == "boj":
            return self.f.fetch_boj(s["db"], s["code"])
        if t == "mof":
            if "since" in s:
                return self.f.fetch_mof_jgb(s.get("col", 10), int(s["since"][:4]))
            return self.f.fetch_mof_jgb(s.get("col", 10))
        if t == "stooq":
            return self.f.fetch_stooq(s["symbol"])
        if t == "cnbc":
            return self.f.fetch_cnbc_bars(s["symbol"], **kw)
        if t == "bundesbank":
            return self.f.fetch_bundesbank(s["key"], **kw)
        if t == "nyfed":
            return self.f.fetch_nyfed_effr()
        if t == "bis":
            return self.f.fetch_bis_cbpol(s["cc"])
        if t == "oecd":
            return self.f.fetch_oecd(s["flow"], s["key"])
        if t == "bls":
            return self.f.fetch_bls(s["id"])
        if t == "treasury":
            return self.f.fetch_treasury_10y()
        if t == "merge":
            merged, errs = {}, []
            for part in s["parts"]:
                try:
                    merged.update(dict(self._fetch_source(part)))
                except Exception as e:  # noqa: BLE001
                    errs.append(f"{part['type']}:{e!r}")
            if errs or not merged:   # 一部だけ成功した短い系列で前回キャッシュを上書きしない
                raise ValueError(" | ".join(errs) or "empty")
            return sorted(merged.items())
        if t == "dbnomics_multi":
            return self.f.fetch_dbnomics_multi(s["ids"], s.get("offset", 0.0))
        raise ValueError(f"unknown source type {t}")

    @staticmethod
    def _sig(ind):
        return hashlib.md5(json.dumps([ind["sources"], ind["transform"]], sort_keys=True).encode()).hexdigest()[:10]

    def job_indicator(self, ind, force=False):
        cur = self.data["ind"].get(ind["id"])
        sig = self._sig(ind)
        if (cur and not force and time.time() - cur.get("fetched", 0) < TTL_IND and cur.get("series")
                and cur.get("sig") == sig):
            return
        errs = []
        for s in ind["sources"]:
            try:
                raw = self._retry(lambda s=s: self._fetch_source(s))
                series = an.transform(raw, ind["transform"], ind["freq"])
                series = an.cut_years(series, KEEP_YEARS)
                if not series:
                    raise ValueError("変換後データなし")
                if (s is not ind["sources"][0] and cur and cur.get("series") and not cur.get("fallback_used")
                        and series[-1][0] < cur["series"][-1][0]):
                    raise ValueError("代替ソースの最新日が既存データより古いため採用しない")
                tier = TIER[s["type"]]
                if s["type"] == "merge":
                    tier = " + ".join(dict.fromkeys(TIER[p["type"]] for p in s["parts"]))
                with self.lock:
                    self.data["ind"][ind["id"]] = {
                        "series": series, "src": tier, "src_id": s.get("id") or s.get("key")
                        or s.get("dataset") or s.get("code") or (s.get("key") and s.get("flow") and s["key"]) or s.get("series") or s.get("path")
                        or (s.get("ids") or [None])[-1] or s.get("cc")
                        or (s["parts"][0].get("id") if s.get("parts") else None) or s["type"],
                        "fetched": time.time(), "fallback_used": s is not ind["sources"][0], "sig": sig}
                self._status(f"指標:{cat.COUNTRIES[ind['country']]} {ind['name']}", True,
                             f"{tier} / 最新 {series[-1][0]}")
                return
            except Exception as e:  # noqa: BLE001
                errs.append(f"{s['type']}:{e!r}")
        self._status(f"指標:{cat.COUNTRIES[ind['country']]} {ind['name']}", False, " | ".join(errs))

    def job_bond_live(self, item):
        """国債の現在値(CNBC・二次)。取得できない国は表示しない。極端に離れた値(単位違い等)は捨てる"""
        cc, name, _ = item
        sym = cat.BOND_LIVE.get(cc)
        if not sym:
            return
        try:
            q = self._retry(lambda: self.f.fetch_cnbc_quotes([sym]), 2).get(sym)
            if not q:
                raise ValueError("CNBC: 値なし")
            v, prev = q["value"], q.get("prev")
            base = (self.data["bonds"].get(cc, {}).get("series") or [[None, None]])[-1][1]
            if base is not None and abs(v - base) > 1.5:
                raise ValueError(f"値が不自然: {v} (日次 {base})")
            with self.lock:
                self.data["bond_live"][cc] = {"value": v, "prev": prev, "time": q.get("time"), "sym": sym, "src": "二次(CNBC)"}
            self._status(f"国債当日:{name}", True, f"CNBC {sym} {v}")
        except Exception as e:  # noqa: BLE001
            old = self.data["bond_live"].get(cc)
            if old and time.time() - (old.get("time") or 0) > 7200:   # 古い値を「現在値」として出し続けない
                with self.lock:
                    self.data["bond_live"].pop(cc, None)
            self._status(f"国債当日:{name}", False, repr(e))

    def job_bond(self, item, force=False):
        """10年国債利回り(日次)。過去20年分。直近約1年は日次、それより前は週次に間引いて保存する"""
        cc, name, sources = item
        cur = self.data["bonds"].get(cc)
        sig = hashlib.md5(json.dumps(sources, sort_keys=True).encode()).hexdigest()[:10]
        if (cur and not force and time.time() - cur.get("fetched", 0) < TTL_BOND and cur.get("series")
                and cur.get("sig") == sig):
            return
        errs = []
        for s in sources:
            try:
                raw = self._retry(lambda s=s: self._fetch_source(s))
                if s["type"] == "cnbc" and cur and cur.get("src_id") == s["symbol"]:
                    # CNBC は直近の日付が欠けた古い内容を返すことがあるので、前回分と日付ごとに合わせる(今回の値を優先)
                    raw = sorted({**dict(cur.get("series") or []), **dict(raw)}.items())
                series = an.compact_long(an.cut_years(sorted(raw), BOND_YEARS))
                if not series:
                    raise ValueError("データなし")
                tier = TIER[s["type"]]
                if s["type"] == "merge":
                    tier = " + ".join(dict.fromkeys(TIER[p["type"]] for p in s["parts"]))
                with self.lock:
                    self.data["bonds"][cc] = {
                        "series": series, "src": tier, "country": cc, "name": name,
                        "src_id": s.get("id") or s.get("key") or s.get("code") or s.get("symbol") or s.get("series") or s["type"],
                        "fetched": time.time(), "fallback_used": s is not sources[0], "sig": sig}
                self._status(f"国債:{name}", True, f"{tier} / 最新 {series[-1][0]}")
                return
            except Exception as e:  # noqa: BLE001
                errs.append(f"{s['type']}:{e!r}")
        self._status(f"国債:{name}", False, " | ".join(errs))

    def job_curves(self, force=False):
        """米国・日本のイールドカーブ(全年限)。最新と、1週間前・1か月前・1年前を比較できるよう保存"""
        for cc, name, fn, order in (("US", "米国", "fetch_treasury_curve", ["1M", "3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "20Y", "30Y"]),
                                    ("JP", "日本", "fetch_mof_curve", ["1Y", "2Y", "3Y", "4Y", "5Y", "6Y", "7Y", "8Y", "9Y", "10Y", "15Y", "20Y", "25Y", "30Y", "40Y"])):
            cur = self.data["curves"].get(cc)
            if cur and not force and time.time() - cur.get("fetched", 0) < 3600 and cur.get("latest"):
                continue
            try:
                rows = self._retry(lambda fn=fn: getattr(self.f, fn)())
                d_last, latest = rows[-1]
                last = date.fromisoformat(d_last)

                def at(days):
                    tgt = (last - timedelta(days=days)).isoformat()
                    best = None
                    for d, r in rows:
                        if d <= tgt:
                            best = (d, r)
                    return best
                ent = {"tenors": order, "date": d_last, "latest": latest, "fetched": time.time(), "name": name}
                for key, days in (("w1", 7), ("m1", 30), ("y1", 365)):
                    b = at(days)
                    if b:
                        ent[key], ent[key + "_date"] = b[1], b[0]
                with self.lock:
                    self.data["curves"][cc] = ent
                self._status(f"イールドカーブ:{name}", True, f"最新 {d_last}")
            except Exception as e:  # noqa: BLE001
                self._status(f"イールドカーブ:{name}", False, repr(e))

    def job_cot(self, force=False):
        """CFTC 週次のポジション(投機筋)。週1回の公表なので6時間キャッシュ"""
        for key, name, code in cat.COT_MARKETS:
            cur = self.data["cot"].get(key)
            if cur and not force and time.time() - cur.get("fetched", 0) < 6 * 3600 and cur.get("rows"):
                continue
            try:
                rows = self._retry(lambda code=code: self.f.fetch_cot(code))
                with self.lock:
                    self.data["cot"][key] = {"name": name, "rows": rows[-52:], "fetched": time.time(), "src": "一次(米CFTC)"}
                self._status(f"COT:{name}", True, f"最新 {rows[-1][0]}")
            except Exception as e:  # noqa: BLE001
                self._status(f"COT:{name}", False, repr(e))

    def job_market(self, item):
        """VIX・ドル指数・原油・金・株価先物(Yahoo・二次)。直近約1年の終値と当日値"""
        mid, name, sym, dec = item
        try:
            bars, meta = self._retry(lambda: self.f.fetch_yahoo_ohlc(sym, "1y"), 2)
            live = meta.get("regularMarketPrice")
            with self.lock:
                self.data["markets"][mid] = {
                    "name": name, "sym": sym, "dec": dec, "live": live if live is not None else bars[-1]["c"],
                    "prev": an.live_prev(bars, meta), "time": meta.get("regularMarketTime"),
                    "series": [[b["date"], b["c"]] for b in bars], "src": "二次(Yahoo)"}
            self._status(f"市場:{name}", True, f"Yahoo {sym}")
        except Exception as e:  # noqa: BLE001
            self._status(f"市場:{name}", False, repr(e))

    def job_commodity(self, item):
        """コモディティ(+BTC)(Yahoo・二次)。為替と同じく 現在値・当日高安・前日/前週終値・日足1年・15分足5日"""
        cid, name, sym, dec, unit = item
        ent = dict(self.data.setdefault("commodities", {}).get(cid) or {})
        ent.update(name=name, sym=sym, dec=dec, unit=unit, src="二次(Yahoo)")
        try:
            bars, meta = self._retry(lambda: self.f.fetch_yahoo_ohlc(sym, "1y"), 2)
            live = meta.get("regularMarketPrice")
            ent["live"] = live if live is not None else bars[-1]["c"]
            ent["live_prev"] = an.live_prev(bars, meta)
            ent["live_time"] = meta.get("regularMarketTime")
            ent["levels"] = an.fx_levels(bars, ent["live"])
            ent["series"] = [[b["date"], b["c"]] for b in bars]
            self._status(f"コモディティ:{name}", True, f"Yahoo {sym}")
        except Exception as e:  # noqa: BLE001
            if time.time() - (ent.get("live_time") or 0) > 7200:   # 古い値を「現在値」として出し続けない
                for k in ("live", "live_prev", "live_time", "levels"):
                    ent.pop(k, None)
            self._status(f"コモディティ:{name}", False, repr(e))
        try:
            ent["intra"] = self._retry(lambda: self.f.fetch_yahoo_intraday(sym, "5d", "15m"), 2)
            self._status(f"コモディティ:{name} 15分足", True, f"Yahoo {len(ent['intra'])}本")
        except Exception as e:  # noqa: BLE001
            self._status(f"コモディティ:{name} 15分足", False, repr(e))
        if ent.get("series") or ent.get("live"):
            with self.lock:
                self.data["commodities"][cid] = ent

    def job_news(self):
        items = []

        def one(country, name, kind, url, tier):
            try:
                if kind == "rss":
                    rows, last = None, None
                    for u in url.split("||"):          # 「||」区切りは先頭から順に試す(日本語版→英語版など)
                        try:
                            rows = self._retry(lambda u=u: self.f.fetch_feed(u))
                            break
                        except Exception as e:  # noqa: BLE001
                            last = e
                    if rows is None:
                        raise last
                else:
                    u, must = url.split("|")
                    rows = self._retry(lambda: self.f.fetch_html_links(u, must))
                for r in rows:
                    r.update(country=country, source=name, tier=tier)
                self._status(f"ニュース:{name}", True, f"{len(rows)}件")
                return rows
            except Exception as e:  # noqa: BLE001
                self._status(f"ニュース:{name}", False, repr(e))
                return []

        with ThreadPoolExecutor(max_workers=6) as ex:
            futs = [ex.submit(one, c, n, k, u, "一次") for c, n, k, u in cat.NEWS_FEEDS]
            idx_name = {i[3]: i[2] for i in cat.INDICES}
            futs += [ex.submit(one, c, f"株式ニュース({idx_name.get(sym, sym)})", "rss", cat.STOCK_NEWS_URL.format(sym=sym), "二次")
                     for c, sym in cat.STOCK_NEWS_SYMBOLS]
            for f in as_completed(futs):
                items += f.result()
        seen, uniq = set(), []
        for it in sorted(items, key=lambda x: x.get("time", ""), reverse=True):
            k = it["link"] or it["title"]
            if k not in seen:
                seen.add(k)
                uniq.append(it)
        if uniq:
            got = {u.get("source") for u in uniq}
            with self.lock:
                for o in self.data.get("news", []):   # 今回取得できなかった配信元の前回記事は残す
                    k = o.get("link") or o.get("title")
                    if o.get("source") not in got and k not in seen:
                        seen.add(k); uniq.append(o)
            uniq = sorted(uniq, key=lambda x: x.get("time", ""), reverse=True)[:400]
            self._attach_japanese(uniq)
            with self.lock:
                self.data["news"] = uniq

    def job_calendar(self, force=False):
        """Forex Factory の経済指標カレンダー(High・Medium)。名称は日本語化。失敗時は前回分を残す"""
        old = self.data.get("calendar") or {}
        if not force and old.get("source") == ffcal.SOURCE and time.time() - old.get("fetched", 0) < TTL_CAL:
            self._status(CAL_STATUS, True, f"{len(old.get('items', []))}件(30分以内のため再取得せず)")
            return
        try:
            rows = self._retry(lambda: self.f.fetch_ff_calendar())
        except Exception as e:  # noqa: BLE001
            self._status(CAL_STATUS, False, repr(e))
            return
        # 辞書で訳せなかった名称は、前回の機械翻訳を再利用 → それでも無ければ翻訳
        cache = {i["name_en"]: i["name"] for i in old.get("items", []) if i.get("mt") and i.get("name")}
        need = []
        for r in rows:
            if r["name"]:
                continue
            if r["name_en"] in cache:
                r["name"], r["mt"] = cache[r["name_en"]], True
            else:
                need.append(r["name_en"])
        info = ""
        if need:
            try:
                done, info = self.translate(list(dict.fromkeys(need)))
            except Exception as e:  # noqa: BLE001
                done, info = {}, repr(e)
            for r in rows:
                if not r["name"] and done.get(r["name_en"]):
                    r["name"], r["mt"] = done[r["name_en"]], True
        left = sum(1 for r in rows if not r["name"])
        for r in rows:
            r["name"] = r["name"] or r["name_en"]      # 訳せなければ原文のまま(画面に「原文のまま」と表示)
            r["untranslated"] = r["name"] == r["name_en"] and not r.get("mt")
        with self.lock:
            self.data["calendar"] = {"source": ffcal.SOURCE, "fetched": time.time(), "items": rows}
        self._status(CAL_STATUS, True, f"High・Medium {len(rows)}件 / 日本語化できず {left}件 {info}".strip())

    def _attach_actuals(self):
        """カレンダーの発表済み項目に、公式統計から結果(実績値)を反映。発表直後で公式統計が未更新の指標は、その場で再取得する"""
        cal = self.data.get("calendar")
        if not cal or not cal.get("items"):
            return
        dec = {i["id"]: i for i in cat.INDICATORS}

        def inds():
            return {k: {"series": v.get("series"), "decimals": dec[k]["decimals"] if k in dec else 1, "src": v.get("src", "")}
                    for k, v in self.data["ind"].items()}
        try:
            now = datetime.now(JST)
            pending = ffcal.attach_actuals(cal["items"], inds(), now)
            for iid in sorted(pending):
                # 公式側が未更新の間は毎回(5分ごと)叩かず、最短15分間隔で再取得する
                if iid in dec and time.time() - self.data["ind"].get(iid, {}).get("fetched", 0) > 900:
                    self.job_indicator(dec[iid], force=True)
            if pending:
                ffcal.attach_actuals(cal["items"], inds(), now)
            n = sum(1 for i in cal["items"] if i.get("actual"))
            self._status("経済指標の結果(公式統計から反映)", True, f"{n}件反映 / 発表直後で未公表 {len(pending)}指標")
        except Exception as e:  # noqa: BLE001
            self._status("経済指標の結果(公式統計から反映)", False, repr(e))

    def _attach_japanese(self, items):
        """見出しに日本語訳(title_ja)を付ける。日本語の見出しはそのまま、翻訳済みは前回分を再利用し、
        新着のみ翻訳する。mt=True は機械翻訳(原文は title に残す)。"""
        with self.lock:
            old = {(n.get("link") or n["title"]): n for n in self.data.get("news", []) if n.get("title")}
        need = []
        for it in items:
            if tr.is_japanese(it["title"]):
                it["title_ja"] = it["title"]
                continue
            o = old.get(it["link"] or it["title"])
            if o and o.get("title") == it["title"] and o.get("title_ja"):
                it["title_ja"], it["mt"] = o["title_ja"], o.get("mt", True)
            else:
                need.append(it)
        if not need:
            self._status("ニュース翻訳", True, "新規の翻訳なし")
            return
        try:
            done, info = self.translate([it["title"] for it in need])
        except Exception as e:  # noqa: BLE001
            self._status("ニュース翻訳", False, repr(e))
            return
        for it in need:
            ja = done.get(it["title"])
            if ja:
                it["title_ja"], it["mt"] = ja, True
        self._status("ニュース翻訳", bool(done), f"{info} / 未翻訳 {sum(1 for it in need if not it.get('title_ja'))}件")

    # ------------------------------------------------------------ 全体
    def refresh(self, force=False, progress=None):
        jobs = [("fx", lambda: self.job_fx(force)), ("news", self.job_news), ("calendar", self.job_calendar)]
        jobs += [(f"stock:{i[0]}", lambda i=i: self.job_stock(i)) for i in cat.INDICES]
        jobs += [(f"bond:{b[0]}", lambda b=b: (self.job_bond(b, force), self.job_bond_live(b))) for b in cat.BONDS]
        jobs += [("curves", lambda: self.job_curves(force)), ("cot", lambda: self.job_cot(force))]
        jobs += [(f"market:{m[0]}", lambda m=m: self.job_market(m)) for m in cat.MARKETS]
        jobs += [(f"commodity:{c[0]}", lambda c=c: self.job_commodity(c)) for c in cat.COMMODITIES]
        jobs += [(f"ind:{i['id']}", lambda i=i: self.job_indicator(i, force)) for i in cat.INDICATORS]
        done = 0
        with ThreadPoolExecutor(max_workers=8) as ex:
            futs = {ex.submit(fn): n for n, fn in jobs}
            for f in as_completed(futs):
                try:
                    f.result()
                except Exception as e:  # noqa: BLE001
                    self._status(futs[f], False, repr(e))
                done += 1
                if progress:
                    progress(done, len(jobs))
        self._attach_actuals()
        self.data["updated"] = datetime.now(JST).strftime("%Y-%m-%d %H:%M")
        self.save()
