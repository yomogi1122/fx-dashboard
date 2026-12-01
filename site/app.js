/* FX・経済指標ダッシュボード — フロントエンド(依存ライブラリなし) */
"use strict";

const REFRESH_MS = 5 * 60 * 1000;   // 5分ごとに data.json を確認(サーバー側の更新も約5分ごと)
const DATA_URL = "data/data.json";
const CODES = ["JP", "US", "GB", "FR", "DE", "AU", "CN"];
const EU_MEMBERS = ["FR", "DE"];

const S = {
  data: null, tab: "overview", country: "ALL", impOnly: false,
  sel: { fx: "USD/JPY", stocks: "N225", cm: "GOLD", ind: "US_CPI", bonds: "US", diff: "US", curve: "US" },
  range: { fx: "1d", cm: "1d", stocks: "1d", ind: 2 },
  nextAt: Date.now() + REFRESH_MS, hiddenAt: null,
};

/* ------------------------------------------------------------ utils */
const $ = (s, r = document) => r.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
function fmt(v, dec = 2, sign = false) {
  if (v === null || v === undefined || !isFinite(v)) return "-";
  if (Math.abs(v) < 0.5 * Math.pow(10, -dec)) v = 0;   // "-0.00" を出さない
  const s = Number(v).toLocaleString("ja-JP", { minimumFractionDigits: dec, maximumFractionDigits: dec });
  return sign && v > 0 ? "+" + s : s;
}
const dir = (d) => (d === null || d === undefined || !isFinite(d) || Math.abs(d) < 1e-12 ? "flat" : d > 0 ? "up" : "down");
const arrow = (d) => ({ up: "▲", down: "▼", flat: "" }[dir(d)]);
function chg(d, dec, suffix = "") {
  if (d === null || d === undefined || !isFinite(d)) return '<span class="flat">-</span>';
  return `<span class="${dir(d)}">${arrow(d)} ${fmt(d, dec, true)}${suffix}</span>`;
}
const cname = (c) => (S.data?.countries?.[c]) || (c === "EU" ? "ユーロ圏" : c);
function cutYears(series, years) {
  if (!series?.length) return [];
  const d = new Date(); d.setFullYear(d.getFullYear() - years);
  const s = d.toISOString().slice(0, 10);
  return series.filter((p) => p[0] >= s);
}
function cutMonths(series, months) {
  if (!series?.length) return [];
  const d = new Date(); d.setMonth(d.getMonth() - months);
  const s = d.toISOString().slice(0, 10);
  return series.filter((p) => p[0] >= s);
}
const JST_OFF = 9 * 36e5;
const pad2 = (n) => String(n).padStart(2, "0");
// 日中足(UTCのISO時刻)を日本時間の "11/30 21:15" に
function jstLabel(d) {
  const t = new Date(Date.parse(d) + JST_OFF);
  return `${t.getUTCMonth() + 1}/${t.getUTCDate()} ${pad2(t.getUTCHours())}:${pad2(t.getUTCMinutes())}`;
}
function summarize(series) {
  if (!series?.length) return null;
  const last = series[series.length - 1], prev = series.length > 1 ? series[series.length - 2] : null;
  const two = cutYears(series, 2), vals = (two.length ? two : [last]).map((p) => p[1]);
  return {
    date: last[0], value: last[1], prev: prev ? prev[1] : null, change: prev ? last[1] - prev[1] : null,
    ago2y: two.length ? two[0][1] : null, min2y: Math.min(...vals), max2y: Math.max(...vals),
  };
}
function isStale(date, freq) {
  const days = (Date.now() - Date.parse(date)) / 864e5;
  return days > ({ I: 4, D: 14, M: 150, Q: 280, A: 560 }[freq] || 150);
}
const staleMark = (date, freq) => (isStale(date, freq) ? ' <span class="badge stale" title="最新値が古く、取得元で更新が止まっている可能性があります">古い</span>' : "");
function periodLabel(d, freq) {
  if (freq === "I") return jstLabel(d);
  if (freq === "Q") { const m = +d.slice(5, 7); return `${d.slice(0, 4)} Q${Math.floor((m - 1) / 3) + 1}`; }
  if (freq === "M") return d.slice(0, 7);
  if (freq === "A") return d.slice(0, 4) + "年";
  return d;
}
function inCountry(cc) {
  if (S.country === "ALL") return true;
  if (cc === S.country) return true;
  return cc === "EU" && EU_MEMBERS.includes(S.country);
}
function fxPairCountries(pair) { return pair.split("/").map((c) => S.data.fx_country[c]); }
const CUR_JA = { USD: "米ドル", JPY: "円", EUR: "ユーロ", GBP: "英ポンド", AUD: "豪ドル", CNY: "人民元" };
const pairName = (p) => p.split("/").map((c) => CUR_JA[c] || c).join("/");                      // USD/JPY -> 米ドル/円
const pairHtml = (p) => `<span title="${esc(p)}">${esc(pairName(p))}</span>`;
const fxDec = (pair) => (pair.endsWith("JPY") ? 3 : 4);
function srcBadge(src) {
  if (!src) return "";
  const p1 = src.startsWith("一次");
  return `<span class="badge ${p1 ? "p1" : ""}">${esc(src)}</span>`;
}

/* ------------------------------------------------------------ チャート(SVG) */
const tip = () => $("#tip");
function showTip(e, html) {
  const t = tip(); t.innerHTML = html; t.hidden = false;
  const r = t.getBoundingClientRect();
  let x = e.clientX + 14, y = e.clientY - r.height - 10;
  if (x + r.width > innerWidth - 8) x = e.clientX - r.width - 14;
  if (y < 8) y = e.clientY + 16;
  t.style.left = x + "px"; t.style.top = y + "px";
}
const hideTip = () => { tip().hidden = true; };

function niceTicks(lo, hi, n = 5) {
  const span = hi - lo || Math.abs(hi) || 1;
  const raw = span / n, mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => span / s <= n) || mag * 10;
  const t = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) t.push(+v.toFixed(10));
  return t;
}

function downsample(series, max = 900) {
  if (series.length <= max) return series;
  const step = series.length / max, out = [];
  for (let i = 0; i < max; i++) out.push(series[Math.floor(i * step)]);
  if (out[out.length - 1] !== series[series.length - 1]) out.push(series[series.length - 1]);
  return out;
}

