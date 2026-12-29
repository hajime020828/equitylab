/* BasketLab — main app. The universe is fetched once at start-up; search / screening / build all run instantly on the client.
   Only the analysis goes to the server (numpy). */
'use strict';
const $ = (s, r) => (r || document).querySelector(s);
const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

// ───────── Formatting ─────────
const _nf = {};
const nf = (d) => _nf[d] || (_nf[d] = new Intl.NumberFormat('en-US', { minimumFractionDigits: d, maximumFractionDigits: d }));
const f = (v, d = 0) => (v == null ? '–' : nf(d).format(v));
const fs = (v, d = 2) => (v == null ? '–' : (v > 0 ? '+' : '') + nf(d).format(v));
const cls = (v) => (v > 0 ? 'up' : v < 0 ? 'dn' : '');
function yenParts(v) {            // [number part, unit part] e.g. ['¥45.6', 'bn']; minus sign goes before the yen sign
  if (v == null) return ['–', ''];
  const a = Math.abs(v), s = v < 0 ? '-¥' : '¥';
  if (a >= 1e12) return [s + f(a / 1e12, 2), 'tn'];
  if (a >= 1e9) return [s + f(a / 1e9, 1), 'bn'];
  return [s + f(a / 1e6, 1), 'mn'];
}
const yen = (v) => yenParts(v).join('');

// ───────── State ─────────
const DEF = {
  name: '', unit: 'weight', notional: 1000, rows: [], bench: 'TPX Index', period: 252, part: 0.1, to: '', wat: 'latest', leg: 'net', tab: 'ov', atab: 'list',
  b: { univ: 'topix', excl: '', sectors: [], rng: {}, sort: 'mcap', dir: -1, top: 30, wt: 'equal', notional: 1000, maxw: '', maxadv: '', lot: true },
  sort: { k: 'w', d: -1 }, hview: 'trade', cmp: [], wdate: '',
};
let S = JSON.parse(JSON.stringify(DEF));
try { const s = JSON.parse(localStorage.getItem('bl.state') || 'null'); if (s) S = Object.assign(S, s, { b: Object.assign(S.b, s.b || {}) }); } catch (e) { /* first run */ }
if (!S.v2) { S.atab = 'list'; S.v2 = 1; }          // the basket list became the first pane
const persist = () => { try { localStorage.setItem('bl.state', JSON.stringify(S)); } catch (e) { /* quota */ } };
let U = null, C = null, IX = {}, A = null, seq = 0, dirty = {}, holdQ = '', SAVED = [], REB = null;
const HOLD_STEP = 80, ED_STEP = 150;          // long lists are drawn a screenful at a time; the rest is added as the list is scrolled
let edN = ED_STEP, edStale = false;
const SCR = {};                                // scroll position of each tab
const COLL = new Intl.Collator('en');
const TABS = ['ov', 'hold', 'exp', 'liq', 'risk', 'perf', 'reb', 'mkt', 'idea'];
const CH = {};
const BW_SRC = { index_shares: 'index shares × close', topixweight_csv: 'JPX published CSV (price-adjusted)', mcap_proxy: 'mkt cap proxy (rough)' };

function toast(msg, ms) { const t = $('#toast'); t.textContent = msg; t.classList.add('on'); clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.remove('on'), ms || 1800); }
function normCode(s) {
  s = String(s || '').trim().toUpperCase();
  const m = s.match(/^([0-9A-Z]{4,5})/); if (!m) return s;
  let c = m[1]; if (c.length === 5 && c.endsWith('0') && IX[c.slice(0, 4)] != null) c = c.slice(0, 4);
  return c;
}

// ───────── Analysis call ─────────
let atimer = 0;
function schedule(ms = 140) { clearTimeout(atimer); atimer = setTimeout(analyze, ms); persist(); }
// The basket's own weights date (Weights as of → Date). It is part of the basket: saved with it and restored when it is opened.
const asofOf = () => (S.unit !== 'shares' && S.wat === 'date' && S.wdate ? S.wdate : '');
function reqBody() {
  const k = S.unit === 'jpy' ? 1e6 : 1;
  const positions = S.rows.filter((r) => r.c).map((r) => { const v = parseFloat(String(r.v).replace(/,/g, '')); return [r.c, isFinite(v) ? v * k : null]; });
  return { positions, unit: S.unit, notional: (+S.notional || 0) * 1e6, bench: S.bench, period: +S.period, part: +S.part, start: S.from || '', end: S.to || '', at: S.wat === 'start' ? 'start' : '', asof: asofOf(), leg: S.leg && S.leg !== 'net' ? S.leg : '' };
}
async function analyze() {
  const my = ++seq, t0 = performance.now();
  let res;
  try {
    const r = await fetch('api/analyze', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(reqBody()) });
    res = await r.json();
  } catch (e) { $('#st1').textContent = 'Cannot connect to server'; return; }
  if (my !== seq) return;
  if (res.error) { $('#st1').textContent = 'Error: ' + res.error; return; }
  A = res.empty ? null : res;
  $('#st1').innerHTML = res.empty ? '' : `Analysis <b>${res.ms.toFixed(1)} ms</b> · round trip <b>${(performance.now() - t0).toFixed(0)} ms</b>`;
  renderWarn(res); renderDesc(); renderLegbar(); renderKpis(); dirty = { ov: 1, hold: 1, exp: 1, liq: 1, risk: 1, perf: 1, reb: 1 }; renderTab(); renderRail();
  if (A && pendingOpt) { const q = pendingOpt; pendingOpt = null; window.runOptLink(q); }
  if (A && pendingStock) { const c = pendingStock; pendingStock = null; openStock(c, A.rows.code.slice()); } else if (STK.code) openStock(STK.code);
}

// ───────── KPI / warnings ─────────
function renderWarn(res) {
  const w = [];
  if (res.unknown && res.unknown.length) w.push(`No data: ${res.unknown.slice(0, 12).map(esc).join(', ')}${res.unknown.length > 12 ? ` +${res.unknown.length - 12} more` : ''}`);
  if (res.short_hist && res.short_hist.length) w.push(`Listed mid-period (zero contribution before listing): ${res.short_hist.slice(0, 8).join(', ')}${res.short_hist.length > 8 ? ` +${res.short_hist.length - 8} more` : ''}`);
  if (res.equal) w.push('Quantities blank — equal weight assumed');
  const wn = res.win;
  if (wn && wn.based) w.push(`Weights as of ${wn.asof || wn.start}: shares fixed at that day's closes and held. Holdings, risk and liquidity show those shares at the latest prices`
    + (wn.asof_i != null ? `. On the performance chart the part before ${wn.asof} is a look-back with those shares` : '')
    + (wn.asof_early ? `. The date asked for is before the data begins, so the first day of the data is used` : ''));
  if (wn && wn.ended) w.push(`Performance window ends ${wn.end}; everything else is as of ${res.asof}`);
  if (res.bench_has_w === false) w.push(`${esc(res.bench_name)} has no constituent weights; sector, factor and risk decomposition are compared against ${esc(res.bench_w)}`);
  const el = $('#warn'); el.style.display = w.length ? 'block' : 'none'; el.innerHTML = w.length ? '<b>Note</b>' + w.join(' / ') : '';
}
function renderKpis() {
  const el = $('#kpis');
  if (!A) { el.innerHTML = ''; return; }
  const k = A.kpi, bn = A.bench_name, ls = k.n_short > 0;
  const g = yenParts(k.gross), c = yenParts(k.cost_jpy), v = yenParts(k.var95);
  const T = (t, val, unit, sub, c2) => `<div class="kpi"><div class="t">${t}</div><div class="v ${c2 || ''}">${val}<small>${unit || ''}</small></div><div class="s">${sub || ''}</div></div>`;
  el.innerHTML =
    T(ls ? 'Gross notional' : 'Notional', g[0], g[1], ls ? `Net ${yen(k.net)}` : `Wtd avg mkt cap ${yen(k.mcap_w)}`) +
    T('# Names', f(k.n), '', ls ? `L ${k.n_long} / S ${k.n_short} · eff. N ${f(k.eff_n, 1)}` : `Eff. N ${f(k.eff_n, 1)} · top 10 ${f(k.top10, 1)}%`) +
    T(`Beta <span class="dim">vs ${bn}</span>`, f(k.beta, 2), '', `${A.params.lookback}d regression · corr ${f(k.corr, 2)}`) +
    T('Est. vol (ann.)', f(k.vol, 1), '%', `TE ${f(k.te, 2)}% · VaR95 ${v.join('')}`) +
    T('Wtd avg %ADV', f(k.padv_w, 1), '%', `Max ${f(k.padv_max, 1)}% · median ${f(k.padv_med, 1)}%`) +
    T(`Days to complete <span class="dim">${Math.round(A.params.part * 100)}% part.</span>`, k.days100 == null ? '60+' : f(k.days100), 'd', `90% in ${k.days90 == null ? '60+' : k.days90}d · day 1 ${f(k.day1, 0)}%`) +
    T('Est. cost <span class="dim">indicative</span>', f(k.cost_bps, 0), 'bp', `${c.join('')} · sprd ${f(k.spread_bps, 0)} + imp ${f(k.impact_bps, 0)}`) +
    (ls ? T('Period return <span class="dim">net</span>', fs(k.bt_ret, 1), '%', A.bt.ls ? `Long ${fs(A.bt.ls.long_ret, 1)}% · short ${fs(A.bt.ls.short_ret, 1)}%` : `${bn} ${fs(k.bench_ret, 1)}%`, cls(k.bt_ret))
      : T(`Excess <span class="dim">vs ${bn}</span>`, fs(k.excess, 1), 'pt', `${BK()} ${fs(k.bt_ret, 1)}% · ${bn} ${fs(k.bench_ret, 1)}%`, cls(k.excess)));
}
// One line that says what kind of basket this is (text and tags come from the server: detail.describe)
function renderDesc() {
  const el = $('#desc'), d = A && A.desc;
  el.classList.toggle('on', !!d); if (!d) { el.innerHTML = ''; return; }
  el.innerHTML = `<b>${esc(d.head)}</b>${d.tags.map((t) => `<span>${esc(t)}</span>`).join('')}<small>tilts vs ${esc(A.bench_w)}</small>`;
}

// Long-short baskets: this bar is always there, so it is plain that the figures are those of a long-short book. It gives each leg on one
// line and switches the whole analysis between the net book, one leg as a long-only basket, and the long leg against the short leg.
// What the analysed book is called in legends and column heads: a leg view shows one leg, not the basket
const BK = () => ({ long: 'Long leg', lvs: 'Long leg', short: 'Short leg' })[A && A.legs ? A.legs.view : ''] || 'Basket';
const LEG_NOTE = {
  long: (b) => `Showing the <b>long leg only</b>, as a long-only basket vs ${b}`,
  short: (b) => `Showing the <b>short leg only</b>, as if held long, vs ${b} — a rising line is a loss for the short`,
  lvs: () => 'Showing the <b>long leg against the short leg</b>: the short leg is the benchmark, so every "active" figure is long − short',
};
function renderLegbar() {
  const el = $('#legbar'), g = A && A.legs;
  if (!g) { el.className = ''; el.innerHTML = ''; $('#benchSel').disabled = false; if (A && S.leg !== 'net') { S.leg = 'net'; persist(); } return; }
  const v = g.view || 'net';
  const one = (k, nm) => { const x = g[k]; return `<a class="lgc ${k}${v === k ? ' on' : ''}" data-v="${k}" title="Analyse the ${nm.toLowerCase()} leg on its own"><i></i><b>${nm}</b>${f(x.n)} names · ${yen(x.notional)} · β ${f(x.beta, 2)} · vol ${f(x.vol, 1)}% · <em class="${cls(x.ret)}">${fs(x.ret, 1)}%</em></a>`; };
  el.className = 'on v-' + v;
  const bs = $('#benchSel'); bs.disabled = v === 'lvs'; bs.title = v === 'lvs' ? 'The short leg is the benchmark in this view' : 'Benchmark';
  el.innerHTML = `<span class="lsb">LONG / SHORT</span>${one('long', 'Long')}${one('short', 'Short')}`
    + `<a class="lgc net${v === 'net' ? ' on' : ''}" data-v="net" title="The whole book"><b>Net</b>${yen(g.net.notional)} of ${yen(g.net.gross)} gross · β ${f(g.net.beta, 2)} · <em class="${cls(g.net.ret)}">${fs(g.net.ret, 1)}%</em></a>`
    + `<div class="sp"></div><div class="seg" id="legSeg">${[['net', 'Net'], ['long', 'Long leg'], ['short', 'Short leg'], ['lvs', 'Long vs short']].map(([k, t]) => `<button data-v="${k}" class="${v === k ? 'on' : ''}">${t}</button>`).join('')}</div>`
    + (LEG_NOTE[v] ? `<div class="lnote">${LEG_NOTE[v](esc(A.bench_name))}</div>` : '');
  $$('[data-v]', el).forEach((b) => (b.onclick = () => { if (S.leg === b.dataset.v) return; S.leg = b.dataset.v; schedule(0); }));
}

// ───────── Shared parts ─────────
const dv = (v, max) => `<div class="dv"><i class="${v >= 0 ? 'p' : 'm'}" style="width:${Math.min(50, Math.abs(v || 0) / (max || 1) * 50).toFixed(2)}%"></i></div>`;
const pb2 = (a, b, max) => `<div class="pb"><i class="a" style="width:${Math.min(100, Math.abs(a || 0) / (max || 1) * 100).toFixed(2)}%"></i><i class="b" style="width:${Math.min(100, Math.abs(b || 0) / (max || 1) * 100).toFixed(2)}%"></i></div>`;
const pb1 = (a, max) => `<div class="pb one"><i class="a" style="width:${Math.min(100, Math.abs(a || 0) / (max || 1) * 100).toFixed(2)}%"></i></div>`;
const cellBar = (v, max, hot) => `<span class="cb"><i class="${hot || ''}" style="width:${Math.min(100, Math.abs(v || 0) / (max || 1) * 100).toFixed(1)}%"></i></span>`;
const card = (span, title, sub, body, lg) => `<div class="card ${span}"><h3>${title}${sub ? `<small>${sub}</small>` : ''}${lg || ''}</h3><div class="body">${body}</div></div>`;
const xDate = (s) => s.slice(2, 7).replace('-', '/');
const pct1 = (v) => v.toFixed(1) + '%';
function chart(id, K) { const el = document.getElementById(id); if (!CH[id] || CH[id].el !== el) CH[id] = new K(el); return CH[id]; }
const rowsOf = () => A.rows.code.map((_, i) => i);
const bnName = () => A.bench_name;

