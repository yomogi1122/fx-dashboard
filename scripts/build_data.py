"""GitHub Actions から約5分ごとに実行。各国の一次情報を取得し site/data/data.json を作る。

python scripts/build_data.py [--seed 前回のdata.jsonのURLかパス] [--out site/data/data.json]
前回分を種(キャッシュ)として読み込むので、ある取得元が一時的に落ちても前回値で表示が続きます。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import catalog as cat  # noqa: E402
from core.engine import Engine  # noqa: E402

JST = timezone(timedelta(hours=9))


def rnd(series, sig=6):
    out = []
    for d, v in series:
        out.append([d, float(f"{v:.{sig}g}")])
    return out


def load_seed(seed: str):
    if not seed:
        return None
    try:
        if seed.startswith("http"):
            last = None
            for i in range(3):   # CDNキャッシュ回避+再試行。404(初回)だけは「シードなし」として続行
                try:
                    req = urllib.request.Request(f"{seed}?t={int(time.time())}", headers={"User-Agent": "FXDash"})
                    with urllib.request.urlopen(req, timeout=30) as r:
                        return json.loads(r.read().decode("utf-8"))
                except urllib.error.HTTPError as e:
                    if e.code == 404:
                        print("seed not found (first run?)", file=sys.stderr)
                        return None
                    last = e
                except Exception as e:  # noqa: BLE001
                    last = e
                time.sleep(2 * (i + 1))
            raise last
        with open(seed, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception as e:  # noqa: BLE001
        print(f"seed not loaded: {e!r}", file=sys.stderr)
        return None


def seed_to_engine(js: dict) -> dict:
    """公開済み data.json を Engine のキャッシュ形式に戻す"""
    raw = js.get("_engine") or {}
    eng = {"fx": {}, "stocks": {}, "ind": {}, "bonds": {}, "bond_live": {}, "curves": js.get("curves", {}), "cot": js.get("cot", {}), "markets": js.get("markets", {}), "commodities": js.get("commodities", {}), "news": js.get("news", []), "calendar": js.get("calendar"),
           "status": {}, "fx_hist_time": raw.get("fx_hist_time", 0)}
    for k, v in js.get("fx", {}).items():
        eng["fx"][k] = {"series": v.get("series", []), "src": v.get("src", ""), "live": v.get("live"),
                        "live_prev": v.get("live_prev"), "live_time": v.get("live_time"), "levels": v.get("levels"),
                        "intra": v.get("intra") or []}
    for k, v in js.get("stocks", {}).items():
        eng["stocks"][k] = {"series": v.get("series", []), "src": v.get("src", ""),
                            "country": v.get("country"), "name": v.get("name"), "intra": v.get("intra") or []}
    for k, v in js.get("indicators", {}).items():
        eng["ind"][k] = {"series": v.get("series", []), "src": v.get("src", ""), "src_id": v.get("src_id"),
                         "fetched": v.get("fetched", 0), "fallback_used": v.get("fallback_used", False),
                         "sig": v.get("sig")}
    for k, v in js.get("bonds", {}).items():
        if v.get("live"):
            eng["bond_live"][k] = v["live"]
        eng["bonds"][k] = {"series": v.get("series", []), "src": v.get("src", ""), "src_id": v.get("src_id"),
                           "country": v.get("country", k), "name": v.get("name", ""), "fetched": v.get("fetched", 0),
                           "fallback_used": v.get("fallback_used", False), "sig": v.get("sig")}
    return eng


def build(engine: Engine) -> dict:
    d = engine.data
    now = datetime.now(JST)
    out = {
        "generated": now.isoformat(timespec="seconds"),
        "countries": cat.COUNTRIES,
        "fx_pairs": [f"{b}/{q}" for b, q in cat.FX_PAIRS],
        "fx_country": cat.FX_COUNTRY,
        "fx": {}, "stocks": {}, "indicators": {}, "bonds": {}, "curves": d.get("curves", {}), "cot": d.get("cot", {}), "markets": {}, "meetings": cat.MEETINGS, "news": d["news"][:300], "calendar": d.get("calendar"),
        "status": d["status"],
        "_engine": {"fx_hist_time": d.get("fx_hist_time", 0)},
    }
    for k, v in d["fx"].items():
        out["fx"][k] = {"series": rnd(v.get("series", [])), "src": v.get("src", ""),
                        "intra": rnd(v.get("intra") or []),
                        "live": v.get("live"), "live_prev": v.get("live_prev"), "live_time": v.get("live_time"),
                        "levels": {k: (round(x, 6) if isinstance(x, float) else x) for k, x in (v.get("levels") or {}).items()} or None}
    for sid, cc, name, ysym, _ in cat.INDICES:
        v = d["stocks"].get(sid)
        meta = {"country": cc, "name": name, "symbol": ysym}
        if v:
            meta.update(series=rnd(v.get("series", [])), src=v.get("src", ""), intra=rnd(v.get("intra") or [], 7))
        out["stocks"][sid] = meta
    for ind in cat.INDICATORS:
        v = d["ind"].get(ind["id"])
        meta = {k: ind[k] for k in ("country", "name", "unit", "freq", "important", "decimals")}
        meta["sources_planned"] = [s["type"] for s in ind["sources"]]
        if v:
            meta.update(series=rnd(v.get("series", [])), src=v.get("src", ""), src_id=v.get("src_id"),
                        fetched=v.get("fetched", 0), fallback_used=v.get("fallback_used", False), sig=v.get("sig"))
        out["indicators"][ind["id"]] = meta
    for mid, m in d.get("markets", {}).items():
        out["markets"][mid] = {**m, "series": rnd(m.get("series", []), 6)}
    out["commodity_ids"] = [c[0] for c in cat.COMMODITIES]
    out["commodities"] = {}
    for cid, *_ in cat.COMMODITIES:
        m = d.get("commodities", {}).get(cid)
        if m:
            out["commodities"][cid] = {**m, "series": rnd(m.get("series", []), 7), "intra": rnd(m.get("intra") or [], 7)}
    for cc, name, _ in cat.BONDS:
        v = d["bonds"].get(cc)
        meta = {"country": cc, "name": name}
        if v:
            meta.update(series=rnd(v.get("series", []), 5), src=v.get("src", ""), src_id=v.get("src_id"),
                        fetched=v.get("fetched", 0), fallback_used=v.get("fallback_used", False), sig=v.get("sig"))
        if d.get("bond_live", {}).get(cc):
            meta["live"] = d["bond_live"][cc]
        out["bonds"][cc] = meta
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", default="")
    ap.add_argument("--out", default=os.path.join(ROOT, "site", "data", "data.json"))
    a = ap.parse_args()
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    tmp = os.path.join(os.path.dirname(a.out), "_engine_cache.json")
    seed = load_seed(a.seed)
    if seed:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(seed_to_engine(seed), fh)
    eng = Engine(path=tmp)
    t0 = time.time()
    eng.refresh(progress=lambda x, n: print(f"{x}/{n}", end="\r", file=sys.stderr))
    print(f"\nfetched in {time.time() - t0:.0f}s", file=sys.stderr)
    out = build(eng)
    n = sum(1 for v in out["indicators"].values() if v.get("series")) + sum(1 for v in out["fx"].values() if v.get("series"))
    if n < 20:   # ほぼ空のデータで公開済みデータを上書きしない(失敗扱いにして前回のサイトを維持)
        sys.exit(f"too little data ({n} series): not publishing")
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    os.remove(tmp)
    ok = sum(1 for s in out["status"].values() if s["ok"])
    print(f"status: {ok}/{len(out['status'])} OK, size {os.path.getsize(a.out) / 1e6:.2f} MB")
    for n, s in sorted(out["status"].items()):
        if not s["ok"]:
            print(f"  NG {n}: {s['msg'][:200]}")
    print("---- 指標一覧(最新日付 / 取得元)")
    for k, v in out["indicators"].items():
        ser = v.get("series") or []
        print(f"  {k:11s} {ser[-1][0] if ser else '----------'} {ser[-1][1] if ser else '':>10} {v.get('src', 'なし')} {v.get('src_id', '')}")
    for k, v in out["bonds"].items():
        ser = v.get("series") or []
        print(f"  国債{k:7s} {ser[-1][0] if ser else '----------'} {ser[-1][1] if ser else '':>8} {v.get('src', 'なし')}")
    for k, v in out["stocks"].items():
        ser = v.get("series") or []
        print(f"  {k:11s} {ser[-1][0] if ser else '----------'} {v.get('src', 'なし')}")
    for k, v in out["fx"].items():
        ser = v.get("series") or []
        print(f"  {k:11s} {ser[-1][0] if ser else '----------'} live={v.get('live')}")
    print(f"  news {len(out['news'])}件")


if __name__ == "__main__":
    main()