function drawChart(el, series, opt) {
  const { dec = 2, freq = "D", unit = "" } = opt;
  const data = downsample(series);
  el.innerHTML = "";
  if (data.length < 2) { el.innerHTML = '<div class="empty">この期間のデータがありません</div>'; return; }
  const W = el.clientWidth || 600, H = el.clientHeight || 300;
  const L = 58, R = 14, T = 14, B = 26;
  const vals = data.map((p) => p[1]);
  let lo = Math.min(...vals), hi = Math.max(...vals);
  const pad = (hi - lo) * 0.08 || Math.abs(hi) * 0.02 || 1; lo -= pad; hi += pad;
  const t0 = Date.parse(data[0][0]), t1 = Date.parse(data[data.length - 1][0]);
  // 日中足(freq "I")は足の順番で並べる(土日など取引のない時間を詰める)。それ以外は時間に比例
  const byIdx = freq === "I", n = data.length;
  const X = byIdx ? (d, i) => L + (i / (n - 1)) * (W - L - R) : (d) => L + ((Date.parse(d) - t0) / (t1 - t0 || 1)) * (W - L - R);
  const Y = (v) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const ns = "http://www.w3.org/2000/svg";
  let s = `<svg xmlns="${ns}" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(opt.title || "chart")}">`;
  s += `<defs><linearGradient id="g${opt.id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="var(--accent)" stop-opacity=".22"/><stop offset="1" stop-color="var(--accent)" stop-opacity="0"/></linearGradient></defs>`;
  for (const v of niceTicks(lo, hi)) {
    if (v < lo || v > hi) continue;
    s += `<line class="gridl" x1="${L}" x2="${W - R}" y1="${Y(v)}" y2="${Y(v)}"/>`;
    s += `<text class="axis" x="${L - 8}" y="${Y(v) + 4}" text-anchor="end">${fmt(v, Math.abs(hi) >= 1000 ? 0 : Math.abs(hi - lo) < 1 ? Math.max(dec, 2) : Math.min(dec, 2))}</text>`;
  }
  if (lo < 0 && hi > 0) s += `<line class="zero" x1="${L}" x2="${W - R}" y1="${Y(0)}" y2="${Y(0)}"/>`;
  // x軸の目盛り: [x座標, ラベル]。日中足=日本時間の時刻/日付、1年以下=日付、それ以上=年・四半期
  const maxN = Math.max(2, Math.floor((W - L) / 70)), span = t1 - t0, H1 = 36e5, D1 = 864e5;
  const md = (d) => `${d.getUTCMonth() + 1}/${d.getUTCDate()}`;
  const ticks = [];
  if (byIdx) {
    const st = span <= 1.5 * D1 ? ([1, 2, 3, 4, 6, 12].find((h) => span / (h * H1) <= maxN) || 24) : 24;
    let prev = null;
    data.forEach((p, i) => {
      const t = Date.parse(p[0]) + JST_OFF, k = Math.floor(t / (st * H1));
      if (prev !== null && k !== prev) {
        const d = new Date(k * st * H1);
        ticks.push([X(p[0], i), d.getUTCHours() === 0 ? md(d) : `${pad2(d.getUTCHours())}:00`]);
      }
      prev = k;
    });
  } else if (span <= 400 * D1) {
    const st = [1, 2, 7, 14, 30.4, 61, 91].find((n2) => span / (n2 * D1) <= maxN) || 91;
    if (st >= 30) {   // 月初ごと
      const a = new Date(t0), stepM = Math.round(st / 30.4);
      for (let y = a.getUTCFullYear(), m = a.getUTCMonth() + 1; ; m += stepM) {
        const tt = Date.UTC(y, m, 1); if (tt > t1) break;
        const d = new Date(tt); ticks.push([X(new Date(tt).toISOString()), d.getUTCMonth() === 0 ? `${d.getUTCFullYear()}` : `${d.getUTCMonth() + 1}月`]);
      }
    } else {
      for (let tt = Math.ceil(t0 / D1) * D1; tt <= t1; tt += st * D1) ticks.push([X(new Date(tt).toISOString()), md(new Date(tt))]);
    }
  } else {
    const years = span / 3.15e10;
    const y0 = new Date(t0).getFullYear(), y1 = new Date(t1).getFullYear();
    for (let y = y0; y <= y1 + 1; y++) for (const m of years <= 3 ? [0, 3, 6, 9] : [0]) {
      const tt = Date.UTC(y, m, 1), d = new Date(tt);
      if (tt >= t0 && tt <= t1) ticks.push([X(d.toISOString()), m === 0 ? `${y}` : `${m + 1}月`]);
    }
  }
  const every = Math.max(1, Math.ceil(ticks.length / maxN));
  ticks.forEach(([x, lbl], i) => {
    if (i % every) return;
    s += `<line class="gridl" x1="${x}" x2="${x}" y1="${H - B}" y2="${H - B + 4}"/><text class="axis" x="${x}" y="${H - 8}" text-anchor="middle">${lbl}</text>`;
  });
  const xs = data.map((p, i) => X(p[0], i));
  const pts = data.map((p, i) => `${xs[i].toFixed(1)},${Y(p[1]).toFixed(1)}`);
  s += `<path d="M${pts[0]} L${pts.join(" L")} L${xs[n - 1]},${H - B} L${L},${H - B} Z" fill="url(#g${opt.id})"/>`;
  s += `<polyline points="${pts.join(" ")}" fill="none" stroke="var(--accent)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`;
  const lx = xs[n - 1], ly = Y(vals[vals.length - 1]);
  s += `<circle cx="${lx}" cy="${ly}" r="4" fill="var(--accent)" stroke="var(--surface)" stroke-width="2"/>`;
  s += `<line id="cx${opt.id}" class="zero" y1="${T}" y2="${H - B}" x1="-10" x2="-10" style="stroke-dasharray:none"/>`;
  s += `<circle id="cd${opt.id}" r="4.5" cx="-10" cy="-10" fill="var(--accent)" stroke="var(--surface)" stroke-width="2"/>`;
  s += `<rect x="${L}" y="${T}" width="${W - L - R}" height="${H - T - B}" fill="transparent" class="hit"/></svg>`;
  el.innerHTML = s;
  const svg = el.firstChild, hit = svg.querySelector(".hit"), cx = svg.getElementById("cx" + opt.id), cd = svg.getElementById("cd" + opt.id);
  hit.addEventListener("pointermove", (e) => {
    const r = svg.getBoundingClientRect(), mx = ((e.clientX - r.left) / r.width) * W;
    let lo2 = 0, hi2 = xs.length - 1;
    while (hi2 - lo2 > 1) { const m = (lo2 + hi2) >> 1; xs[m] < mx ? (lo2 = m) : (hi2 = m); }
    const i = Math.abs(xs[lo2] - mx) < Math.abs(xs[hi2] - mx) ? lo2 : hi2;
    cx.setAttribute("x1", xs[i]); cx.setAttribute("x2", xs[i]);
    cd.setAttribute("cx", xs[i]); cd.setAttribute("cy", Y(data[i][1]));
    const pv = i > 0 ? data[i][1] - data[i - 1][1] : null;
    showTip(e, `${periodLabel(data[i][0], freq)}<br><b>${fmt(data[i][1], dec)}</b> ${esc(unit)}${pv !== null && freq !== "D" && freq !== "I" ?`<br>前回比 ${chg(pv, dec)}` : ""}`);
  });
  hit.addEventListener("pointerleave", () => { hideTip(); cx.setAttribute("x1", -10); cx.setAttribute("x2", -10); cd.setAttribute("cx", -10); });
}

function sparkline(series) {
  const d = downsample(cutYears(series, 2), 120);
  if (d.length < 2) return "<svg></svg>";
  const v = d.map((p) => p[1]), lo = Math.min(...v), hi = Math.max(...v), W = 200, H = 38;
  const pts = d.map((p, i) => `${((i / (d.length - 1)) * W).toFixed(1)},${(H - 3 - ((p[1] - lo) / (hi - lo || 1)) * (H - 6)).toFixed(1)}`);
  return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true"><polyline points="${pts.join(" ")}" fill="none" stroke="var(--accent)" stroke-width="1.6" vector-effect="non-scaling-stroke"/></svg>`;
}