const FM = () => (A && A.fm) || null;
const fmTag = (m) => (m.prelim ? ` <span class="tag w" title="Covariance estimated from ${m.n_days} business days (${m.first} to ${m.last}). Indicative until ${m.min_days}+ days are available">Indicative · ${m.n_days}d est.</span>` : '');
function fmNote(m) {
  const w = [];
  if (m.dead && m.dead.length) w.push(`${m.dead.join(', ')} not included (insufficient data)`);
  if (m.cover_spec != null && m.cover_spec < 90) w.push(`${f(100 - m.cover_spec, 0)}% of notional is outside the model estimation universe (TOPIX) — style values there are mostly missing (=0) and specific risk is proxied`);
  if (m.stale) w.push(`Model as of ${m.last} (${m.stale} business days older than prices)`);
  return w.length ? `<div class="note">${w.join(' / ')}</div>` : '';
}
const radarData = () => factorRadar(A);          // charts.js: shared with the report
// Size and Non-linear size are two parts of one bet and often offset each other: show them as one row where contributions are listed
function mergeSize(list, keys) {
  const a = list.find((x) => x.key === 'SIZE'), b = list.find((x) => x.key === 'NLSIZE');
  if (!a || !b) return list;
  const mg = Object.assign({}, a, { n: 'Size (incl. non-linear)', merged: true });
  keys.forEach((k) => { mg[k] = (a[k] || 0) + (b[k] || 0); });
  return list.filter((x) => x !== a && x !== b).concat([mg]);
}
function facBars(full) {
  const m = FM(), fa = m ? m.styles : A.factors, max = Math.max(0.5, ...fa.map((x) => Math.abs(x.a)));
  if (!full) {
    const top = fa.slice().sort((x, y) => Math.abs(y.a) - Math.abs(x.a)).slice(0, 12);
    return `<div class="bars" style="grid-template-columns:fit-content(60%) 1fr 46px">` +
      top.map((x) => `<div class="l" title="${esc(x.desc)}">${x.name}</div>${dv(x.a, max)}<div class="n ${cls(x.a)}">${fs(x.a, 2)}</div>`).join('') + '</div>';
  }
  const rmax = m ? Math.max(1, ...fa.map((x) => Math.abs(x.rc || 0))) : 1;
  const lead = m ? mergeSize(fa.map((x) => ({ key: x.key, n: x.name, rc: x.rc || 0 })), ['rc']).filter((x) => Math.abs(x.rc) >= 3).sort((x, y) => Math.abs(y.rc) - Math.abs(x.rc)).slice(0, 3) : [];
  return (lead.length ? `<div class="note" style="margin:0 0 8px">Tilts that drive tracking error: ${lead.map((x) => `<b>${esc(x.n)}</b> ${f(x.rc, 0)}%`).join(' · ')} of TE² (styles ${f(m.share.style, 0)}%, industries ${f(m.share.ind, 0)}%, stock-specific ${f(m.share.spec, 0)}%). A large tilt on a quiet factor matters less than a small one on a volatile factor.</div>` : '') +
    `<div class="bars" style="grid-template-columns:minmax(110px,1.1fr) 52px 52px 1.3fr 52px${m ? ' 0.7fr 46px 62px' : ''}"><div class="h">Factor</div><div class="h n">${BK()}</div><div class="h n">Bench</div><div class="h">Active (σ)</div><div class="h n"></div>${m ? '<div class="h" title="Share of tracking-error variance that comes from this tilt (covariances with the other tilts included); negative = it offsets other tilts">Share of TE²</div><div class="h n">%</div><div class="h n" title="Annualized volatility of the factor\'s own return">Factor vol%</div>' : ''}` +
    fa.map((x) => `<div class="l">${x.name} <span class="dim" style="font-size:11px">${esc(x.desc)}</span></div><div class="n">${fs(x.p, 2)}</div><div class="n dim">${fs(x.b, 2)}</div>${dv(x.a, max)}<div class="n ${cls(x.a)}">${fs(x.a, 2)}</div>${m ? `${dv(x.rc || 0, rmax)}<div class="n">${f(x.rc, 1)}</div><div class="n dim">${f(x.fvol, 1)}</div>` : ''}`).join('') + '</div>' + (m ? fmNote(m) : '');
}
// Factor model: risk decomposition (Risk tab) / attribution (Performance tab)
function fmRiskCards() {
  const m = FM(); if (!m) return '';
  const k = A.kpi, sh = m.share;
  const st = [['TE (model)', f(m.te, 2) + ' %'], ['&nbsp;&nbsp;of which factor', `${f(m.te_factor, 2)} % · ${f(sh.factor, 0)}%`], ['&nbsp;&nbsp;of which specific', `${f(m.te_spec, 2)} % · ${f(sh.spec, 0)}%`],
    ['TE (sample, ref.)', f(k.te, 2) + ' %'], ['Total risk model / sample', `${f(m.vol, 1)} % / ${f(k.vol, 1)} %`], ['Model coverage (% notional)', f(m.cover_spec, 0) + ' %']];
  const gr = [['Style', sh.style], ['Industry', sh.ind], ['Market (net)', sh.mkt], ['Stock-specific', sh.spec]], gmax = Math.max(1, ...gr.map((g) => Math.abs(g[1] || 0)));
  const all = mergeSize(m.styles.map((x) => ({ key: x.key, n: x.name, t: x.desc, a: fs(x.a, 2), rc: x.rc })), ['rc']).map((x) => (x.merged ? Object.assign(x, { t: 'Size and Non-linear size together' }) : x)).concat(m.inds.map((x) => ({ n: x.k, t: 'Industry', a: fs(x.a, 1) + '%', rc: x.rc })));
  const top = all.filter((x) => x.rc).sort((x, y) => Math.abs(y.rc) - Math.abs(x.rc)).slice(0, 12), tmax = Math.max(1, ...top.map((x) => Math.abs(x.rc)));
  const smax = Math.max(1, ...m.spec_top.map((x) => x.rc));
  const vsT = `vs ${esc(A.bench_w)}`;
  return card('c4', `Factor risk decomposition${fmTag(m)}`, vsT,
      `<div class="stats">${st.map((x) => `<span>${x[0]}</span><b>${x[1]}</b>`).join('')}</div>
       <div class="bars" style="grid-template-columns:100px 1fr 46px;margin-top:12px"><div class="h">TE² breakdown</div><div class="h"></div><div class="h n">%</div>${gr.map((g) => `<div class="l">${g[0]}</div>${dv(g[1], gmax)}<div class="n">${f(g[1], 1)}</div>`).join('')}</div>${fmNote(m)}`) +
    card('c4', 'Top factors by TE contribution', '% of TE² · negative = reduces variance',
      top.length ? `<div class="bars" style="grid-template-columns:fit-content(50%) 1fr 54px 52px"><div class="h"></div><div class="h"></div><div class="h n">Contrib%</div><div class="h n">Active</div>${top.map((x) => `<div class="l" title="${esc(x.t)}">${esc(x.n)}</div>${dv(x.rc, tmax)}<div class="n">${f(x.rc, 1)}</div><div class="n dim">${x.a}</div>`).join('')}</div>` : '<span class="dim">No active risk (identical to benchmark)</span>') +
    card('c4', 'Top stock-specific risk', '% of TE² · includes benchmark names not held',
      m.spec_top.length ? `<div class="bars" style="grid-template-columns:fit-content(45%) 1fr 54px 52px 52px"><div class="h"></div><div class="h"></div><div class="h n">Contrib%</div><div class="h n">Active%</div><div class="h n">Spec σ%</div>${m.spec_top.map((x) => `<div class="l" data-code="${x.code}" title="${x.code} ${esc(x.name)}${x.held === false ? ' — not held: being absent from a benchmark name is active risk too' : ''}">${esc(x.name)}${x.held === false ? ' <span class="dim" style="font-size:11px">not held</span>' : ''}</div>${pb1(x.rc, smax)}<div class="n">${f(x.rc, 1)}</div><div class="n ${cls(x.a)}">${fs(x.a, 2)}</div><div class="n dim">${f(x.s, 0)}</div>`).join('')}</div>` : '<span class="dim">–</span>');
}
const ATTR = [['style', 'Style', '--accent'], ['ind', 'Industry', '--c2'], ['spec', 'Specific & other', '--c3'], ['mkt', 'Market (net)', '--bench']];
function fmAttrCards() {
  const m = FM(); if (!m) return '';
  const a = m.attr;
  if (!a) return card('c12', 'Excess return attribution', '', `<span class="dim">${esc(m.attr_note || '–')}</span>`);
  const rows = [{ n: 'Market (net)', v: a.mkt, g: 1 }].concat(mergeSize(a.styles.map((x) => ({ key: x.key, name: x.name, v: x.v || 0 })), ['v']).map((x) => (x.merged ? Object.assign(x, { name: x.n }) : x)).filter((x) => x.v).sort((x, y) => Math.abs(y.v) - Math.abs(x.v)).slice(0, 9).map((x) => ({ n: x.name, v: x.v })));
  const shown = rows.slice(1).reduce((q, x) => q + x.v, 0);
  rows.push({ n: 'Other styles', v: a.style - shown, dim: 1 }, { n: 'Industry total', v: a.ind, g: 1 }, { n: 'Specific & other', v: a.spec, g: 1 });
  const max = Math.max(0.01, ...rows.map((x) => Math.abs(x.v)));
  const it = a.inds.filter((x) => x.v).sort((x, y) => Math.abs(y.v) - Math.abs(x.v)).slice(0, 8), imax = Math.max(0.01, ...it.map((x) => Math.abs(x.v)));
  const lg = `<span class="seg" id="attrSeg">${[['grp', 'Factor groups'], ['style', 'Styles'], ['ind', 'Industries']].map((q) => `<button data-v="${q[0]}" class="${attrMode === q[0] ? 'on' : ''}">${q[1]}</button>`).join('')}</span>`;
  const bk = bucketize(A.bt.dates, a.series, ['total']);
  const exAll = A.bt.ex[A.bt.ex.length - 1], nAll = A.bt.dates.length - 1;
  const gap = a.partial ? `<div class="note" style="margin:0 0 8px"><b class="w">Covers ${a.n} of ${nAll} days.</b> Factor returns start ${a.first}, so this explains <b>${fs(a.total, 2)}pt</b> of the period's <b>${fs(exAll, 2)}pt</b> excess; the other ${fs(exAll - a.total, 2)}pt came before that date and cannot be attributed.</div>` : '';
  return card('c8', `Excess return attribution${fmTag(m)}`, `${a.first} – ${a.last} · cumulative %pt${a.partial ? ' · only where factor returns exist' : ''}`, gap + '<div class="lg2" id="attrLg"></div><div class="chart" id="ch_attr" style="height:230px"></div>' +
      `<div class="subh">${bk.monthly ? 'Monthly' : 'Weekly'} attribution <small>excess return per period (pt) stacked by style / industry / specific &amp; other / market · ● = total</small></div><div class="chart" id="ch_attr_bar" style="height:210px"></div>`, lg) +
    card('c4', 'Contribution by factor group', `total ${fs(a.total, 2)}pt`,
      `<div class="bars" style="grid-template-columns:fit-content(55%) 1fr 52px">${rows.map((x) => `<div class="l${x.dim ? ' dim' : ''}"${x.g ? ' style="font-weight:600"' : ''}>${esc(x.n)}</div>${dv(x.v, max)}<div class="n ${cls(x.v)}">${fs(x.v, 2)}</div>`).join('')}</div>
       ${it.length ? `<div class="bars" style="grid-template-columns:fit-content(55%) 1fr 52px;margin-top:10px"><div class="h">Top industries</div><div class="h"></div><div class="h n">pt</div>${it.map((x) => `<div class="l">${esc(x.k)}</div>${dv(x.v, imax)}<div class="n ${cls(x.v)}">${fs(x.v, 2)}</div>`).join('')}</div>` : ''}`);
}
let attrMode = 'grp';
const PAL = ['--accent', '--c2', '--c3', '--c4', '--c5', '--c6'];
function attrSeries(a, mode) {          // line series (leading nulls kept)
  if (mode === 'grp') return [{ name: 'Total', color: '--text2', data: a.series.total, width: 1.5, dash: [4, 3] }].concat(ATTR.map((q) => ({ name: q[1], color: q[2], data: a.series[q[0]], width: q[0] === 'mkt' ? 1.2 : 2 })));
  const src = mode === 'style' ? a.styles.map((x) => ({ n: x.name, v: x.v, s: x.s })) : a.inds.filter((x) => x.s).map((x) => ({ n: x.k, v: x.v, s: x.s }));
  const top = src.filter((x) => x.s && x.v).sort((x, y) => Math.abs(y.v) - Math.abs(x.v)).slice(0, PAL.length);
  return [{ name: mode === 'style' ? 'Style total' : 'Industry total', color: '--text2', data: a.series[mode], width: 1.5, dash: [4, 3] }].concat(top.map((x, i) => ({ name: x.n, color: PAL[i], data: x.s, width: 1.8 })));
}
function fmAttrDraw() {
  const m = FM(); if (!m || !m.attr || !document.getElementById('ch_attr')) return;
  const a = m.attr, i0 = Math.max(0, a.series.total.findIndex((v) => v != null));       // draw only where factor returns exist
  const ser = attrSeries(a, attrMode).map((s) => Object.assign({}, s, { data: s.data.slice(i0) }));
  $('#attrLg').innerHTML = ser.map((s) => `<span><i style="background:var(${s.color})"></i>${esc(s.name)}</span>`).join('');
  chart('ch_attr', LineChart).set({ x: A.bt.dates.slice(i0), xfmt: xDate, base: 0, fmt: (v) => fs(v, 2) + 'pt', tfmt: (v) => v.toFixed(0), series: ser });
  const bk = bucketize(A.bt.dates, a.series, ['total', 'style', 'ind', 'spec', 'mkt']);
  chart('ch_attr_bar', StackedBar).set({ x: bk.x, total: bk.v.total, fmt: (v) => fs(v, 2) + 'pt', tfmt: (v) => v.toFixed(0), series: ATTR.map((q) => ({ name: q[1], color: q[2], data: bk.v[q[0]] })) });
  const sg = $('#attrSeg'); if (sg) sg.onclick = (e) => { const v = e.target.dataset.v; if (!v) return; attrMode = v; $$('button', sg).forEach((b) => b.classList.toggle('on', b.dataset.v === v)); fmAttrDraw(); };
}
// Lines of the performance chart. The long leg is always green and solid, the short leg always orange and dashed — as legs of the net
// book, as the leg being analysed, or (Long vs short) as the benchmark — so the two cannot be mistaken for each other.
const SHORT_DASH = [5, 3];
// With `cmp`, the saved baskets picked under Compare are drawn between the benchmark and the basket; in the net view they take
// the place of the two leg lines, so the chart stays readable.
function perfSeries(cmp) {
  const b = A.bt, v = A.legs ? A.legs.view : 'net';
  const short = (data, width) => ({ name: 'Short leg', color: '--c2', data, width, dash: SHORT_DASH }), long = (data, width) => ({ name: 'Long leg', color: '--c3', data, width });
  const bench = v === 'lvs' ? short(b.b, 1.6) : { name: bnName(), color: '--bench', data: b.b, width: 1.5 };
  const cs = cmp ? cmpItems().map((x) => ({ name: esc(x.name), color: x.look.color, data: x.p, width: 1.6, dash: x.look.dash })) : [];
  if (v === 'short') return [bench].concat(cs, [short(b.p, 2)]);
  if (v === 'long' || v === 'lvs') return [bench].concat(cs, [long(b.p, 2)]);
  return [bench].concat(cs.length ? cs : b.ls ? [short(b.ls.short, 1.4), long(b.ls.long, 1.4)] : [], [{ name: b.ls ? 'Basket (net)' : 'Basket', color: '--accent', data: b.p, width: 2 }]);
}
function perfData(cmp) {
  const b = A.bt;
  return { x: b.dates, xfmt: xDate, base: 100, fmt: (v) => v.toFixed(1), tfmt: (v) => v.toFixed(0), series: perfSeries(cmp),
    marks: A.win && A.win.asof_i != null ? [{ i: A.win.asof_i }] : [],       // the day the weights hold on
    extra: (i) => `<div class="r" style="margin-top:3px;border-top:1px solid var(--line);padding-top:3px">Excess<b>${fs(b.ex[i], 2)}pt</b></div>` };
}
const swatch = (x) => `<i style="${x.dash ? `background:none;height:0;border-top:2px dashed var(${x.color})` : `background:var(${x.color})`}"></i>`;
const perfLegend = () => `<span class="lg">${perfSeries().slice().reverse().map((x) => `<span>${swatch(x)}${esc(x.name)}</span>`).join('')}</span>`;

// ───────── Compare: other saved baskets on the performance chart ─────────
// S.cmp holds the ids. The server analyses each one over the same window and against the same benchmark as the basket on screen.
const CMP_MAX = 8, CMP_COL = ['--c4', '--c5', '--c6', '--warn'];          // the first four solid, the next four dotted
let CMP = { key: null, items: [], dates: [], loading: null };
const cmpLook = (i) => ({ color: CMP_COL[i % CMP_COL.length], dash: i < CMP_COL.length ? null : [2, 2] });
const cmpKey = () => JSON.stringify([S.cmp, S.bench, +S.period, S.from || '', S.to || '', S.wat, mkKey()]);      // a compared basket's own weights date is in mkKey
const cmpReady = () => CMP.key === cmpKey();
function cmpItems() {               // lines that match the window on screen (none while a new window is still being fetched)
  if (!A || !cmpReady() || CMP.dates.length !== A.bt.dates.length) return [];
  return CMP.items.map((x, i) => Object.assign({ look: cmpLook(i) }, x)).filter((x) => !x.error);
}
async function loadCmp() {
  const key = cmpKey();
  if (CMP.key === key || CMP.loading === key) return;
  if (!S.cmp.length) { CMP = { key, items: [], dates: [], loading: null }; return; }
  CMP.loading = key;
  const q = reqBody();
  const r = await post('api/compare', { ids: S.cmp, bench: q.bench, period: q.period, start: q.start, end: q.end, at: q.at });
  if (key !== cmpKey()) { CMP.loading = null; return loadCmp(); }          // the selection or the window changed meanwhile
  CMP = { key, items: r.items || [], dates: r.dates || [], loading: null, error: r.error };
  if (A) { dirty.perf = 1; if (S.tab === 'perf') renderTab(); }
}
function cmpSet(ids) { S.cmp = ids.slice(0, CMP_MAX); persist(); dirty.perf = 1; if (S.tab === 'perf') renderTab(); }
// The picker above the chart: one chip per basket drawn (click to remove) and a list to add another
function cmpBar() {
  const here = LOADED.id, rest = SAVED.filter((b) => !S.cmp.includes(b.id) && b.id !== here);
  const chips = S.cmp.map((id, i) => { const b = SAVED.find((x) => x.id === id); return `<span class="chip on" data-rm="${esc(id)}" title="Remove from the chart">${swatch(cmpLook(i))}${esc(b ? b.name : id)} ×</span>`; }).join('');
  const add = S.cmp.length >= CMP_MAX ? `<span class="lbl">${CMP_MAX} at most</span>` : rest.length
    ? `<select id="cmpAdd"><option value="">+ Add a saved basket…</option>${rest.map((b) => `<option value="${esc(b.id)}">${esc(b.name)}${b.src === 'bbg' ? ' (BloombergDB)' : ''}</option>`).join('')}</select>` : '';
  return `<div class="cmpbar"><span class="lbl" title="Draw other saved baskets on this chart: same window, same benchmark, start = 100">Compare</span>${chips}${add}${S.cmp.length > 1 ? '<span class="chip" data-rm="*">Clear</span>' : ''}</div>`;
}
// The table under the chart doubles as its legend: the basket on screen, the compared baskets, then the benchmark
function cmpCard() {
  const items = cmpReady() ? CMP.items : [];
  if (!S.cmp.length) return '';
  if (!items.length) return card('c12', 'Compared baskets', '', `<span class="dim">${CMP.error ? esc(CMP.error) : 'Loading…'}</span>`);
  const k = A.kpi, v = A.legs ? A.legs.view : 'net', me = perfSeries().slice(-1)[0];
  const num = (x, d, sign) => `<td class="n ${sign ? cls(x) : ''}">${sign ? fs(x, d) : f(x, d)}</td>`;
  const row = (sw, name, tag, n, x) => `<tr><td class="cmpn">${sw}${name}${tag ? ` <span class="dim">${tag}</span>` : ''}</td><td class="n">${n == null ? '' : f(n)}</td>${num(x.ret, 2, 1)}${num(x.excess, 2, 1)}${num(x.vol, 1)}${num(x.mdd, 1)}${num(x.beta, 2)}${num(x.te, 1)}</tr>`;
  const ok = items.map((x, i) => Object.assign({ look: cmpLook(i) }, x));
  return card('c12', 'Compared baskets', `${A.bt.dates[0]} – ${A.bt.dates[A.bt.dates.length - 1]} · vs ${esc(bnName())} · long-short baskets: return on gross`,
    `<table class="cmpt"><thead><tr><th>Basket</th><th class="n">Names</th><th class="n">Return %</th><th class="n">Excess pt</th><th class="n">Vol %</th><th class="n">Max DD %</th><th class="n">Beta</th><th class="n">TE %</th></tr></thead><tbody>${
      row(swatch(me), esc(S.name || BK()), [v === 'net' ? 'on screen' : BK().toLowerCase(), A.win.asof ? 'weights ' + A.win.asof : ''].filter(Boolean).join(' · '), k.n, { ret: k.bt_ret, excess: k.excess, vol: k.bt_vol, mdd: k.mdd, beta: k.beta, te: k.te })}${
      ok.map((x) => (x.error ? `<tr><td class="cmpn">${swatch(x.look)}${esc(x.name)}</td><td colspan="7" class="dim">${esc(x.error)}</td></tr>` : row(swatch(x.look), esc(x.name), [x.ls ? 'L/S' : '', x.asof ? 'weights ' + x.asof : ''].filter(Boolean).join(' · '), x.n, x))).join('')}${
      v === 'lvs' ? '' : `<tr><td class="cmpn">${swatch({ color: '--bench' })}${esc(bnName())} <span class="dim">benchmark</span></td><td class="n"></td>${num(k.bench_ret, 2, 1)}<td colspan="5"></td></tr>`}</tbody></table>`);
}
// Long − short spread (only when both legs exist)
function lsCards() {
  const l = A.bt.ls; if (!l) return '';
  const st = [['Long leg return', fs(l.long_ret, 2) + ' %', cls(l.long_ret)], ['Short leg return', fs(l.short_ret, 2) + ' %', cls(l.short_ret)], ['Spread (long − short)', fs(l.spread_last, 2) + ' pt', cls(l.spread_last)],
    ['Max / min in period', `${fs(l.spread_max, 1)} / ${fs(l.spread_min, 1)} pt`, ''], ['Spread vol (ann.)', l.spread_vol == null ? '–' : f(l.spread_vol, 1) + ' pt', ''],
    ['Long / short notional (current)', `${yen(l.long_gross)} / ${yen(l.short_gross)}`, ''], ['Notional ratio (long ÷ short)', f(l.ratio, 2), '']];
  return card('c8', 'Long − short spread', 'difference of the two legs, each indexed to start = 100 · cumulative pt', '<div class="chart sm" id="ch_ls"></div>') +
    card('c4', 'Long / short', '', `<div class="stats">${st.map((s) => `<span>${s[0]}</span><b class="${s[2]}">${s[1]}</b>`).join('')}</div>`);
}
function lsDraw() {
  const l = A.bt.ls; if (!l || !document.getElementById('ch_ls')) return;
  chart('ch_ls', LineChart).set({ x: A.bt.dates, xfmt: xDate, base: 0, fmt: (v) => fs(v, 2) + 'pt', tfmt: (v) => v.toFixed(0), series: [{ name: 'Spread', color: '--c3', data: l.spread, width: 2, fill: true }] });
}
function liqData() {
  const c = A.liq_curve;
  return { x: c.d.map((d) => d + 'd'), base: 0, fmt: pct1, tfmt: (v) => v.toFixed(0) + '%', series: [{ name: '% complete', color: '--accent', data: c.done, width: 2, fill: true }] };
}

// ───────── Phone layout ─────────
// Below 760px (style.css) one pane shows at a time, picked from the bottom bar: the basket list, the analysis, the editor or the builder.
// On a desktop the bar is hidden and this only records the choice.
function mnavSync() { const m = document.body.dataset.m === 'main' ? 'main' : S.atab; $$('#mnav button').forEach((b) => b.classList.toggle('on', b.dataset.m === m)); }
function mview(v) {
  document.body.dataset.m = v === 'main' ? 'main' : 'side';
  if (v !== 'main') setAtab(v);
  mnavSync();
  try { sessionStorage.setItem('bl.m', v === 'main' ? 'main' : 'side'); } catch (e) { /* */ }
}

// ───────── Tab rendering ─────────
// Rebalance is opened from the header (an action on the basket, like Report), not from the tab row: no tab is lit while it shows.
function setTab(t) {
  const vw = $('#views');
  if (t !== S.tab) SCR[S.tab] = vw.scrollTop;
  if (t === 'reb' && S.tab !== 'reb') S.backTab = S.tab;
  S.tab = t;
  $$('#tabs button').forEach((b) => b.classList.toggle('on', b.dataset.t === t));
  $('#btnReb').classList.toggle('on', t === 'reb');
  persist(); renderTab();
  vw.scrollTop = SCR[t] || 0;                           // each tab keeps its own place; a tab not seen yet starts at the top
  if (location.hash.slice(1) !== t) location.hash = t;   // Back / Forward step through the tabs, and the address can be bookmarked
}
function renderTab() {
  const t = S.tab;
  $$('.view').forEach((v) => v.classList.toggle('on', v.id === 'v-' + t));
  const el = $('#v-' + t);
  if (t === 'mkt') return vMkt(el);                     // not about the basket: works with an empty editor too
  if (t === 'idea') return vIdea(el);                   // ideas.js
  if (!A) { el.innerHTML = '<div class="empty">Enter stocks in the editor on the left, or create a basket with the builder</div>'; return; }
  if (!dirty[t]) return;
  dirty[t] = 0;
  ({ ov: vOv, hold: vHold, exp: vExp, liq: vLiq, risk: vRisk, perf: vPerf, reb: vReb })[t](el);
}

const SIZE_SHORT = { 'TOPIX Core30': 'Core30', 'TOPIX Large70': 'Large70', 'TOPIX Mid400': 'Mid400', 'TOPIX Small 1': 'Small 1', 'TOPIX Small 2': 'Small 2', 'TOPIX Other': 'Other' };
function vOv(el) {
  const R = A.rows, k = A.kpi, ls = k.n_short > 0, part = Math.round(A.params.part * 100);
  const sec = A.sectors.filter((s) => Math.abs(s.a) > 0.005), top = sec.slice(0, 6), bot = sec.slice(-Math.min(6, Math.max(0, sec.length - 6)));
  const sl = top.concat(bot), smax = Math.max(1, ...sl.map((s) => Math.abs(s.a)));
  const ord = rowsOf().sort((a, b) => Math.abs(R.w[b]) - Math.abs(R.w[a])).slice(0, 10), wmax = Math.abs(R.w[ord[0]]) || 1;
  const sz = A.sizes.filter((s) => Math.abs(s.w) > 0.05 || s.b > 0.5), zmax = Math.max(1, ...sz.map((s) => Math.max(Math.abs(s.w), s.b)));
  const sizeBars = `<div class="bars" style="grid-template-columns:70px 1fr 44px 44px"><div class="h">Size segment</div><div class="h"></div><div class="h n">${BK()}%</div><div class="h n">Bench%</div>${sz.map((s) =>
    `<div class="l lnk" data-by="size" data-key="${esc(s.k)}" title="Show the names in ${esc(s.k)}">${esc(SIZE_SHORT[s.k] || s.k)}</div>${pb2(s.w, s.b, zmax)}<div class="n">${f(s.w, 0)}</div><div class="n dim">${f(s.b, 0)}</div>`).join('')}</div>`;
  const il = rowsOf().sort((a, b) => (R.padv[b] || 0) - (R.padv[a] || 0))[0], ir = rowsOf().sort((a, b) => Math.abs(R.rc[b] || 0) - Math.abs(R.rc[a] || 0))[0];
  const nm = (i) => `<span data-code="${R.code[i]}" title="${esc(R.name[i])}">${esc(R.name[i].length > 22 ? R.name[i].slice(0, 21) + '…' : R.name[i])}</span>`;
  const st = [[`90% / 100% traded <span class="dim">at ${part}% of ADV</span>`, `${k.days90 == null ? '60+' : k.days90} d / ${k.days100 == null ? '60+' : k.days100} d`],
    ['Wtd avg / max %ADV', `${f(k.padv_w, 1)} % / ${f(k.padv_max, 1)} %`], ['Least liquid name', `${nm(il)} ${f(R.padv[il], 1)}%`],
    [`Names above ${part}% of ADV`, `${k.n_over} / ${k.n}`], ['Est. cost (indicative)', `${f(k.cost_bps, 0)} bp · ${yen(k.cost_jpy)}`],
    ['Largest risk contributor', `${nm(ir)} ${f(R.rc[ir], 0)}%`], ['Top 10 weight / effective N', `${f(k.top10, 1)} % / ${f(k.eff_n, 1)}`],
    ['Active share', f(k.active_share, 1) + ' %'], ['Max drawdown (period)', f(k.mdd, 1) + ' %']];
  el.innerHTML =
    card('c7', 'Performance', `${A.win && A.win.based ? `weights as of ${A.win.asof}, shares held` : 'holding current shares, look-back'} · start = 100`, '<div class="chart" id="ch_ov_perf"></div>', perfLegend()) +
    card('c5', ls ? 'Sector net weight' : 'Sector active weight', ls ? `% of gross, less ${esc(A.bench_w)} × net exposure · click for names` : `vs ${esc(A.bench_w)} · %pt · click for names`,
      `<div class="bars" style="grid-template-columns:minmax(96px,max-content) 1fr 50px">${sl.map((s) => `<div class="l lnk" data-by="sector" data-key="${esc(s.k)}" title="Show the names in ${esc(s.k)}">${esc(s.k)}</div>${dv(s.a, smax)}<div class="n ${cls(s.a)}">${fs(s.a, 1)}</div>`).join('')}</div>`) +
    card('c4', 'Style tilts', `${ls ? 'net' : 'active'} exposure vs ${esc(A.bench_w)}, σ · largest first`, facBars(false)) +
    card('c4', 'Factor profile', 'exposure, σ', '<div class="chart" id="ch_radar" style="height:262px"></div>', `<span class="lg"><span><i style="background:var(--accent)"></i>${BK()}</span><span><i style="background:var(--bench)"></i>${esc(A.bench_w)}</span></span>`) +
    card('c4', 'Size and characteristics', `basket vs ${esc(A.bench_w)}`, sizeBars + `<div style="margin-top:8px">${charTable(['dy', 'pbr', 'per', 'roe', 'beta', 'mom'])}</div>`, lgBB()) +
    card('c8', 'Top holdings', `top 10 = ${f(k.top10, 1)}% of ${k.n} names · click a name for its detail`,
      `<table><thead><tr><th>Code</th><th>Name</th><th>Sector</th><th class="n">Weight</th><th class="n">vs bench</th><th class="n">%ADV</th><th class="n">1M</th><th class="n">Risk<br>contrib%</th><th class="n">Period<br>contrib</th></tr></thead><tbody>${ord.map((i) =>
        `<tr data-code="${R.code[i]}"><td class="code">${R.code[i]}</td><td class="nm" title="${esc(R.name[i])}">${esc(R.name[i])}</td><td class="dim nm">${esc(R.sector[i])}</td><td class="n">${f(R.w[i], 2)}%${cellBar(R.w[i], wmax, R.w[i] < 0 ? 'neg' : '')}</td><td class="n ${cls(R.aw[i])}">${fs(R.aw[i], 2)}</td><td class="n">${f(R.padv[i], 1)}%</td><td class="n ${cls(R.r1m[i])}">${fs(R.r1m[i], 1)}</td><td class="n">${f(R.rc[i], 1)}</td><td class="n ${cls(R.contrib[i])}">${fs(R.contrib[i], 2)}</td></tr>`).join('')}</tbody></table>`) +
    card('c4', 'Liquidity and risk', 'the tail names', `<div class="stats">${st.map((x) => `<span>${x[0]}</span><b>${x[1]}</b>`).join('')}</div>`);
  chart('ch_ov_perf', LineChart).set(perfData());
  chart('ch_radar', RadarChart).set(radarData());
}

