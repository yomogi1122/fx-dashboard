/* トレーダー向け追加機能(市場時間・指標カウントダウン・金利差・イールドカーブ・中銀会合・市場環境・COT・ウォッチリスト・通知・PNG保存)
   app.js より先に読み込む。S / fmt / chg などは app.js 側の定義を呼び出し時に参照する。 */
"use strict";

const store = {
  get(k, d) { try { const v = localStorage.getItem("fxdash:" + k) ?? localStorage.getItem(k); const j = v ? JSON.parse(v) : d; return Array.isArray(d) && !Array.isArray(j) ? d : j; } catch { return d; } },
  set(k, v) { try { localStorage.setItem("fxdash:" + k, JSON.stringify(v)); } catch { /* 保存できない環境では無視 */ } },
};

/* ------------------------------------------------------------ 市場時間(日本時間) */
const SESSIONS = [
  { n: "シドニー", tz: "Australia/Sydney", o: 7, c: 16, col: "#c98a00" },
  { n: "東京", tz: "Asia/Tokyo", o: 9, c: 18, col: "#e5484d" },
  { n: "ロンドン", tz: "Europe/London", o: 8, c: 17, col: "#2f9e44" },
  { n: "ニューヨーク", tz: "America/New_York", o: 8, c: 17, col: "#257de0" },
];

