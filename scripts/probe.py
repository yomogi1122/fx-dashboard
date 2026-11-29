"""取得元の調査用(手動実行)。"""
import sys, time, json, urllib.request, urllib.parse, ssl
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"}
def get(u, n=600, t=40, h=None):
    t0 = time.time()
    try:
        r = urllib.request.urlopen(urllib.request.Request(u, headers=h or UA), timeout=t)
        b = r.read()
        print(f"\n### OK {r.status} {time.time()-t0:.1f}s {len(b)}B {u}")
        print(b[:n].decode("utf-8", "replace"))
        return b
    except Exception as e:
        print(f"\n### NG {time.time()-t0:.1f}s {u} -> {e!r}")
def js(u):
    b = get(u, 0)
    return json.loads(b) if b else None
for u in sys.argv[1:]:
    if u.startswith("PROV:"):
        j = js("https://api.db.nomics.world/v22/providers?limit=500")
        if j: print(" ".join(d["code"] for d in j["providers"]["docs"]))
    elif u.startswith("SRCH:"):
        j = js("https://api.db.nomics.world/v22/search?limit=12&q=" + urllib.parse.quote(u[5:].replace("+", " ")))
        if j:
            for d in j["results"]["docs"]:
                print(f'{d.get("provider_code")}/{d.get("code")} | {d.get("name","")[:90]} | n={d.get("nb_matching_series")}')
    elif u.startswith("DSL:"):
        prov, _, kw = u[4:].partition("|")
        prov, _, off = prov.partition("@")
        j = js(f"https://api.db.nomics.world/v22/datasets/{prov}?limit=500&offset={off or 0}")
        if j:
            for d in j["datasets"]["docs"]:
                if not kw or all(k.lower() in (d["code"] + " " + d.get("name", "")).lower() for k in kw.split("+")):
                    print(f'{prov}/{d["code"]} | {d.get("name","")[:100]} | {d.get("nb_series")}')
    elif u.startswith("DBS:"):
        path, _, q = u[4:].partition("|")
        j = js(f"https://api.db.nomics.world/v22/series/{path}?limit=50&q=" + urllib.parse.quote(q.replace("+", " ")))
        if j:
            for d in j["series"]["docs"]:
                print(f'{d.get("provider_code")}/{d.get("dataset_code")}/{d.get("series_code")} | {d.get("series_name","")[:110]}')
    elif u.startswith("TAIL:"):
        b = get(u[5:], 0)
        if b: print(b[-500:].decode("utf-8","replace"))
    elif u.startswith("GREP:"):
        _, pat, url = u.split(":", 2)
        b = get(url, 0)
        if b:
            for line in b.decode("utf-8","replace").splitlines():
                if pat.lower() in line.lower(): print(line[:300])
    else:
        get(u)