const COLS = [
  { k: 'code', t: 'Code', s: 1, c: 'code' }, { k: 'name', t: 'Name', s: 1, c: 'nm' }, { k: 'sector', t: 'Sector', s: 1, c: 'dim' },
  { k: 'side', t: 'Side', h: (R, i) => (R.side[i] > 0 ? '<span class="tag">B</span>' : '<span class="tag s">S</span>') },
  { k: 'shares', t: 'Shares', d: 0 }, { k: 'notional', t: 'Notional<br>¥mn', h: (R, i) => f(R.notional[i] / 1e6, 1) },
  { k: 'w', t: 'Weight%', bar: 1, d: 2 }, { k: 'bw', t: 'Bench%', d: 2, dim: 1 }, { k: 'aw', t: 'Active', sg: 2 },
  { k: 'mcap', t: 'Mkt cap<br>¥bn', d: 0 }, { k: 'adv', t: 'ADV<br>¥bn', d: 2 }, { k: 'padv', t: '%ADV', heat: 1, d: 1 }, { k: 'days', t: 'Days', d: 1 },
  { k: 'spread', t: 'Sprd<br>bp', d: 1, dim: 1 }, { k: 'cost', t: 'Cost<br>bp', d: 1 }, { k: 'beta', t: 'β', d: 2 }, { k: 'vol', t: 'Vol%', d: 0 },
  { k: 'rc', t: 'Risk<br>contrib%', d: 1 }, { k: 'r1d', t: '1D', sg: 1 }, { k: 'r1w', t: '1W', sg: 1 }, { k: 'r1m', t: '1M', sg: 1 }, { k: 'r3m', t: '3M', sg: 1 },
  { k: 'contrib', t: 'Period<br>contrib', sg: 2 },
];
// Holdings tab has two column sets: trading (weights, liquidity, cost, returns) and factors (raw values + model exposures)
const fxBg = (v) => { if (v == null || !v) return ''; const a = Math.min(1, Math.abs(v) / 2.5) * 0.55; return `background:rgba(${v > 0 ? '51,140,237' : '235,98,99'},${a.toFixed(2)})`; };
function factorCols() {
  const m = FM(), raw = [
    { k: 'code', t: 'Code', s: 1, c: 'code' }, { k: 'name', t: 'Name', s: 1, c: 'nm' }, { k: 'sector', t: 'Sector', s: 1, c: 'dim sec' },
    { k: 'w', t: 'Weight%', d: 2, w: 1 }, { k: 'aw', t: 'Active', sg: 2, w: 1 },
    { k: 'beta', t: 'β', d: 2, ch: 'beta' }, { k: 'bp', t: 'B/P', d: 2, ch: 'bp' }, { k: 'ep', t: 'E/P%', d: 1, ch: 'ep' }, { k: 'dy', t: 'Div<br>yld%', d: 1, ch: 'dy' }, { k: 'roe', t: 'ROE%', d: 1, ch: 'roe' },
    { k: 'mom', t: 'Mom<br>12-1%', d: 0, ch: 'mom' }, { k: 'vol', t: 'Vol%', d: 0, ch: 'vol' }, { k: 'turn', t: 'Turn<br>%', d: 2, ch: 'turn' }, { k: 'mcap', t: 'Mkt cap<br>¥bn', d: 0, ch: 'mcap', sc: 1e-9 }];
  const sty = m ? m.styles.map((x) => ({ k: 'f_' + x.key, t: x.name.replace(/ /g, '<br>'), d: 2, fx: 1, st: x, tip: x.desc })) : [];
  return raw.concat(sty);
}
function vHold(el) {
  const R = A.rows, sk = S.sort.k, sd = S.sort.d, q = holdQ.trim().toLowerCase(), m = FM();
  if (m && m.stock && !R._fx) { Object.keys(m.stock).forEach((k) => (R['f_' + k] = m.stock[k])); R._fx = 1; }     // flatten model exposures into sortable columns
  const fac = S.hview === 'factor', cols = fac ? factorCols() : COLS;
  let ord = rowsOf();
  if (q) ord = ord.filter((i) => (R.code[i] + ' ' + R.name[i] + ' ' + R.sector[i]).toLowerCase().includes(q));
  const col = R[sk] || R.w, str = typeof col[0] === 'string';
  ord.sort((a, b) => { const x = col[a], y = col[b]; if (x == null) return 1; if (y == null) return -1; return str ? sd * COLL.compare(x, y) : sd * (x - y); });
  const total = ord.length; let shown = Math.min(total, HOLD_STEP);
  const wmax = Math.max(...R.w.map(Math.abs)) || 1, part = A.params.part * 100;
  const rowHtml = (i) => `<tr data-code="${R.code[i]}">` + cols.map((c) => {
    if (c.s) return `<td class="${c.c}" title="${esc(R[c.k][i])}">${esc(R[c.k][i])}</td>`;
    if (c.h) return `<td class="n">${c.h(R, i)}</td>`;
    const v = (R[c.k] || [])[i];
    if (c.fx) return `<td class="fx" style="${fxBg(v)}">${v == null ? '–' : fs(v, 2)}</td>`;
    if (c.sg) return `<td class="n ${cls(v)}">${fs(v, c.sg)}</td>`;
    if (c.bar) return `<td class="n">${f(v, c.d)}${cellBar(v, wmax, v < 0 ? 'neg' : '')}</td>`;
    if (c.heat) return `<td class="n">${f(v, c.d)}${cellBar(v, Math.max(part, 1) * 3, v > part * 3 ? 'hot' : v > part ? 'mid' : '')}</td>`;
    return `<td class="n${c.dim ? ' dim' : ''}">${f(v, c.d)}</td>`;
  }).join('') + '</tr>';
  const body = ord.slice(0, shown).map(rowHtml).join('');
  // Factor view: three pinned rows that tie the per-stock numbers to the basket-level ones
  let avg = '';
  if (fac) {
    const ch = {}; (A.chars || []).forEach((c) => (ch[c.key] = c));
    const row = (label, cl, get, signed) => `<tr class="avg ${cl}"><td></td><td>${label}</td><td></td>` + cols.slice(3).map((c) => { const v = get(c); return c.fx ? `<td class="fx" style="${fxBg(v)}">${v == null ? '' : fs(v, 2)}</td>` : `<td class="n ${signed ? cls(v) : ''}">${v == null ? '' : (signed ? fs(v, c.d) : f(v, c.d))}</td>`; }).join('') + '</tr>';
    const val = (c, side) => (c.w ? null : c.fx ? c.st[side] : c.ch && ch[c.ch] ? (ch[c.ch][side] == null ? null : ch[c.ch][side] * (c.sc || 1)) : null);
    avg = row('Basket (weighted)', 'r1', (c) => val(c, 'p')) + row(esc(A.bench_w), 'r2', (c) => val(c, 'b')) +
      row('Active', 'r3', (c) => { if (c.w) return null; if (c.fx) return c.st.a; const x = val(c, 'p'), y = val(c, 'b'); return x == null || y == null || c.sc ? null : x - y; }, true);
  }
  const seg2 = `<span class="seg" id="hview" style="margin-left:10px"><button data-v="trade" class="${fac ? '' : 'on'}">Trading</button><button data-v="factor" class="${fac ? 'on' : ''}">Factors</button></span>`;
  const sub = fac ? `${f(total)} names${q ? ' (filtered)' : ''} · raw values, then ${m ? `model exposures (σ; blue = positive, red = negative${m.cover_spec != null && m.cover_spec < 99.5 ? '; names outside the model universe have many blanks = 0' : ''})` : 'no factor model loaded'}`
    : `${f(total)} names${q ? ' (filtered)' : ''} · %ADV bar: amber above ${part.toFixed(0)}% participation, red above 3×`;
  el.innerHTML = `<div class="card c12"><h3>Holdings${seg2}<small>${sub}</small>
    <span class="lg"><input id="holdQ" type="text" placeholder="Filter by code / name / sector" style="width:220px;height:24px" value="${esc(holdQ)}"></span></h3>
    <div class="body" style="padding:6px 0 0"><div class="tw"><table class="${fac ? 'fac' : ''}"><thead><tr>${cols.map((c) => `<th class="s ${c.s ? '' : 'n'} ${sk === c.k ? (sd > 0 ? 'asc' : 'desc') : ''}" data-k="${c.k}" title="${esc(c.tip || '')}">${c.t}</th>`).join('')}</tr></thead><tbody>${avg}${body}</tbody></table>
    ${total > shown ? `<div id="holdMoreBox" style="padding:10px;text-align:center"><span class="dim" id="holdShown" style="margin-right:10px"></span><button class="btn" id="holdMore" title="Draw every row now (for Ctrl+F or copying the whole table)">Show all ${f(total)}</button></div>` : ''}</div></div></div>`;
  const qi = $('#holdQ');
  qi.oninput = () => { holdQ = qi.value; vHold(el); const n = $('#holdQ'); n.focus(); n.setSelectionRange(n.value.length, n.value.length); };
  $$('th.s', el).forEach((th) => (th.onclick = () => { const k = th.dataset.k; if (!R[k]) return; S.sort = { k, d: S.sort.k === k ? -S.sort.d : (typeof R[k][0] === 'string' ? 1 : -1) }; persist(); vHold(el); }));
  $('#hview').onclick = (e) => { const v = e.target.dataset.v; if (!v || v === S.hview) return; S.hview = v; if (!(S.sort.k in R)) S.sort = { k: 'w', d: -1 }; persist(); vHold(el); };
  const box = $('#holdMoreBox');
  if (box) {                                             // rows are added as the table is scrolled towards its end
    const tw = $('.tw', el), tb = $('tbody', el), note = () => { $('#holdShown').textContent = `${f(shown)} of ${f(total)} rows · scroll for more`; };
    const grow = (n) => {
      if (shown >= total) return;
      const to = Math.min(total, shown + n); tb.insertAdjacentHTML('beforeend', ord.slice(shown, to).map(rowHtml).join('')); shown = to;
      if (shown >= total) { box.style.display = 'none'; tw.onscroll = null; } else note();
    };
    note(); tw.onscroll = () => { if (tw.scrollTop + tw.clientHeight > tw.scrollHeight - 600) grow(HOLD_STEP * 3); };
    $('#holdMore').onclick = () => grow(total);
    if (tw.clientHeight > 0 && tw.scrollHeight - tw.clientHeight < 200) grow(HOLD_STEP * 3);      // a very tall window: the first rows do not fill it
  }
}