function tzParts(tz, d) {
  const f = new Intl.DateTimeFormat("en-US", { timeZone: tz, hourCycle: "h23", weekday: "short", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" });
  return Object.fromEntries(f.formatToParts(d).map((x) => [x.type, x.value]));
}
function tzOffsetMin(tz, d = new Date()) {
  const p = tzParts(tz, d);
  const asUTC = Date.UTC(+p.year, +p.month - 1, +p.day, +p.hour, +p.minute, +p.second);
  return Math.round((asUTC - Math.floor(d.getTime() / 1000) * 1000) / 60000);   // サマータイムも反映される
}
// その市場の取引時間を、日本時間の0〜1440分の区間(最大2つ)で返す
function sessionSegs(s, d = new Date()) {
  const start = (((s.o * 60 - tzOffsetMin(s.tz, d) + 540) % 1440) + 1440) % 1440, dur = (s.c - s.o) * 60;
  return start + dur <= 1440 ? [[start, start + dur]] : [[start, 1440], [0, start + dur - 1440]];
}
function sessionOpen(s, d = new Date()) {
  const p = tzParts(s.tz, d), m = +p.hour * 60 + +p.minute;
  return !["Sat", "Sun"].includes(p.weekday) && m >= s.o * 60 && m < s.c * 60;
}
const hhmm = (m) => `${String(Math.floor(((m % 1440) + 1440) % 1440 / 60)).padStart(2, "0")}:${String(((m % 60) + 60) % 60).padStart(2, "0")}`;
function overlapText(a, b, d) {
  const sa = sessionSegs(a, d), sb = sessionSegs(b, d), on = (segs, m) => segs.some(([x, y]) => m >= x && m < y);
  const mins = []; for (let m = 0; m < 1440; m += 10) if (on(sa, m) && on(sb, m)) mins.push(m);
  if (!mins.length) return "なし";
  let st = mins[0], prev = mins[0]; const out = [];
  for (const m of mins.slice(1).concat([null])) {
    if (m === null || m - prev > 10) { out.push(`${hhmm(st)}〜${hhmm(prev + 10)}`); st = m; }
    prev = m;
  }
  if (out.length > 1 && out[0].startsWith("00:00") && out[out.length - 1].endsWith("24:00")) {   // 日付をまたぐ重なりは1つにまとめる
    const first = out.shift(), last = out.pop();
    out.push(`${last.split("〜")[0]}〜翌${first.split("〜")[1]}`);
  }
  return out.join("、");
}

function marketClockHtml() {
  const now = new Date(), j = new Date(now.getTime() + 9 * 3600e3), jm = j.getUTCHours() * 60 + j.getUTCMinutes();
  const open = SESSIONS.filter((s) => sessionOpen(s, now)).map((s) => s.n);
  const rows = SESSIONS.map((s) => {
    const segs = sessionSegs(s, now).map(([x, y]) => `<i style="left:${(x / 14.4).toFixed(2)}%;width:${((y - x) / 14.4).toFixed(2)}%;background:${s.col}"></i>`).join("");
    const o = sessionOpen(s, now);
    return `<div class="mk-row"><span class="mk-n ${o ? "on" : ""}">${s.n}${o ? " ●" : ""}</span><div class="mk-track">${segs}<b class="mk-now" style="left:${(jm / 14.4).toFixed(2)}%"></b></div></div>`;
  }).join("");
  const axis = [0, 3, 6, 9, 12, 15, 18, 21].map((h) => `<span style="left:${(h / 24 * 100).toFixed(2)}%">${h}</span>`).join("");
  const byName = Object.fromEntries(SESSIONS.map((s) => [s.n, s]));
  return `<div class="mk"><div class="mk-head"><b>主要市場の時間帯(日本時間)</b> <span class="muted">現在 ${hhmm(jm)} ・ 開いている市場: <b>${open.length ? open.join("・") : "なし(週末など)"}</b></span></div>
    ${rows}<div class="mk-axis">${axis}</div>
    <p class="src">東京×ロンドンの重なり ${overlapText(byName["東京"], byName["ロンドン"], now)} ／ ロンドン×NYの重なり ${overlapText(byName["ロンドン"], byName["ニューヨーク"], now)}(値動きが出やすい時間帯。サマータイムは自動反映。各市場の時間は目安: 東京9-18時・ロンドン8-17時・NY8-17時・シドニー7-16時 現地時間)</p></div>`;
}

/* ------------------------------------------------------------ 指標カウントダウン */
function nextEvents(n = 3, minStars = 3) {
  const cal = S.data && S.data.calendar;
  if (!cal || !cal.items) return [];
  const now = Date.now();
  return cal.items.filter((i) => i.stars >= minStars && /^\d{1,2}:\d{2}$/.test(i.time || ""))
    .map((i) => ({ ...i, t: Date.parse(`${i.date}T${i.time.padStart(5, "0")}:00+09:00`) }))
    .filter((i) => i.t > now).sort((a, b) => a.t - b.t).slice(0, n);
}
function fmtRemain(ms) {
  const s = Math.max(0, Math.floor(ms / 1000)), d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60);
  return d ? `${d}日${h}時間${m}分` : h ? `${h}時間${m}分` : `${m}分${String(s % 60).padStart(2, "0")}秒`;
}
function countdownHtml() {
  const ev = nextEvents(3);
  if (!ev.length) return '<div class="cdn"><b>次の重要指標</b> <span class="muted">今週の残りに重要度「高」の指標はありません(または取得できていません)</span></div>';
  return `<div class="cdn"><b>次の重要指標(重要度「高」)</b>${ev.map((e, i) => `<div class="cdn-row ${i ? "" : "first"}"><span class="cdn-t" data-t="${e.t}">あと ${fmtRemain(e.t - Date.now())}</span><span>${esc(e.date.slice(5).replace("-", "/"))} ${esc(e.time)}</span><span>${esc(e.country_name || "")}</span><span>${esc(e.name)}</span><span class="muted">予想 ${esc(e.forecast || "-")} / 前回 ${esc(e.prev || "-")}</span></div>`).join("")}</div>`;
}
function stripHtml() { return `<div class="card strip" id="strip">${countdownHtml()}${marketClockHtml()}</div>`; }
// 1秒ごとに呼ぶ(カウントダウンの文字だけ更新。30秒ごとに帯全体を描き直す)
let _stripAt = 0;
function tickStrip() {
  const el = document.getElementById("strip");
  if (!el || !S.data) return;
  if (Date.now() - _stripAt > 30000) { _stripAt = Date.now(); el.innerHTML = countdownHtml() + marketClockHtml(); return; }
  el.querySelectorAll(".cdn-t").forEach((n) => { n.textContent = "あと " + fmtRemain(+n.dataset.t - Date.now()); });
}

/* ------------------------------------------------------------ ウォッチリスト・通知 */
const wl = { get: () => store.get("wl", []), has: (p) => wl.get().includes(p), toggle(p) { const l = wl.get(); store.set("wl", l.includes(p) ? l.filter((x) => x !== p) : [...l, p]); } };
const alertsGet = () => store.get("alerts", []);

function watchlistHtml() {
  const rows = fxRows().filter((r) => wl.has(r.p));
  if (!rows.length) return "";
  return `<div class="card"><h2>ウォッチリスト <small>為替タブの★で追加・解除</small></h2><div class="grid">${rows.map((r) => `<div class="tile" data-go="fx" data-k="${r.p}"><div class="name"><span>${pairHtml(r.p)}</span><span>★</span></div><div class="val">${fmt(r.last, r.dec)}</div><div class="chg">${chg(r.d, r.dec)} ${r.pct != null ? `<span class="${dir(r.pct)}">(${fmt(r.pct, 2, true)}%)</span>` : ""}</div>${sparkline(r.e.series)}</div>`).join("")}</div></div>`;
}

function alertsCardHtml() {
  const al = alertsGet(), pairs = S.data.fx_pairs;
  const perm = typeof Notification === "undefined" ? "このブラウザは通知に対応していません" : Notification.permission === "granted" ? "通知: 許可済み" : Notification.permission === "denied" ? "通知: ブロック中(ブラウザの設定で許可してください)" : "通知: 未許可(追加時に許可を求めます)";
  return `<div class="card" id="alert-card"><h2>レート通知 <small>このページを開いている間、約5分ごとの更新で判定します</small></h2>
    <div class="toolbar"><select id="al-p" aria-label="通貨ペア">${pairs.map((p) => `<option value="${p}">${esc(pairName(p))}</option>`).join("")}</select>
      <input id="al-v" aria-label="通知する水準" type="number" step="any" placeholder="水準(例 150.00)">
      <select id="al-d" aria-label="条件"><option value="above">以上になったら</option><option value="below">以下になったら</option></select>
      <button type="button" id="al-add">追加</button><span class="muted">${perm}</span></div>
    ${al.length ? `<ul class="al-list">${al.map((a, i) => `<li>${esc(pairName(a.p))} が ${fmt(a.v, fxDec(a.p))} ${a.d === "above" ? "以上" : "以下"} <button type="button" data-del="${i}">削除</button></li>`).join("")}</ul>` : '<p class="muted">設定中の通知はありません。メールやLINEへの通知には、別途サーバー側の仕組みと連携情報が必要です。</p>'}</div>`;
}
function bindAlerts() {
  const c = document.getElementById("alert-card"); if (!c) return;
  c.querySelector("#al-add").addEventListener("click", async () => {
    const v = parseFloat(c.querySelector("#al-v").value); if (!isFinite(v)) return;
    store.set("alerts", [...alertsGet(), { p: c.querySelector("#al-p").value, v, d: c.querySelector("#al-d").value }]);
    renderFx();
    if (typeof Notification !== "undefined" && Notification.permission === "default") { try { await Notification.requestPermission(); renderFx(); } catch { /* 無視 */ } }
  });
  c.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", () => { store.set("alerts", alertsGet().filter((_, i) => i !== +b.dataset.del)); renderFx(); }));
}
function notify(title, body) {
  try { if (typeof Notification !== "undefined" && Notification.permission === "granted") new Notification(title, { body }); } catch { /* 無視 */ }
  const t = document.getElementById("toast"); if (t) { t.textContent = `${title} ${body}`; t.hidden = false; clearTimeout(notify._t); notify._t = setTimeout(() => { t.hidden = true; }, 12000); }
}
// データ更新のたびに呼ぶ: レート通知の判定(達成したら1回通知して削除)
function checkAlerts() {
  if (!S.data) return;
  const rows = Object.fromEntries(fxRows(true).map((r) => [r.p, r])), keep = [];
  for (const a of alertsGet()) {
    const v = rows[a.p] && rows[a.p].last;
    const hit = v != null && (a.d === "above" ? v >= a.v : v <= a.v);
    if (hit) notify("レート通知", `${pairName(a.p)} が ${fmt(v, fxDec(a.p))}(設定 ${fmt(a.v, fxDec(a.p))} ${a.d === "above" ? "以上" : "以下"})`); else keep.push(a);
  }
  if (keep.length !== alertsGet().length) store.set("alerts", keep);
}
// 重要指標の15分前に通知(ページを開いている間)
const _fired = new Set();
function checkEventAlerts() {
  for (const e of nextEvents(5)) {
    const left = e.t - Date.now(), k = e.date + e.time + e.name_en;
    if (left <= 15 * 60e3 && !_fired.has(k)) { _fired.add(k); notify("まもなく重要指標", `${e.time} ${e.country_name} ${e.name}(あと約${Math.ceil(left / 60000)}分)`); }
  }
}

/* ------------------------------------------------------------ PNG保存・印刷 */
function savePng(id, name) {
  const svg = document.querySelector(`#${id} svg`); if (!svg) return;
  const cs = getComputedStyle(document.documentElement), v = (n) => cs.getPropertyValue(n).trim();
  const c = svg.cloneNode(true);
  const css = `.axis{fill:${v("--text-2")};font-size:11px}.gridl{stroke:${v("--grid")}}.zero{stroke:${v("--text-2")};stroke-dasharray:3 3}text{font-family:sans-serif}`;
  c.insertAdjacentHTML("afterbegin", `<style>${css}</style>`);
  let xml = new XMLSerializer().serializeToString(c);
  for (const n of ["--accent", "--surface", "--text-2", "--star", "--up", "--down"]) xml = xml.split(`var(${n})`).join(v(n));
  const W = svg.viewBox.baseVal.width || 800, H = svg.viewBox.baseVal.height || 300, img = new Image();
  img.onload = () => {
    const cv = document.createElement("canvas"); cv.width = W * 2; cv.height = (H + 40) * 2;
    const x = cv.getContext("2d"); x.scale(2, 2); x.fillStyle = v("--surface") || "#fff"; x.fillRect(0, 0, W, H + 40);
    x.fillStyle = v("--text") || "#000"; x.font = "bold 14px sans-serif"; x.fillText(name, 10, 22); x.drawImage(img, 0, 36, W, H);
    cv.toBlob((b) => { const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = name.replace(/[\\/:*?"<>|\s]+/g, "_") + ".png"; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000); });
  };
  img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(xml);
}
const pngBtn = (id, name) => `<button type="button" class="png" data-png="${id}" data-name="${esc(name)}" title="このチャートを画像(PNG)で保存">PNG保存</button>`;
function bindPng(root = document) {
  root.querySelectorAll("button.png").forEach((b) => { if (b.dataset.b) return; b.dataset.b = 1; b.addEventListener("click", () => savePng(b.dataset.png, b.dataset.name)); });
}

/* ------------------------------------------------------------ 金利差 */
const DIFFS = [
  { c: "US", pair: "USD/JPY", n: "米日" }, { c: "GB", pair: "GBP/JPY", n: "英日" },
  { c: "DE", pair: "EUR/JPY", n: "独日" }, { c: "AU", pair: "AUD/JPY", n: "豪日" },
];
function diffSeries(cc) {
  const a = ((S.data.bonds || {})[cc] || {}).series || [], j = ((S.data.bonds || {}).JP || {}).series || [];
  if (!isDailySeries(a) || !isDailySeries(j)) return [];
  const m = new Map(j.map((p) => [p[0], p[1]])), out = []; let lastJ = null;
  const cut = cutYears(a, 1);
  for (const [d, v] of cut) { if (m.has(d)) lastJ = m.get(d); if (lastJ !== null) out.push([d, v - lastJ]); }
  return out;
}
function diffNow(cc) {
  const a = (S.data.bonds || {})[cc], j = (S.data.bonds || {}).JP; if (!a || !j) return null;
  const x = bondNow(a), y = bondNow(j); return x && y ? x.value - y.value : null;
}

function drawDual(el, A, B, opt) {   // A: 左軸(為替)・B: 右軸(金利差)
  el.innerHTML = ""; if (A.length < 2 || B.length < 2) { el.innerHTML = '<div class="empty">データがありません</div>'; return; }
  const W = el.clientWidth || 600, H = el.clientHeight || 300, L = 56, R = 52, T = 14, Bt = 26;
  const t0 = Math.max(Date.parse(A[0][0]), Date.parse(B[0][0])), t1 = Math.min(Date.parse(A[A.length - 1][0]), Date.parse(B[B.length - 1][0]));
  const fa = A.filter((p) => Date.parse(p[0]) >= t0 && Date.parse(p[0]) <= t1), fb = B.filter((p) => Date.parse(p[0]) >= t0 && Date.parse(p[0]) <= t1);
  if (fa.length < 2 || fb.length < 2) { el.innerHTML = '<div class="empty">期間が重なるデータがありません</div>'; return; }
  const rng = (arr) => { let lo = Math.min(...arr.map((p) => p[1])), hi = Math.max(...arr.map((p) => p[1])); const pad = (hi - lo) * 0.08 || 1; return [lo - pad, hi + pad]; };
  const [al, ah] = rng(fa), [bl, bh] = rng(fb), X = (d) => L + ((Date.parse(d) - t0) / (t1 - t0 || 1)) * (W - L - R);
  const YA = (v) => T + (1 - (v - al) / (ah - al)) * (H - T - Bt), YB = (v) => T + (1 - (v - bl) / (bh - bl)) * (H - T - Bt);
  const line = (arr, Y, col, w) => `<polyline points="${arr.map((p) => `${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`).join(" ")}" fill="none" stroke="${col}" stroke-width="${w}" stroke-linejoin="round"/>`;
  let s = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(opt.title)}">`;
  for (const t of niceTicks(al, ah)) if (t >= al && t <= ah) s += `<line class="gridl" x1="${L}" x2="${W - R}" y1="${YA(t)}" y2="${YA(t)}"/><text class="axis" x="${L - 6}" y="${YA(t) + 4}" text-anchor="end">${fmt(t, opt.dec)}</text>`;
  for (const t of niceTicks(bl, bh)) if (t >= bl && t <= bh) s += `<text class="axis" x="${W - R + 6}" y="${YB(t) + 4}" fill="var(--star)" style="fill:var(--star)">${fmt(t, 2)}</text>`;
  for (let k = 0; k <= 4; k++) { const tt = t0 + (t1 - t0) * k / 4, d = new Date(tt); s += `<text class="axis" x="${L + (W - L - R) * k / 4}" y="${H - 8}" text-anchor="middle">${d.getUTCFullYear() % 100}/${d.getUTCMonth() + 1}</text>`; }
  s += line(fa, YA, "var(--accent)", 2) + line(fb, YB, "var(--star)", 1.8);
  s += `<text class="axis" x="${L}" y="10" style="fill:var(--accent)">― ${esc(opt.la)}(左軸)</text><text class="axis" x="${L + 170}" y="10" style="fill:var(--star)">― ${esc(opt.lb)}(右軸・%ポイント)</text>`;
  s += `<line id="dx${opt.id}" class="zero" y1="${T}" y2="${H - Bt}" x1="-10" x2="-10" style="stroke-dasharray:none"/><rect class="hit" x="${L}" y="${T}" width="${W - L - R}" height="${H - T - Bt}" fill="transparent"/></svg>`;
  el.innerHTML = s;
  const svg = el.firstChild, hit = svg.querySelector(".hit"), cx = svg.getElementById("dx" + opt.id);
  const near = (arr, t) => { let b = arr[0], bd = Infinity; for (const p of arr) { const d = Math.abs(Date.parse(p[0]) - t); if (d < bd) { bd = d; b = p; } } return b; };
  hit.addEventListener("pointermove", (e) => {
    const r = svg.getBoundingClientRect(), mx = ((e.clientX - r.left) / r.width) * W, t = t0 + ((mx - L) / (W - L - R)) * (t1 - t0);
    const pa = near(fa, t), pb = near(fb, t); cx.setAttribute("x1", X(pa[0])); cx.setAttribute("x2", X(pa[0]));
    showTip(e, `${pa[0]}<br>${esc(opt.la)}: <b>${fmt(pa[1], opt.dec)}</b><br>${esc(opt.lb)}: <b>${fmt(pb[1], 3)}</b>`);
  });
  hit.addEventListener("pointerleave", () => { hideTip(); cx.setAttribute("x1", -10); cx.setAttribute("x2", -10); });
}

function renderDiffs() {
  const box = document.getElementById("bond-diff"); if (!box) return;
  const sel = DIFFS.find((d) => d.c === S.sel.diff) || DIFFS[0];
  const rows = DIFFS.map((d) => {
    const now = diffNow(d.c), ser = diffSeries(d.c), pick = (days) => { const tgt = new Date(Date.now() - days * 864e5).toISOString().slice(0, 10); let b = null; for (const p of ser) if (p[0] <= tgt) b = p; return b ? b[1] : null; };
    return `<tr class="click ${d.c === sel.c ? "sel" : ""}" data-k="${d.c}"><td><b>${d.n}</b> <small class="muted">${cname(d.c)}−日本</small></td><td class="n"><b>${fmt(now, 3)}</b></td><td class="n">${fmt(pick(30), 3)}</td><td class="n">${fmt(pick(90), 3)}</td><td class="n">${fmt(ser.length ? ser[0][1] : null, 3)}</td><td>${pairHtml(d.pair)}</td></tr>`;
  }).join("");
  box.innerHTML = `<h2>10年債の金利差 <small>各国−日本(%ポイント)。為替との関係を見る定番の指標</small></h2>
    <div class="tbl"><table id="diff-table"><thead><tr><th>組み合わせ</th><th class="n">現在</th><th class="n">1か月前</th><th class="n">3か月前</th><th class="n">1年前</th><th>対応する為替</th></tr></thead><tbody>${rows}</tbody></table></div>
    <h3 style="margin:12px 0 4px;font-size:14px">${sel.n}の金利差と${pairName(sel.pair)}(過去1年) ${pngBtn("diff-chart", sel.n + "金利差と" + pairName(sel.pair))}</h3><div class="chart" id="diff-chart"></div>
    <p class="src">金利差が拡大(米金利が日本より上昇)すると、一般にドル高・円安に働きやすいとされます(常にその通りに動くわけではありません)。為替=ECB参照レート(日次)、金利差=日次の確定値ベース。</p>`;
  box.querySelectorAll("#diff-table tr[data-k]").forEach((tr) => tr.addEventListener("click", () => { S.sel.diff = tr.dataset.k; renderDiffs(); }));
  const fx = ((S.data.fx[sel.pair] || {}).series) || [];
  const el = document.getElementById("diff-chart"), A = cutYears(fx, 1), B = diffSeries(sel.c);
  const o = { dec: sel.pair.endsWith("JPY") ? 2 : 4, la: pairName(sel.pair), lb: sel.n + "金利差", id: "dd", title: sel.n + "金利差" };
  charts.set("diff-chart", { redraw: () => drawDual(el, A, B, o) });
  drawDual(el, A, B, o);
  bindPng(box);
}

/* ------------------------------------------------------------ イールドカーブ */
function drawCurve(el, cur) {
  if (!cur || !cur.latest || !Array.isArray(cur.tenors)) { el.innerHTML = '<div class="empty">データがありません</div>'; return; }
  const ten = cur.tenors.filter((t) => cur.latest[t] != null), lines = [["latest", cur.date + "(最新)", "var(--accent)", 2.4], ["w1", (cur.w1_date || "") + "(1週間前)", "#8a8f98", 1.5], ["m1", (cur.m1_date || "") + "(1か月前)", "var(--star)", 1.5], ["y1", (cur.y1_date || "") + "(1年前)", "#a05cc7", 1.5]].filter(([k]) => cur[k]);
  const vals = lines.flatMap(([k]) => ten.map((t) => cur[k][t]).filter((v) => v != null)), W = el.clientWidth || 600, H = el.clientHeight || 300, L = 46, R = 14, T = 22, B = 28;
  let lo = Math.min(...vals), hi = Math.max(...vals); const pad = (hi - lo) * 0.1 || 0.5; lo -= pad; hi += pad;
  const X = (i) => L + (i / (ten.length - 1 || 1)) * (W - L - R), Y = (v) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  let s = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="イールドカーブ">`;
  for (const t of niceTicks(lo, hi)) if (t >= lo && t <= hi) s += `<line class="gridl" x1="${L}" x2="${W - R}" y1="${Y(t)}" y2="${Y(t)}"/><text class="axis" x="${L - 6}" y="${Y(t) + 4}" text-anchor="end">${fmt(t, 2)}</text>`;
  ten.forEach((t, i) => { s += `<text class="axis" x="${X(i)}" y="${H - 8}" text-anchor="middle">${t}</text>`; });
  lines.forEach(([k, lbl, col, w], li) => {
    const pts = ten.map((t, i) => cur[k][t] != null ? `${X(i).toFixed(1)},${Y(cur[k][t]).toFixed(1)}` : null).filter(Boolean);
    s += `<polyline points="${pts.join(" ")}" fill="none" stroke="${col}" stroke-width="${w}" stroke-linejoin="round" ${k === "latest" ? "" : 'stroke-dasharray="5 3"'}/>`;
    s += `<text class="axis" x="${L + li * 150}" y="12" style="fill:${col}">― ${esc(lbl)}</text>`;
  });
  el.innerHTML = s + "</svg>";
}
function renderCurves() {
  const box = document.getElementById("bond-curve"); if (!box) return;
  const C = S.data.curves || {}, sel = C[S.sel.curve] ? S.sel.curve : Object.keys(C)[0];
  const btns = ["US", "JP"].filter((c) => C[c]).map((c) => `<button data-c="${c}" class="${c === sel ? "on" : ""}">${cname(c)}</button>`).join("");
  if (!sel) { box.innerHTML = '<h2>イールドカーブ</h2><div class="empty">取得できていません(データ取得状況タブを参照)</div>'; return; }
  const cur = C[sel], g = (t, k = "latest") => (cur[k] || {})[t], spread = (k) => (g("10Y", k) != null && g("2Y", k) != null ? g("10Y", k) - g("2Y", k) : null);
  const sp = spread(), cols = ["2Y", "5Y", "10Y", "30Y"];
  box.innerHTML = `<h2>イールドカーブ <span class="seg">${btns}</span> <small>満期ごとの利回り。${esc(cur.date)}時点</small> ${pngBtn("curve-chart", cname(sel) + "イールドカーブ")}</h2>
    <div class="chart" id="curve-chart"></div>
    <div class="kpis"><div>2年<b>${fmt(g("2Y"), 3)}%</b></div><div>5年<b>${fmt(g("5Y"), 3)}%</b></div><div>10年<b>${fmt(g("10Y"), 3)}%</b></div><div>30年<b>${fmt(g("30Y"), 3)}%</b></div>
      <div>10年−2年の差<b>${fmt(sp, 3, true)} ${sp != null && sp < 0 ? '<span class="badge stale">逆イールド</span>' : ""}</b></div>
      <div>1か月前の差<b>${fmt(spread("m1"), 3, true)}</b></div></div>
    <p class="src">出典: ${sel === "US" ? "米財務省(日次イールドカーブ)" : "財務省(国債金利情報)"}。10年−2年の差がマイナス(短期金利が長期より高い状態)を「逆イールド」と呼び、景気後退の先行指標として参照されます。</p>`;
  box.querySelectorAll(".seg button").forEach((b) => b.addEventListener("click", () => { S.sel.curve = b.dataset.c; renderCurves(); }));
  const ce = document.getElementById("curve-chart"); charts.set("curve-chart", { redraw: () => drawCurve(ce, cur) }); drawCurve(ce, cur); bindPng(box);
}

/* ------------------------------------------------------------ 中銀会合 */
function renderMeetings() {
  const M = S.data.meetings || [], today = jstToday();
  const rows = M.filter((m) => inCountry(m.country)).map((m) => {
    const v = S.data.indicators[m.ind], sm = v && summarize(v.series), up = m.dates.filter((d) => d >= today);
    const nxt = up[0], days = nxt ? Math.round((Date.parse(nxt) - Date.parse(today)) / 864e5) : null;
    return `<tr><td><b><a href="${esc(m.url)}" target="_blank" rel="noopener">${esc(m.bank)}</a></b></td>
      <td class="n">${sm ? `<b>${fmt(sm.value, 2)}</b>%<br><small class="muted">${esc(m.rate_name)}${sm.change ? ` ・ 直近の変更 ${chg(sm.change, 2)}` : ""}</small>` : "-"}</td>
      <td>${nxt ? `<b>${dayLabel(nxt)}</b>${days === 0 ? ' <span class="badge stale">本日</span>' : ""}` : "(公式日程の公表待ち)"}</td>
      <td class="n">${days != null ? `あと ${days}日` : "-"}</td>
      <td class="src" style="white-space:normal">${up.slice(1, 4).map((d) => dayLabel(d)).join(" / ") || "-"}</td></tr>`;
  }).join("");
  $("#cb-box").innerHTML = `<div class="card"><h2>中央銀行の政策会合 <small>日程は各中銀の公式発表(決定日)</small></h2>
    <div class="tbl"><table><thead><tr><th>中央銀行</th><th class="n">現在の政策金利</th><th>次回の決定日</th><th class="n">残り</th><th>その後の予定</th></tr></thead><tbody>${rows || '<tr><td colspan="5" class="empty">該当なし</td></tr>'}</tbody></table></div>
    <p class="src">日付は各中銀の現地の決定日(日本時間とは日付がずれる場合があります。例: 米FOMCの結果は日本時間の翌朝)。政策金利は公式統計からの最新値です。市場の織り込み(利上げ・利下げ確率)は、無料で使える公式データがないため表示していません。CME FedWatch など外部サイトをご確認ください。日程は暫定の場合があり、毎年見直しが必要です。</p></div>
    <div class="card"><h2>政策金利の推移 <small>各中銀の最新値を、経済指標タブの政策金利と同じデータで表示</small></h2><div class="grid">${M.filter((m) => inCountry(m.country)).map((m) => { const v = S.data.indicators[m.ind], sm = v && summarize(v.series); return sm ? `<div class="tile" data-go="ind" data-k="${m.ind}"><div class="name"><span>${esc(m.bank)}</span><span>${esc(m.rate_name)}</span></div><div class="val">${fmt(sm.value, 2)}%</div>${sparkline(v.series)}</div>` : ""; }).join("")}</div></div>`;
  $("#cb-box").querySelectorAll("[data-go]").forEach((el) => el.addEventListener("click", () => { S.sel[el.dataset.go] = el.dataset.k; setTab(el.dataset.go); }));
}

/* ------------------------------------------------------------ 市場環境(リスク指標・通貨強弱・COT) */
function strengthHtml() {
  const rows = fxRows(true).filter((r) => r.pct != null), sum = {}, cnt = {};
  for (const r of rows) { const [b, q] = r.p.split("/"); sum[b] = (sum[b] || 0) + r.pct; cnt[b] = (cnt[b] || 0) + 1; sum[q] = (sum[q] || 0) - r.pct; cnt[q] = (cnt[q] || 0) + 1; }
  const list = Object.keys(sum).map((c) => [c, sum[c] / cnt[c]]).sort((a, b) => b[1] - a[1]);
  if (!list.length) return '<div class="empty">為替データがありません</div>';
  const mx = Math.max(...list.map((x) => Math.abs(x[1])), 0.01);
  return list.map(([c, v]) => `<div class="str-row"><span class="str-n">${esc(CUR_JA[c] || c)}</span><div class="str-track"><i class="${dir(v)}" style="${v >= 0 ? "left:50%" : `right:50%`};width:${(Math.abs(v) / mx * 50).toFixed(1)}%"></i></div><span class="${dir(v)} str-v">${fmt(v, 2, true)}%</span></div>`).join("") +
    '<p class="src">各通貨の「前日比(日中値)」を、為替タブの全ペアから平均して算出した相対的な強弱です(対象は表示中の10ペア)。参考値であり、通貨の絶対的な強さではありません。</p>';
}
function marketTiles() {
  const M = S.data.markets || {}, ids = Object.keys(M);
  if (!ids.length) return '<div class="empty">取得できていません(データ取得状況タブを参照)</div>';
  return `<div class="grid">${ids.map((k) => { const m = M[k], d = m.prev != null ? m.live - m.prev : null, pct = m.prev ? (m.live / m.prev - 1) * 100 : null;
    return `<div class="tile" style="cursor:default"><div class="name"><span>${esc(m.name)}</span><span>${esc(m.src)}</span></div><div class="val">${fmt(m.live, m.dec)}</div><div class="chg">${chg(d, m.dec)} ${pct != null ? `<span class="${dir(pct)}">(${fmt(pct, 2, true)}%)</span>` : ""}</div>${sparkline(m.series)}</div>`; }).join("")}</div>
    <p class="src">VIX=市場の不安度(高いほどリスク回避)。ドル指数=主要通貨に対するドルの総合的な強さ。値は Yahoo Finance の日中値(約5分ごと更新・先物は取引所の時間に準じる)で、グラフは過去約1年です。</p>`;
}
function cotHtml() {
  const C = S.data.cot || {}, ks = Object.keys(C).filter((k) => C[k] && (C[k].rows || []).length);
  if (!ks.length) return '<div class="empty">取得できていません(データ取得状況タブを参照)</div>';
  return `<div class="tbl"><table><thead><tr><th>通貨(対ドル先物)</th><th>基準日</th><th class="n">買い</th><th class="n">売り</th><th class="n">ネット</th><th class="n">前週比</th><th>過去1年のネット</th></tr></thead><tbody>${ks.map((k) => {
    const r = C[k].rows || []; if (r.length < 1) return ""; const l = r[r.length - 1], p = r[r.length - 2], net = l[1] - l[2], pn = p ? p[1] - p[2] : null;
    const ser = r.map((x) => [x[0], x[1] - x[2]]);
    return `<tr><td><b>${esc(C[k].name)}</b></td><td>${l[0]}</td><td class="n">${fmt(l[1], 0)}</td><td class="n">${fmt(l[2], 0)}</td><td class="n"><b class="${dir(net)}">${fmt(net, 0, true)}</b></td><td class="n">${chg(pn != null ? net - pn : null, 0)}</td><td style="width:140px"><div style="height:26px">${sparklineRaw(ser)}</div></td></tr>`; }).join("")}</tbody></table></div>
    <p class="src">米CFTC(商品先物取引委員会)が毎週金曜に公表する、シカゴ先物市場の「非商業(投機筋)」のポジションです(基準日は火曜)。ネットがプラス=買い越し。円のネットが売り越しなら円安方向のポジションが積み上がっている目安です。取得元: 一次(米CFTC)。</p>`;
}
function sparklineRaw(d) {
  if (d.length < 2) return "<svg></svg>";
  const v = d.map((p) => p[1]), lo = Math.min(...v, 0), hi = Math.max(...v, 0), W = 200, H = 26;
  const Y = (x) => (H - 2 - ((x - lo) / (hi - lo || 1)) * (H - 4)).toFixed(1);
  return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true" style="width:100%;height:26px"><line x1="0" x2="${W}" y1="${Y(0)}" y2="${Y(0)}" stroke="var(--grid)"/><polyline points="${d.map((p, i) => `${((i / (d.length - 1)) * W).toFixed(1)},${Y(p[1])}`).join(" ")}" fill="none" stroke="var(--accent)" stroke-width="1.6" vector-effect="non-scaling-stroke"/></svg>`;
}
function renderMarkets() {
  $("#mk-risk").innerHTML = `<h2>リスク指標 <small>リスクオン/オフの判断材料</small></h2>${marketTiles()}`;
  $("#mk-str").innerHTML = `<h2>通貨強弱メーター <small>前日比の相対的な強さ</small></h2>${strengthHtml()}`;
  $("#mk-cot").innerHTML = `<h2>投機筋のポジション(COT) <small>週次・米CFTC</small></h2>${cotHtml()}`;
}