const charts = new Map(); // el.id -> {series, opt}
function mountChart(el, series, opt) { charts.set(el.id, { series, opt }); drawChart(el, series, opt); }
new ResizeObserver(() => {
  for (const [id, c] of charts) { const el = document.getElementById(id); if (el && el.offsetParent) (c.redraw ? c.redraw() : drawChart(el, c.series, c.opt)); }
}).observe(document.body);

/* ------------------------------------------------------------ 詳細パネル */
// 期間ボタンごとに系列・頻度・取得元が変わる詳細パネル(為替)
// cfg: {title, dec, unit, ranges: [{k, label, sub, series, freq, src, note}]}
function rangePanel(box, key, cfg) {
  const r = cfg.ranges.find((x) => x.k === S.range[key]) || cfg.ranges[0];
  const vis = r.series || [], title = `${cfg.title}(${r.sub})`;
  const btns = `<span class="seg">${cfg.ranges.map((x) => `<button data-r="${x.k}" class="${x.k === r.k ? "on" : ""}">${esc(x.label)}</button>`).join("")}</span>`;
  let h = `<h2><span>${esc(title)}</span><span>${pngBtn("chart-" + key, title)} ${btns}</span></h2>`;
  if (vis.length) {
    const last = vis[vis.length - 1], first = vis[0], vals = vis.map((p) => p[1]), d = last[1] - first[1];
    h += `<div class="kpis">
      <div>最新(${esc(periodLabel(last[0], r.freq))})${staleMark(last[0], r.freq)}<b>${fmt(last[1], cfg.dec)} <small>${esc(cfg.unit)}</small></b></div>
      <div>期間内 高値 / 安値<b>${fmt(Math.max(...vals), cfg.dec)} / ${fmt(Math.min(...vals), cfg.dec)}</b></div>
      <div>期間の変化<b>${chg(d, cfg.dec)} <small>${first[1] ? fmt((d / first[1]) * 100, 2, true) + "%" : ""}</small></b></div>
      <div>期間<b><small>${esc(periodLabel(first[0], r.freq))} 〜 ${esc(periodLabel(last[0], r.freq))}</small></b></div></div>`;
  }
  h += `<div class="chart" id="chart-${key}"></div><div class="src" style="margin-top:6px">取得元: ${srcBadge(r.src)} ${r.note ? esc(r.note) : ""}</div>`;
  box.innerHTML = h;
  box.querySelectorAll(".seg button").forEach((b) => b.addEventListener("click", () => { S.range[key] = b.dataset.r; rangePanel(box, key, cfg); }));
  mountChart($("#chart-" + key, box), vis, { dec: cfg.dec, unit: cfg.unit, freq: r.freq, id: key, title });
  bindPng(box);
}

function detailPanel(box, key, cfg) {
  // cfg: {title, series, dec, unit, freq, allow10, src, note, histLabel}
  if (cfg.ranges) return rangePanel(box, key, cfg);
  const yrs = cfg.allow10 ? S.range[key] : 2;
  const sm = summarize(cfg.series);
  const vis = cutYears(cfg.series, yrs);
  const rangeBtns = `<span class="seg"><button data-r="2" class="${yrs === 2 ? "on" : ""}">過去2年</button><button data-r="10" class="${yrs === 10 ? "on" : ""}" ${cfg.allow10 ? "" : 'disabled title="10年表示は重要指標のみ"'}>過去10年</button></span>`;
  let h = `<h2><span>${esc(cfg.title)}</span><span>${pngBtn("chart-" + key, cfg.title)} ${rangeBtns}</span></h2>`;
  if (!sm) { box.innerHTML = h + '<div class="empty">データを取得できていません(データ取得状況タブを参照)</div>'; return; }
  const first = vis.length ? vis[0][1] : null;
  h += `<div class="kpis">
    <div>最新(${esc(periodLabel(sm.date, cfg.freq))})${staleMark(sm.date, cfg.freq)}<b>${fmt(sm.value, cfg.dec)} <small>${esc(cfg.unit)}</small></b></div>
    <div>前回比<b>${chg(sm.change, cfg.dec)}</b></div>
    <div>期間内 高値 / 安値<b>${fmt(Math.max(...vis.map((p) => p[1])), cfg.dec)} / ${fmt(Math.min(...vis.map((p) => p[1])), cfg.dec)}</b></div>
    <div>期間の変化<b>${chg(first !== null ? sm.value - first : null, cfg.dec)}</b></div></div>`;
  h += `<div class="chart" id="chart-${key}"></div><div class="src" style="margin-top:6px">取得元: ${srcBadge(cfg.src)} ${cfg.note ? esc(cfg.note) : ""}</div>`;
  if (cfg.histLabel) {
    const two = cutYears(cfg.series, 2).slice().reverse();
    h += `<div class="hist"><table><thead><tr><th>${cfg.histLabel}</th><th class="n">値</th><th class="n">前回差</th></tr></thead><tbody>${
      two.map((p, i) => { const nx = two[i + 1]; return `<tr><td>${periodLabel(p[0], cfg.freq)}</td><td class="n">${fmt(p[1], cfg.dec)}</td><td class="n">${chg(nx ? p[1] - nx[1] : null, cfg.dec)}</td></tr>`; }).join("")
    }</tbody></table></div>`;
  }
  box.innerHTML = h;
  box.querySelectorAll(".seg button").forEach((b) => b.addEventListener("click", () => {
    if (b.disabled) return; S.range[key] = +b.dataset.r; detailPanel(box, key, cfg);
  }));
  mountChart($("#chart-" + key, box), vis, { dec: cfg.dec, unit: cfg.unit, freq: cfg.freq, id: key, title: cfg.title });
  bindPng(box);
}

/* ------------------------------------------------------------ 各タブ */
function fxRows(all = false) {
  return (S.data.fx_pairs || []).filter((p) => all || fxPairCountries(p).some(inCountry)).map((p) => {
    const e = S.data.fx[p] || {}, sm = summarize(e.series), dec = fxDec(p);
    const liveOk = e.live && (!sm || Math.abs(e.live / sm.value - 1) < 0.05);
    const last = liveOk ? e.live : sm?.value, prev = liveOk ? e.live_prev : sm?.prev;
    return { p, e, sm, dec, last, d: last != null && prev ? last - prev : null, pct: last != null && prev ? (last / prev - 1) * 100 : null };
  });
}