// Constituents of a sector / size segment / market segment: what the basket holds there, and what it does not
async function openGroup(by, key) {
  const ov = $('#grp'), LAB = { sector: 'Sector', size: 'Size segment', segment: 'Market segment' };
  $('#grpTitle').textContent = `${LAB[by]}: ${key}`; $('#grpSub').textContent = ''; $('#grpBody').innerHTML = '<div class="empty" style="padding:40px 0">Loading …</div>'; $('#grpFoot').textContent = '';
  ov.classList.add('on');
  const r = await post('api/group', Object.assign(reqBody(), { by, key }));
  if (r.error) { $('#grpBody').innerHTML = `<div class="empty" style="padding:40px 0">${esc(r.error)}</div>`; return; }
  if (!r.rows) { $('#grpBody').innerHTML = '<div class="empty" style="padding:40px 0">No names</div>'; return; }
  const R = r.rows, n = R.code.length, wmax = Math.max(0.01, ...R.w.map(Math.abs), ...R.bw);
  $('#grpSub').textContent = `basket ${f(r.w, 1)}% · ${r.bench} ${f(r.b, 1)}% · active ${fs(r.a, 1)}pt`;
  const LIM = 300, m = Math.min(n, LIM);
  $('#grpBody').innerHTML = `<table><thead><tr><th>Code</th><th>Name</th>${by === 'sector' ? '<th>Size</th>' : '<th>Sector</th>'}<th class="n">${BK()}%</th><th class="n">${esc(r.bench)}%</th><th class="n">Active</th><th class="n">Mkt cap<br>¥bn</th><th class="n">ADV<br>¥bn</th><th class="n">β</th><th class="n">B/P</th><th class="n">Div<br>yld%</th><th class="n">Mom<br>12-1%</th><th class="n">1M%</th><th class="n">3M%</th><th></th></tr></thead><tbody>
    <tr class="sum"><td></td><td>Total (${r.n_held} held of ${r.n} names)</td><td></td><td class="n">${f(r.w, 2)}</td><td class="n">${f(r.b, 2)}</td><td class="n ${cls(r.a)}">${fs(r.a, 2)}</td><td colspan="9"></td></tr>` +
    Array.from({ length: m }, (_, i) => `<tr class="${R.w[i] ? '' : 'nh'}" data-code="${R.code[i]}"><td class="code">${R.code[i]}</td><td class="nm" title="${esc(R.name[i])}">${esc(R.name[i])}</td><td class="dim">${esc(by === 'sector' ? R.size[i] : R.sector[i])}</td><td class="n">${R.w[i] ? `<b>${f(R.w[i], 2)}</b>` + cellBar(R.w[i], wmax) : ''}</td><td class="n">${R.bw[i] ? f(R.bw[i], 2) : ''}</td><td class="n ${cls(R.aw[i])}">${fs(R.aw[i], 2)}</td><td class="n">${f(R.mcap[i], 0)}</td><td class="n">${f(R.adv[i], 2)}</td><td class="n">${f(R.beta[i], 2)}</td><td class="n">${f(R.bp[i], 2)}</td><td class="n">${f(R.dy[i], 1)}</td><td class="n ${cls(R.mom[i])}">${fs(R.mom[i], 0)}</td><td class="n ${cls(R.r1m[i])}">${fs(R.r1m[i], 1)}</td><td class="n ${cls(R.r3m[i])}">${fs(R.r3m[i], 1)}</td><td class="act">${R.w[i] ? '' : `<button data-add="${R.code[i]}" title="Add this name to the basket in the editor">Add</button>`}</td></tr>`).join('') + '</tbody></table>';
  $('#grpFoot').innerHTML = `<span>${r.n_held} held · ${r.n_bench} in ${esc(r.bench)}</span><span>${esc(r.bench)} weight in names not held: <b>${f(r.missed, 2)}%</b></span>${n > m ? `<span>showing the first ${m} of ${n}</span>` : ''}<span class="sp"></span><span>Held names first, then by benchmark weight</span>`;
}
function initGroup() {
  const ov = $('#grp'), close = () => ov.classList.remove('on');
  $('#grpClose').onclick = close;
  ov.addEventListener('mousedown', (e) => { if (e.target === ov) close(); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') close(); });
  $('#grpBody').addEventListener('click', (e) => { const b = e.target.closest('button[data-add]'); if (!b) return; S.rows.push({ c: b.dataset.add, v: '' }); renderEditor(); schedule(0); b.disabled = true; b.textContent = 'Added'; toast(`Added ${b.dataset.add} — set its quantity in the editor`, 2600); });
  $('#views').addEventListener('click', (e) => { const l = e.target.closest('.lnk[data-by]'); if (l) openGroup(l.dataset.by, l.dataset.key); });
}

function groupBars(rows, withRc, by) {
  const max = Math.max(1, ...rows.map((s) => Math.max(Math.abs(s.w), s.b))), amax = Math.max(1, ...rows.map((s) => Math.abs(s.a)));
  return `<div class="bars" style="grid-template-columns:minmax(100px,max-content) 1fr 52px 52px 1fr 50px ${withRc ? '72px ' : ''}34px">
    <div class="h"></div><div class="h">Weight</div><div class="h n">${BK()}</div><div class="h n">Bench</div><div class="h">Active</div><div class="h n">%pt</div>${withRc ? '<div class="h n">Risk contrib</div>' : ''}<div class="h n">#</div>` +
    rows.map((s) => `<div class="l${by ? ' lnk' : ''}"${by ? ` data-by="${by}" data-key="${esc(s.k)}" title="Show the names in ${esc(s.k)}"` : ''}>${esc(s.k || 'Unknown')}</div>${pb2(s.w, s.b, max)}<div class="n">${f(s.w, 1)}</div><div class="n dim">${f(s.b, 1)}</div>${dv(s.a, amax)}<div class="n ${cls(s.a)}">${fs(s.a, 1)}</div>${withRc ? `<div class="n">${f(s.rc, 1)}</div>` : ''}<div class="n dim">${s.n || ''}</div>`).join('') + '</div>';
}
const lgBB = () => `<span class="lg"><span><i style="background:var(--accent);height:6px"></i>${BK()}</span><span><i style="background:var(--bench);height:6px"></i>${esc(A.bench_w)}</span></span>`;
// Raw characteristics, basket next to benchmark (weighted averages; price multiples are weighted harmonic means)
function charTable(keys) {
  const cv = (c, v) => (v == null ? '–' : c.unit === 'jpy' ? yen(v) : f(v, c.d) + (c.unit === 'x' ? 'x' : c.unit === '%' ? '%' : ''));
  const df = (c) => { if (c.p == null || c.b == null) return ''; if (c.unit === 'jpy') return c.b ? f(c.p / c.b, 2) + '×' : ''; return fs(c.p - c.b, c.d) + (c.unit === '%' ? 'pt' : ''); };
  return `<table><thead><tr><th></th><th class="n">${BK()}</th><th class="n">${esc(A.bench_w)}</th><th class="n">Diff</th></tr></thead><tbody>${A.chars.filter((c) => !keys || keys.includes(c.key)).map((c) =>
    `<tr><td title="${c.cov != null && c.cov < 99.5 ? `Data for ${f(c.cov, 0)}% of the basket by weight; the rest is left out of this item` : ''}">${esc(c.name)}${c.cov != null && c.cov < 90 ? ` <span class="dim">(${f(c.cov, 0)}% cov.)</span>` : ''}</td><td class="n"><b>${cv(c, c.p)}</b></td><td class="n dim">${cv(c, c.b)}</td><td class="n ${c.unit === 'jpy' ? 'dim' : cls(c.p - c.b)}">${df(c)}</td></tr>`).join('')}</tbody></table>`;
}
let secAll = false;
function vExp(el) {
  const k = A.kpi;
  const sAll = A.sectors.filter((x) => Math.abs(x.w) > 1e-9 || x.b > 0.05), sHeld = sAll.filter((x) => Math.abs(x.w) > 1e-9), rest = sAll.length - sHeld.length, fold = rest >= 6;
  const secBody = groupBars(fold && !secAll ? sHeld : sAll, true, 'sector') + (fold ? `<div class="note"><a id="secAll">${secAll ? 'Show only the sectors held' : `Show the ${rest} sectors not held (${f(sAll.reduce((q, x) => q + (Math.abs(x.w) > 1e-9 ? 0 : x.b), 0), 1)}% of ${esc(A.bench_w)})`}</a></div>` : '');
  const st = [['Median mkt cap', yen(k.mcap_med)], ['Active share', f(k.active_share, 1) + ' %'],
    [`${A.bench_w} constituents`, `${k.in_topix} / ${k.n}`], [`${A.bench_w} coverage`, f(k.topix_cover, 1) + ' %']];
  el.innerHTML =
    `<div class="c7" style="display:grid;gap:10px;align-content:start">` +
    card('', 'Sector', `TSE-33 sectors${U.sectors && U.sectors.n33 < U.sectors.n ? ` (${f(U.sectors.n33)} of ${f(U.sectors.n)} names)` : ''} · % · click a row for its names · TOPIX weights: ${BW_SRC[U.bw_src] || ''} ${esc(U.tw_asof)}`, secBody, lgBB()) +
    card('', 'Factor exposure', FM() ? `jpfactor model · ${FM().styles.length} styles · as of ${FM().last} · cap-weighted mean 0 / std dev 1` : 'Weighted average of z-scores standardized within TOPIX constituents (simplified · factor model not connected)', facBars(true)) + '</div>' +
    `<div class="c5" style="display:grid;gap:10px;align-content:start">` +
    card('', 'Size segment', 'click a row for its names', groupBars(A.sizes, false, 'size'), lgBB()) + card('', 'Market segment', '', groupBars(A.segments, false, 'segment')) +
    card('', 'Characteristics', `weighted average · basket vs ${esc(A.bench_w)}`, `${charTable()}<div class="stats" style="margin-top:10px">${st.map((s) => `<span>${s[0]}</span><b>${s[1]}</b>`).join('')}</div><div class="note">Raw values, weighted by the absolute weight of each holding. P/B and P/E are weighted harmonic means (B/P and E/P are their inverse); names with non-positive book value or earnings are left out of those four. Beta here is the average of single-stock betas; the Risk tab has the basket's own regression beta. Momentum and 3-month return are clipped at the 1st–99th percentile of TOPIX names and weighted by today's weights, so they read higher than the index's own return over the period.</div>`) + '</div>';
  const sa = $('#secAll'); if (sa) sa.onclick = () => { secAll = !secAll; vExp(el); };
}

function vLiq(el) {
  const R = A.rows, k = A.kpi, bk = A.buckets, nmax = Math.max(1, ...bk.map((b) => b.w));
  const st = [['Wtd avg %ADV', f(k.padv_w, 2) + ' %'], ['Median / max', `${f(k.padv_med, 1)} % / ${f(k.padv_max, 1)} %`],
    [`Names above participation (>${Math.round(A.params.part * 100)}% ADV)`, `${k.n_over} / ${k.n}`], ['Day-1 completion', f(k.day1, 1) + ' %'],
    ['90% / 100% complete', `${k.days90 == null ? '60+' : k.days90} d / ${k.days100 == null ? '60+' : k.days100} d`],
    ['Half spread', f(k.spread_bps, 2) + ' bp'], ['Market impact', f(k.impact_bps, 2) + ' bp'], ['Est. total cost', `${f(k.cost_bps, 2)} bp · ${yen(k.cost_jpy)}`]];
  const ord = rowsOf().sort((a, b) => (R.padv[b] || 0) - (R.padv[a] || 0)).slice(0, 40), part = A.params.part * 100;
  el.innerHTML =
    card('c4', '%ADV distribution', '% of notional', `<div class="bars" style="grid-template-columns:64px 1fr 48px 44px"><div class="h">%ADV</div><div class="h">% of notional</div><div class="h n">%</div><div class="h n">Names</div>${bk.map((b) => `<div class="l">${b.k}</div>${pb1(b.w, nmax)}<div class="n">${f(b.w, 1)}</div><div class="n dim">${b.n}</div>`).join('')}</div>`) +
    card('c4', 'Liquidation curve', `cumulative completion at ${part.toFixed(0)}% participation`, '<div class="chart sm" id="ch_liq"></div>') +
    card('c4', 'Execution cost estimate', `spread/2 + ${A.params.impact_k}·σ·√(Q/ADV)`, `<div class="stats">${st.map((s) => `<span>${s[0]}</span><b>${s[1]}</b>`).join('')}</div>`) +
    card('c12', 'Least liquid names', 'top 40 by %ADV', `<div class="tw" style="max-height:none"><table><thead><tr><th>Code</th><th>Name</th><th>Sector</th><th class="n">Notional (¥mn)</th><th class="n">Weight%</th><th class="n">ADV (¥bn)</th><th class="n">%ADV</th><th class="n">Days to complete</th><th class="n">Sprd bp</th><th class="n">Impact bp</th><th class="n">Cost bp</th><th class="n">Cost (¥k)</th></tr></thead><tbody>${ord.map((i) =>
      `<tr data-code="${R.code[i]}"><td class="code">${R.code[i]}</td><td class="nm" title="${esc(R.name[i])}">${esc(R.name[i])}</td><td class="dim">${esc(R.sector[i])}</td><td class="n">${f(R.notional[i] / 1e6, 1)}</td><td class="n">${f(R.w[i], 2)}</td><td class="n">${f(R.adv[i], 2)}</td><td class="n">${f(R.padv[i], 1)}${cellBar(R.padv[i], Math.max(part, 1) * 3, R.padv[i] > part * 3 ? 'hot' : R.padv[i] > part ? 'mid' : '')}</td><td class="n">${f(R.days[i], 1)}</td><td class="n dim">${f(R.spread[i], 1)}</td><td class="n">${f(R.impact[i], 1)}</td><td class="n">${f(R.cost[i], 1)}</td><td class="n">${f(R.cost_jpy[i] / 1e3, 0)}</td></tr>`).join('')}</tbody></table></div>`);
  chart('ch_liq', LineChart).set(liqData());
}

// Scenarios, tail risk and hedge (Risk tab)
function scenCards() {
  const s = A.scen; if (!s) return '';
  const k = A.kpi, dr = s.drivers, max = Math.max(0.5, ...dr.map((d) => Math.abs(d.imp || 0)));
  const sc = dr.length ? `<div class="bars" style="grid-template-columns:minmax(96px,max-content) 40px minmax(0,1fr) 50px 68px 52px 52px 30px;column-gap:6px">
      <div class="h">Driver</div><div class="h n">Shock</div><div class="h">Impact</div><div class="h n">%</div><div class="h n">P&amp;L</div><div class="h n" title="Impact on the return vs the benchmark">Active pt</div><div class="h n" title="Impact after controlling for TOPIX (regression on the driver and TOPIX together)">Ex-mkt %</div><div class="h n" title="t-statistic of the basket's beta to the driver. |t| below 2 means the sensitivity is not statistically reliable">t</div>` +
      dr.map((d) => `<div class="l">${esc(d.name)}</div><div class="n dim">${d.shock}</div>${dv(d.imp, max)}<div class="n ${cls(d.imp)}">${fs(d.imp, 2)}</div><div class="n ${cls(d.imp_jpy)}">${yen(d.imp_jpy)}</div><div class="n ${cls(d.act)}">${fs(d.act, 2)}</div><div class="n dim">${d.imp_x == null ? '–' : fs(d.imp_x, 2)}</div><div class="n ${Math.abs(d.t || 0) < 2 ? 'dim' : ''}">${f(d.t, 1)}</div>`).join('') + '</div>'
    : '<span class="dim">No driver series available</span>';
  const v = s.var, w = v.worst || [];
  const tail = [['Parametric VaR 95% (1d)', `${f(k.var95_pct, 2)} % · ${yen(k.var95)}`], ['Historical VaR 95% (1d)', `${f(v.hist95, 2)} % · ${yen(v.hist95_jpy)}`], ['Expected shortfall 95% (1d)', `${f(v.es95, 2)} % · ${yen(v.es95_jpy)}`]]
    .concat(w.map((x) => [`Worst ${x.k}d`, `${f(x.v, 2)} % <span class="dim">${x.k > 1 ? x.d0.slice(5) + '–' : ''}${x.d1.slice(5)}</span>`]));
  const wd = `<table style="margin-top:10px"><thead><tr><th>Worst ${esc(s.bench)} days</th><th class="n">${esc(s.bench)}</th><th class="n">${BK()}</th><th class="n">Active</th></tr></thead><tbody>${s.worst.map((x) =>
    `<tr><td>${x.d}</td><td class="n ${cls(x.b)}">${fs(x.b, 2)}</td><td class="n ${cls(x.p)}">${fs(x.p, 2)}</td><td class="n ${cls(x.a)}">${fs(x.a, 2)}</td></tr>`).join('')}</tbody></table>`;
  const hd = s.hedge.map((h) => `<span>${esc(h.name)}</span><b>${h.notional < 0 ? 'Short' : 'Long'} ${yen(Math.abs(h.notional))}</b><span class="dim" style="padding-left:10px">ratio ${f(h.ratio, 2)} · R² ${f(h.r2, 2)}</span><b>vol ${f(h.vol_before, 1)} → ${f(h.vol_after, 1)} %</b>`).join('');
  const lg = s.legs, legs = lg ? `<div class="subh">Long / short legs <small>vs TOPIX</small></div><div class="stats">
      <span>Beta long / short</span><b>${f(lg.beta_long, 2)} / ${f(lg.beta_short, 2)}</b><span>Vol long / short</span><b>${f(lg.vol_long, 1)} / ${f(lg.vol_short, 1)} %</b>
      <span>Correlation between legs</span><b>${f(lg.corr, 2)}</b><span>Net beta (per unit of gross)</span><b class="${cls(lg.net_beta)}">${fs(lg.net_beta, 3)}</b>
      <span>Short notional now</span><b>${yen(lg.short_jpy)}</b><span>Beta-neutral short notional</span><b>${lg.neutral_short_jpy == null ? '–' : `${yen(lg.neutral_short_jpy)} <span class="dim">(${f(lg.neutral_ratio, 2)}× long)</span>`}</b></div>` : '';
  return card('c6', 'Scenarios', `historical beta of the current holdings · last ${s.n} business days`, sc + `<div class="note">Impact = beta × shock, from a regression of the basket's daily return (current weights held fixed) on each driver. US drivers use the previous US session. Not a forecast; weak when |t| &lt; 2.</div>`) +
    card('c3', 'Tail risk', `last ${v.n} business days`, `<div class="stats">${tail.map((x) => `<span>${x[0]}</span><b>${x[1]}</b>`).join('')}</div>${wd}`) +
    card('c3', 'Hedge', 'minimum-variance hedge with index futures', `<div class="stats">${hd || '<span class="dim">–</span>'}</div>${legs}<div class="note">Hedge ratio = cov(basket, index) / var(index) on daily returns; the notional is for the current gross of ${yen(k.gross)}. Index returns stand in for futures (no basis, roll or margin).</div>`);
}

// Rebalance tab: current holdings (a saved basket) → the basket in the editor
async function vReb(el) {
  const opts = SAVED.map((b) => `<option value="${esc(b.id)}" ${S.reb.from === b.id ? 'selected' : ''}>${esc(b.name)}${b.src === 'bbg' ? ' (BloombergDB)' : ''}</option>`).join('');
  el.innerHTML = `<div class="rebbar"><span class="lbl">Current holdings</span><select id="rebFrom"><option value="">— pick a saved basket —</option>${opts}</select>
      <label><input type="checkbox" id="rebLot" ${S.reb.lot ? 'checked' : ''}> Round lots of 100</label><div class="sp"></div>
      <span class="dim">Target = the basket in the editor</span><button class="btn" id="rebCsv">Export trades CSV</button><button class="btn ghost" id="rebClose" title="Back to the analysis tabs">✕</button></div><div id="rebBody" style="display:contents"></div>`;
  $('#rebClose').onclick = () => setTab(S.backTab || 'ov');
  $('#rebFrom').onchange = (e) => { S.reb.from = e.target.value; persist(); vReb(el); };
  $('#rebLot').onchange = (e) => { S.reb.lot = e.target.checked; persist(); vReb(el); };
  const body = $('#rebBody');
  $('#rebCsv').onclick = () => {
    if (!REB) return toast('No trades to export');
    const R = REB.rows, q = (s) => `"${String(s).replace(/"/g, '""')}"`;
    const rows = R.code.map((c, i) => i).filter((i) => R.trade[i]);
    const csv = '\ufeffcode,name,side,shares,price,notional_jpy,status,current_shares,target_shares\r\n' + rows.map((i) => [R.code[i], q(R.name[i]), R.side[i], Math.abs(R.trade[i]), R.px[i], Math.abs(R.notional[i]), R.status[i], R.cur[i], R.tgt[i]].join(',')).join('\r\n');
    const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv' })); a.download = `${S.name || 'basket'}_trades_${A.asof}.csv`; a.click(); URL.revokeObjectURL(a.href);
  };
  if (!S.reb.from) { REB = null; body.innerHTML = '<div class="empty">Pick the basket you hold now. The trade list takes you from it to the basket in the editor.</div>'; return; }
  let r;
  try { r = await (await fetch('api/trades', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ from_id: S.reb.from, from_notional: A.kpi.gross, to: reqBody(), part: +S.part, lot: S.reb.lot }) })).json(); }
  catch (e) { body.innerHTML = '<div class="empty">Cannot reach the server</div>'; return; }
  if (r.error || r.empty) { REB = null; body.innerHTML = `<div class="empty">${esc(r.error || 'Nothing to compare')}</div>`; return; }
  REB = r;
  const s = r.summary, a = r.cur, b = r.tgt, R = r.rows;
  const row = (t, x, y, d, sgn) => `<tr><td>${t}</td><td class="n">${x}</td><td class="n">${y}</td><td class="n ${sgn ? cls(d) : 'dim'}">${d == null || isNaN(d) ? '' : fs(d, 2)}</td></tr>`;
  const num = (k, d) => row(k[0], f(a[k[1]], d), f(b[k[1]], d), b[k[1]] != null && a[k[1]] != null ? b[k[1]] - a[k[1]] : null);
  const cmp = a && b ? `<table><thead><tr><th></th><th class="n">${esc(r.from_name || 'Current')}</th><th class="n">Target</th><th class="n">Change</th></tr></thead><tbody>` +
    row('# Names', f(a.n), f(b.n), b.n - a.n) + row('Gross notional', yen(a.gross), yen(b.gross), null) +
    [[['Beta', 'beta'], 2], [['Est. volatility %', 'vol'], 2], [['Tracking error %', 'te'], 2], [['TE (model) %', 'te_model'], 2], [['Active share %', 'active_share'], 1], [['Effective N', 'eff_n'], 1],
      [['Top 10 weight %', 'top10'], 1], [['Wtd avg %ADV', 'padv_w'], 2], [['P/B', 'pbr'], 2], [['P/E', 'per'], 1], [['Div yield %', 'dy'], 2]].map((x) => num(x[0], x[1])).join('') + `</tbody></table><div class="note">vs ${esc(b.bench)}; both sides analysed with the same benchmark, period and participation.</div>` : '<span class="dim">–</span>';
  const st = [['Trades', `${s.n_trades} <span class="dim">(${s.n_buy} buys / ${s.n_sell} sells)</span>`], ['New / exit / unchanged', `${s.n_new} / ${s.n_exit} / ${s.n_hold}`], ['Buy', yen(s.buy)], ['Sell', yen(s.sell)], ['Net', yen(s.net)],
    ['One-way turnover', f(s.turnover, 1) + ' %'], ['Est. cost', `${f(s.cost_bps, 1)} bp of traded · ${yen(s.cost_jpy)}`], ['Est. cost vs target gross', f(s.cost_bps_nav, 2) + ' bp'],
    [`Days to complete <span class="dim">${Math.round(s.part * 100)}% part.</span>`, `${s.days} d`], ['Names above participation', `${s.n_over} / ${s.n_trades}`]];
  const dbars = (list, d, u) => { const mx = Math.max(0.01, ...list.map((x) => Math.abs((x.b || 0) - (x.a || 0))));
    return `<div class="bars" style="grid-template-columns:minmax(110px,1.2fr) 52px 52px 1fr 52px"><div class="h"></div><div class="h n">Current</div><div class="h n">Target</div><div class="h">Change</div><div class="h n">${u}</div>${list.map((x) =>
      `<div class="l">${esc(x.k)}</div><div class="n dim">${fs(x.a, d)}</div><div class="n">${fs(x.b, d)}</div>${dv((x.b || 0) - (x.a || 0), mx)}<div class="n ${cls((x.b || 0) - (x.a || 0))}">${fs((x.b || 0) - (x.a || 0), d)}</div>`).join('')}</div>`; };
  const LIM = 400, n = Math.min(LIM, R.code.length), pmax = Math.max(1, s.part * 100) * 3;
  const tbl = `<div class="tw" style="max-height:none"><table><thead><tr><th>Code</th><th>Name</th><th>Sector</th><th>Status</th><th>Side</th><th class="n">Current sh</th><th class="n">Target sh</th><th class="n">Trade sh</th><th class="n">Notional ¥mn</th><th class="n">W cur %</th><th class="n">W tgt %</th><th class="n">%ADV</th><th class="n">Days</th><th class="n">Cost bp</th><th class="n">Cost ¥k</th></tr></thead><tbody>${Array.from({ length: n }, (_, i) =>
    `<tr><td class="code">${R.code[i]}</td><td class="nm">${esc(R.name[i])}</td><td class="dim">${esc(R.sector[i])}</td><td class="st-${R.status[i]}">${R.status[i]}</td><td>${R.side[i] ? `<span class="tag ${R.side[i] === 'SELL' ? 's' : ''}">${R.side[i] === 'SELL' ? 'S' : 'B'}</span>` : ''}</td><td class="n dim">${f(R.cur[i])}</td><td class="n">${f(R.tgt[i])}</td><td class="n ${cls(R.trade[i])}">${R.trade[i] ? fs(R.trade[i], 0) : ''}</td><td class="n">${R.trade[i] ? f(R.notional[i] / 1e6, 1) : ''}</td><td class="n dim">${f(R.w_cur[i], 2)}</td><td class="n">${f(R.w_tgt[i], 2)}</td><td class="n">${R.trade[i] ? f(R.padv[i], 1) + cellBar(R.padv[i], pmax, R.padv[i] > pmax ? 'hot' : R.padv[i] > s.part * 100 ? 'mid' : '') : ''}</td><td class="n">${R.trade[i] ? f(R.days[i], 1) : ''}</td><td class="n">${R.trade[i] ? f(R.cost[i], 1) : ''}</td><td class="n">${R.trade[i] ? f(R.cost_jpy[i] / 1e3, 0) : ''}</td></tr>`).join('')}</tbody></table>${R.code.length > n ? `<div class="note">Showing the ${n} largest of ${R.code.length} rows; the CSV has all trades.</div>` : ''}</div>`;
  body.innerHTML = card('c5', 'Before / after', '', cmp) + card('c3', 'Trade summary', s.lot ? 'round lots of 100' : 'fractional shares', `<div class="stats">${st.map((x) => `<span>${x[0]}</span><b>${x[1]}</b>`).join('')}</div>`) +
    card('c4', 'Largest exposure changes', 'active vs benchmark', r.diff ? `${dbars(r.diff.sectors, 1, 'pt')}<div class="subh">Style <small>active exposure (σ)</small></div>${dbars(r.diff.styles, 2, 'σ')}` : '<span class="dim">–</span>') +
    card('c12', 'Trade list', `sorted by size · %ADV bar turns amber above ${Math.round(s.part * 100)}% participation, red above 3×`, tbl);
}

function vRisk(el) {
  const R = A.rows, k = A.kpi;
  const ord = rowsOf().sort((a, b) => Math.abs(R.rc[b]) - Math.abs(R.rc[a])).slice(0, 15), max = Math.max(1, ...ord.map((i) => Math.max(Math.abs(R.rc[i]), Math.abs(R.w[i]))));
  const st = [['Est. volatility (ann.)', f(k.vol, 2) + ' %'], [`Beta (vs ${bnName()})`, f(k.beta, 3)], ['Tracking error', f(k.te, 2) + ' %'],
    ['Correlation / R²', `${f(k.corr, 2)} / ${f(k.r2, 2)}`], ['VaR 95% (1d)', `${yen(k.var95)} · ${f(k.var95_pct, 2)} %`], ['Diversification ratio', f(k.div_ratio, 2)],
    ['Avg pairwise corr. (top names)', f(k.avg_corr, 2)], ['Effective N', f(k.eff_n, 1)], ['Max weight / top 5', `${f(k.max_w, 1)} % / ${f(k.top5, 1)} %`], ['Max drawdown (period)', f(k.mdd, 1) + ' %']];
  const sec = A.sectors.filter((s) => Math.abs(s.w) > 1e-9).sort((a, b) => Math.abs(b.rc) - Math.abs(a.rc)).slice(0, 12), smax = Math.max(1, ...sec.map((s) => Math.max(Math.abs(s.rc), Math.abs(s.w))));
  const lg = `<span class="lg"><span><i style="background:var(--accent);height:6px"></i>Risk contribution</span><span><i style="background:var(--bench);height:6px"></i>Weight</span></span>`;
  el.innerHTML =
    card('c4', 'Risk metrics', `sample covariance · last ${A.params.lookback} business days`, `<div class="stats">${st.map((s) => `<span>${s[0]}</span><b>${s[1]}</b>`).join('')}</div>`) +
    card('c4', 'Risk contribution by stock', 'top 15 · %', `<div class="bars" style="grid-template-columns:fit-content(50%) 1fr 44px 44px"><div class="h"></div><div class="h"></div><div class="h n">Risk</div><div class="h n">Weight</div>${ord.map((i) => `<div class="l" data-code="${R.code[i]}" title="${esc(R.name[i])}">${esc(R.name[i])}</div>${pb2(R.rc[i], R.w[i], max)}<div class="n">${f(R.rc[i], 1)}</div><div class="n dim">${f(R.w[i], 1)}</div>`).join('')}</div>`, lg) +
    card('c4', 'Risk contribution by sector', '%', `<div class="bars" style="grid-template-columns:fit-content(50%) 1fr 44px 44px"><div class="h"></div><div class="h"></div><div class="h n">Risk</div><div class="h n">Weight</div>${sec.map((s) => `<div class="l">${esc(s.k)}</div>${pb2(s.rc, s.w, smax)}<div class="n">${f(s.rc, 1)}</div><div class="n dim">${f(s.w, 1)}</div>`).join('')}</div>`, lg) +
    scenCards() +
    fmRiskCards() +
    card('c12', 'Correlation matrix', `the ${A.corr.labels.length} largest risk contributors · daily returns`, `<div class="chart" id="ch_corr" style="height:${Math.min(620, 60 + A.corr.labels.length * 24)}px"></div>`);
  chart('ch_corr', HeatMap).set(A.corr);
}

