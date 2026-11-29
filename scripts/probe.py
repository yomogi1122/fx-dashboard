"""取得元の調査用(手動実行)。"""
import sys, time, json, urllib.request, ssl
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
for u in sys.argv[1:]:
    if u.startswith("TAIL:"):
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