function renderFx() {
  const rows = fxRows();
  $("#fx-table").innerHTML = `<table><thead><tr><th>通貨ペア</th><th class="n">現在値</th><th class="n">前日比</th><th class="n">当日高値</th><th class="n">当日安値</th><th class="n">前日終値</th><th class="n">前週終値</th></tr></thead><tbody>${
    rows.map((r) => `<tr class="click ${S.sel.fx === r.p ? "sel" : ""}" data-k="${r.p}"><td><button type="button" class="star-btn" data-wl="${r.p}" aria-label="${esc(r.p)} をウォッチリストに追加/解除" title="ウォッチリストに追加/解除">${wl.has(r.p) ? "★" : "☆"}</button> <b>${pairHtml(r.p)}</b></td><td class="n"><b>${fmt(r.last, r.dec)}</b></td><td class="n">${chg(r.d, r.dec)}<br><small>${r.pct != null ? fmt(r.pct, 2, true) + "%" : ""}</small></td>${["day_high", "day_low", "prev_close", "prev_week_close"].map((k) => `<td class="n">${fmt(r.e.levels?.[k], r.dec)}</td>`).join("")}</tr>`).join("")
  }</tbody></table><p class="src">現在値・高値・安値・終値=Yahoo Finance の日足(参考・二次。現在値は日中値で約5分ごとに更新)。当日=最新の営業日、前週終値=前週最後の営業日の終値(土日・休場時は直近の営業日が「当日」)。下のチャートの「当日・1週間」は Yahoo Finance の15分足(参考・二次)、「1カ月・1年」は欧州中央銀行(ECB)の日次参照レート(一次。クロス円はユーロ基準レートから算出)。</p>`;
  bindRows("#fx-table", "fx", renderFx);
  $("#fx-table").querySelectorAll(".star-btn").forEach((b) => b.addEventListener("click", (ev) => { ev.stopPropagation(); wl.toggle(b.dataset.wl); renderFx(); }));
  $("#fx-alerts").innerHTML = alertsCardHtml(); bindAlerts();
  if (!rows.find((r) => r.p === S.sel.fx) && rows.length) S.sel.fx = rows[0].p;
  const e = S.data.fx[S.sel.fx] || {};
  detailPanel($("#fx-detail"), "fx", { title: pairName(S.sel.fx), dec: fxDec(S.sel.fx), unit: "",
    ranges: periodRanges(e.intra, e.series, { sub: "ECB日次参照レート", src: e.src || "一次(ECB)", note: "クロス円はユーロ基準レートから算出" }) });
}

// 当日・1週間(Yahoo 15分足)/1カ月・1年(日足)の期間ボタン定義。為替・コモディティ共通
function periodRanges(intra, daily, d) {
  intra = intra || []; daily = daily || [];
  const lastT = intra.length ? Date.parse(intra[intra.length - 1][0]) : 0, ysrc = "二次(Yahoo)";
  let day = intra.filter((p) => Date.parse(p[0]) > lastT - 864e5);
  if (d.session) {   // 株価指数: 3時間以上の空き(取引時間外)より後=最新の取引セッションだけ
    let i = day.length - 1;
    while (i > 0 && Date.parse(day[i][0]) - Date.parse(day[i - 1][0]) < 3 * 36e5) i--;
    day = day.slice(i);
  }
  return [
    d.session
      ? { k: "1d", label: "当日", sub: "最新の取引日・15分足", freq: "I", src: ysrc, series: day,
        note: "Yahoo Finance の15分足(参考)。最新の取引日の値動き・時刻は日本時間" }
      : { k: "1d", label: "当日", sub: "直近24時間・15分足", freq: "I", src: ysrc, series: day,
        note: "Yahoo Finance の15分足(参考)。最新の足から24時間分・時刻は日本時間" },
    { k: "1w", label: "1週間", sub: "直近5営業日・15分足", freq: "I", src: ysrc, series: intra,
      note: "Yahoo Finance の15分足(参考)。土日など取引のない時間は詰めて表示・時刻は日本時間" },
    { k: "1m", label: "1カ月", sub: d.sub, freq: "D", src: d.src, series: cutMonths(daily, 1), note: d.note },
    { k: "1y", label: "1年", sub: d.sub, freq: "D", src: d.src, series: cutYears(daily, 1), note: d.note },
  ];
}

/* ------------------------------------------------------------ コモディティ(+BTC) */
function cmRows() {
  return (S.data.commodity_ids || []).filter((k) => S.data.commodities[k]).map((k) => {
    const e = S.data.commodities[k], last = e.live, prev = e.live_prev;
    return { k, e, dec: e.dec ?? 2, last, d: last != null && prev ? last - prev : null, pct: last != null && prev ? (last / prev - 1) * 100 : null };
  });
}

function renderCommodities() {
  const rows = cmRows();
  $("#cm-table").innerHTML = rows.length ? `<table><thead><tr><th>銘柄</th><th class="n">現在値</th><th class="n">前日比</th><th class="n">当日高値</th><th class="n">当日安値</th><th class="n">前日終値</th><th class="n">前週終値</th></tr></thead><tbody>${
    rows.map((r) => `<tr class="click ${S.sel.cm === r.k ? "sel" : ""}" data-k="${r.k}"><td><b>${esc(r.e.name)}</b><br><small class="muted">${esc(r.e.unit || "")}</small></td><td class="n"><b>${fmt(r.last, r.dec)}</b></td><td class="n">${chg(r.d, r.dec)}<br><small>${r.pct != null ? fmt(r.pct, 2, true) + "%" : ""}</small></td>${["day_high", "day_low", "prev_close", "prev_week_close"].map((k) => `<td class="n">${fmt(r.e.levels?.[k], r.dec)}</td>`).join("")}</tr>`).join("")
  }</tbody></table><p class="src">Yahoo Finance(参考・二次)。ゴールド・シルバー・WTI・天然ガスは米国の先物(期近)、ビットコインは対米ドルの値です。現在値は日中値で約5分ごとに更新。当日=最新の取引日、前週終値=前週最後の取引日の終値。ビットコインはコモディティではありませんが、ここにまとめて表示しています。</p>`
    : '<div class="empty">データを取得できていません(データ取得状況タブを参照)</div>';
  bindRows("#cm-table", "cm", renderCommodities);
  if (!rows.find((r) => r.k === S.sel.cm) && rows.length) S.sel.cm = rows[0].k;
  const e = S.data.commodities[S.sel.cm];
  if (!e) { $("#cm-detail").innerHTML = ""; return; }
  detailPanel($("#cm-detail"), "cm", { title: e.name, dec: e.dec ?? 2, unit: e.unit || "",
    ranges: periodRanges(e.intra, e.series, { sub: "日足終値", src: e.src || "二次(Yahoo)", note: "Yahoo Finance の日足終値(参考)" }) });
}

// 系列(日付昇順 [日付, 値])から、前日・前週・前月の終値と1年前の値を求める
function stockLevels(series) {
  const n = series ? series.length : 0;
  if (!n) return {};
  const [ld] = series[n - 1], d = new Date(ld + "T00:00:00Z"), dow = (d.getUTCDay() + 6) % 7;
  const wk = new Date(d.getTime() - dow * 864e5).toISOString().slice(0, 10), mo = ld.slice(0, 7) + "-01";
  const before = (lim) => { for (let i = n - 1; i >= 0; i--) if (series[i][0] < lim) return series[i][1]; return null; };
  return { prevClose: n > 1 ? series[n - 2][1] : null, weekClose: before(wk), monthClose: before(mo) };
}
// 最新日の1年前の日付以降で最初の値
function yearAgo(series) {
  if (!series || !series.length) return null;
  const last = series[series.length - 1][0], t = new Date(last + "T00:00:00Z");
  t.setUTCFullYear(t.getUTCFullYear() - 1);
  const key = t.toISOString().slice(0, 10);
  let v = null;
  for (const [d, x] of series) { if (d <= key) v = x; else break; }
  return v;   // 1年前以前で最も新しい値(系列が1年に満たなければ null)
}