// Market tab: factor returns (what has been paying) and how the stored baskets relate (which ones are the same bet)
let MK = null, mkSort = 'm1', mkBusy = false;
const heat = (v, mx) => fxBg(v == null ? null : v * 2.5 / (mx || 1));
const mkKey = () => U.version + '|' + SAVED.map((b) => b.id + (b.version || '') + (b.updated || '')).join(',');
async function vMkt(el) {
  if (!MK || MK._v !== mkKey()) {
    if (mkBusy) return; mkBusy = true;
    if (!MK) el.innerHTML = '<div class="empty">Loading …</div>';
    try { MK = await (await fetch('api/market')).json(); } catch (e) { mkBusy = false; el.innerHTML = '<div class="empty">Cannot reach the server</div>'; return; }
    mkBusy = false;
    MK._v = mkKey();
    if (S.tab !== 'mkt') return;
  }
  const F = MK.factors, B = MK.baskets, W = [['d1', '1D'], ['w1', '1W'], ['m1', '1M'], ['m3', '3M'], ['all', F ? F.n + 'd' : 'All']];
  const ftab = (rows, first) => {
    const mx = {}; W.forEach(([k]) => (mx[k] = Math.max(0.01, ...rows.map((x) => Math.abs(x[k] || 0)))));
    const ord = rows.slice().sort((a, b) => (b[mkSort] || 0) - (a[mkSort] || 0));
    return `<div class="tw" style="max-height:none"><table class="mk"><thead><tr><th>${first}</th>${W.map(([k, t]) => `<th class="n s ${mkSort === k ? 'desc' : ''}" data-mk="${k}">${t}</th>`).join('')}<th class="n" title="Annualized volatility of the factor's daily return">Vol%</th></tr></thead><tbody>${ord.map((x) =>
      `<tr><td title="${esc(x.desc || '')}">${esc(x.name)}</td>${W.map(([k]) => `<td class="fx" style="${heat(x[k], mx[k])}">${x[k] == null ? '–' : fs(x[k], 2)}</td>`).join('')}<td class="n dim">${f(x.vol, 1)}</td></tr>`).join('')}</tbody></table></div>`;
  };
  const tag = F && F.prelim ? ` <span class="tag w" title="Factor model estimated from ${F.n} business days">Indicative</span>` : '';
  let h = '';
  if (F) {
    h += `<div class="c7" style="display:grid;gap:10px;align-content:start">` +
      card('', 'Style factor returns' + tag, `${F.first} – ${F.last} · %, sum of daily returns · return of +1σ exposure to the style, other exposures zero · click a period to sort`, ftab(F.styles, 'Style') +
        (F.mkt ? `<div class="note">Market factor: 1D ${fs(F.mkt.d1, 2)} · 1W ${fs(F.mkt.w1, 2)} · 1M ${fs(F.mkt.m1, 2)} · 3M ${fs(F.mkt.m3, 2)} · ${F.n}d ${fs(F.mkt.all, 2)}%</div>` : '')) +
      card('', 'Cumulative style returns', `the six largest moves over ${W.find((w) => w[0] === mkSort)[1]} · %`, '<div class="lg2" id="mkLg"></div><div class="chart" id="ch_mk" style="height:300px"></div>') + '</div>' +
      card('c5', 'Industry factor returns' + tag, 'TSE-33 · % · net of market and styles', ftab(F.inds, 'Industry'));
  } else h += card('c12', 'Factor returns', '', '<span class="dim">The factor model is not connected</span>');
  if (B && B.corr) {
    const R = B.rows, mxw = {}; ['w1', 'm1', 'm3'].forEach((k) => (mxw[k] = Math.max(0.01, ...R.map((x) => Math.abs(x[k] || 0)))));
    const pl = (list) => `<table class="mk"><thead><tr><th>Basket</th><th>Basket</th><th class="n">Corr.</th><th class="n" title="Weight held in common, same side, % of gross">Overlap%</th></tr></thead><tbody>${list.map((p) =>
      `<tr><td class="lnk" data-bk="${esc(p.ai)}">${esc(p.a)}</td><td class="lnk" data-bk="${esc(p.bi)}">${esc(p.b)}</td><td class="fx" style="${heat(p.c, 1)}">${fs(p.c, 2)}</td><td class="n dim">${f(p.ov, 0)}</td></tr>`).join('')}</tbody></table>`;
    h += card('c7', 'Baskets: correlation of active returns', `${R.length} stored baskets · last ${B.look} days · active = return minus net exposure × TOPIX`, `<div class="chart" id="ch_mkc" style="height:${Math.min(640, 70 + R.length * 26)}px"></div>`) +
      `<div class="c5" style="display:grid;gap:10px;align-content:start">` +
      card('', 'Most alike', 'the same bet under two names · high correlation with little overlap = the same factors through different stocks', pl(B.alike)) +
      card('', 'Most opposite', 'they offset each other', pl(B.opposite)) + '</div>' +
      card('c12', 'Basket scoreboard', `active return vs TOPIX, % · tracking error annualized · nearest / most opposite = by correlation of active returns · click a name to open it`,
        `<div class="tw" style="max-height:none"><table class="mk"><thead><tr><th>Basket</th><th class="n">Names</th><th class="n">TE%</th><th class="n">1W</th><th class="n">1M</th><th class="n">3M</th><th>Nearest</th><th class="n">Corr.</th><th class="n">Overlap%</th><th>Most opposite</th><th class="n">Corr.</th></tr></thead><tbody>${R.slice().sort((a, b) => (b.m1 || 0) - (a.m1 || 0)).map((x) =>
          `<tr><td class="lnk" data-bk="${esc(x.id)}"><b>${esc(x.name)}</b>${x.ls ? ' <span class="dim">L/S</span>' : ''}</td><td class="n dim">${x.n}</td><td class="n">${f(x.te, 1)}</td>${['w1', 'm1', 'm3'].map((k) => `<td class="fx" style="${heat(x[k], mxw[k])}">${fs(x[k], 2)}</td>`).join('')}<td class="dim">${esc(x.near)}</td><td class="n">${fs(x.near_c, 2)}</td><td class="n dim">${f(x.near_ov, 0)}</td><td class="dim">${esc(x.far)}</td><td class="n">${fs(x.far_c, 2)}</td></tr>`).join('')}</tbody></table></div>`);
  } else h += card('c12', 'Baskets', '', '<span class="dim">Store at least two baskets to compare them</span>');
  el.innerHTML = h;
  $$('th[data-mk]', el).forEach((th) => (th.onclick = () => { mkSort = th.dataset.mk; vMkt(el); }));
  $$('[data-bk]', el).forEach((td) => (td.onclick = () => { setTab('ov'); pickBasket(td.dataset.bk); }));
  if (F) {
    const top = F.styles.slice().sort((a, b) => Math.abs(b[mkSort] || 0) - Math.abs(a[mkSort] || 0)).slice(0, PAL.length);
    $('#mkLg').innerHTML = top.map((x, i) => `<span><i style="background:var(${PAL[i]})"></i>${esc(x.name)}</span>`).join('');
    chart('ch_mk', LineChart).set({ x: F.dates, xfmt: xDate, base: 0, fmt: (v) => fs(v, 2) + '%', tfmt: (v) => v.toFixed(0), series: top.map((x, i) => ({ name: x.name, color: PAL[i], data: x.s, width: 1.8 })) });
  }
  if (B && B.corr) chart('ch_mkc', HeatMap).set({ labels: B.rows.map((x) => x.name), codes: B.rows.map((x) => x.name.slice(0, 9)), m: B.corr });
}

function vPerf(el) {
  const R = A.rows, b = A.bt, k = A.kpi;
  const ord = rowsOf().sort((x, y) => R.contrib[y] - R.contrib[x]);
  const nb = Math.min(10, Math.ceil(ord.length / 2)), best = ord.slice(0, nb), worst = ord.slice(nb).slice(-10).reverse();
  const cmax = Math.max(0.01, ...best.concat(worst).map((i) => Math.abs(R.contrib[i])));
  const cl = (list) => `<div class="bars" style="grid-template-columns:44px minmax(90px,1fr) 1.2fr 52px">${list.map((i) => `<div class="l dim">${R.code[i]}</div><div class="l" data-code="${R.code[i]}" title="${esc(R.name[i])}">${esc(R.name[i])}</div>${dv(R.contrib[i], cmax)}<div class="n ${cls(R.contrib[i])}">${fs(R.contrib[i], 2)}</div>`).join('')}</div>`;
  S.cmp = (S.cmp || []).filter((id) => SAVED.some((x) => x.id === id));       // a compared basket may have been deleted
  loadCmp();                                                                  // redraws this tab when the lines arrive
  const drawn = cmpItems().length > 0;
  el.innerHTML =
    card('c8', 'Cumulative performance', `${b.dates[0]} – ${b.dates[b.dates.length - 1]} · ${A.win && A.win.based ? `weights as of ${A.win.asof}${A.win.asof_i != null ? ' (marked)' : ''}, shares held` : 'holding current shares'} (no rebalancing, no costs, ex-dividends)`, cmpBar() + '<div class="chart lg" id="ch_perf"></div>', drawn ? '' : perfLegend()) +
    card('c4', 'Returns by period', '%', `<table><thead><tr><th>Period</th><th class="n">${BK()}</th><th class="n">${bnName()}</th><th class="n">Excess</th></tr></thead><tbody>${A.periods.map((p) =>
      `<tr><td>${p.k}</td><td class="n ${cls(p.p)}">${fs(p.p, 2)}</td><td class="n ${cls(p.b)}">${fs(p.b, 2)}</td><td class="n ${cls(p.a)}">${fs(p.a, 2)}</td></tr>`).join('')}</tbody></table>
      <div class="stats" style="margin-top:12px"><span>Period return</span><b class="${cls(k.bt_ret)}">${fs(k.bt_ret, 2)} %</b><span>Realized vol (ann.)</span><b>${f(k.bt_vol, 1)} %</b><span>Max drawdown</span><b>${f(k.mdd, 1)} %</b></div>`) +
    cmpCard() + lsCards() +
    card('c6', `Excess return`, `vs ${esc(bnName())} · cumulative %pt`, '<div class="chart sm" id="ch_ex"></div>') +
    card('c6', 'Drawdown', '%', '<div class="chart sm" id="ch_dd"></div>') +
    fmAttrCards() +
    card('c6', 'Top contributors', 'period · %pt', cl(best)) + card('c6', 'Bottom contributors', 'period · %pt', worst.length ? cl(worst) : '<span class="dim">–</span>');
  chart('ch_perf', LineChart).set(perfData(true));
  const bar = $('.cmpbar', el);
  bar.onclick = (e) => { const t = e.target.closest('[data-rm]'); if (t) cmpSet(t.dataset.rm === '*' ? [] : S.cmp.filter((id) => id !== t.dataset.rm)); };
  const add = $('#cmpAdd', el); if (add) add.onchange = () => { if (add.value) cmpSet(S.cmp.concat([add.value])); };
  chart('ch_ex', LineChart).set({ x: b.dates, xfmt: xDate, base: 0, fmt: (v) => fs(v, 2) + 'pt', tfmt: (v) => v.toFixed(0), series: [{ name: 'Excess', color: '--accent', data: b.ex, width: 2, fill: true }] });
  fmAttrDraw(); lsDraw();
  chart('ch_dd', LineChart).set({ x: b.dates, xfmt: xDate, base: 0, fmt: (v) => v.toFixed(2) + '%', tfmt: (v) => v.toFixed(0) + '%', series: [{ name: 'Drawdown', color: '--neg', data: b.dd, width: 1.5, fill: true }] });
}

// ───────── Editor ─────────
const UNIT_HEAD = { shares: 'Shares', weight: 'Weight', jpy: 'Notional (¥mn)' };
function renderEditor() {
  $('#bname').value = S.name || '';
  $$('#unitSeg button').forEach((b) => b.classList.toggle('on', b.dataset.v === S.unit));
  $('#watRow').style.display = S.unit === 'shares' ? 'none' : '';
  $$('#watSeg button').forEach((b) => b.classList.toggle('on', b.dataset.v === S.wat));
  const wd = $('#watDate'); wd.style.display = S.wat === 'date' ? '' : 'none'; wd.value = S.wdate || '';
  $('#vhead').textContent = UNIT_HEAD[S.unit];
  $('#notional').value = S.notional; $('#notional').disabled = S.unit !== 'weight';
  $('#ecount').textContent = `${S.rows.length} rows`;
  if (!$('#pane-edit').classList.contains('on')) { edStale = true; return; }     // the rows are drawn when the pane is opened (setAtab)
  edStale = false;
  const n = Math.min(S.rows.length, Math.max(edN, ED_STEP)); edN = n;
  $('#erows').innerHTML = S.rows.slice(0, n).map(erowHtml).join('') + erowMore(n);
}
const erowHtml = (r, i) => { const j = IX[r.c];
  return `<div class="erow" data-i="${i}"><input class="c" value="${esc(r.c)}" spellcheck="false"><span class="nm ${j == null ? 'bad' : ''}" title="${j == null ? '' : esc(C.name[j])}">${j == null ? (r.c ? 'Not found' : '') : esc(C.name[j])}</span><input class="v" value="${esc(r.v)}" inputmode="decimal" placeholder="${S.unit === 'weight' ? 'eq' : ''}"><button class="x" title="Remove">×</button></div>`; };
const erowMore = (n) => (S.rows.length > n ? `<div class="hint" id="emore">${f(n)} of ${f(S.rows.length)} rows · scroll for more</div>` : '');
function growEditor(to) {                              // add rows n … to-1 below the ones already drawn
  const n = edN, m = Math.min(S.rows.length, to); if (m <= n || edStale) return;
  const more = $('#emore'); if (more) more.outerHTML = '';
  edN = m; $('#erows').insertAdjacentHTML('beforeend', S.rows.slice(n, m).map((r, k) => erowHtml(r, n + k)).join('') + erowMore(m));
}
function setRows(rows, unit, name) {
  S.rows = rows; if (unit) S.unit = unit; if (name != null) S.name = name;
  edN = ED_STEP; $('#erows').scrollTop = 0; Object.keys(SCR).forEach((k) => { SCR[k] = 0; });     // another basket: lists and tabs start at the top
  renderEditor(); schedule(0);
}
function parsePaste(text) {
  const out = [];
  for (const line of text.split(/\r?\n/)) {
    if (!line.trim()) continue;
    const tk = (line.includes('\t') ? line.split('\t') : line.trim().split(/[,;\s]+/)).map((s) => s.trim()).filter(Boolean);
    if (!tk.length) continue;
    const c = normCode(tk[0]);
    if (IX[c] == null && !/^[0-9][0-9A-Z]{3,4}$/.test(c)) continue;          // header rows etc.
    let v = '';
    for (let i = tk.length - 1; i >= 1; i--) { const n = tk[i].replace(/[,%¥\s]/g, ''); if (n !== '' && isFinite(+n)) { v = n; break; } }
    out.push({ c, v });
  }
  return out;
}
function initEditor() {
  $('#bname').oninput = (e) => { S.name = e.target.value; persist(); };
  $('#unitSeg').onclick = (e) => { const v = e.target.dataset.v; if (!v || v === S.unit) return; S.unit = v; renderEditor(); schedule(0); };
  $('#notional').oninput = (e) => { S.notional = e.target.value; schedule(); };
  $('#btnClear').onclick = () => setRows([], null, '');
  $('#btnOpt').onclick = () => { const on = $('#optPanel').classList.toggle('on'); if (!on) $('#optRes').classList.remove('on'); };
  // Style-neutral: chips for the styles whose tilt is to be kept (left out of the neutrality target)
  const keep = new Set();
  const drawKeep = () => {
    const box = $('#optKeep'), m = FM(), on = $('#optSty').checked && m;
    box.style.display = on ? 'flex' : 'none'; if (!on) return;
    box.style.cssText = 'display:flex;flex-basis:100%;flex-wrap:wrap;gap:4px;align-items:center';
    box.innerHTML = '<span class="lbl" title="Styles left free: their tilt is not removed">Keep</span>' + m.styles.map((x) => `<span class="chip ${keep.has(x.key) ? 'on' : ''}" data-k="${x.key}" title="${esc(x.desc)} · active ${fs(x.a, 2)}σ">${esc(x.name)}</span>`).join('');
  };
  $('#optSty').onchange = () => { if ($('#optSty').checked && !FM()) { $('#optSty').checked = false; toast('Style-neutral needs the factor model'); } drawKeep(); };
  $('#optKeep').onclick = (e) => { const k = e.target.dataset.k; if (!k) return; keep.has(k) ? keep.delete(k) : keep.add(k); drawKeep(); };
  const runOpt = async (objective) => {
    if (!A) return toast('Basket is empty');
    const sn = $('#optSty').checked;
    if (sn) { const el = $('#optRes'); el.innerHTML = 'Optimizing … style-neutral takes a few seconds'; el.classList.add('on'); }
    let r;
    try { r = await (await fetch('api/optimize', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(Object.assign(reqBody(), { objective, maxw: +$('#optMax').value || 0, maxadv: +$('#optAdv').value || 0, max_turnover: +$('#optTo').value || 0, beta_neutral: $('#optBeta').checked, sector_neutral: $('#optSec').checked, style_neutral: sn, style_keep: [...keep], notional: A.kpi.gross })) })).json(); }
    catch (e) { return toast('Cannot reach the server'); }
    if (r.error) { const el = $('#optRes'); el.innerHTML = `<span class="w">${esc(r.error)}</span>`; el.classList.add('on'); return; }
    if (S.unit !== 'weight') S.notional = Math.round(A.kpi.gross / 1e6);
    setRows(r.weights.map((x) => ({ c: x[0], v: String(x[1]) })), 'weight');
    // Result summary stays under the panel until the next run
    const b4 = r.before, af = r.after, t = r.trade, nt = r.neutral || {}, L = [];
    L.push(objective === 'min_te' ? `TE <b>${f(b4.te, 2)}% → ${f(af.te, 2)}%</b> vs ${esc(r.bench)} · vol ${f(b4.vol, 1)}% → ${f(af.vol, 1)}%` : `Vol <b>${f(b4.vol, 1)}% → ${f(af.vol, 1)}%</b>${af.te != null ? ` · TE ${f(b4.te, 2)}% → ${f(af.te, 2)}%` : ''}`);
    L.push(`${r.long_short ? 'Net beta' : 'Beta'} ${fs(b4.net_beta, 2)} → <b>${fs(af.net_beta, 2)}</b>${nt.beta && !nt.beta.ok ? ` <span class="w">(target ${f(nt.beta.target, 0)} not reached)</span>` : ''} · max weight ${f(af.max_w, 1)}% · max %ADV ${f(af.max_padv, 1)}%`);
    if (nt.sector) L.push(nt.sector.ok ? 'Sector-neutral: <b>yes</b>' : `<span class="w">Sector gap ${fs(nt.sector.max_gap, 1)}pt in ${esc(nt.sector.name)} — full neutrality not reachable with these limits</span>`);
    if (nt.style) L.push(nt.style.ok ? `Style-neutral: <b>yes</b> · all ${nt.style.n} styles within 0.05σ` : `<span class="w">Style-neutral: closest possible · largest tilt left ${esc(nt.style.name)} ${fs(nt.style.max_gap, 2)}σ — these names cannot remove it; keep that style, add names or loosen the caps</span>`);
    L.push(`Turnover <b>${f(t.turnover, 1)}%</b> one-way · est. cost <b>${yen(t.cost_jpy)}</b> (${f(t.cost_bps_gross, 1)}bp of gross)${t.limited ? ` <span class="w">· stopped ${f(t.theta * 100, 0)}% of the way: the optimum needs ${f(t.turnover_full, 1)}%</span>` : ''}`);
    L.push(`${af.n} names${r.dropped ? ` (${r.dropped} dropped)` : ''}${r.n_at_cap ? ` · ${r.n_at_cap} at a cap` : ''} · in-sample, last ${r.lookback} days`);
    let stT = '';
    if (nt.style && r.styles) {                          // active tilt of every style, before and after, on one scale
      const mx = Math.max(0.5, ...r.styles.map((x) => Math.max(Math.abs(x.b), Math.abs(x.a))));
      stT = `<div class="bars" style="grid-template-columns:minmax(84px,1fr) 1fr 40px 1fr 40px;margin-top:8px;row-gap:2px"><div class="h">Active tilt, σ</div><div class="h">Before</div><div class="h n"></div><div class="h">After</div><div class="h n"></div>${r.styles.map((x) =>
        `<div class="l"${x.free ? ' style="color:var(--accent);font-weight:600" title="Kept: left free"' : ''}>${esc(x.name)}${x.free ? ' ★' : ''}</div>${dv(x.b, mx)}<div class="n dim">${fs(x.b, 2)}</div>${dv(x.a, mx)}<div class="n ${x.con && Math.abs(x.a) >= 0.05 ? 'w' : ''}"><b>${fs(x.a, 2)}</b></div>`).join('')}</div><div style="margin-top:4px">★ = kept on purpose · the others are pushed to zero</div>`;
    }
    const el = $('#optRes'); el.innerHTML = L.join('<br>') + stT; el.classList.add('on');
    toast('Weights updated');
  };
  $('#optTe').onclick = () => runOpt('min_te'); $('#optVol').onclick = () => runOpt('min_vol');
  // deep link: /?open=<basket>&pane=edit&opt=min_vol&optmax=4&optsty=BP,EY runs the optimizer once the first analysis is in
  window.runOptLink = (qs) => {
    $('#optPanel').classList.add('on');
    if (qs.get('optmax')) $('#optMax').value = qs.get('optmax');
    if (qs.get('optadv')) $('#optAdv').value = qs.get('optadv');
    if (qs.get('optsty') != null) { $('#optSty').checked = true; qs.get('optsty').split(',').filter(Boolean).forEach((k) => keep.add(k)); drawKeep(); }
    runOpt(qs.get('opt') === 'min_te' ? 'min_te' : 'min_vol');
  };
  $('#btnToShares').onclick = () => {
    if (!A) return; const R = A.rows;
    const rows = R.code.map((c, i) => ({ c, v: String(Math.round(R.shares[i] / 100) * 100) })).filter((r) => +r.v !== 0);
    setRows(rows, 'shares'); toast('Converted to shares in round lots of 100');
  };
  const er = $('#erows');
  er.addEventListener('input', (e) => {
    const row = e.target.closest('.erow'); if (!row) return; const r = S.rows[+row.dataset.i];
    if (e.target.classList.contains('c')) { r.c = normCode(e.target.value); const j = IX[r.c], nm = $('.nm', row); nm.textContent = j == null ? (r.c ? 'Not found' : '') : C.name[j]; nm.classList.toggle('bad', j == null); }
    else r.v = e.target.value;
    schedule();
  });
  er.addEventListener('click', (e) => { if (!e.target.classList.contains('x')) return; S.rows.splice(+e.target.closest('.erow').dataset.i, 1); renderEditor(); schedule(0); });
  er.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' && e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
    const row = e.target.closest('.erow'); if (!row) return; e.preventDefault();
    const nx = e.key === 'ArrowUp' ? row.previousElementSibling : row.nextElementSibling;
    if (nx && nx.classList.contains('erow')) { const t = $(e.target.classList.contains('c') ? '.c' : '.v', nx); t.focus(); t.select(); } else if (e.key === 'Enter') $('#q').focus();
  });
  $('#pane-edit').addEventListener('paste', (e) => {
    const text = (e.clipboardData || window.clipboardData).getData('text');
    if (!/[\n\t]/.test(text.trim()) && e.target.id !== 'q') return;
    const rows = parsePaste(text); if (!rows.length) return;
    if (rows.length === 1 && e.target.id !== 'q') return;
    e.preventDefault(); $('#q').value = ''; hideSugg();
    setRows(S.rows.concat(rows)); toast(`Added ${rows.length} rows`);
  });
  // search suggestions (code prefix, then English or Japanese name)
  const q = $('#q'), sg = $('#sugg'); let hits = [], sel = 0;
  const hideSugg = () => { sg.style.display = 'none'; hits = []; };
  window.hideSugg = hideSugg;
  const show = () => {
    const s = q.value.trim(); if (!s) return hideSugg();
    const up = s.toUpperCase(), lo = s.toLowerCase(), J = C.name_jp || []; hits = [];
    for (let i = 0; i < C.code.length && hits.length < 8; i++) if (C.code[i].startsWith(up)) hits.push(i);
    if (hits.length < 8) for (let i = 0; i < C.code.length && hits.length < 8; i++) if (!hits.includes(i) && (C.name[i].toLowerCase().includes(lo) || (J[i] && J[i].toLowerCase().includes(lo)))) hits.push(i);
    sel = 0;
    sg.innerHTML = hits.map((i, n) => `<div data-i="${i}" class="${n === 0 ? 'on' : ''}"><span>${C.code[i]}</span><span>${esc(C.name[i])}</span><span>${esc(C.sector[i])}</span></div>`).join('');
    sg.style.display = hits.length ? 'block' : 'none';
  };
  er.addEventListener('scroll', () => { if (edN < S.rows.length && er.scrollTop + er.clientHeight > er.scrollHeight - 400) growEditor(edN + ED_STEP * 2); });
  const add = (i) => {
    S.rows.push({ c: C.code[i], v: '' }); q.value = ''; hideSugg(); edN = S.rows.length; renderEditor(); schedule(0);     // the new row is the last one: draw down to it
    const last = er.querySelector('.erow:last-of-type .v'); if (last) { last.focus(); er.scrollTop = er.scrollHeight; }
  };
  q.oninput = show;
  q.onkeydown = (e) => {
    if (e.key === 'Enter' && hits.length) { e.preventDefault(); add(hits[sel]); }
    else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { if (!hits.length) return; e.preventDefault(); sel = (sel + (e.key === 'ArrowDown' ? 1 : hits.length - 1)) % hits.length; $$('div', sg).forEach((d, n) => d.classList.toggle('on', n === sel)); }
    else if (e.key === 'Escape') hideSugg();
  };
  sg.onmousedown = (e) => { const d = e.target.closest('div[data-i]'); if (d) { e.preventDefault(); add(+d.dataset.i); } };
  q.onblur = () => setTimeout(hideSugg, 120);
}

