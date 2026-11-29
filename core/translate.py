"""ニュース見出しの日本語化。

優先順位:
  1) 環境変数 ANTHROPIC_API_KEY があれば Claude API(金融用語の訳語を指定でき、品質が高い)
  2) 無ければ(または失敗した分は)Google 翻訳の無料エンドポイント(非公式。鍵不要だが仕様変更・制限があり得る)
翻訳に失敗した見出しは原文のまま表示する(サイト側で「原文のまま」と表示)。
訳は data.json に保存され、次回以降は再利用するので、API呼び出しは新着見出しの分だけ。
"""
from __future__ import annotations

import json
import os
import re
import ssl
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

MAX_PER_RUN = 120          # 1回の実行で翻訳する新着見出しの上限(超えた分は次回以降)
BUDGET_SEC = 240           # 翻訳全体の時間上限
CLAUDE_MODEL = os.environ.get("TRANSLATE_MODEL", "claude-haiku-5-5")
UA = "Mozilla/5.0 (FXDash)"

_CJK = re.compile(r"[぀-ヿ㐀-鿿]")
_LETTER = re.compile(r"[^\W\d_]", re.UNICODE)

SYSTEM = (
    "あなたは金融ニュースの翻訳者です。与えられた中央銀行・金融市場ニュースの見出し(JSON配列)を、"
    "自然で簡潔な日本語に翻訳してください。\n"
    "規則: 数値・日付・固有名詞は変えない。情報を足さない・省かない。"
    "FRB(米連邦準備制度理事会)、FOMC(米連邦公開市場委員会)、イングランド銀行、欧州中央銀行(ECB)、"
    "ドイツ連銀、豪準備銀行(RBA)、中国人民銀行、国際決済銀行(BIS)など、日本で一般的な訳語・略称を使う。"
    "Federal Funds Rate は『FF金利』、Bank Rate は『政策金利(Bank Rate)』のように通例に従う。\n"
    "出力は入力と同じ要素数のJSON配列のみ(説明文・コードブロック不要)。"
)


def is_japanese(text: str) -> bool:
    """文字のうち日本語(かな・漢字)が3割以上なら日本語とみなす"""
    letters = _LETTER.findall(text or "")
    if not letters:
        return True  # 記号だけ等は翻訳不要
    return len(_CJK.findall(text)) / len(letters) >= 0.3


# ------------------------------------------------------------ Claude API
def parse_claude_response(js: dict, n: int):
    """Messages API の応答から翻訳リストを取り出す。要素数が合わなければ None"""
    text = "".join(b.get("text", "") for b in js.get("content", []) if b.get("type") == "text")
    i, j = text.find("["), text.rfind("]")
    if i < 0 or j < i:
        return None
    try:
        arr = json.loads(text[i:j + 1])
    except ValueError:
        return None
    if not (isinstance(arr, list) and len(arr) == n and all(isinstance(x, str) for x in arr)):
        return None
    return [x.strip() for x in arr]


def _claude_batch(titles, key, post=None):
    body = json.dumps({
        "model": CLAUDE_MODEL, "max_tokens": 4096, "system": SYSTEM,
        "messages": [{"role": "user", "content": json.dumps(titles, ensure_ascii=False)}],
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages", data=body, method="POST",
        headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    if post:
        js = post(req)
    else:
        with urllib.request.urlopen(req, timeout=60, context=ssl.create_default_context()) as r:
            js = json.loads(r.read().decode("utf-8"))
    return parse_claude_response(js, len(titles))


# ------------------------------------------------------------ Google 無料エンドポイント(非公式)
def parse_gtx_response(js) -> str:
    segs = js[0] if js and isinstance(js, list) and js[0] else []
    return "".join(s[0] for s in segs if s and s[0]).strip()


def _gtx_one(title, get=None):
    url = ("https://translate.googleapis.com/translate_a/single?client=gtx&sl=auto&tl=ja&dt=t&q="
           + urllib.parse.quote(title))
    if get:
        js = get(url)
    else:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=15, context=ssl.create_default_context()) as r:
            js = json.loads(r.read().decode("utf-8"))
    return parse_gtx_response(js)


# ------------------------------------------------------------ 公開関数
def translate_titles(titles, env=None, claude_post=None, gtx_get=None):
    """titles(英語等) -> ({原文: 日本語訳}, 状況メッセージ)。失敗した見出しは結果に含めない。"""
    env = os.environ if env is None else env
    titles = list(dict.fromkeys(t for t in titles if t and not is_japanese(t)))[:MAX_PER_RUN]
    out, notes = {}, []
    if not titles:
        return out, "翻訳対象なし"
    t0 = time.time()

    key = env.get("ANTHROPIC_API_KEY", "").strip()
    if key:
        ok = 0
        for i in range(0, len(titles), 40):
            if time.time() - t0 > BUDGET_SEC:
                break
            chunk = titles[i:i + 40]
            try:
                res = _claude_batch(chunk, key, claude_post)
            except Exception as e:  # noqa: BLE001
                notes.append(f"Claude失敗:{type(e).__name__}")
                break
            if res:
                for a, b in zip(chunk, res):
                    if b:
                        out[a] = b
                        ok += 1
        notes.append(f"Claude {ok}件")

    rest = [t for t in titles if t not in out]
    if rest:
        fails = [0]

        def one(t):
            if fails[0] >= 5 or time.time() - t0 > BUDGET_SEC:  # 連続して落ちるなら打ち切り
                return t, None
            try:
                ja = _gtx_one(t, gtx_get)
                time.sleep(0.2)
                return t, ja or None
            except Exception:  # noqa: BLE001
                fails[0] += 1
                return t, None

        with ThreadPoolExecutor(max_workers=3) as ex:
            ok = 0
            for t, ja in ex.map(one, rest):
                if ja and ja != t:
                    out[t] = ja
                    ok += 1
        notes.append(f"Google翻訳 {ok}/{len(rest)}件")
    return out, f"{len(out)}/{len(titles)}件翻訳(" + "、".join(notes) + ")"