function renderStocks() {
  const ids = Object.keys(S.data.stocks).filter((k) => inCountry(S.data.stocks[k].country));
  $("#st-table").innerHTML = `<table><thead><tr><th>指数</th><th>国</th><th class="n">終値</th><th class="n">前日比</th><th class="n">前日終値</th><th class="n">前週終値</th><th class="n">前月終値</th></tr></thead><tbody>${
    ids.map((k) => {
      const e = S.data.stocks[k], sm = summarize(e.series);
      if (!sm) return `<tr class="fail" data-k="${k}"><td>${esc(e.name)}</td><td>${cname(e.country)}</td><td colspan="5">取得できていません</td></tr>`;
      const pct = sm.prev ? (sm.change / sm.prev) * 100 : null, lv = stockLevels(e.series);
      return `<tr class="click ${S.sel.stocks === k ? "sel" : ""}" data-k="${k}"><td><b>${esc(e.name)}</b></td><td>${cname(e.country)}</td><td class="n"><b>${fmt(sm.value)}</b></td><td class="n">${chg(pct, 2, "%")}</td><td class="n">${fmt(lv.prevClose)}</td><td class="n">${fmt(lv.weekClose)}</td><td class="n">${fmt(lv.monthClose)}</td></tr>`;
    }).join("")
  }</tbody></table><p class="src">株価指数は取引所に無料の公式APIがないため Yahoo Finance(取得できない場合 Stooq)の日次終値です。前日終値=直前の営業日、前週終値=前週最後の営業日、前月終値=前月最後の営業日の終値です。チャートの「当日・1週間」は Yahoo Finance の15分足、「1カ月・1年」は日次終値です。</p>`;
  bindRows("#st-table", "stocks", renderStocks);
  if (!ids.includes(S.sel.stocks) && ids.length) S.sel.stocks = ids[0];
  const e = S.data.stocks[S.sel.stocks] || {};
  detailPanel($("#st-detail"), "stocks", { title: e.name || "", dec: 2, unit: "",
    ranges: periodRanges(e.intra, e.series, { sub: "日次終値", src: e.src, session: true, note: "取引所に無料の公式APIがないため Yahoo Finance(取得できない場合 Stooq)の日次終値" }) });
}

// ---- 本日の経済指標(Forex Factory・重要度 高/中のみ)。「すべて」表示の一番上に出す
const jstToday = () => new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Tokyo" }).format(new Date());  // YYYY-MM-DD
const WD = ["日", "月", "火", "水", "木", "金", "土"];
const dayLabel = (iso) => { const [y, m, d] = iso.split("-").map(Number); return `${m}月${d}日(${WD[new Date(Date.UTC(y, m - 1, d)).getUTCDay()]})`; };
// 結果(公式統計から反映)。予想との比較を ▲(上振れ)/▼(下振れ) で示す。対応外の指標・未公表は「-」
function actualHtml(i) {
  if (!i.actual) return '<span class="muted" title="未発表、または公式統計から自動で反映できない指標です">-</span>';
  const num = (x) => parseFloat(String(x).replace(/\u2212/g, "-").replace(/[^0-9.\-]/g, "")), a = num(i.actual), f = num(i.forecast);
  const mark = isFinite(a) && isFinite(f) && a !== f ? (a > f ? ' <span class="up" title="予想より上">▲</span>' : ' <span class="down" title="予想より下">▼</span>') : "";
  return `<b title="${esc(i.actual_src || "")}">${esc(i.actual)}</b>${mark}`;
}
function calRows(items) {
  return items.map((i) => {
    const mt = i.mt ? ` <span class="badge" title="機械翻訳です。原文: ${esc(i.name_en)}">機械翻訳</span>` : i.untranslated ? ' <span class="badge stale" title="日本語にできなかったため原文のまま表示しています">原文のまま</span>' : "";
    return `<tr class="${i.impact === "High" ? "hi" : ""}"><td>${esc(i.time)}</td><td>${esc(i.country_name || "")}</td><td>${esc(i.name)}${mt}</td><td class="stars" title="重要度: ${esc(i.impact_ja)}">${"★".repeat(Math.max(0, i.stars))} <small>${esc(i.impact_ja)}</small></td><td class="n">${esc(i.prev || "-")}</td><td class="n">${esc(i.forecast || "-")}</td><td class="n">${actualHtml(i)}</td></tr>`;
  }).join("");
}
function calTable(items) {
  return `<div class="tbl"><table><thead><tr><th>時刻</th><th>国・地域</th><th>指標</th><th>重要度</th><th class="n">前回</th><th class="n">予想</th><th class="n">結果</th></tr></thead><tbody>${calRows(items)}</tbody></table></div>`;
}
function calendarHtml() {
  const cal = S.data.calendar, today = jstToday();
  const st = (S.data.status || {})["経済指標カレンダー(Forex Factory)"];
  const all = S.country === "ALL", who = all ? "" : cname(S.country) + "の";
  let h = `<div class="card cal"><h3 class="country-h"><span class="cc">本日</span>${dayLabel(today)}の${who}主な経済指標 <small class="muted">重要度「高」「中」のみ・時刻は日本時間</small></h3>`;
  if (!cal || !cal.items) {
    return h + `<div class="empty">経済指標カレンダーを取得できていません。${st && !st.ok ? esc(st.msg) : "初回はデータの準備に数分かかります。"}</div></div>`;
  }
  const items = cal.items.filter((i) => all || inCountry(i.country));   // 国を選んだ時はその国(ユーロ圏の指標はフランス・ドイツにも表示)
  const todays = items.filter((i) => i.date === today), later = items.filter((i) => i.date > today);
  h += todays.length ? calTable(todays) : `<div class="empty">本日、${who}重要度「高」「中」の指標はありません</div>`;
  if (later.length) {
    const days = [...new Set(later.map((i) => i.date))];
    h += `<details class="cal-more" open><summary>今週のこれから(${later.length}件)</summary>${days.map((d) => `<h4>${dayLabel(d)}</h4>${calTable(later.filter((i) => i.date === d))}`).join("")}</details>`;
  }
  const ageH = (Date.now() / 1000 - cal.fetched) / 3600;
  const stale = ageH > 3 ? ` <span class="badge stale" title="取得が止まっている可能性があります(データ取得状況タブを確認)">${Math.round(ageH)}時間前のデータ</span>` : "";
  return h + `<p class="muted cal-note">データ提供: Forex Factory(無料の週間カレンダー)。重要度は同サイトの「高(★★★)」「中(★★)」です。「結果」は無料の週間カレンダーに含まれないため、各国の公式統計(米労働統計局・日本の統計局・英国統計局・豪準備銀行・OECDなど)で同じ指標・同じ対象期間の値が公表されたものだけを自動で反映します(主要な雇用・物価・GDPが対象。公表から最大数時間遅れることがあります)。${stale}${st && !st.ok ? ' <span class="badge stale">最新の取得に失敗(前回分を表示)</span>' : ""}</p></div>`;
}