// ───────── Builder ─────────
const RNG = [['mcap', 'Mkt cap (¥bn)'], ['adv', 'ADV 20d (¥bn)'], ['pbr', 'PBR (x)'], ['per', 'PER (x)'], ['dy', 'Div yield (%)'], ['roe', 'ROE (%)'], ['mom', 'Mom 12-1 (%)'], ['r3m', '3M return (%)'], ['vol', 'Vol 60d (%)'], ['beta', 'Beta']];
const SORTS = [['mcap', 'Mkt cap'], ['adv', 'ADV'], ['bw', 'TOPIX weight'], ['dy', 'Div yield'], ['roe', 'ROE'], ['pbr', 'PBR'], ['per', 'PER'], ['mom', 'Momentum 12-1'], ['r1m', '1M return'], ['r3m', '3M return'], ['vol', 'Volatility'], ['beta', 'Beta']];
const UNIV = {
  topix: (i) => C.bw[i] > 0, t100: (i) => C.size[i] === 'TOPIX Core30' || C.size[i] === 'TOPIX Large70', core30: (i) => C.size[i] === 'TOPIX Core30',
  large70: (i) => C.size[i] === 'TOPIX Large70', mid400: (i) => C.size[i] === 'TOPIX Mid400',
  t500: (i) => C.size[i] === 'TOPIX Core30' || C.size[i] === 'TOPIX Large70' || C.size[i] === 'TOPIX Mid400',
  small: (i) => C.size[i].startsWith('TOPIX Small'), prime: (i) => C.segment[i] === 'Prime', standard: (i) => C.segment[i] === 'Standard',
  growth: (i) => C.segment[i] === 'Growth', all: () => true,
};
function capWeights(w, cap) {
  const n = w.length; let s = w.reduce((a, b) => a + b, 0); if (!(s > 0)) return w.map(() => 0);
  w = w.map((x) => x / s); const fixed = new Array(n).fill(false);
  for (let it = 0; it < 60; it++) {
    let over = false, fsum = 0, free = 0;
    for (let i = 0; i < n; i++) if (!fixed[i] && w[i] > cap[i] + 1e-12) { w[i] = cap[i]; fixed[i] = true; over = true; }
    for (let i = 0; i < n; i++) if (fixed[i]) fsum += w[i]; else free += w[i];
    if (!over || free <= 0) break;
    const k = (1 - fsum) / free; for (let i = 0; i < n; i++) if (!fixed[i]) w[i] *= k;
  }
  return w;
}
function buildCompute() {
  const b = S.b, inU = UNIV[b.univ] || UNIV.topix, secs = new Set(b.sectors), excl = new Set(String(b.excl || '').split(/[,\s]+/).map(normCode).filter(Boolean));
  const rng = RNG.map(([k]) => { const r = b.rng[k] || {}, lo = r.lo === '' || r.lo == null ? null : +r.lo, hi = r.hi === '' || r.hi == null ? null : +r.hi; return lo == null && hi == null ? null : [C[k], lo, hi]; }).filter(Boolean);
  let ix = [];
  outer: for (let i = 0; i < C.code.length; i++) {
    if (C.px[i] == null || C.adv[i] == null || !inU(i)) continue;
    if (secs.size && !secs.has(C.sector[i])) continue;
    if (excl.has(C.code[i])) continue;
    for (const [col, lo, hi] of rng) { const v = col[i]; if (v == null || (lo != null && v < lo) || (hi != null && v > hi)) continue outer; }
    ix.push(i);
  }
  const sc = C[b.sort] || C.mcap, d = +b.dir || -1;
  ix.sort((x, y) => { const a = sc[x], c = sc[y]; if (a == null) return 1; if (c == null) return -1; return d * (a - c); });
  const top = parseInt(b.top, 10); if (top > 0) ix = ix.slice(0, top);
  const raw = ix.map((i) => (b.wt === 'mcap' ? C.mcap[i] : b.wt === 'topix' ? C.bw[i] : b.wt === 'invvol' ? (C.vol[i] > 0 ? 1 / C.vol[i] : 0) : b.wt === 'adv' ? C.adv[i] : 1) || 0);
  const notional = (+b.notional || 1000) * 1e6, mw = +b.maxw > 0 ? +b.maxw / 100 : 1, ma = +b.maxadv > 0 ? +b.maxadv / 100 : null;
  const cap = ix.map((i) => Math.min(mw, ma == null ? 1 : ma * C.adv[i] * 1e9 / notional));
  const w = capWeights(raw, cap);
  return { ix, w, notional, invested: w.reduce((a, c) => a + c, 0) };
}
function buildPreview() {
  const r = buildCompute(); $('#b_cnt').textContent = f(r.ix.length);
  $('#b_note').innerHTML = r.ix.length && r.invested < 0.999 ? `<span style="color:var(--warn)">· ${f((1 - r.invested) * 100, 1)}% uninvested due to caps</span>` : '';
  persist(); return r;
}
function initBuilder() {
  const b = S.b;
  const secs = Array.from(new Set(C.sector.filter((s, i) => C.bw[i] > 0))).sort((x, y) => x.localeCompare(y, 'en'));
  $('#bsectors').innerHTML = secs.map((s) => `<span class="chip ${b.sectors.includes(s) ? 'on' : ''}" data-s="${esc(s)}">${esc(s)}</span>`).join('');
  $('#bsectors').onclick = (e) => { const s = e.target.dataset.s; if (!s) return; const i = b.sectors.indexOf(s); if (i >= 0) b.sectors.splice(i, 1); else b.sectors.push(s); e.target.classList.toggle('on'); buildPreview(); };
  $('#branges').innerHTML = RNG.map(([k, t]) => `<div class="rng"><span>${t}</span><input type="number" data-k="${k}" data-e="lo" placeholder="Min" value="${(b.rng[k] || {}).lo ?? ''}"><i>–</i><input type="number" data-k="${k}" data-e="hi" placeholder="Max" value="${(b.rng[k] || {}).hi ?? ''}"></div>`).join('');
  $('#branges').oninput = (e) => { const k = e.target.dataset.k; if (!k) return; (b.rng[k] = b.rng[k] || {})[e.target.dataset.e] = e.target.value; buildPreview(); };
  $('#b_sort').innerHTML = SORTS.map(([k, t]) => `<option value="${k}">${t}</option>`).join('');
  const bind = (id, key, chk) => { const el = $(id); if (chk) el.checked = !!b[key]; else el.value = b[key] ?? ''; el.oninput = () => { b[key] = chk ? el.checked : el.value; buildPreview(); }; };
  bind('#b_univ', 'univ'); bind('#b_excl', 'excl'); bind('#b_sort', 'sort'); bind('#b_dir', 'dir'); bind('#b_top', 'top'); bind('#b_wt', 'wt');
  bind('#b_notional', 'notional'); bind('#b_maxw', 'maxw'); bind('#b_maxadv', 'maxadv'); bind('#b_lot', 'lot', true);
  $('#b_reset').onclick = () => { S.b = JSON.parse(JSON.stringify(DEF.b)); initBuilder(); };
  $('#b_apply').onclick = () => {
    const r = buildPreview(); if (!r.ix.length) return toast('No matching stocks');
    if (matchMedia('(max-width: 760px)').matches) mview('main');
    const ul = $('#b_univ').selectedOptions[0].textContent.replace(/\s*\(.*\)/, '').replace(/\s+/g, ''), name = S.name || `${ul}_${$('#b_sort').selectedOptions[0].textContent}${b.top ? '_top' + b.top : ''}`;
    let rows, unit;
    if (b.lot) { unit = 'shares'; rows = r.ix.map((i, n) => ({ c: C.code[i], v: String(Math.round(r.w[n] * r.notional / C.px[i] / 100) * 100) })).filter((x) => +x.v > 0); }
    else { unit = 'weight'; S.notional = Math.round(r.notional * r.invested / 1e6); rows = r.ix.map((i, n) => ({ c: C.code[i], v: (r.w[n] * 100).toFixed(4) })).filter((x) => +x.v > 0); }
    setRows(rows, unit, name); toast(`Applied ${rows.length} names to the basket`);
  };
  buildPreview();
}

// ───────── Save / load / export ─────────
function exportRows() {
  const R = A.rows;
  return R.code.map((c, i) => ({ code: c, name: R.name[i], side: R.side[i] > 0 ? 'BUY' : 'SELL', shares: Math.abs(Math.round(R.shares[i])), px: R.px[i], notional: Math.abs(Math.round(R.notional[i])), w: R.w[i] }));
}
function initIO() {
  $('#btnCsv').onclick = () => {
    if (!A) return toast('Basket is empty');
    const q = (s) => `"${String(s).replace(/"/g, '""')}"`;
    const csv = '﻿code,name,side,shares,price,notional_jpy,weight_pct\r\n' + exportRows().map((r) => [r.code, q(r.name), r.side, r.shares, r.px, r.notional, r.w].join(',')).join('\r\n');
    const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv' }));
    a.download = `${S.name || 'basket'}_${A.asof}.csv`; a.click(); URL.revokeObjectURL(a.href);
  };
  $('#btnReport').onclick = () => {
    if (!A) return toast('Basket is empty');
    try { localStorage.setItem('bl.report', JSON.stringify({ name: S.name || 'Basket', req: reqBody(), pitch: currentPitch() })); } catch (e) { return toast('Could not open the report'); }   // a basket opened from Ideas keeps its pitch page
    window.open('report.html', '_blank');
  };
  $('#btnCopy').onclick = async () => {
    if (!A) return toast('Basket is empty');
    const t = 'code\tside\tshares\r\n' + exportRows().map((r) => `${r.code}\t${r.side}\t${r.shares}`).join('\r\n');
    try { await navigator.clipboard.writeText(t); toast(`Copied ${A.kpi.n} names`); } catch (e) { toast('Copy failed'); }
  };
  $('#btnSave').onclick = async () => {
    const rows = S.rows.filter((r) => r.c);
    if (!rows.length) return toast('Basket is empty');
    if (!S.name.trim()) { $('#bname').focus(); return toast('Enter a basket name'); }
    const r = await post('api/basket/save', { name: S.name.trim(), unit: S.unit, notional: S.unit === 'weight' ? +S.notional || null : null, positions: rows.map((x) => [x.c, x.v]), asof: asofOf() || null });
    if (r.error) return toast('Save failed: ' + r.error, 4000);
    S.name = r.name; $('#bname').value = r.name; persist(); LOADED.id = r.name; LOADED.sig = sig();
    toast(r.created ? `Saved "${r.name}" to the library` : r.changed ? `Saved "${r.name}" as version ${r.version}` : `"${r.name}" is unchanged (version ${r.version})`, 3000);
    refreshSaved();
  };
  initLibrary(); initGroup(); initRail(); initStock();
}
const post = async (url, body) => { try { return await (await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })).json(); } catch (e) { return { error: 'Cannot reach the server' }; } };
const getj = async (url) => { try { return await (await fetch(url)).json(); } catch (e) { return { error: 'Cannot reach the server' }; } };

// Saved baskets feed three places: the library, the benchmark picker and "Current holdings" on the Rebalance tab
function fillBench() {
  const bsel = $('#benchSel'), groups = [];
  const opts = U.benches.concat(SAVED.map((b) => ({ id: 'basket:' + b.id, name: b.name, group: b.src === 'bbg' ? 'BloombergDB baskets' : 'Saved baskets', w: true })));
  opts.forEach((o) => { let g = groups.find((x) => x.k === o.group); if (!g) groups.push((g = { k: o.group, l: [] })); g.l.push(o); });
  bsel.innerHTML = groups.map((g) => `<optgroup label="${esc(g.k)}">${g.l.map((o) => `<option value="${esc(o.id)}">${esc(o.name)}${o.w ? '' : ' *'}</option>`).join('')}</optgroup>`).join('');
  return opts;
}
async function refreshSaved() {
  const list = await getj('api/baskets'); if (list.error) return;
  SAVED = list;
  const opts = fillBench();
  if (!opts.some((o) => o.id === S.bench)) { S.bench = opts[0].id; schedule(0); }       // the benchmark basket was renamed or deleted
  $('#benchSel').value = S.bench;
  if (S.reb.from && !SAVED.some((b) => b.id === S.reb.from)) S.reb.from = '';
  if (S.tab === 'reb') { dirty.reb = 1; renderTab(); }
  if (S.cmp.length) { dirty.perf = 1; if (S.tab === 'perf') renderTab(); }           // a compared basket was saved again, renamed or deleted
  renderRail(); loadSumm();
}

// ───────── Basket library (SQLite on the server: versions, trash) ─────────
const LIB = { tab: 'live', q: '', list: [], open: null, hist: [], edit: null };
function initLibrary() {
  const ov = $('#lib');
  const close = () => ov.classList.remove('on');
  $('#btnLoad').onclick = () => { ov.classList.add('on'); LIB.open = null; LIB.edit = null; loadLib(); setTimeout(() => $('#libQ').focus(), 30); };
  $('#libClose').onclick = close;
  ov.addEventListener('mousedown', (e) => { if (e.target === ov) close(); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && ov.classList.contains('on')) { if (LIB.edit) { LIB.edit = null; renderLib(); } else close(); } });
  $('#libQ').oninput = (e) => { LIB.q = e.target.value; renderLib(); };
  $('#libTab').onclick = (e) => { const v = e.target.dataset.v; if (!v) return; LIB.tab = v; LIB.open = null; LIB.edit = null; $$('#libTab button').forEach((b) => b.classList.toggle('on', b.dataset.v === v)); loadLib(); };
  const body = $('#libBody');
  body.addEventListener('click', async (e) => {
    const tr = e.target.closest('tr[data-id]'); if (!tr) return;
    const id = tr.dataset.id, act = (e.target.closest('[data-act]') || {}).dataset;
    if (!act) return;
    const done = async (r, msg) => { if (r.error) return toast(r.error, 4000); if (msg) toast(msg, 2600); await loadLib(); refreshSaved(); };
    switch (act.act) {
      case 'open': close(); openBasket(id, act.ver ? +act.ver : null); mview('main'); break;
      case 'hist': LIB.open = LIB.open === id ? null : id; LIB.hist = LIB.open ? await getj('api/basket/history?id=' + encodeURIComponent(id)) : []; renderLib(); break;
      case 'rename': LIB.edit = { id, f: 'name' }; renderLib(); break;
      case 'note': LIB.edit = { id, f: 'note' }; renderLib(); break;
      case 'dup': { let n = tr.dataset.name + ' copy', k = 1; while (LIB.list.some((b) => b.name === n)) n = `${tr.dataset.name} copy ${++k}`; done(await post('api/basket/duplicate', { id, name: n }), `Created "${n}"`); break; }
      case 'del': done(await post('api/basket/delete', { id }), `Moved "${tr.dataset.name}" to the trash`); break;
      case 'restore': done(await post('api/basket/restore', { id }), 'Restored'); break;
      case 'revert': done(await post('api/basket/revert', { id, version: +act.ver }), `Version ${act.ver} is current again (saved as a new version)`); LIB.open = null; break;
      case 'purge': {          // two clicks instead of a browser dialog
        const btn = e.target.closest('button');
        if (!btn.classList.contains('armed')) { btn.classList.add('armed'); btn.textContent = 'Click again to delete for good'; setTimeout(() => { if (btn.isConnected) { btn.classList.remove('armed'); btn.textContent = 'Delete permanently'; } }, 4000); return; }
        done(await post('api/basket/purge', { id }), 'Deleted permanently'); break;
      }
      default: break;
    }
  });
  const commit = async (inp) => {
    const ed = LIB.edit; if (!ed) return; LIB.edit = null;
    const v = inp.value.trim(), cur = LIB.list.find((b) => b.id === ed.id) || {};
    if (ed.f === 'name') {
      if (!v || v === cur.name) return renderLib();
      const r = await post('api/basket/rename', { id: ed.id, name: v }); if (r.error) { toast(r.error, 4000); return renderLib(); }
      if (S.name === cur.name) { S.name = r.name; $('#bname').value = r.name; persist(); }
      if (LOADED.id === ed.id) LOADED.id = r.id;
      if (S.bench === 'basket:' + ed.id) S.bench = 'basket:' + r.id;
      if (S.reb.from === ed.id) S.reb.from = r.id;
    } else {
      if (v === (cur.note || '')) return renderLib();
      const r = await post('api/basket/note', { id: ed.id, note: v }); if (r.error) toast(r.error, 4000);
    }
    await loadLib(); refreshSaved();
  };
  body.addEventListener('keydown', (e) => { if (e.target.tagName === 'INPUT' && e.key === 'Enter') { e.preventDefault(); commit(e.target); } });
  body.addEventListener('focusout', (e) => { if (e.target.tagName === 'INPUT' && LIB.edit) commit(e.target); });
}
async function loadLib() {
  const list = await getj('api/baskets' + (LIB.tab === 'trash' ? '?trash=1' : ''));
  LIB.list = list.error ? [] : list.filter((b) => (LIB.tab === 'bbg' ? b.src === 'bbg' : b.src !== 'bbg'));
  const st = await getj('api/store');
  $('#libFoot').innerHTML = st.error ? '' : `<span>${st.n} saved · ${st.trash} in trash</span><span>Every save that changes a basket adds a version; nothing is overwritten.</span><span class="sp"></span><span>${esc(st.path)}</span>`;
  renderLib();
}
function renderLib() {
  const q = LIB.q.trim().toLowerCase(), t = LIB.tab, U_ = { shares: 'Shares', weight: 'Weight', jpy: '¥mn' };
  const list = LIB.list.filter((b) => !q || (b.name + ' ' + (b.note || '')).toLowerCase().includes(q));
  const ed = LIB.edit, body = $('#libBody');
  if (!list.length) { body.innerHTML = `<div class="empty" style="padding:50px 0">${t === 'trash' ? 'The trash is empty' : t === 'bbg' ? 'No BloombergDB baskets' : q ? 'No match' : 'No saved baskets yet — build one in the editor and press Save'}</div>`; return; }
  const head = t === 'bbg' ? '<th>Name</th><th>Updated</th><th></th>' : `<th>Name</th><th class="n">Names</th><th>Unit</th><th class="n">Version</th><th>${t === 'trash' ? 'Deleted' : 'Updated'}</th><th>Note</th><th></th>`;
  body.innerHTML = `<table><thead><tr>${head}</tr></thead><tbody>` + list.map((b) => {
    const id = esc(b.id), at = `data-id="${id}" data-name="${esc(b.name)}"`;
    if (t === 'bbg') return `<tr ${at}><td class="nm2" data-act="open">${esc(b.name)}</td><td class="dim">${esc(b.updated || '')}</td><td class="act"><span class="dim">read-only</span><button class="pri" data-act="open">Open</button></td></tr>`;
    if (t === 'trash') return `<tr ${at}><td>${esc(b.name)}</td><td class="n">${b.n}</td><td class="dim">${U_[b.unit] || b.unit}</td><td class="n dim">v${b.version}</td><td class="dim">${esc(b.deleted || '')}</td><td class="dim">${esc(b.note || '')}</td><td class="act"><button data-act="restore">Restore</button><button class="danger" data-act="purge">Delete permanently</button></td></tr>`;
    const nameCell = ed && ed.id === b.id && ed.f === 'name' ? `<td><input value="${esc(b.name)}" spellcheck="false"></td>` : `<td class="nm2" data-act="open" title="Open">${esc(b.name)}</td>`;
    const noteCell = ed && ed.id === b.id && ed.f === 'note' ? `<td><input value="${esc(b.note || '')}" maxlength="500"></td>` : `<td class="note" data-act="note" title="${esc(b.note || 'Click to add a note')}">${esc(b.note || '')}</td>`;
    let h = '';
    if (LIB.open === b.id && Array.isArray(LIB.hist)) h = LIB.hist.map((v, i) => `<tr class="hist" ${at}><td>version ${v.version}${i === 0 ? ' · current' : ''}</td><td class="n">${v.n}</td><td>${U_[v.unit] || v.unit}</td><td></td><td>${esc(v.saved)}</td><td>${esc(v.comment || '')}</td><td class="act"><button data-act="open" data-ver="${v.version}">Open</button>${i === 0 ? '' : `<button data-act="revert" data-ver="${v.version}">Make current</button>`}</td></tr>`).join('');
    return `<tr ${at} class="${S.name === b.name ? 'cur' : ''}">${nameCell}<td class="n">${b.n}</td><td class="dim">${U_[b.unit] || b.unit}</td><td class="n dim">v${b.version}</td><td class="dim">${esc(b.updated)}</td>${noteCell}<td class="act"><button class="pri" data-act="open">Open</button><button data-act="hist" title="Version history">History${b.versions > 1 ? ` (${b.versions})` : ''}</button><button data-act="rename">Rename</button><button data-act="dup">Duplicate</button><a href="api/basket/csv?id=${encodeURIComponent(b.id)}" download="${esc(b.name)}.csv"><button type="button">CSV</button></a><button class="danger" data-act="del" title="Move to the trash (can be restored)">Delete</button></td></tr>${h}`;
  }).join('') + '</tbody></table>';
  const inp = body.querySelector('input'); if (inp) { inp.focus(); inp.select(); }
}
let watKeep = false;                                   // set by /?asof=…
let legKeep = false;                                   // set by /?leg=…: the first basket opened keeps that leg view
async function openBasket(id, version) {
  if (!legKeep) S.leg = 'net';
  legKeep = false;
  const r = await getj('api/basket?id=' + encodeURIComponent(id) + (version ? '&version=' + version : ''));
  if (r.error) return toast('Cannot load: ' + r.error, 4000);
  if (r.unit === 'weight' && r.notional) S.notional = r.notional;
  if (watKeep) watKeep = false;                                                                      // /?asof=… wins for the first basket opened
  else if (r.asof) { S.wat = 'date'; S.wdate = r.asof; } else if (S.wat === 'date') S.wat = 'latest';   // the date belongs to the basket that has it
  setRows(r.positions.map((p) => ({ c: normCode(p[0]), v: p[1] || '' })), r.unit, r.name);
  LOADED.id = id; LOADED.sig = version ? '~' : sig();
  if (version) toast(`Opened version ${version} of "${r.name}" — press Save to make it the current version`, 4500);
}