function renderInd() {
  const inds = S.data.indicators;
  const byC = {};
  for (const [k, v] of Object.entries(inds)) {
    if (!inCountry(v.country) || (S.impOnly && !v.important)) continue;
    (byC[v.country] ||= []).push([k, v]);
  }
  $("#ind-tables").innerHTML = calendarHtml() + CODES.filter((c) => byC[c]).map((c) => `<div class="card"><h3 class="country-h"><span class="cc">${cname(c)}</span></h3><div class="tbl"><table><thead><tr><th>指標</th><th class="n">最新値</th><th class="n">前回</th><th class="n">変化</th><th>対象期間</th><th class="n">1年前</th><th>2年の推移</th><th>取得元</th></tr></thead><tbody>${
    byC[c].map(([k, v]) => {
      const sm = summarize(v.series), dec = v.decimals;
      const nm = `${v.important ? '<span class="star" title="重要指標(10年表示あり)">★</span> ' : ""}${esc(v.name)}`;
      if (!sm) return `<tr class="fail click" data-k="${k}"><td>${nm}</td><td colspan="7">取得できていません</td></tr>`;
      return `<tr class="click ${S.sel.ind === k ? "sel" : ""}" data-k="${k}"><td>${nm}</td><td class="n"><b>${fmt(sm.value, dec)}</b> <small>${esc(v.unit)}</small></td><td class="n">${fmt(sm.prev, dec)}</td><td class="n">${chg(sm.change, dec)}</td><td>${periodLabel(sm.date, v.freq)}${staleMark(sm.date, v.freq)}</td><td class="n">${fmt(yearAgo(v.series), dec)}</td><td style="width:110px;min-width:90px"><div style="height:24px">${sparkline(v.series)}</div></td><td class="src">${esc(v.src)}${v.fallback_used ? "(代替)" : ""}</td></tr>`;
    }).join("")
  }</tbody></table></div></div>`).join("") || '<div class="card empty">該当する指標がありません</div>';
  $("#ind-tables").querySelectorAll("td svg").forEach((s) => { s.style.width = "100%"; s.style.height = "24px"; });
  bindRows("#ind-tables", "ind", renderInd);
  const keys = Object.keys(inds).filter((k) => inCountry(inds[k].country) && (!S.impOnly || inds[k].important));
  if (!keys.includes(S.sel.ind) && keys.length) S.sel.ind = keys[0];
  const v = inds[S.sel.ind];
  if (!v) { $("#ind-detail").innerHTML = ""; return; }
  detailPanel($("#ind-detail"), "ind", {
    title: `${cname(v.country)} ${v.name}`, series: v.series || [], dec: v.decimals, unit: v.unit, freq: v.freq,
    allow10: v.important, src: v.src ? v.src + (v.fallback_used ? "(代替)" : "") : "", note: v.src_id ? `系列: ${v.src_id}` : "",
    histLabel: v.freq === "D" ? "日付" : "対象期間",
  });
}