// ───────── Basket list (left pane) ─────────
// SUMM: one summary per stored basket (server: /api/baskets/summary, always vs TOPIX over one year).
// LOADED: which stored basket the editor holds, and what it looked like when opened, so edits can be told apart.
let SUMM = {}, DRAFT = null, pendingStock = null, pendingOpt = null, setAtab = () => {};
const RAIL = { q: '', sort: 'name' }, LOADED = { id: null, sig: '' };
const sig = () => JSON.stringify([S.unit, S.unit === 'weight' ? +S.notional || 0 : 0, S.rows.filter((r) => r.c).map((r) => [r.c, String(r.v == null ? '' : r.v)]), asofOf()]);
const isDirty = () => (LOADED.id == null ? S.rows.some((r) => r.c) : sig() !== LOADED.sig);
const stash = () => ({ name: S.name, unit: S.unit, notional: S.notional, rows: S.rows.map((r) => ({ c: r.c, v: r.v })), from: LOADED.id, wat: S.wat, wdate: S.wdate });
function spark(a) {
  if (!a || a.length < 2) return '';
  const w = 64, h = 18, lo = Math.min(0, ...a), hi = Math.max(0, ...a), sp = hi - lo || 1, y = (v) => (h - 1 - (v - lo) / sp * (h - 2)).toFixed(1);
  return `<svg class="spk" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}"><line x1="0" x2="${w}" y1="${y(0)}" y2="${y(0)}"/><polyline class="${a[a.length - 1] >= 0 ? 'p' : 'm'}" points="${a.map((v, i) => `${(i / (a.length - 1) * w).toFixed(1)},${y(v)}`).join(' ')}"/></svg>`;
}
async function loadSumm() { const r = await getj('api/baskets/summary'); if (!r.error) { SUMM = r; renderRail(); } }
function renderRail() {
  const el = $('#rail'); if (!el) return;
  const q = RAIL.q.trim().toLowerCase(), k = RAIL.sort, dirtyNow = isDirty(), had = el.contains(document.activeElement);
  let list = SAVED.filter((b) => { const s = SUMM[b.id] || {}; return !q || (b.name + ' ' + (s.head || '') + ' ' + (s.tags || []).join(' ') + ' ' + (b.note || '')).toLowerCase().includes(q); });
  if (k !== 'name') list = list.slice().sort((a, b) => { const x = (SUMM[a.id] || {})[k], y = (SUMM[b.id] || {})[k]; return (y == null ? -1e9 : y) - (x == null ? -1e9 : x); });
  const row = (b) => {
    const s = SUMM[b.id] || {}, on = LOADED.id === b.id;
    return `<div class="rb${on ? ' on' : ''}" data-id="${esc(b.id)}" title="${esc((s.tags || []).join(' · '))}">
      <div class="r1"><b>${esc(b.name)}</b>${on && dirtyNow ? '<span class="ed">edited</span>' : ''}<span class="sp"></span>${s.x1m == null ? '' : `<span class="${cls(s.x1m)}">${fs(s.x1m, 1)}</span>`}</div>
      <div class="r2">${esc(s.head || (s.error ? 'Cannot analyse: ' + s.error : s.empty ? 'No valid names' : '…'))}</div>
      <div class="r3"><span>${s.n == null ? '' : s.ls ? `${s.n_long}L / ${s.n_short}S` : s.n + ' names'}</span><span>${s.beta == null ? '' : 'β ' + f(s.beta, 2)}</span><span>${s.x1y == null ? '' : '1Y ' + fs(s.x1y, 0)}</span>${b.asof ? `<span title="Weights as of ${b.asof}">@${b.asof.slice(2)}</span>` : ''}<span class="sp"></span>${spark(s.spark)}</div></div>`;
  };
  const loc = list.filter((b) => b.src !== 'bbg'), bbg = list.filter((b) => b.src === 'bbg');
  const cur = LOADED.id == null && dirtyNow ? `<div class="rb on"><div class="r1"><b>${esc(S.name || 'Untitled')}</b><span class="ed">not saved</span></div><div class="r2">${S.rows.filter((r) => r.c).length} names in the editor — press Save to keep it</div></div>` : '';
  const draft = DRAFT ? `<div class="rb dr" data-draft="1"><div class="r1"><b>${esc(DRAFT.name || 'Untitled')}</b><span class="ed">draft</span></div><div class="r2">Unsaved edits set aside — click to go back to them</div></div>` : '';
  const body = k === 'name' ? (loc.length ? '<div class="rg">Saved</div>' + loc.map(row).join('') : '') + (bbg.length ? '<div class="rg">BloombergDB<span>read-only</span></div>' + bbg.map(row).join('') : '') : list.map(row).join('');
  el.innerHTML = cur + draft + (body || `<div class="hint" style="padding:20px 12px">${q ? 'No match' : 'No baskets yet. Build one in the Editor or Builder and press Save.'}</div>`);
  $('#railCount').textContent = `${list.length} baskets · figures vs TOPIX, 1 year`;
  if (had) el.focus();
}
async function pickBasket(id) {
  if (id === LOADED.id && !isDirty()) return;
  if (isDirty()) { DRAFT = stash(); toast('Unsaved edits set aside as a draft at the top of the list', 2800); }
  await openBasket(id);
}
function restoreDraft() {
  const d = DRAFT; if (!d) return;
  DRAFT = isDirty() ? stash() : null;
  S.notional = d.notional; S.wat = d.wat || 'latest'; S.wdate = d.wdate || ''; LOADED.id = d.from; LOADED.sig = '~'; setRows(d.rows, d.unit, d.name);
}
function initRail() {
  const el = $('#rail');
  el.addEventListener('click', (e) => { const r = e.target.closest('.rb'); if (!r) return; if (r.dataset.draft) restoreDraft(); else if (r.dataset.id) pickBasket(r.dataset.id); mview('main'); });
  el.addEventListener('keydown', (e) => {                       // ↑ / ↓ walk the list; each step shows that basket
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
    e.preventDefault();
    const rows = $$('.rb[data-id]', el), i = rows.findIndex((r) => r.dataset.id === LOADED.id), n = rows[Math.max(0, Math.min(rows.length - 1, i + (e.key === 'ArrowDown' ? 1 : -1)))];
    if (n && n.dataset.id !== LOADED.id) pickBasket(n.dataset.id).then(() => { const c = $('.rb.on[data-id]', el); if (c) c.scrollIntoView({ block: 'nearest' }); });
  });
  $('#railQ').oninput = (e) => { RAIL.q = e.target.value; renderRail(); };
  $('#railSort').onclick = (e) => { const v = e.target.dataset.v; if (!v) return; RAIL.sort = v; $$('#railSort button').forEach((b) => b.classList.toggle('on', b.dataset.v === v)); renderRail(); };
  $('#railLib').onclick = () => $('#btnLoad').click();
  $('#railNew').onclick = () => { if (isDirty()) DRAFT = stash(); LOADED.id = null; LOADED.sig = ''; if (S.wat === 'date') S.wat = 'latest'; setRows([], 'weight', ''); setAtab('edit'); $('#q').focus(); };
}