function newsTime(t) {
  if (!t) return "";
  const d = new Date(t); if (isNaN(d)) return "";
  return d.toLocaleString("ja-JP", { timeZone: "Asia/Tokyo", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
}
function newsItems(limit, filtered = false) {
  const q = filtered ? ($("#news-q")?.value || "").toLowerCase() : "", kind = filtered ? ($("#news-kind")?.value || "") : "";
  return (S.data.news || []).filter((n) => n && n.title && inCountry(n.country) && (!kind || n.tier === kind) && (!q || `${n.title_ja || ""} ${n.title}`.toLowerCase().includes(q))).slice(0, limit);
}
function safeUrl(u) { return /^https?:\/\//i.test(String(u || "")) ? String(u) : ""; }
const HAS_JA = /[\u3040-\u30ff\u3400-\u9fff]/;
function newsHtml(items) {
  return items.map((n) => {
    const ja = n.title_ja || n.title;
    const untranslated = !n.title_ja && !HAS_JA.test(n.title);
    const orig = n.mt && n.title_ja && n.title_ja !== n.title ? `<div class="orig">原文: ${esc(n.title)}</div>` : "";
    const mark = n.mt ? ' <span class="badge" title="機械翻訳です。正確な内容は原文(リンク先)で確認してください">機械翻訳</span>'
      : untranslated ? ' <span class="badge stale" title="翻訳できなかったため原文のまま表示しています">原文のまま</span>' : "";
    return `<div class="item"><div class="t">${newsTime(n.time)}</div><a class="title" href="${esc(safeUrl(n.link))}" target="_blank" rel="noopener noreferrer">${esc(ja)}</a>${orig}<div class="by"><span class="cc">${esc(cname(n.country))}</span> ${esc(n.source)} <span class="badge ${n.tier === "一次" ? "p1" : ""}">${esc(n.tier)}</span>${mark}</div></div>`;
  }).join("") || '<div class="empty">該当するニュースがありません</div>';
}
function renderNews() { $("#news-list").innerHTML = newsHtml(newsItems(300, true)); }

function renderStatus() {
  const st = Object.entries(S.data.status || {}).sort((a, b) => (a[1].ok - b[1].ok) || a[0].localeCompare(b[0], "ja"));
  const ok = st.filter((x) => x[1].ok).length;
  $("#st-sum").textContent = `成功 ${ok} / ${st.length}`;
  $("#status-table").innerHTML = `<table><thead><tr><th>項目</th><th>結果</th><th>時刻(JST)</th><th>詳細</th></tr></thead><tbody>${
    st.map(([n, s]) => `<tr><td>${esc(n)}</td><td class="${s.ok ? "ok" : "ng"}">${s.ok ? "✓ 成功" : "✕ 失敗"}</td><td>${esc(s.time)}</td><td class="src" style="white-space:normal;max-width:700px">${esc(s.msg)}</td></tr>`).join("")
  }</tbody></table>`;
}

/* ------------------------------------------------------------ 国債(10年債利回り) */
const isDailySeries = (s) => s && s.length > 1 && (Date.parse(s[s.length - 1][0]) - Date.parse(s[s.length - 2][0])) / 864e5 <= 10;

// 当日値(CNBC・日中)があればそれを、なければ日次の最新値を返す
function bondNow(e) {
  const sm = summarize(e.series), lv = e.live;
  if (lv && lv.value != null && sm) {
    const day = lv.time ? new Date(lv.time * 1000).toLocaleString("ja-JP", { timeZone: "Asia/Tokyo", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "";
    return { value: lv.value, change: lv.prev != null ? lv.value - lv.prev : null, label: "当日 " + day, live: true };
  }
  if (!sm) return null;
  return { value: sm.value, change: isDailySeries(e.series) ? sm.change : null, label: sm.date, live: false };
}

function renderBonds() {
  const B = S.data.bonds || {};
  const ids = CODES.filter((c) => B[c] && inCountry(c));
  $("#bond-table").innerHTML = `<table><thead><tr><th>国</th><th class="n">利回り(%)</th><th class="n">前日比(%ポイント)</th><th>日付</th><th>取得元</th></tr></thead><tbody>${
    ids.map((c) => {
      const e = B[c], sm = summarize(e.series);
      if (!sm) return `<tr class="fail click ${S.sel.bonds === c ? "sel" : ""}" data-k="${c}"><td><b>${cname(c)}</b></td><td colspan="4">取得できていません(データ取得状況タブを参照)</td></tr>`;
      const daily = isDailySeries(e.series), nw = bondNow(e);
      return `<tr class="click ${S.sel.bonds === c ? "sel" : ""}" data-k="${c}"><td><b>${cname(c)}</b></td><td class="n"><b>${fmt(nw.value, 3)}</b></td><td class="n">${nw.change != null ? chg(nw.change, 3) : '<span class="flat">日次なし</span>'}</td><td>${nw.label}${daily || nw.live ? "" : ' <span class="badge stale" title="日次の取得元が使えず月次データです">月次</span>'}${nw.live ? ` <small class="muted">(確定値 ${sm.date}: ${fmt(sm.value, 3)})</small>` : ""}</td><td class="src">${srcBadge(e.src)}${e.fallback_used ? "(代替)" : ""}${nw.live ? ` <span class="badge">当日=${esc(e.live.src || "二次(CNBC)")}</span>` : ""}</td></tr>`;
    }).join("") || '<tr><td colspan="5" class="empty">該当するデータがありません</td></tr>'
  }</tbody></table><p class="src">「当日」と日次の利回りは CNBC(二次・市場の利回り)の値で、データ更新のたびに最新になります(取得できない国は各国の公式統計など)。前日比は前営業日終値からの利回りの差(%ポイント。0.010=1bp)です。CNBC が取れない国は公式統計・Stooq または月次データで代替し、その旨を表示します。</p>`;
  bindRows("#bond-table", "bonds", renderBonds);

  // 過去20日: 各国の直近20営業日の日付を集め、新しい順に20行
  const per = {};
  for (const c of ids) {
    const s = B[c].series || [];
    if (!isDailySeries(s)) continue;
    const m = new Map();
    s.forEach((p, i) => m.set(p[0], { v: p[1], d: i > 0 ? p[1] - s[i - 1][1] : null }));
    per[c] = { m, dates: s.slice(-20).map((p) => p[0]) };
  }
  const days = [...new Set(Object.values(per).flatMap((x) => x.dates))].sort().reverse().slice(0, 20);
  const dc = ids.filter((c) => per[c]);
  $("#bond-days").innerHTML = dc.length ? `<table><thead><tr><th>日付</th>${dc.map((c) => `<th class="n">${cname(c)}</th>`).join("")}</tr></thead><tbody>${
    (dc.some((c) => B[c].live) ? [`<tr class="hi"><td><b>当日(日中値)</b></td>${dc.map((c) => { const nw = B[c].live ? bondNow(B[c]) : null; return nw ? `<td class="n"><b>${fmt(nw.value, 3)}</b><br><small>${chg(nw.change, 3)}</small></td>` : '<td class="n muted">-</td>'; }).join("")}</tr>`] : []).concat(days.map((d) => `<tr><td>${d}</td>${dc.map((c) => { const x = per[c].m.get(d); return x && per[c].dates.includes(d) ? `<td class="n"><b>${fmt(x.v, 3)}</b><br><small>${chg(x.d, 3)}</small></td>` : '<td class="n muted">-</td>'; }).join("")}</tr>`)).join("")
  }</tbody></table><p class="src">数値=利回り(%)、下段=前日比(%ポイント)。休場日などで値がない日は「-」です。</p>` : '<div class="empty">日次データがありません</div>';

  if (!ids.includes(S.sel.bonds)) S.sel.bonds = ids.length ? ids[0] : null;
  const e = B[S.sel.bonds] || {}, s = e.series || [];
  const panel = (box, id, label, yrs) => {
    const vis = cutYears(s, yrs), sm = summarize(s);
    if (!sm || vis.length < 2) { $(box).innerHTML = `<h2>${label}</h2><div class="empty">データがありません</div>`; return; }
    const v = vis.map((p) => p[1]);
    $(box).innerHTML = `<h2>${cname(S.sel.bonds)} 10年国債利回り <small>${label}</small></h2>
      <div class="kpis"><div>最新<b>${fmt(sm.value, 3)}%</b></div><div>期間内 高値 / 安値<b>${fmt(Math.max(...v), 3)} / ${fmt(Math.min(...v), 3)}</b></div><div>期間の変化<b>${chg(sm.value - vis[0][1], 3)}</b></div></div>
      <div class="chart" id="${id}"></div><div class="src" style="margin-top:6px">${pngBtn(id, cname(S.sel.bonds) + " 10年国債利回り " + label)} 取得元: ${srcBadge(e.src)}${yrs > 2 ? " ※1年より前は週ごとの最終値" : ""}</div>`;
    mountChart($("#" + id), vis, { dec: 3, unit: "%", freq: "D", id, title: label });
    bindPng($(box));
  };
  panel("#bond-c20", "bond20", "過去20年の推移", 20);
  panel("#bond-c1", "bond1", "過去1年の推移", 1);
  renderDiffs(); renderCurves();
}

function renderOverview() {
  const box = $("#tab-overview");
  const fx = fxRows();
  const tiles = fx.map((r) => `<div class="tile" data-go="fx" data-k="${r.p}"><div class="name"><span>${pairHtml(r.p)}</span><span>過去2年</span></div><div class="val">${fmt(r.last, r.dec)}</div><div class="chg">${chg(r.d, r.dec)} ${r.pct != null ? `<span class="${dir(r.pct)}">(${fmt(r.pct, 2, true)}%)</span>` : ""}</div>${sparkline(r.e.series)}</div>`).join("");
  const st = Object.entries(S.data.stocks).filter(([, e]) => inCountry(e.country)).map(([k, e]) => {
    const sm = summarize(e.series); if (!sm) return "";
    const pct = sm.prev ? (sm.change / sm.prev) * 100 : null;
    return `<div class="tile" data-go="stocks" data-k="${k}"><div class="name"><span>${esc(e.name)}</span><span>${cname(e.country)}</span></div><div class="val">${fmt(sm.value)}</div><div class="chg">${chg(pct, 2, "%")} <span class="muted" style="font-weight:normal">${sm.date}</span></div>${sparkline(e.series)}</div>`;
  }).join("");
  // 主要指標マトリクス
  const cols = [["UNEMP", "失業率"], ["CPI", "物価(前年比)"], ["GDP", "実質GDP"], ["RATE", "政策金利"]];
  const mrows = CODES.filter(inCountry).map((c) => `<tr><td><b>${cname(c)}</b></td>${cols.map(([s]) => {
    const k = `${c}_${s}`, v = S.data.indicators[k], sm = v && summarize(v.series);
    if (!sm) return `<td class="n muted">-</td>`;
    return `<td class="n click" data-go="ind" data-k="${k}" style="cursor:pointer"><b>${fmt(sm.value, v.decimals)}</b>%<br><small>${chg(sm.change, v.decimals)} ・ ${periodLabel(sm.date, v.freq)}${staleMark(sm.date, v.freq)}</small></td>`;
  }).join("")}${(() => {
    const e = (S.data.bonds || {})[c], nw = e && bondNow(e);
    if (!nw) return '<td class="n muted">-</td>';
    return `<td class="n click" data-go="bonds" data-k="${c}" style="cursor:pointer"><b>${fmt(nw.value, 3)}</b>%<br><small>${nw.change != null ? chg(nw.change, 3) : "月次"} ・ ${nw.label}</small></td>`;
  })()}</tr>`).join("");
  box.innerHTML = `
    ${stripHtml()}${watchlistHtml()}
    <div class="card"><h2>為替 <small>現在値と過去2年の推移・クリックで詳細</small></h2><div class="grid">${tiles}</div></div>
    <div class="card"><h2>主要経済指標 <small>各国の最新値・前回比/クリックでチャート</small></h2><div class="tbl"><table><thead><tr><th>国</th>${cols.map(([, n]) => `<th class="n">${n}</th>`).join("")}<th class="n">10年債利回り</th></tr></thead><tbody>${mrows}</tbody></table></div>
      <p class="src">GDPは米国=前期比年率、中国=前年比、その他=前期比。フランス・ドイツの政策金利はECB預金ファシリティ金利。</p></div>
    <div class="grid2">
      <div class="card"><h2>株価指数</h2><div class="grid">${st || '<div class="empty">データなし</div>'}</div></div>
      <div class="card"><h2>最新の中銀・市場ニュース <small><a href="#" data-go="news">すべて見る</a></small></h2><div class="news">${newsHtml(newsItems(12))}</div></div>
    </div>`;
  box.querySelectorAll("[data-go]").forEach((el) => {
    const go = (ev) => { ev.preventDefault(); const t = el.dataset.go; if (el.dataset.k) S.sel[t] = el.dataset.k; setTab(t); };
    if (el.tagName !== "A") { el.tabIndex = 0; el.setAttribute("role", "button"); el.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") go(ev); }); }
    el.addEventListener("click", go);
  });
}

function bindRows(sel, key, rerender) {
  $(sel).querySelectorAll("tr[data-k]").forEach((tr) => {
    const go = () => { S.sel[key] = tr.dataset.k; rerender(); };
    tr.tabIndex = 0; tr.setAttribute("aria-selected", tr.classList.contains("sel") ? "true" : "false");
    tr.addEventListener("click", go);
    tr.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); go(); } });
  });
}

/* ------------------------------------------------------------ 全体 */
const RENDER = { overview: renderOverview, fx: renderFx, stocks: renderStocks, cm: renderCommodities, ind: renderInd, bonds: renderBonds, markets: renderMarkets, cb: renderMeetings, news: renderNews, status: renderStatus };
function render() {
  if (!S.data) return;
  charts.clear();
  S.renderFailed = false;
  const opened = [...document.querySelectorAll(".tab.on details")].map((d) => d.open);
  const fa = document.activeElement, fkey = fa && fa !== document.body ? (fa.id ? "#" + fa.id : fa.closest && fa.closest("tr[data-k]") ? `tr[data-k="${fa.closest("tr[data-k]").dataset.k}"]` : null) : null;
  try { RENDER[S.tab](); $("#render-err")?.setAttribute("hidden", ""); }
  catch (e) {
    S.renderFailed = true; console.error(e);
    const el = $("#render-err"); if (el) { el.hidden = false; el.textContent = "このタブの表示中にエラーが発生しました(" + e.message + ")。データの一部が欠けている可能性があります。次回の更新で直ることがあります。"; }
  } finally {
    document.querySelectorAll(".tab.on details").forEach((d, i) => { if (opened[i]) d.open = true; });
    if (fkey) { try { document.querySelector(".tab.on " + fkey)?.focus({ preventScroll: true }); } catch { /* ignore */ } }
  }
}
function normalize(js) {
  for (const k of ["fx", "stocks", "commodities", "indicators", "bonds", "curves", "cot", "markets", "status"]) if (!js[k] || typeof js[k] !== "object") js[k] = {};
  for (const k of ["news", "meetings", "fx_pairs", "commodity_ids"]) if (!Array.isArray(js[k])) js[k] = [];
  if (!js.calendar || typeof js.calendar !== "object" || Array.isArray(js.calendar)) js.calendar = null;
  if (!js.countries || typeof js.countries !== "object") js.countries = {};
  if (!js.fx_country || typeof js.fx_country !== "object") js.fx_country = {};
  return js;
}

function setTab(t) {
  S.tab = t;
  document.querySelectorAll("#tabs button").forEach((b) => { b.classList.toggle("on", b.dataset.tab === t); b.setAttribute("aria-pressed", b.dataset.tab === t ? "true" : "false"); });
  document.querySelectorAll(".tab").forEach((s) => s.classList.toggle("on", s.id === "tab-" + t));
  history.replaceState(null, "", "#" + t);
  render(); scrollTo({ top: 0 });
}

function renderCountries() {
  const list = [["ALL", "すべて"], ...CODES.map((c) => [c, cname(c)])];
  $("#countries").innerHTML = list.map(([c, n]) => `<button data-c="${c}" aria-pressed="${S.country === c}" class="${S.country === c ? "on" : ""}">${n}</button>`).join("");
  $("#countries").querySelectorAll("button").forEach((b) => b.addEventListener("click", () => { S.country = b.dataset.c; renderCountries(); render(); }));
}

async function load(force = false) {
  let js;
  try {
    const r = await fetch(`${DATA_URL}?t=${Date.now()}`, { cache: "no-store" });
    if (!r.ok) throw new Error("HTTP " + r.status);
    js = normalize(await r.json());
  } catch (e) {
    $("#notice").hidden = false;
    $("#notice").textContent = "データを読み込めませんでした(" + e.message + ")。初回はデータの準備に数分かかります。しばらくして再読み込みしてください。";
    S.nextAt = Date.now() + REFRESH_MS;
    return;
  }
  const unchanged = !force && S.data && S.data.generated === js.generated && !S.renderFailed;
  S.data = js;
  $("#notice").hidden = true;
  const g = new Date(S.data.generated);
  const ageMin = (Date.now() - g) / 60000;
  $("#updated").innerHTML = `データ取得: <b>${isNaN(g) ? "-" : g.toLocaleString("ja-JP", { timeZone: "Asia/Tokyo", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" })}</b>`;
  if (ageMin > 120) { $("#notice").hidden = false; $("#notice").textContent = `データが ${Math.round(ageMin / 60)} 時間更新されていません。GitHub の Actions(自動取得)が停止している可能性があります。`; }
  const ae = document.activeElement, typing = ae && /^(INPUT|SELECT|TEXTAREA)$/.test(ae.tagName) && ae.id !== "imp-only" && ae.closest(".tab");
  if (!unchanged && !typing) { renderCountries(); render(); } else if (!unchanged) S.renderFailed = true;   // 入力中は再描画を見送り、次回に回す
  try { checkAlerts(); } catch (e) { console.error(e); }
  S.nextAt = Date.now() + REFRESH_MS;
}

function tick() {
  tickStrip(); checkEventAlerts();
  const ms = S.nextAt - Date.now();
  if (ms <= 0 && !document.hidden) load();
  const m = Math.max(0, Math.floor(ms / 60000)), s = Math.max(0, Math.floor((ms % 60000) / 1000));
  $("#countdown").textContent = `次の自動更新まで ${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function initTheme() {
  const saved = (() => { try { return localStorage.getItem("theme"); } catch { return null; } })();
  if (saved) document.documentElement.dataset.theme = saved;
  $("#theme").addEventListener("click", () => {
    const cur = document.documentElement.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    const nx = cur === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = nx;
    try { localStorage.setItem("theme", nx); } catch { /* ignore */ }
    render();
  });
}

document.addEventListener("DOMContentLoaded", () => {
  initTheme();
  document.querySelectorAll("#tabs button").forEach((b) => b.addEventListener("click", () => setTab(b.dataset.tab)));
  $("#reload").addEventListener("click", () => load(true));
  $("#print").addEventListener("click", () => window.print());
  $("#imp-only").addEventListener("change", (e) => { S.impOnly = e.target.checked; render(); });
  $("#news-q").addEventListener("input", renderNews);
  $("#news-kind").addEventListener("change", renderNews);
  // 非表示(別タブ・最小化)の間は更新せず、戻った時に期限切れなら更新
  document.addEventListener("visibilitychange", () => { if (!document.hidden && Date.now() >= S.nextAt) load(); });
  const h = location.hash.slice(1); if (Object.hasOwn(RENDER, h)) S.tab = h;
  addEventListener("hashchange", () => { const t = location.hash.slice(1); if (Object.hasOwn(RENDER, t) && t !== S.tab) setTab(t); });
  setTab(S.tab);
  load();
  setInterval(tick, 1000);
});