// ───────── Single-stock panel (server: /api/stock) ─────────
// Opens from any element that carries data-code. ‹ › step through the list the name was clicked in.
const STK = { code: null, list: [], d: null, seq: 0, pview: 'rel' };
async function openStock(code, list) {
  if (!code) return;
  STK.code = code; if (list && list.length) STK.list = list;
  $('#stk').classList.add('on');
  if (!STK.d || STK.d.code !== code) { const j = IX[code]; $('#stkTitle').innerHTML = `<b>${esc(code)}</b>${j == null ? '' : esc(C.name[j])}<small>Loading …</small>`; }
  const my = ++STK.seq, d = await post('api/stock', { code, bench: S.bench, period: +S.period });
  if (my !== STK.seq || STK.code !== code) return;
  if (d.error) { $('#stkBody').innerHTML = `<div class="empty" style="padding:40px 0">${esc(d.error)}</div>`; return; }
  STK.d = d; renderStock();
}
function closeStock() { $('#stk').classList.remove('on'); STK.code = null; STK.seq++; }
function stockNav(dir) { const n = STK.list.length, i = STK.list.indexOf(STK.code); if (n < 2 || i < 0) return; openStock(STK.list[(i + dir + n) % n]); }
function renderStock() {
  const d = STK.d, R = A && A.rows, i = R ? R.code.indexOf(d.code) : -1, pos = STK.list.indexOf(d.code), m = FM();
  $('#stkTitle').innerHTML = `<b>${esc(d.code)}</b>${esc(d.name)}<small>${esc(d.sector)} · ${esc(d.size)} · ${esc(d.segment)}${pos >= 0 && STK.list.length > 1 ? ` · ${pos + 1} of ${STK.list.length}` : ''}</small>`;
  const K = (t, v, c) => `<div><span>${t}</span><b class="${c || ''}">${v}</b></div>`;
  const strip = (i >= 0
    ? K('Weight', f(R.w[i], 2) + '%') + K('Active', fs(R.aw[i], 2) + 'pt', cls(R.aw[i])) + K('Notional', yen(R.notional[i])) + K('%ADV', f(R.padv[i], 1) + '%') + K('Days to trade', f(R.days[i], 1)) +
      K('Est. cost', f(R.cost[i], 0) + ' bp') + K('Risk contrib', f(R.rc[i], 1) + '%') + K('Period contrib', fs(R.contrib[i], 2) + 'pt', cls(R.contrib[i]))
    : K('In the basket', 'Not held') + K(`${esc(d.bench_w)} weight`, d.bw ? f(d.bw, 2) + '%' : '–')) +
    K('Price', '¥' + f(d.px, d.px < 1000 ? 1 : 0)) + K('ADV (20d)', yen(d.adv20 == null ? null : d.adv20 * 1e9));
  const H = (t, sub) => `<h4>${t}${sub ? `<small>${sub}</small>` : ''}</h4>`;
  const rr = d.rets, rrow = (t, k, sg) => `<tr><td>${t}</td>${rr.map((x) => `<td class="n ${cls(x[k])}">${x[k] == null ? '–' : fs(x[k], 1)}</td>`).join('')}</tr>`;
  const retT = `<table><thead><tr><th>%</th>${rr.map((x) => `<th class="n">${x.k}</th>`).join('')}</tr></thead><tbody>${rrow(esc(d.code), 'p')}${rrow(esc(d.bench), 'b')}${d.sector_bench ? rrow(esc(d.sector_bench), 's') : ''}${rrow('vs ' + esc(d.bench), 'a')}${d.sector_bench ? rrow('vs sector', 'as_') : ''}</tbody></table>`;
  const cv = (c, v) => (v == null ? '–' : c.unit === 'jpy' ? yen(v) : f(v, c.d) + (c.unit === '%' ? '%' : ''));
  const chT = `<table><thead><tr><th></th><th class="n">${esc(d.code)}</th><th class="n">Sector median</th><th class="n">Rank in sector</th></tr></thead><tbody>${d.chars.map((c) =>
    `<tr><td>${esc(c.name)}</td><td class="n"><b>${cv(c, c.v)}</b></td><td class="n dim">${cv(c, c.med)}</td><td class="n">${c.pct == null ? '–' : f(c.pct, 0) + cellBar(c.pct, 100)}</td></tr>`).join('')}</tbody></table>`;
  let sty = `<div class="note" style="border:0;margin:0;padding:0">${esc(d.fm_note || '')}</div>`, dec = '', risk = '';
  if (d.styles) {
    const bm = {}; if (m) m.styles.forEach((x) => (bm[x.key] = x));
    const mx = Math.max(1, ...d.styles.map((x) => Math.abs(x.x || 0)));
    sty = `<div class="bars" style="grid-template-columns:minmax(120px,1fr) 1.3fr 46px 46px 46px"><div class="h">Style</div><div class="h"></div><div class="h n">${esc(d.code)}</div><div class="h n">Sector</div><div class="h n">${BK()}</div>${d.styles.map((x) =>
      `<div class="l" title="${esc(x.desc)}">${esc(x.name)}</div>${dv(x.x, mx)}<div class="n ${cls(x.x)}">${fs(x.x, 2)}</div><div class="n dim">${x.s == null ? '–' : fs(x.s, 2)}</div><div class="n dim">${bm[x.key] ? fs(bm[x.key].p, 2) : '–'}</div>`).join('')}</div>`;
  }
  if (d.risk) {
    const r = d.risk;
    risk = `<div class="stats"><span>Total volatility (model, ann.)</span><b>${f(r.total, 1)} %</b><span>&nbsp;&nbsp;from factors</span><b>${f(r.factor, 1)} %</b><span>&nbsp;&nbsp;stock-specific</span><b>${f(r.spec, 1)} % · ${f(r.spec_share, 0)}% of variance</b></div>`;
  }
  if (d.decomp) {
    const q = d.decomp, col = (v) => `<td class="n ${cls(v)}">${fs(v, 2)}</td>`, smx = Math.max(0.01, ...q.styles.map((x) => Math.abs(x.v)));
    dec = `<table><thead><tr><th>%</th><th class="n">Return</th><th class="n">Market</th><th class="n">Industry</th><th class="n">Style</th><th class="n">Specific</th></tr></thead><tbody>${q.wins.map((w) =>
      `<tr><td>${w.k === 'Window' ? `${w.n} days` : w.k}</td><td class="n"><b>${fs(w.total, 2)}</b></td>${col(w.mkt)}${col(w.ind)}${col(w.style)}${col(w.spec)}</tr>`).join('')}</tbody></table>
      <div class="lg2" id="stkDcLg" style="margin-top:8px"></div><div class="chart" id="ch_stk_dc" style="height:170px"></div>
      ${q.styles.length ? `<div class="bars" style="grid-template-columns:minmax(120px,1fr) 1.3fr 52px;margin-top:8px"><div class="h">Largest style contributions, ${q.n} days</div><div class="h"></div><div class="h n">%</div>${q.styles.map((x) => `<div class="l">${esc(x.name)}</div>${dv(x.v, smx)}<div class="n ${cls(x.v)}">${fs(x.v, 2)}</div>`).join('')}</div>` : ''}`;
  }
  const tag = d.risk && d.risk.prelim ? ` <span class="tag w" title="Factor model estimated from ${d.risk.n_days} business days">Indicative</span>` : '';
  const peers = d.peers.length ? `<table><thead><tr><th>Code</th><th>Name</th><th class="n">Mkt cap<br>¥bn</th><th class="n">1M%</th><th class="n">3M%</th><th class="n">B/P</th><th class="n">Div<br>yld%</th><th class="n">β</th></tr></thead><tbody>${d.peers.map((x) =>
    `<tr data-code="${x.code}"><td class="code">${x.code}</td><td class="nm" title="${esc(x.name)}">${esc(x.name)}</td><td class="n">${f(x.mcap, 0)}</td><td class="n ${cls(x.r1m)}">${fs(x.r1m, 1)}</td><td class="n ${cls(x.r3m)}">${fs(x.r3m, 1)}</td><td class="n">${f(x.bp, 2)}</td><td class="n">${f(x.dy, 1)}</td><td class="n">${f(x.beta, 2)}</td></tr>`).join('')}</tbody></table>` : '';
  const ev = d.events || [], evAt = {}; ev.forEach((e) => (evAt[e.i] = e));
  const eps = (e) => (e.act == null ? '–' : f(e.act, 1) + (e.exp == null ? '' : ` <span class="dim">vs ${f(e.exp, 1)}</span>`));
  const evT = ev.length ? H('Earnings', `▼ on the chart · reaction = the first session that could trade on it · vs ${esc(d.bench)}`) +
    `<table><thead><tr><th>Announced</th><th>Period</th><th class="n" title="Actual EPS vs the estimate at the announcement">EPS vs est.</th><th class="n">Reaction day</th><th class="n">Return%</th><th class="n">vs bench</th></tr></thead><tbody>${ev.slice().reverse().map((e) =>
      `<tr><td>${e.date} <span class="dim">${e.t || ''}</span></td><td class="dim">${esc(e.per)}</td><td class="n">${eps(e)}</td><td class="n dim">${e.day === e.date ? 'same day' : e.day.slice(5)}</td><td class="n ${cls(e.r)}">${fs(e.r, 1)}</td><td class="n ${cls(e.x)}"><b>${fs(e.x, 1)}</b></td></tr>`).join('')}</tbody></table>` : '';
  const bars = d.ohlc && STK.pview === 'bar', o = d.ohlc && d.ohlc.stats, px = (v) => (v == null ? '–' : '¥' + f(v, v < 1000 ? 1 : 0));
  const pseg = d.ohlc ? `<span class="seg" id="stkPv" style="margin-left:auto"><button data-v="rel" class="${bars ? '' : 'on'}">Relative</button><button data-v="bar" class="${bars ? 'on' : ''}">Bars</button></span>` : '';
  const lg = bars ? '' : `<div class="lg2" style="margin:0 0 4px"><span><i style="background:var(--accent)"></i>${esc(d.code)}</span><span><i style="background:var(--bench)"></i>${esc(d.bench)}</span>${d.s ? `<span title="${d.sector_official ? 'Official TOPIX-33 sector index' : 'Built from the TOPIX constituents of the sector at current weights'}"><i style="background:var(--c2)"></i>${esc(d.sector_bench)}</span>` : ''}</div>`;
  const rng = o ? `<div class="stats" style="margin-top:6px"><span>Window high</span><b>${px(o.high)} <span class="dim">${o.high_date.slice(5)}</span> · ${fs(o.off_high, 1)}%</b><span>Window low</span><b>${px(o.low)} <span class="dim">${o.low_date.slice(5)}</span> · ${fs(o.off_low, 1)}%</b><span title="0 = at the window low, 100 = at the window high">Position in range</span><b>${f(o.pos, 0)}%</b><span title="Latest session against the average of the 20 sessions before it">Volume</span><b>${o.vol == null ? '–' : f(o.vol / 1e6, 2) + 'm sh'}${o.vol_ratio == null ? '' : ` · ${f(o.vol_ratio, 2)}× 20d avg`}</b></div>` : '';
  // Quarterly results (JPY bn), consensus and payouts: present only when the database has them for this name
  const yy = (v, u) => `<td class="n ${cls(v)}">${v == null ? '–' : fs(v, 1) + (u || '')}</td>`, nn = (v, k) => `<td class="n">${v == null ? '–' : f(v, k)}</td>`;
  const fin = d.fin ? H('Quarterly results', `JPY bn · YoY = against the same quarter a year earlier${d.fin.ttm_eps == null ? '' : ` · trailing 12m EPS ¥${f(d.fin.ttm_eps, 1)}`}`) +
    `<table><thead><tr><th>Quarter</th><th class="n">Sales</th><th class="n">YoY%</th><th class="n">Op. margin%</th><th class="n">YoY pt</th><th class="n">Net income</th><th class="n">YoY%</th><th class="n">EPS ¥</th><th class="n">ROE%</th></tr></thead><tbody>${d.fin.rows.map((q) =>
      `<tr><td title="Announced ${q.ann || '–'}">${q.per.slice(0, 7)}</td>${nn(q.sales, q.sales != null && Math.abs(q.sales) < 100 ? 1 : 0)}${yy(q.sales_yoy)}${nn(q.opm, 1)}${yy(q.opm_chg)}<td class="n ${q.ni < 0 ? 'dn' : ''}">${q.ni == null ? '–' : f(q.ni, Math.abs(q.ni) < 100 ? 1 : 0)}</td>${yy(q.ni_yoy)}${nn(q.eps, 1)}${nn(q.roe, 1)}</tr>`).join('')}</tbody></table>` : '';
  const e = d.est, erow = (t, v, a, b) => `<tr><td>${t}</td><td class="n"><b>${v}</b></td>${yy(a, '%')}${yy(b, '%')}</tr>`;
  const est = e ? H('Consensus', `next fiscal year blend (1BF) · as of ${e.asof}${e.n_eps ? ` · ${f(e.n_eps, 0)} EPS estimates` : ''}`) +
    `<table><thead><tr><th></th><th class="n">Now</th><th class="n">4w revision</th><th class="n">13w revision</th></tr></thead><tbody>${erow('EPS', e.eps == null ? '–' : '¥' + f(e.eps, 1), e.eps_4w, e.eps_13w)}${erow('Sales', e.sales == null ? '–' : '¥' + f(e.sales, 0) + 'bn', e.sales_4w, e.sales_13w)}${erow('Target price', px(e.tp), e.tp_4w, e.tp_13w)}</tbody></table>
    <div class="stats" style="margin-top:6px"><span>Forward P/E</span><b>${f(e.pe, 1)}</b><span>Upside to target</span><b class="${cls(e.upside)}">${e.upside == null ? '–' : fs(e.upside, 1) + '%'}</b><span title="Bloomberg consensus rating: 5 = buy, 3 = hold, 1 = sell">Rating (1–5)</span><b>${f(e.rating, 2)}${e.n_rec ? ` <span class="dim">· ${f(e.n_rec, 0)} analysts</span>` : ''}</b><span title="Consensus EPS two fiscal years ahead (2BF) against one year ahead (1BF)">EPS growth, next year</span><b class="${cls(e.growth)}">${e.growth == null ? '–' : fs(e.growth, 1) + '%'}</b></div>` +
    (e.dates.length >= 2 ? `<div class="lg2" style="margin-top:8px"><span><i style="background:var(--accent)"></i>Price</span><span><i style="background:var(--c2)"></i>Consensus EPS</span><span><i style="background:var(--c3)"></i>Target price</span><span class="dim">weekly · start = 100</span></div><div class="chart" id="ch_stk_est" style="height:150px"></div>` : '') : '';
  const p = d.payout, pay = p ? H('Dividends and buybacks', 'per share · buybacks in JPY bn as reported') +
    `<div class="stats"><span>Dividends, last 12m</span><b>${p.dps_12m == null ? '–' : '¥' + f(p.dps_12m, 1)}${p.yld_12m == null ? '' : ` · ${f(p.yld_12m, 2)}%`}</b><span>Indicated yield</span><b>${p.yld_ind == null ? '–' : f(p.yld_ind, 2) + '%'}</b><span>Next ex-date</span><b>${p.next_ex || '–'}</b><span title="Sum of the amounts reported in the last 12 months, against today's market cap">Buybacks, last 12m</span><b>${p.bb_12m == null ? '–' : '¥' + f(p.bb_12m, 1) + 'bn'}${p.bb_yld == null ? '' : ` · ${f(p.bb_yld, 2)}% of mkt cap`}</b></div>` +
    `<div class="two">${p.div.length ? `<table><thead><tr><th>Ex-date</th><th>Type</th><th class="n">¥ / share</th></tr></thead><tbody>${p.div.map((x) => `<tr title="Announced ${x.decl || '–'}"><td>${x.ex}${x.next ? ' <span class="tag">ahead</span>' : ''}</td><td class="dim">${esc(x.sub)}</td><td class="n">${f(x.v, x.v % 1 ? 1 : 0)}</td></tr>`).join('')}</tbody></table>` : '<div></div>'}` +
    `${p.buyback.length ? `<table><thead><tr><th>Buyback reported</th><th>Type</th><th class="n">¥bn</th></tr></thead><tbody>${p.buyback.map((x) => `<tr><td>${x.date}</td><td class="dim">${esc(x.sub)}</td><td class="n">${f(x.v, x.v < 10 ? 2 : 1)}</td></tr>`).join('')}</tbody></table>` : '<div></div>'}</div>` : '';
  $('#stkBody').innerHTML = `<div class="strip">${strip}</div>` +
    `<h4>Price<small>${d.dates[0]} – ${d.dates[d.dates.length - 1]} · ${bars ? 'daily bars, split-adjusted · volume below' : 'start = 100'}</small>${pseg}</h4>${lg}<div class="chart" id="ch_stk" style="height:${bars ? 260 : 200}px"></div>` +
    (d.turn && !bars ? `<div class="chart" id="ch_stk_to" style="height:74px"></div>` : '') + rng +
    H('Returns') + retT + evT + fin + est + pay +
    H('Why it moved' + tag, d.decomp ? `${d.decomp.first} – ${d.decomp.last} · sum of daily returns${d.decomp.partial ? ' · only where factor returns exist' : ''}` : '') + (dec || `<div class="dim">${esc(d.fm_note || 'No factor returns in this window')}</div>`) +
    H('Style exposures' + tag, 'σ · cap-weighted market average = 0') + sty + risk +
    H('Characteristics', `rank among ${d.n_peers} names in ${esc(d.sector)} · 100 = highest`) + chT +
    (peers ? H('Largest sector peers', 'click to open') + peers : '');
  const evTip = (i) => (evAt[i] ? `<div class="r" style="color:var(--warn)">Earnings ${esc(evAt[i].per)}<b>${fs(evAt[i].r, 1)}%</b></div>` : '');
  if ($('#stkPv')) $('#stkPv').onclick = (ev_) => { const v = ev_.target.dataset.v; if (!v || v === STK.pview) return; STK.pview = v; const top = $('#stkBody').scrollTop; renderStock(); $('#stkBody').scrollTop = top; };
  if (bars) chart('ch_stk', CandleChart).set({ x: d.dates, xfmt: xDate, o: d.ohlc.o, h: d.ohlc.h, l: d.ohlc.l, c: d.ohlc.c, v: d.ohlc.v, fmt: (v) => f(v, v < 1000 ? 1 : 0), tfmt: (v) => f(v, 0), marks: ev.map((x) => ({ i: x.i })), extra: evTip });
  else chart('ch_stk', LineChart).set({ x: d.dates, xfmt: xDate, base: 100, fmt: (v) => v.toFixed(1), tfmt: (v) => v.toFixed(0), marks: ev.map((e) => ({ i: e.i })),
    extra: (i) => (evAt[i] ? `<div class="r" style="color:var(--warn)">Earnings ${esc(evAt[i].per)}<b>${fs(evAt[i].r, 1)}%</b></div>` : ''),
    series: [{ name: d.bench, color: '--bench', data: d.b, width: 1.4 }].concat(d.s ? [{ name: d.sector_bench, color: '--c2', data: d.s, width: 1.4 }] : [], [{ name: d.code, color: '--accent', data: d.p, width: 2 }]) });
  if (e && e.dates.length >= 2) chart('ch_stk_est', LineChart).set({ x: e.dates, xfmt: xDate, base: 100, fmt: (v) => v.toFixed(1), tfmt: (v) => v.toFixed(0),
    series: [{ name: 'Target price', color: '--c3', data: e.tp_i, width: 1.6 }, { name: 'Consensus EPS', color: '--c2', data: e.eps_i, width: 1.8 }, { name: 'Price', color: '--accent', data: e.px_i, width: 2 }] });
  if (d.turn && !bars) chart('ch_stk_to', LineChart).set({ x: d.dates, xfmt: xDate, base: 0, fmt: (v) => '¥' + f(v, 1) + 'bn', tfmt: (v) => f(v, v < 10 ? 1 : 0), series: [{ name: 'Turnover', color: '--bench', data: d.turn, width: 1, fill: true }] });
  if (d.decomp) {
    const q = d.decomp.series, i0 = Math.max(0, q.total.findIndex((v) => v != null));
    const ser = [['total', 'Return', '--text2', [4, 3]], ['mkt', 'Market', '--bench'], ['ind', 'Industry', '--c2'], ['style', 'Style', '--accent'], ['spec', 'Specific', '--c3']].map((x) => ({ name: x[1], color: x[2], data: q[x[0]].slice(i0), width: x[0] === 'total' ? 1.5 : 1.8, dash: x[3] }));
    $('#stkDcLg').innerHTML = ser.map((x) => `<span><i style="background:var(${x.color})"></i>${x.name}</span>`).join('');
    chart('ch_stk_dc', LineChart).set({ x: d.dates.slice(i0), xfmt: xDate, base: 0, fmt: (v) => fs(v, 2) + '%', tfmt: (v) => v.toFixed(0), series: ser });
  }
}
// Text cut short by its column shows in full on hover
document.addEventListener('mouseover', (e) => {
  const t = e.target.closest ? e.target.closest('.bars .l, .kpi .t, .kpi .s, .stats span, #stk .strip span, #desc span') : null;
  if (t && !t.title && t.scrollWidth > t.clientWidth) t.title = t.textContent;
});
function initStock() {
  $('#stkClose').onclick = closeStock; $('#stkPrev').onclick = () => stockNav(-1); $('#stkNext').onclick = () => stockNav(1);
  document.addEventListener('click', (e) => {
    if (e.target.closest('button, input, select, a, th')) return;
    const t = e.target.closest('[data-code]'); if (!t) return;
    const box = t.closest('tbody, .bars') || t.parentNode, seen = new Set();
    $$('[data-code]', box).forEach((x) => seen.add(x.dataset.code));
    openStock(t.dataset.code, Array.from(seen));
  });
  document.addEventListener('keydown', (e) => {
    if (!$('#stk').classList.contains('on') || /INPUT|SELECT|TEXTAREA/.test(e.target.tagName)) return;
    if (e.key === 'Escape' && !$('#lib').classList.contains('on') && !$('#grp').classList.contains('on')) closeStock();
    else if (e.key === 'ArrowLeft') stockNav(-1); else if (e.key === 'ArrowRight') stockNav(1);
  });
}

// ───────── Start-up ─────────
function seg(id, key, cb) {
  const el = $(id), sync = () => $$('button', el).forEach((b) => b.classList.toggle('on', String(b.dataset.v) === String(S[key])));
  el.onclick = (e) => { const v = e.target.dataset.v; if (v == null) return; S[key] = isNaN(+v) ? v : +v; sync(); (cb || schedule)(0); };
  sync();
}
async function init() {
  const t0 = performance.now();
  const first = await Promise.all([fetch('api/universe').then((r) => r.json()), fetch('api/baskets').then((r) => r.json()).catch(() => [])]);
  U = first[0]; C = U.cols;
  C.code.forEach((c, i) => (IX[c.toUpperCase()] = i));
  $('#asof').innerHTML = `Data as of <b>${U.asof}</b>`;
  // Data freshness: flag old data, and offer a refresh when the server has reloaded a newer database
  const fresh = async () => {
    let s; try { s = await (await fetch('api/status')).json(); } catch (e) { return; }
    const el = $('#asof');
    if (s.version && s.version !== U.version) {
      el.innerHTML = `<a href="#" id="newData" title="The server reloaded the database at ${esc(s.loaded_at || '')}">New data (as of <b>${esc(s.asof)}</b>) — click to refresh</a>`;
      el.classList.add('stale'); $('#newData').onclick = (e) => { e.preventDefault(); location.reload(); };
      return;
    }
    const old = s.stale_bdays != null && s.stale_bdays > 3;
    el.classList.toggle('stale', old);
    el.title = old ? `The data is ${s.stale_bdays} business days old (today ${s.today}). The server reloads by itself when the database is updated.` : `Loaded ${s.loaded_at || ''}`;
    el.innerHTML = `Data as of <b>${U.asof}</b>${old ? ` · ${s.stale_bdays} business days old` : ''}`;
  };
  fresh(); setInterval(fresh, 30000);
  $('#st2').innerHTML = `Universe <b>${f(U.n)}</b> names · <b>${U.t}</b> business days (from ${U.first_date})`;
  $('#st3').textContent = `Factors: ${U.fm && U.fm.ok ? `jpfactor ${U.fm.last} (${U.fm.n_days}d est.)` : 'simplified'} · TOPIX weights: ${BW_SRC[U.bw_src] || U.bw_src} ${U.tw_asof || ''} · load ${(performance.now() - t0).toFixed(0)} ms`;
  // Benchmark picker: index / synthetic from constituents / sectors / saved baskets
  const bsel = $('#benchSel');
  const saved = Array.isArray(first[1]) ? first[1] : [];
  SAVED = saved; S.reb = Object.assign({ from: '', lot: true }, S.reb || {});
  const opts = fillBench();
  if (!opts.some((o) => o.id === S.bench)) S.bench = opts[0].id;
  const qs = new URLSearchParams(location.search);            // e.g. /?open=LS_sample&bench=syn:t100#perf opens directly
  if (opts.some((o) => o.id === qs.get('bench'))) S.bench = qs.get('bench');
  if (saved.some((b) => b.id === qs.get('from'))) S.reb.from = qs.get('from');      // e.g. /?open=target&from=current#reb
  if (qs.get('cmp') != null) S.cmp = qs.get('cmp').split(',').filter((id) => saved.some((b) => b.id === id)).slice(0, CMP_MAX);   // /?open=A&cmp=B,C#perf
  bsel.value = S.bench; bsel.onchange = () => { S.bench = bsel.value; schedule(0); };
  const h = location.hash.slice(1); if (TABS.includes(h)) S.tab = h;   // e.g. /#risk opens directly
  window.addEventListener('hashchange', () => { const t = location.hash.slice(1); if (TABS.includes(t) && t !== S.tab) setTab(t); });
  // Performance window: rolling Period buttons, or a start date (the end is always the latest data date)
  const fd = $('#fromDate'), last = U.dates.length - 1;
  fd.min = U.dates[0]; fd.max = U.dates[Math.max(0, last - 2)];
  const fromToPeriod = (d) => { const i = U.dates.findIndex((x) => x >= d); return i < 0 ? 0 : last - i; };
  if (/^\d{4}-\d\d-\d\d$/.test(qs.get('start') || '')) S.from = qs.get('start');             // e.g. /?start=2026-03-02#perf
  if (S.from) { const n = fromToPeriod(S.from); if (n >= 2) S.period = n; else S.from = ''; }   // re-anchor to the date after a data update
  const showFrom = () => { fd.value = S.from || ''; fd.classList.toggle('on', !!S.from); };
  fd.onchange = () => {
    if (!fd.value) { S.from = ''; S.period = 252; }
    else { const n = fromToPeriod(fd.value); if (n < 2 || (S.to && fd.value >= S.to)) { toast('Pick an earlier date'); showFrom(); return; } S.from = U.dates[last - n]; S.period = n; }
    showFrom(); $$('#periodSeg button').forEach((b) => b.classList.toggle('on', !S.from && String(b.dataset.v) === String(S.period))); schedule(0);
  };
  seg('#periodSeg', 'period', (ms) => { S.from = ''; showFrom(); schedule(ms); }); seg('#partSeg', 'part');
  showFrom(); if (S.from) $$('#periodSeg button').forEach((b) => b.classList.remove('on'));
  // End of the window (empty = the latest date), and the date the weights hold on. /?start=2025-09-30&end=2025-10-31&at=start
  const td = $('#toDate'); td.min = U.dates[2]; td.max = U.dates[last];
  if (/^\d{4}-\d\d-\d\d$/.test(qs.get('end') || '')) S.to = qs.get('end');
  if (S.to && (S.to >= U.dates[last] || (S.from && S.to <= S.from))) S.to = '';
  if (['start', 'latest'].includes(qs.get('at'))) S.wat = qs.get('at');
  if (/^\d{4}-\d\d-\d\d$/.test(qs.get('asof') || '')) { S.wat = 'date'; S.wdate = qs.get('asof'); watKeep = true; }      // /?asof=2026-03-02 (a basket opened with ?open= brings its own)
  if (S.wat === 'date' && !S.wdate) S.wat = 'latest';
  if (['net', 'long', 'short', 'lvs'].includes(qs.get('leg'))) { S.leg = qs.get('leg'); legKeep = true; }   // /?open=LS_sample&leg=lvs
  const showTo = () => { td.value = S.to || ''; td.classList.toggle('on', !!S.to); };
  td.onchange = () => {
    const v = td.value;
    if (v && S.from && v <= S.from) { toast('The end date has to be after the start date'); showTo(); return; }
    S.to = v && v < U.dates[last] ? v : ''; showTo(); schedule(0);
  };
  showTo();
  // Weights as of → Date: starts on the first day of the window on screen; the date is then the basket's own (saved with it)
  seg('#watSeg', 'wat', () => { if (S.wat === 'date' && !S.wdate) S.wdate = (A && A.win.start) || U.dates[last]; renderEditor(); schedule(0); });
  const wdt = $('#watDate'); wdt.min = U.dates[0]; wdt.max = U.dates[last];
  wdt.onchange = () => {
    const v = wdt.value;
    if (!v) S.wat = 'latest'; else S.wdate = v < U.dates[0] ? U.dates[0] : v > U.dates[last] ? U.dates[last] : v;
    renderEditor(); schedule(0);
  };
  $$('#tabs button').forEach((b) => { b.classList.toggle('on', b.dataset.t === S.tab); b.onclick = () => setTab(b.dataset.t); });
  $('#btnReb').classList.toggle('on', S.tab === 'reb');
  $('#btnReb').onclick = () => setTab(S.tab === 'reb' ? (S.backTab || 'ov') : 'reb');
  const atab = setAtab = (a) => { S.atab = a; $$('.atabs button').forEach((x) => x.classList.toggle('on', x.dataset.a === a)); $$('.apane').forEach((p) => p.classList.toggle('on', p.id === 'pane-' + a)); persist(); mnavSync(); if (a === 'edit' && edStale) renderEditor(); };
  $$('.atabs button').forEach((b) => (b.onclick = () => atab(b.dataset.a))); atab(S.atab);
  $$('#mnav button').forEach((b) => (b.onclick = () => mview(b.dataset.m)));
  let m0 = ''; try { m0 = sessionStorage.getItem('bl.m') || ''; } catch (e) { /* */ }
  if (qs.get('open') || qs.get('stock') || location.hash.length > 1) m0 = 'main';
  if (['main', 'side'].includes(qs.get('m'))) m0 = qs.get('m');                         // /?m=side opens the list (or ?pane=) on a phone
  document.body.dataset.m = m0 === 'main' ? 'main' : 'side'; mnavSync();
  $('#btnTheme').onclick = () => { const r = document.documentElement, t = r.dataset.theme === 'light' ? 'dark' : 'light'; r.dataset.theme = t; try { localStorage.setItem('bl.theme', t); } catch (e) { /* */ } Object.values(CH).forEach((c) => c.draw()); };
  initEditor(); initBuilder(); initIO(); renderEditor();
  if (['trade', 'factor'].includes(qs.get('hview'))) S.hview = qs.get('hview');          // /?hview=factor#hold
  if ((qs.get('group') || '').includes(':')) setTimeout(() => { const g = qs.get('group'), i = g.indexOf(':'); openGroup(g.slice(0, i), g.slice(i + 1)); }, 1200);   // /?group=sector:Banks
  if (qs.get('lib')) $('#btnLoad').click();                    // /?lib=1 opens the library
  if (qs.get('opt')) pendingOpt = qs;
  if (qs.get('pview') === 'bar') STK.pview = 'bar';                // /?open=core10&stock=7203&pview=bar opens the bars view
  if (qs.get('stock')) pendingStock = normCode(qs.get('stock'));   // /?open=core10&stock=7203 opens the stock panel
  if (['list', 'edit', 'build'].includes(qs.get('pane'))) atab(qs.get('pane'));
  // The link has done its work: without it in the address, a reload brings back the screen as it is now (not the basket the link opened,
  // and not another optimizer run), and the tab links stay short.
  if (location.search) history.replaceState(null, '', location.pathname + location.hash);
  renderRail(); loadSumm();
  if (qs.get('open')) return openBasket(qs.get('open'));
  if (!S.rows.length) {
    const b0 = saved.find((b) => b.name === 'core10') || saved[0];
    if (b0) return openBasket(b0.id);
    return setRows(['7203', '6758', '8306', '9984', '6501', '8035', '9432', '7974', '4063', '8058'].map((c) => ({ c, v: '' })), 'weight', 'Sample');
  }
  const same = SAVED.find((b) => b.name === S.name); if (same) { LOADED.id = same.id; LOADED.sig = sig(); }   // rows restored from the last session
  analyze();
}
init();
