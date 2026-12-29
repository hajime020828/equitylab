/* EquityLab screen. Plain JS, no build step. URL: /?code=7203#sd  (tabs: ov, tech, val, sd, fin, disc) · /?view=screen */
'use strict';
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
window.addEventListener('error', e => { const el = $('#err'); el.hidden = false; el.textContent += `${e.message}  (${(e.filename || '').split('/').pop()}:${e.lineno})\n`; });
window.addEventListener('unhandledrejection', e => { const el = $('#err'); el.hidden = false; el.textContent += `${e.reason && e.reason.stack || e.reason}\n`; });

const F = {
  n: (v, d = 0) => v == null ? '–' : v.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d }),
  px: v => v == null ? '–' : v.toLocaleString('en-US', { maximumFractionDigits: v < 1000 ? 1 : 0 }),
  yen: v => { if (v == null) return '–'; const a = Math.abs(v), s = v < 0 ? '−' : ''; return s + '¥' + (a >= 1e12 ? (a / 1e12).toFixed(2) + 'tn' : a >= 1e9 ? (a / 1e9).toFixed(1) + 'bn' : a >= 1e6 ? (a / 1e6).toFixed(0) + 'mn' : F.n(a)); },
    sh: v => { if (v == null) return '–'; const a = Math.abs(v); return (v < 0 ? '−' : '') + (a >= 1e9 ? (a / 1e9).toFixed(2) + 'bn' : a >= 1e6 ? (a / 1e6).toFixed(2) + 'mn' : a >= 1e4 ? (a / 1e3).toFixed(0) + 'k' : F.n(a)); },
  pct: (v, d = 1) => v == null ? '–' : (v * 100).toFixed(d) + '%',
  spct: (v, d = 1) => v == null ? '–' : (v > 0 ? '+' : v < 0 ? '−' : '') + Math.abs(v * 100).toFixed(d) + '%',
  x: (v, d = 1) => v == null ? '–' : v.toFixed(d) + '×',
  cls: v => v == null || v === 0 ? '' : v > 0 ? 'pos' : 'neg',
};
const RANGES = [['3M', 63], ['6M', 126], ['1Y', 252], ['3Y', 756], ['5Y', 1260], ['All', 0]];
const TABS = [['ov', 'Overview'], ['tech', 'Technical'], ['val', 'Valuation'], ['sd', 'Supply & demand'], ['fin', 'Financials'], ['disc', 'Disclosures']];
const TYPE_EN = { earnings: 'Earnings', forecast_rev: 'Forecast revision', dividend: 'Dividend', buyback_decision: 'Buyback decision', buyback_progress: 'Buyback progress',
  buyback_tob: 'Buyback tender', cancel: 'Share cancellation', governance: 'Governance report', shareholder_meeting: 'Shareholder meeting', personnel: 'Personnel', pr: 'PR',
  other: 'Other', english: 'English version', offering: 'Offering', split: 'Stock split', reverse_split: 'Reverse split', third_party: 'Third-party allotment',
  so_issuance: 'Stock options', rs_grant: 'Restricted stock', warrant_exercise: 'Warrant exercise', cb: 'Convertible bond', merger: 'Merger', tob_squeeze: 'Tender offer',
  share_exchange: 'Share exchange', major_holder_change: 'Major holder change', offbook_sale: 'Off-auction sale', treasury_disposal: 'Treasury disposal',
  benefit_trust: 'Benefit trust', capital_reduction: 'Capital reduction', monthly_kpi: 'Monthly figures', bylaws: 'Articles', etf: 'ETF', reit: 'REIT' };
const typeEn = t => TYPE_EN[t] || t.replace(/_/g, ' ').replace(/^./, c => c.toUpperCase());

let U = [], D = null, ST = null, tab = 'ov', range = 252, discFilter = { type: '', en: false, q: '' };
const C = () => ({ a: Charts.css('--accent'), b: Charts.css('--bench'), c2: Charts.css('--c2'), c3: Charts.css('--c3'), c4: Charts.css('--c4'), c5: Charts.css('--c5'), c6: Charts.css('--c6'), neg: Charts.css('--neg'), warn: Charts.css('--warn') });
const api = async p => { const r = await fetch(p); const j = await r.json(); if (!r.ok) throw new Error(j.error || r.statusText); return j; };

/* ── stock pages: loaded ahead of the click ──
   A page starts loading when the pointer rests on its row or it becomes the highlighted search hit. A loaded page is reused
   for STOCK_MS; after that the server is asked again, and answers "not modified" when nothing was collected since. */
const STOCK_MS = 60000, STOCK_KEEP = 12, stocks = new Map();
function loadStock(code) {
  code = code.trim().toUpperCase();
  const hit = stocks.get(code);
  if (hit && performance.now() - hit.t < STOCK_MS) return hit.p;
  const e = { t: performance.now(), p: api('/api/stock?code=' + encodeURIComponent(code)) };
  e.p.catch(() => { if (stocks.get(code) === e) stocks.delete(code); });
  stocks.delete(code); stocks.set(code, e);
  while (stocks.size > STOCK_KEEP) stocks.delete(stocks.keys().next().value);
  return e.p;
}
let aheadTimer = 0;
function ahead(code, ms) { clearTimeout(aheadTimer); if (code) aheadTimer = setTimeout(() => loadStock(code).catch(() => {}), ms); }
document.addEventListener('pointerover', e => { const el = e.target.closest && e.target.closest('[data-go], .hit'); ahead(el && (el.dataset.go || el.dataset.c), 60); });

/* ── search ── */
function matches(q) {
  q = q.trim().toLowerCase(); if (!q) return [];
  const sc = [];
  for (const u of U) {
    const code = u[0].toLowerCase(), nm = u[1].toLowerCase(), jp = u[2];
    const s = code === q ? 0 : code.startsWith(q) ? 1 : nm.startsWith(q) ? 2 : jp.startsWith(q) ? 2 : nm.includes(q) ? 3 : jp.toLowerCase().includes(q) ? 3 : -1;
    if (s >= 0) sc.push([s, u]);
  }
  return sc.sort((a, b) => a[0] - b[0] || (a[1][0] < b[1][0] ? -1 : 1)).slice(0, 12).map(x => x[1]);
}
function initSearch() {
  const q = $('#q'), box = $('#hits'); let cur = 0, list = [];
  const draw = () => { box.hidden = !list.length; box.innerHTML = list.map((u, i) => `<div class="hit${i === cur ? ' on' : ''}" data-c="${u[0]}"><b>${u[0]}</b><span>${esc(u[1])}</span><em>${esc(u[2])}</em></div>`).join(''); };
  q.addEventListener('input', () => { list = matches(q.value); cur = 0; draw(); ahead(list[0] && list[0][0], 120); });
  q.addEventListener('keydown', e => {
    if (e.key === 'ArrowDown') { cur = Math.min(list.length - 1, cur + 1); draw(); ahead(list[cur] && list[cur][0], 120); e.preventDefault(); }
    else if (e.key === 'ArrowUp') { cur = Math.max(0, cur - 1); draw(); ahead(list[cur] && list[cur][0], 120); e.preventDefault(); }
    else if (e.key === 'Enter' && list[cur]) { go(list[cur][0]); q.value = ''; list = []; draw(); q.blur(); }
    else if (e.key === 'Escape') { list = []; draw(); }
  });
  box.addEventListener('mousedown', e => { const el = e.target.closest('.hit'); if (el) { go(el.dataset.c); q.value = ''; list = []; draw(); } });
  q.addEventListener('blur', () => setTimeout(() => { box.hidden = true; }, 120));
  document.addEventListener('keydown', e => { if (e.key === '/' && document.activeElement !== q) { q.focus(); e.preventDefault(); } });
}

/* ── routing ── */
function go(code, t) { history.pushState(null, '', `/?code=${encodeURIComponent(code)}#${t || tab}`); route(); }
let nav = 0;                                             // the page asked for last; an answer for an earlier one is dropped
async function route() {
  const me = ++nav;
  const qs = new URLSearchParams(location.search), code = qs.get('code'), t = location.hash.slice(1);
  if (TABS.some(x => x[0] === t)) tab = t;
  const scr = !code && qs.get('view') === 'screen', wall = !code && qs.get('view') === 'charts', dayv = !code && qs.get('view') === 'day', facv = !code && qs.get('view') === 'factors', datav = !code && qs.get('view') === 'data';
  $('#nav-screen').classList.toggle('on', !!scr); $('#nav-charts').classList.toggle('on', !!wall); $('#nav-day').classList.toggle('on', !!dayv); $('#nav-factors').classList.toggle('on', !!facv); $('#nav-data').classList.toggle('on', !!datav); $('#nav-home').classList.toggle('on', !code && !scr && !wall && !dayv && !facv && !datav);
  if (dayv) { D = null; return dayPage(); }
  if (facv) { D = null; return factorPage(); }
  if (datav) { D = null; return dataPage(); }
  if (wall) { D = null; return chartWall(); }
  if (scr) { D = null; if (qs.get('preset')) { setPreset(qs.get('preset')); history.replaceState(null, '', '/?view=screen'); } return screener(); }
  if (!code) { D = null; return home(); }
  if (D && D.code === code.toUpperCase()) return render();
  // the page on screen stays until the next one is there; "Loading" appears only when that takes a while
  const slow = setTimeout(() => { if (me === nav) { D = null; $('#main').innerHTML = '<div class="empty">Loading…</div>'; } }, 250);
  try { const d = await loadStock(code); if (me !== nav) return; D = d; discFilter = { type: '', en: false, q: '' }; render(); window.scrollTo(0, 0); }
  catch (e) { if (me !== nav) return; D = null; $('#main').innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
  finally { clearTimeout(slow); }
}
window.addEventListener('popstate', route);
document.addEventListener('click', e => {
  const r = e.target.closest('[data-go]'); if (r) return go(r.dataset.go, r.dataset.tab);
  const v = e.target.closest('a[data-view]'); if (v) { e.preventDefault(); history.pushState(null, '', v.getAttribute('href')); route(); }
});

/* the start page (market dashboard) is static/home.js */

/* ── stock page ── */
function win() {                                        // first index of the selected window
  const n = D.cal.length; return range ? Math.max(0, n - range) : 0;
}
const cut = a => a.slice(win());
function render() {
  const d = D, m = d.meta, k = d.kpi, sd = d.sd, c = C();
  document.title = `${d.code} ${m.name} — EquityLab`;
  const flags = sd.flags.now.map(f => `<span class="warn" title="${esc(f.detail)}">${esc(f.kind)}${f.since ? ' since ' + f.since : ''}</span>`).join('');
  const newest = [sd.last.margin, sd.last.jsf].filter(Boolean).sort().pop();
  const note = newest && newest > d.px.last ? `<div class="note">Prices end on <b>${d.px.last}</b> (${esc(d.px.src)}). Supply-and-demand data continues to ${newest}; price-based figures (market cap, valuation, returns) are as of ${k.date}.</div>` : '';
  const mg = k.margin, kp = (label, val, sub, cls) => `<div class="kpi"><label>${label}</label><b class="${cls || ''}">${val}</b><i>${sub || '&nbsp;'}</i></div>`;
  $('#main').innerHTML = `
  <div class="head"><span class="code">${d.code}</span><h1>${esc(m.name)}<small>${esc(m.name_jp)}</small></h1>
    <div class="tags">${[m.sector, m.market, m.size, m.margin].filter(Boolean).map(t => `<span>${esc(t)}</span>`).join('')}${flags}</div></div>
  <div class="kpis">
    ${kp('Close', '¥' + F.px(k.close), `<span class="${F.cls(k.chg)}">${F.spct(k.chg, 2)}</span> · ${k.date}`)}
    ${kp('Market cap', F.yen(k.mcap), k.shares ? F.sh(k.shares.out) + ' shares' : '')}
    ${kp('ADV 20d', F.yen(k.adv), '52w ' + F.px(k.lo52) + ' – ' + F.px(k.hi52))}
    ${kp('P/E', F.x(k.per), k.per_basis || '')}
    ${kp('P/B', F.x(k.pbr, 2), 'ROE ' + F.pct(k.roe))}
    ${kp('Dividend yield', F.pct(k.dy, 2), k.dy_basis || '')}
    ${kp('Margin L/S ratio', mg ? F.x(mg.ratio, 2) : '–', mg ? `${F.sh(mg.long)} / ${F.sh(mg.short)} · ${mg.date}` : '')}
    ${kp('Margin long', mg ? F.pct(mg.long_pct, 2) : '–', mg && mg.long_days != null ? F.n(mg.long_days, 1) + ' days of volume' : 'of shares out')}
    ${kp('JSF loan / stock', k.jsf ? F.sh(k.jsf.loan) : '–', k.jsf ? F.sh(k.jsf.stock) + ' stock loan · ' + k.jsf.date : '')}
  </div>${note}
  <div class="tabs">${TABS.map(([id, nm]) => `<button data-t="${id}" class="${id === tab ? 'on' : ''}">${nm}</button>`).join('')}
    <div class="rng">${RANGES.map(([nm, v]) => `<button data-r="${v}" class="${v === range ? 'on' : ''}">${nm}</button>`).join('')}</div></div>
  <div id="body" class="grid"></div>`;
  $('.tabs').addEventListener('click', e => {
    const b = e.target.closest('button'); if (!b) return;
    if (b.dataset.t) { tab = b.dataset.t; history.replaceState(null, '', location.search + '#' + tab); render(); }
    else if (b.dataset.r != null) { range = +b.dataset.r; render(); }
  });
  ({ ov: tabOverview, tech: tabTech, val: tabVal, sd: tabSD, fin: tabFin, disc: tabDisc })[tab](c);
}
const fcTitle = fc => fc && fc.kind === 'consensus' ? 'Consensus estimate' : 'Company forecast';
const fcYear = fc => fc.kind === 'consensus' ? esc(fc.fy) : 'FY to ' + fc.fy;
const legend = items => `<div class="legend">${items.map(([n, col]) => `<span><i style="background:${col}"></i>${n}</span>`).join('')}</div>`;
const earnMarks = x => { const set = new Set(D.fin.earnings_dates || []), out = []; x.forEach((d, i) => { if (set.has(d)) out.push({ i, label: 'Earnings announcement', color: Charts.css('--c4') }); }); return out; };


function priceChart(id, c, h) {
  const x = cut(D.cal), px = cut(D.px.c), tp = cut(D.topix), i0 = px.findIndex(v => v != null), t0 = tp[i0];
  const tpx = tp.map(v => v != null && t0 ? v / t0 * px[i0] : null);
  Charts.ts($(id), { x, height: h || 250, fmtL: F.px, marks: earnMarks(x), series: [
    { name: 'TOPIX (rebased)', data: tpx, color: c.b, width: 1.2, connect: true, fmt: F.px }, { name: D.code, data: px, color: c.a, connect: true, fmt: v => '¥' + F.px(v) }] });
}

/* tabOverview (the one-page summary) is static/summary.js */

function tabSD(c) {
  const d = D, sd = d.sd, k = d.kpi, x = cut(d.cal), mg = k.margin, cols = [c.a, c.c2, c.c3, c.c4, c.c5, c.c6];
  const li = d.cal.length - 1, last = a => { for (let i = li; i >= 0; i--) if (a[i] != null) return a[i]; return null; };
  const fl = sd.flags, flNow = fl.now.map(f => `<tr><td class="l"><span class="pill w">${esc(f.kind)}</span></td><td class="l">${f.since || ''}</td><td class="wrap">${esc(f.detail)}${f.basis && f.basis !== 'new' ? ' <span class="mute">' + esc(f.basis) + '</span>' : ''}</td></tr>`).join('');
  const flHist = fl.history.map(f => `<tr><td class="l">${esc(f.kind)}</td><td class="l">${f.start}</td><td class="l">${f.end}</td></tr>`).join('');
  $('#body').innerHTML = `
    <div class="card s8"><h3>Margin balances <small>TSE, shares on today's split basis · to ${sd.last.margin || '–'} · weekly before the daily series began · lower panel: long / short, omitted above 1,000×</small></h3>${legend([['Long (buy)', c.a], ['Short (sell)', c.neg], ['Price (right)', c.b]])}<canvas id="s3"></canvas><canvas id="s4"></canvas></div>
    <div class="card s4"><h3>Latest margin balance <small>${mg ? mg.date : ''}</small></h3>${mg ? `<dl class="kv">
        <dt>Long (buy)</dt><dd>${F.n(mg.long)}</dd><dt>&nbsp; standardized</dt><dd>${F.n(last(sd.m_long_std))}</dd><dt>&nbsp; negotiable</dt><dd>${F.n(last(sd.m_long_neg))}</dd>
        <dt>Short (sell)</dt><dd>${F.n(mg.short)}</dd><dt>&nbsp; standardized</dt><dd>${F.n(last(sd.m_short_std))}</dd><dt>&nbsp; negotiable</dt><dd>${F.n(last(sd.m_short_neg))}</dd>
        <dt>Long / short</dt><dd>${F.x(mg.ratio, 2)}</dd><dt>Long, % of shares out</dt><dd>${F.pct(mg.long_pct, 2)}</dd><dt>Short, % of shares out</dt><dd>${F.pct(mg.short_pct, 2)}</dd>
        <dt>Long, days of 20d volume</dt><dd>${F.n(mg.long_days, 1)}</dd></dl>` : '<p class="sub">Not a margin-eligible issue, or no data.</p>'}</div>
    <div class="card s6"><h3>JSF loan-trading balances <small>shares · to ${sd.last.jsf || '–'}</small></h3><p class="sub">Loans finance margin buying; stock loans cover margin selling. Collected daily: the source keeps the latest day only.</p>${legend([['Loans (buy side)', c.a], ['Stock loans (sell side)', c.neg]])}<canvas id="s5"></canvas></div>
    <div class="card s6"><h3>Stock-lending fee <small>yen per share per day · to ${sd.last.fee || '–'}</small></h3><p class="sub">Charged when stock loans exceed loans. ${k.fee ? `Latest: ¥${F.n(k.fee.rate, 2)} for ${F.n(k.fee.days)} day(s), excess ${F.sh(k.fee.excess)} shares, maximum rate ¥${F.n(k.fee.max_rate, 1)}.` : 'No fee on record.'}</p><canvas id="s6"></canvas></div>
    <div class="card s6"><h3>Short sales, share of sell value <small>to ${sd.last.sshare || '–'}, archive only</small></h3><p class="sub">Short sales without margin plus new margin sales, over the day's total sell value. No public source continues this series.</p>${legend([['Daily', c.b], ['20-day average', c.c2]])}<canvas id="s7"></canvas></div>
    <div class="card s6"><h3>Lists and regulations</h3>
      <table><tr><th class="l">In force now</th><th class="l">Since</th><th class="l">Detail</th></tr>${flNow || '<tr><td class="l mute" colspan="3">On no list in the latest snapshot</td></tr>'}</table>
      <h3 style="margin-top:12px">History <small>archive, to ${ST.archive['margin balances'] || '–'}</small></h3><div class="scroll" style="max-height:170px"><table><tr><th class="l">List</th><th class="l">From</th><th class="l">To</th></tr>${flHist || '<tr><td class="l mute" colspan="3">Never listed</td></tr>'}</table></div></div>`;
  const px = cut(d.px.c);
  Charts.ts($('#s3'), { x, height: 220, fmtL: F.sh, fmtR: F.px, zeroL: true, series: [
    { name: 'Long', data: cut(sd.m_long), color: c.a, connect: true, fmt: v => F.n(v) }, { name: 'Short', data: cut(sd.m_short), color: c.neg, connect: true, fmt: v => F.n(v) },
    { name: 'Price', data: px, color: c.b, axis: 'r', width: 1.2, connect: true, fmt: v => '¥' + F.px(v) }] });
  const ml = cut(sd.m_long), ms = cut(sd.m_short);
  Charts.ts($('#s4'), { x, height: 100, fmtL: v => F.x(v, 1), series: [{ name: 'Long / short', data: ml.map((v, i) => v != null && ms[i] && v / ms[i] <= 1000 ? v / ms[i] : null), color: c.c3, connect: true, fmt: v => F.x(v, 2) }] });
  Charts.ts($('#s5'), { x, height: 190, fmtL: F.sh, zeroL: true, series: [{ name: 'Loans', data: cut(sd.jsf_loan), color: c.a, connect: true, fmt: v => F.n(v) }, { name: 'Stock loans', data: cut(sd.jsf_stock), color: c.neg, connect: true, fmt: v => F.n(v) }] });
  Charts.ts($('#s6'), { x, height: 190, fmtL: v => F.n(v, 2), zeroL: true, empty: 'No fee on record', series: [{ name: 'Fee', data: cut(sd.fee).map(v => v || null), color: c.c2, type: 'bar', alpha: 0.9, fmt: v => '¥' + F.n(v, 2) }] });
  Charts.ts($('#s7'), { x, height: 190, fmtL: v => F.pct(v, 0), series: [{ name: 'Daily', data: cut(sd.sshare), color: c.b, width: 1, alpha: 0.6, fmt: v => F.pct(v, 1) }, { name: '20-day average', data: cut(sd.sshare20), color: c.c2, connect: true, fmt: v => F.pct(v, 1) }] });
}

function tabFin(c) {
  const f = D.fin, ar = D.ar || {}, an = f.annual || [], qs = (f.quarterly || []).slice().reverse(), fc = f.forecast;
  const small = Math.max(0, ...an.map(a => Math.abs(a.sales || 0))) < 2e10, un = small ? '¥mn' : '¥bn';
  const M = v => v == null ? '–' : (v / (small ? 1e6 : 1e9)).toLocaleString('en-US', small ? { maximumFractionDigits: 0 } : { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  const GAAP = { JP: 'Japanese GAAP', JGAAP: 'Japanese GAAP', IFRS: 'IFRS', US: 'US GAAP' };
  if (!an.length && !qs.length) { $('#body').innerHTML = '<div class="card"><p class="sub">No earnings summaries for this issue (ETFs, REITs and some listings have none).</p></div>'; return; }
  const yoy = v => `<td class="${F.cls(v)}">${F.spct(v)}</td>`;
  const arow = a => `<tr><td class="l">${a.fy}</td><td>${M(a.sales)}</td>${yoy(a.sales_yoy)}<td>${M(a.op)}</td>${yoy(a.op_yoy)}<td>${a.op != null && a.sales ? F.pct(a.op / a.sales) : '–'}</td><td>${M(a.np)}</td><td>${F.n(a.eps, 1)}</td><td>${F.n(a.bps, 0)}</td><td>${F.n(a.dps, 1)}</td><td>${F.pct(a.payout, 0)}</td><td>${F.pct(a.roe)}</td><td>${F.pct(a.eq_ratio)}</td><td>${M(a.cfo)}</td><td>${M(a.fcf)}</td></tr>`;
  const qrow = q => `<tr><td class="l">${q.end}</td><td class="l">Q${q.q}</td><td>${M(q.sales)}</td>${yoy(q.sales_yoy)}<td>${M(q.op)}</td>${yoy(q.op_yoy)}<td>${F.pct(q.margin)}</td><td>${M(q.np)}</td>${yoy(q.np_yoy)}<td class="l">${q.disc}</td></tr>`;
  const prog = (label, v) => `<tr><td class="l">${label}</td><td>${F.pct(v, 0)}</td><td><div class="bar"><i style="width:${Math.max(0, Math.min(100, (v || 0) * 100))}%"></i></div></td></tr>`;
  const yrs = ar.years || [], yh = yrs.map(y => `<th>${y.fy.slice(0, 7)}</th>`).join('');
  const arRow = (label, key, fmt) => `<tr><td class="l">${label}</td>${yrs.map(y => `<td>${fmt(y[key])}</td>`).join('')}</tr>`;
  const own = yrs.length ? Object.keys(yrs[yrs.length - 1].own).map(kx => `<tr><td class="l">${kx}</td>${yrs.map(y => `<td>${F.pct(y.own[kx])}</td>`).join('')}</tr>`).join('') : '';
  const seg = (ar.segments || []).map(s => `<tr><td class="l">${esc(s.name)}</td><td>${M(s.sales)}</td><td class="${F.cls(s.sales != null && s.sales_prev ? s.sales / s.sales_prev - 1 : null)}">${s.sales != null && s.sales_prev ? F.spct(s.sales / s.sales_prev - 1) : '–'}</td><td>${M(s.profit)}</td><td>${F.n(s.employees)}</td></tr>`).join('');
  $('#body').innerHTML = `
    <div class="card s7"><h3>Annual results <small>${esc(GAAP[f.gaap] || f.gaap || '')} · ${un}</small></h3>${legend([['Sales', c.b], ['Operating profit', c.a], ['Operating margin (right)', c.c2]])}<canvas id="f1"></canvas></div>
    <div class="card s5"><h3>${fcTitle(fc)} ${fc ? `<small>${fcYear(fc)}</small>` : ''}</h3>${fc ? `
      <table><tr><th class="l">${fc.kind === 'consensus' ? 'Date' : 'Disclosed'}</th><th class="l">${fc.kind === 'consensus' ? '' : 'In'}</th><th>Sales</th><th>OP</th><th>Net income</th><th>EPS</th></tr>
      ${fc.history.slice().reverse().map(h => `<tr><td class="l">${h.disc}</td><td class="l">${esc(h.doc)}</td><td>${M(h.sales)}</td><td>${M(h.op)}</td><td>${M(h.np)}</td><td>${F.n(h.eps, 1)}</td></tr>`).join('')}</table>
      ${fc.progress ? `<h3 style="margin-top:12px">Progress <small>cumulative to ${fc.progress.end} (${fc.progress.q}) against the latest forecast</small></h3><table>${prog('Sales', fc.progress.sales)}${prog('Operating profit', fc.progress.op)}${prog('Net income', fc.progress.np)}</table>` : ''}` : '<p class="sub">No current company forecast in the data.</p>'}</div>
    <div class="card"><h3>Annual <small>${un}; per-share figures in yen on today's split basis · earnings summaries to ${f.last || '–'}</small></h3><div class="scroll"><table>
      <tr><th class="l">FY end</th><th>Sales</th><th>YoY</th><th>OP</th><th>YoY</th><th>Margin</th><th>Net income</th><th>EPS</th><th>BPS</th><th>DPS</th><th>Payout</th><th>ROE</th><th>Equity ratio</th><th>CFO</th><th title="Operating plus investing cash flow">CFO + CFI</th></tr>${an.slice().reverse().map(arow).join('')}</table></div></div>
    <div class="card"><h3>Quarterly <small>the quarter alone (cumulative minus the previous cumulative), ${un}; YoY against the same quarter a year earlier</small></h3><div class="scroll"><table>
      <tr><th class="l">Period end</th><th class="l"></th><th>Sales</th><th>YoY</th><th>OP</th><th>YoY</th><th>Margin</th><th>Net income</th><th>YoY</th><th class="l">Announced</th></tr>${qs.map(qrow).join('')}</table></div></div>
    <div class="card s6"><h3>Annual securities report <small>EDINET, to ${ar.last || '–'}</small></h3>${yrs.length ? `<div class="scroll"><table><tr><th class="l"></th>${yh}</tr>
      ${arRow('Employees', 'employees', F.n)}${arRow('Average salary, parent (¥k)', 'salary', v => v == null ? '–' : F.n(v / 1000))}${arRow('Average age, parent', 'age', v => F.n(v, 1))}${arRow('Average tenure, parent (years)', 'tenure', v => F.n(v, 1))}
      ${arRow(`R&D (${un})`, 'rd', M)}${arRow(`Capex (${un})`, 'capex', M)}${arRow(`Depreciation (${un})`, 'dep', M)}${arRow('Shareholders', 'holders', F.n)}</table></div>` : '<p class="sub">No annual report in the EDINET database for this code.</p>'}</div>
    <div class="card s6"><h3>Shareholder composition <small>share of units held, by type of holder</small></h3>${own ? `<div class="scroll"><table><tr><th class="l"></th>${yh}</tr>${own}</table></div>` : '<p class="sub">Not available.</p>'}
      ${seg ? `<h3 style="margin-top:12px">Segments <small>latest annual report; external sales and segment profit, ${un}</small></h3><div class="scroll"><table><tr><th class="l">Segment</th><th>Sales</th><th>YoY</th><th>Profit</th><th>Employees</th></tr>${seg}</table></div>` : ''}</div>`;
  const sy = (ar.stm || {}).years || [], sh = ar.seg_hist || { years: [], rows: [] };
  if (sy.length) {
    const hd = sy.map(y => `<th>${y.fy.slice(0, 7)}</th>`).join(''), R = (label, key, fmt) => `<tr><td class="l">${label}</td>${sy.map(y => `<td>${(fmt || M)(y[key])}</td>`).join('')}</tr>`;
    const H = t => `<tr class="grp"><td class="l" colspan="${sy.length + 1}">${t}</td></tr>`, P = v => F.pct(v), X = v => v == null ? '–' : v.toFixed(2) + '×';
    const segs = sh.rows.length ? `<div class="card"><h3>Segments by year <small>${un} · sales, then ${esc(sh.profit || 'profit')} · a renamed or reorganised segment starts a new row</small></h3><div class="scroll"><table>
      <tr><th class="l">Segment</th>${sh.years.map(y => `<th>${y.slice(0, 7)}</th>`).join('')}${sh.years.map(y => `<th>${y.slice(0, 7)}</th>`).join('')}</tr>
      ${sh.rows.map(r => `<tr><td class="l el" title="${esc(r.name)}">${esc(r.name)}</td>${r.sales.map(v => `<td>${M(v)}</td>`).join('')}${r.profit.map(v => `<td class="${F.cls(v)}">${M(v)}</td>`).join('')}</tr>`).join('')}</table></div></div>` : '';
    $('#body').insertAdjacentHTML('beforeend', `<div class="card"><h3>Statements <small>annual securities reports (EDINET), ${esc(ar.stm.basis || '')}, ${un} · definitions in README</small></h3><div class="scroll" style="max-height:none"><table><tr><th class="l"></th>${hd}</tr>
      ${H('Income')}${R('Sales', 'sales')}${R('Gross profit', 'gross')}${R('SG&A', 'sga')}${R('Operating profit', 'op')}${R('Pre-tax profit', 'pretax')}${R('Net income', 'np')}${R('R&D', 'rd')}${R('Depreciation', 'dep')}
      ${R('Gross margin', 'gross_m', P)}${R('SG&A / sales', 'sga_r', P)}${R('Operating margin', 'op_m', P)}${R('Net margin', 'net_m', P)}${R('Tax rate', 'tax_rate', P)}
      ${H('Balance sheet')}${R('Cash and short-term securities', 'cash')}${R('Receivables', 'recv')}${R('Inventories', 'inv')}${R('Current assets', 'ca')}${R('Property and equipment', 'ppe')}${R('Intangibles and goodwill', 'intang')}${R('Total assets', 'assets')}
      ${R('Payables', 'pay')}${R('Current liabilities', 'cl')}${R('Loans and bonds', 'debt')}${R('Total liabilities', 'liab')}${R('Equity (owners)', 'equity')}${R('Net cash', 'net_cash')}
      ${R('Equity ratio', 'eq_ratio', P)}${R('Net debt / equity', 'net_de', X)}${R('Current ratio', 'current', X)}${R('Cash conversion cycle, days', 'ccc', v => F.n(v, 0))}
      ${H('Cash flow')}${R('Operating cash flow', 'cfo')}${R('Investing cash flow', 'cfi')}${R('Financing cash flow', 'cff')}${R('Capital expenditure', 'capex')}${R('Free cash flow (CFO less capex)', 'fcf')}${R('Dividends paid', 'div_paid')}${R('Buybacks', 'buyback')}${R('Returned / net income', 'payout_total', v => F.pct(v, 0))}
      ${H('Returns')}${R('ROE', 'roe', P)}${R('ROA', 'roa', P)}${R('ROIC', 'roic', P)}${R('Asset turnover', 'turnover', X)}${R('Leverage', 'leverage', X)}</table></div></div>${segs}`);
  }
  Charts.cat($('#f1'), { cats: an.map(a => a.fy.slice(0, 7)), height: 240, fmt: M, bars: [{ name: 'Sales', data: an.map(a => a.sales), color: c.b }, { name: 'Operating profit', data: an.map(a => a.op), color: c.a }],
    line: { name: 'Operating margin', data: an.map(a => a.op != null && a.sales ? a.op / a.sales : null), color: c.c2, fmt: v => F.pct(v, 0) } });
}

function tabDisc() {
  const all = D.disc, cnt = {};
  for (const r of all) if (r.lang !== 'en') cnt[r.type] = (cnt[r.type] || 0) + 1;
  const types = Object.entries(cnt).sort((a, b) => b[1] - a[1]);
  const draw = () => {
    const q = discFilter.q.toLowerCase();
    const rows = all.filter(r => (discFilter.en ? r.lang === 'en' : r.lang !== 'en') && (!discFilter.type || r.type === discFilter.type) && (!q || r.title.toLowerCase().includes(q)));
    $('#dt').innerHTML = `<tr><th class="l">Date</th><th class="l">Time</th><th class="l">Type</th><th class="l">Title</th><th class="l">No.</th></tr>` +
      (rows.map(r => `<tr><td class="l">${r.d}</td><td class="l">${r.t}</td><td class="l"><span class="pill">${typeEn(r.type)}${r.corr ? ' · correction' : ''}</span></td><td class="wrap">${esc(r.title)}</td><td class="l mute">${r.no}</td></tr>`).join('') || '<tr><td class="l mute" colspan="5">Nothing matches</td></tr>');
    $('#dn').textContent = rows.length + ' of ' + all.length;
  };
  $('#body').innerHTML = `<div class="card"><h3>Timely disclosures <small>TDnet store, to ${ST.tdnet || '–'} · <span id="dn"></span> · documents are not stored, only the list</small></h3>
    <div class="chips" id="chips"><button data-ty="" class="${discFilter.type === '' && !discFilter.en ? 'on' : ''}">All</button>
      ${types.map(([t, n]) => `<button data-ty="${t}" class="${discFilter.type === t ? 'on' : ''}">${typeEn(t)} ${n}</button>`).join('')}
      <button data-en="1" class="${discFilter.en ? 'on' : ''}">English versions</button><input id="dq" placeholder="Filter titles" value="${esc(discFilter.q)}"></div>
    <div class="scroll tall"><table id="dt"></table></div></div>`;
  $('#chips').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; if (b.dataset.en) { discFilter.en = !discFilter.en; discFilter.type = ''; } else { discFilter.type = b.dataset.ty; discFilter.en = false; } tabDisc(); });
  $('#dq').addEventListener('input', e => { discFilter.q = e.target.value; draw(); });
  draw();
}

/* ── screener data (also feeds the sector comparison and the peer table of a stock) ── */
let SCR = null, SCRp = null;
function screenData() {
  if (!SCRp) SCRp = api('/api/screener').then(t => {
    const um = new Map(U.map(u => [u[0], u]));
    t.list = t.rows.map(r => { const o = {}; t.keys.forEach((k, i) => { o[k] = r[i]; }); const u = um.get(o.code) || []; o.name = u[1] || o.code; o.name_jp = u[2] || ''; o.sector = u[3] || ''; o.market = u[4] || ''; return o; });
    t.by = new Map(t.list.map(o => [o.code, o]));
    SCR = t; return t;
  }).catch(e => { SCRp = null; throw e; });
  return SCRp;
}
const median = a => { const v = a.filter(x => x != null).sort((p, q) => p - q), n = v.length; return n ? (n % 2 ? v[(n - 1) / 2] : (v[n / 2 - 1] + v[n / 2]) / 2) : null; };
const lastOf = a => { for (let i = a.length - 1; i >= 0; i--) if (a[i] != null) return a[i]; return null; };

/* ── Technical tab ── */
let techOpt = { candle: true, ma: true, bb: true };
function tabTech(c) {
  const d = D, k = d.kpi, t = d.tech, s = k.tech || {}, x = cut(d.cal), px = cut(d.px.c), tp = cut(d.topix);
  const i0 = px.findIndex(v => v != null), bars = px.filter(v => v != null).length;
  let peak = null, mdd = null;
  const dd = px.map(v => { if (v == null) return null; peak = peak == null ? v : Math.max(peak, v); const r = v / peak - 1; if (mdd == null || r < mdd) mdd = r; return r; });
  const rs = px.map((v, i) => v != null && tp[i] && tp[i0] ? v / tp[i] / (px[i0] / tp[i0]) * 100 : null);
  const pills = [];
  if (s.ma200_dev != null) pills.push(s.ma200_dev >= 0 ? ['a', 'Above the 200-day average'] : ['n', 'Below the 200-day average']);
  if (s.cross) pills.push([s.cross.up ? 'a' : 'n', `25-day average ${s.cross.up ? 'above' : 'below'} the 75-day for ${s.cross.days} day${s.cross.days === 1 ? '' : 's'}`]);
  if (s.rsi != null && s.rsi >= 70) pills.push(['w', 'RSI above 70']);
  if (s.rsi != null && s.rsi <= 30) pills.push(['w', 'RSI below 30']);
  if (s.macd != null && s.macd_sig != null) pills.push([s.macd > s.macd_sig ? 'a' : 'n', `MACD ${s.macd > s.macd_sig ? 'above' : 'below'} its signal line`]);
  const row = (label, val, cls) => `<dt>${label}</dt><dd class="${cls || ''}">${val}</dd>`;
  const dev = (n) => row(`Close against the ${n}-day average`, `${F.spct(s['ma' + n + '_dev'])} <span class="mute">${F.px(s['ma' + n])}</span>`, F.cls(s['ma' + n + '_dev']));
  const opt = (id, label) => `<button data-o="${id}" class="${techOpt[id] ? 'on' : ''}">${label}</button>`;
  $('#body').innerHTML = `
    <div class="card s8"><h3>Price <small>split-adjusted${bars > 320 && techOpt.candle ? ' · candles are drawn for windows of up to 320 days, a line beyond' : ''} · ▼ earnings announcements</small></h3>
      <div class="frow"><div class="chips" id="topt">${opt('candle', 'Candles')}${opt('ma', 'Moving averages')}${opt('bb', 'Bollinger band')}</div>
        ${legend([[d.code, c.a], ...(techOpt.ma ? [['25-day', c.c2], ['75-day', c.c3], ['200-day', c.c4]] : []), ...(techOpt.bb ? [['20-day ± 2σ', c.b]] : [])])}</div>
      <canvas id="t1"></canvas><canvas id="t2"></canvas>
      <h3 style="margin-top:10px">RSI <small>14 days, Wilder; 70 and 30 marked</small></h3><canvas id="t3"></canvas>
      <h3 style="margin-top:10px">MACD <small>12, 26, 9</small></h3>${legend([['MACD', c.a], ['Signal', c.c2], ['Histogram', c.b]])}<canvas id="t4"></canvas></div>
    <div class="card s4"><h3>Technical summary <small>${k.date}</small></h3><div class="pills">${pills.map(([cl, tx]) => `<span class="pill ${cl}">${tx}</span>`).join('')}</div>
      <dl class="kv">${dev(25)}${dev(75)}${dev(200)}
        ${row('52-week high', `${F.spct(s.hi52_dev)} <span class="mute">${F.px(s.hi52)}</span>`, F.cls(s.hi52_dev))}${row('52-week low', `${F.spct(s.lo52_dev)} <span class="mute">${F.px(s.lo52)}</span>`, F.cls(s.lo52_dev))}
        ${row('RSI (14)', F.n(s.rsi, 1))}${row('MACD / signal', `${F.n(s.macd, 1)} / ${F.n(s.macd_sig, 1)}`)}${row('Position in the Bollinger band', s.bb_pos == null ? '–' : `${F.n(s.bb_pos * 2, 1)}σ`)}
        ${row('Volatility 20d / 60d / 1Y', `${F.pct(s.vol20, 0)} / ${F.pct(s.vol60, 0)} / ${F.pct(s.vol250, 0)}`)}${row('Beta to TOPIX, 1Y', F.n(s.beta, 2))}${row('Correlation with TOPIX, 1Y', F.n(s.corr, 2))}
        ${row('Drawdown from the high of the window', F.spct(lastOf(dd)), 'neg')}${row('Largest drawdown in the window', F.spct(mdd), 'neg')}</dl>
      <h3 style="margin-top:14px">Returns against the sector <small id="tsecn">${esc(d.meta.sector || '')}</small></h3><table id="tsec"><tr><td class="l mute">Loading…</td></tr></table></div>
    <div class="card s6"><h3>Relative strength <small>${d.code} over TOPIX, first day shown = 100</small></h3><canvas id="t5"></canvas></div>
    <div class="card s6"><h3>Drawdown <small>from the highest close in the window</small></h3><canvas id="t6"></canvas></div>
    <div class="card s6"><h3>Realized volatility <small>daily log returns, annualized</small></h3>${legend([['20 days', c.a], ['60 days', c.c2]])}<canvas id="t7"></canvas></div>
    <div class="card s6"><h3>Beta to TOPIX <small>rolling 250 days of daily returns</small></h3><canvas id="t8"></canvas></div>`;
  $('#topt').addEventListener('click', e => { const b = e.target.closest('button'); if (b) { techOpt[b.dataset.o] = !techOpt[b.dataset.o]; render(); } });
  const yen = v => '¥' + F.px(v), ser = [];
  if (techOpt.bb) ser.push({ name: 'Bollinger band', type: 'band', data: cut(t.bbu), lo: cut(t.bbl), color: c.b, fmt: F.px });
  if (techOpt.ma) ser.push({ name: '25-day', data: cut(t.ma25), color: c.c2, width: 1.1, fmt: F.px }, { name: '75-day', data: cut(t.ma75), color: c.c3, width: 1.1, fmt: F.px }, { name: '200-day', data: cut(t.ma200), color: c.c4, width: 1.1, fmt: F.px });
  ser.push(techOpt.candle ? { name: d.code, type: 'candle', data: px, o: cut(d.px.o), h: cut(d.px.h), l: cut(d.px.l), color: c.a, up: c.a, down: c.neg, connect: true, fmt: F.px }
    : { name: d.code, data: px, color: c.a, connect: true, fmt: yen });
  Charts.ts($('#t1'), { x, height: 300, fmtL: F.px, marks: earnMarks(x), series: ser });
  Charts.ts($('#t2'), { x, height: 70, fmtL: F.yen, series: [{ name: 'Turnover', data: cut(d.px.va), color: c.b, type: 'bar' }] });
  Charts.ts($('#t3'), { x, height: 100, fmtL: v => F.n(v), rangeL: [0, 100], hlines: [{ v: 70, color: c.neg }, { v: 30, color: c.a }], series: [{ name: 'RSI', data: cut(t.rsi), color: c.c4, fmt: v => F.n(v, 1) }] });
  Charts.ts($('#t4'), { x, height: 120, fmtL: v => F.n(v, Math.abs(k.close) < 500 ? 1 : 0), series: [{ name: 'Histogram', data: cut(t.macd_hist), color: c.a, colorNeg: c.neg, type: 'bar', alpha: 0.5, fmt: v => F.n(v, 1) },
    { name: 'MACD', data: cut(t.macd), color: c.a, fmt: v => F.n(v, 1) }, { name: 'Signal', data: cut(t.macd_sig), color: c.c2, fmt: v => F.n(v, 1) }] });
  Charts.ts($('#t5'), { x, height: 190, fmtL: v => F.n(v), hlines: [{ v: 100 }], series: [{ name: 'Relative to TOPIX', data: rs, color: c.c3, connect: true, fmt: v => F.n(v, 1) }] });
  Charts.ts($('#t6'), { x, height: 190, fmtL: v => F.pct(v, 0), series: [{ name: 'Drawdown', data: dd, color: c.neg, type: 'area', fmt: v => F.pct(v, 1) }] });
  Charts.ts($('#t7'), { x, height: 190, fmtL: v => F.pct(v, 0), zeroL: true, series: [{ name: '20 days', data: cut(t.vol20), color: c.a, width: 1.1, fmt: v => F.pct(v, 1) }, { name: '60 days', data: cut(t.vol60), color: c.c2, fmt: v => F.pct(v, 1) }] });
  Charts.ts($('#t8'), { x, height: 190, fmtL: v => F.n(v, 1), hlines: [{ v: 1 }], empty: 'Needs 250 days of history', series: [{ name: 'Beta', data: cut(t.beta), color: c.c5, fmt: v => F.n(v, 2) }] });
  const code = d.code;
  screenData().then(sc => {
    const el = $('#tsec'), me = sc.by.get(code);
    if (!el || !D || D.code !== code) return;
    const peers = me && me.sector ? sc.list.filter(r => r.sector === me.sector) : [];
    if (!me || peers.length < 3) { el.innerHTML = '<tr><td class="l mute">No sector group for this listing.</td></tr>'; return; }
    $('#tsecn').textContent = `${me.sector}, ${peers.length} listings, to ${sc.asof}`;
    const line = (label, key, f, hiBetter) => {
      const v = peers.map(r => r[key]).filter(u => u != null), m = median(v), mine = me[key];
      const rank = mine == null ? null : v.filter(u => (hiBetter ? u > mine : u < mine)).length + 1;
      return `<tr><td class="l">${label}</td><td class="${hiBetter ? F.cls(mine) : ''}">${f(mine)}</td><td>${f(m)}</td><td>${rank ? rank + ' / ' + v.length : '–'}</td></tr>`;
    };
    el.innerHTML = '<tr><th class="l"></th><th>' + code + '</th><th>Sector median</th><th>Rank</th></tr>' +
      [['1M', 'r1m'], ['3M', 'r3m'], ['6M', 'r6m'], ['1Y', 'r1y'], ['YTD', 'ytd']].map(([l, key]) => line(l, key, F.spct, true)).join('') +
      line('Volatility 60d', 'vol60', v => F.pct(v, 0), false) + line('RSI (14)', 'rsi', v => F.n(v, 1), true) + line('Against the 200-day average', 'ma200', F.spct, true);
  }).catch(() => { const el = $('#tsec'); if (el) el.innerHTML = '<tr><td class="l mute">Sector figures are not available.</td></tr>'; });
}

/* ── Valuation tab ── */
function stat(a) {
  const v = a.filter(u => u != null), n = v.length;
  if (n < 20) return null;
  const mean = v.reduce((p, q) => p + q, 0) / n, sd = Math.sqrt(v.reduce((p, q) => p + (q - mean) ** 2, 0) / (n - 1)), now = lastOf(a);
  return { n, now, mean, sd, med: median(v), min: Math.min(...v), max: Math.max(...v), pct: v.filter(u => u <= now).length / n, z: sd ? (now - mean) / sd : null };
}
function tabVal(c) {
  const d = D, v = d.val, b = d.val_basis || {}, x = cut(d.cal), px = cut(d.px.c);
  const fx1 = u => F.x(u, 1), fx2 = u => F.x(u, 2), fp = u => F.pct(u, 2);
  const M = [['pe_f', 'P/E on the forecast', b.f_basis || 'forecast', fx1, c.a], ['pe_a', 'P/E on actual earnings', b.a_basis || 'actual', fx1, c.c2],
    ['pb', 'P/B', 'latest book value per share', fx2, c.c3], ['dy', 'Dividend yield', b.dy_basis && !d.val.dps.some(u => u != null) ? b.dy_basis : (b.f_basis === 'company forecast' ? 'company forecast, else the dividend last paid' : 'dividends of the last 12 months'), fp, c.c4]];
  const S = {}; for (const m of M) S[m[0]] = stat(cut(v[m[0]]));
  const any = M.some(m => v[m[0]].some(u => u != null));
  if (!any) { $('#body').innerHTML = '<div class="card"><p class="sub">No earnings or book value on record for this listing, so there are no multiples (ETFs, REITs and some listings have none).</p></div>'; return; }
  const trow = ([key, name, basis, f]) => { const s = S[key]; return `<tr><td class="l">${name}</td><td class="l mute">${esc(basis)}</td>` + (s ? `<td><b>${f(s.now)}</b></td><td>${f(s.mean)}</td><td>${f(s.med)}</td><td>${f(s.mean - s.sd)}</td><td>${f(s.mean + s.sd)}</td><td>${f(s.min)}</td><td>${f(s.max)}</td><td>${s.z == null ? '–' : (s.z > 0 ? '+' : s.z < 0 ? '−' : '') + Math.abs(s.z).toFixed(1) + 'σ'}</td><td>${F.pct(s.pct, 0)}</td><td><div class="pbar"><i style="left:${(s.pct * 100).toFixed(1)}%"></i></div></td>` : '<td colspan="10" class="l mute">Not enough history in this window</td>') + '</tr>'; };
  const hl = s => s ? [{ v: s.mean, label: 'mean' }, { v: s.mean + s.sd, label: '+1σ', alpha: 0.5 }, { v: s.mean - s.sd, label: '−1σ', alpha: 0.5 }] : [];
  const card = (id, title, sub, lg) => `<div class="card s6"><h3>${title} <small>${sub}</small></h3>${lg ? legend(lg) : ''}<canvas id="${id}"></canvas></div>`;
  const pe = S.pe_f ? 'pe_f' : 'pe_a';
  $('#body').innerHTML = `
    <div class="card"><h3>Valuation against its own history <small>window shown: ${x[0]} to ${d.px.last} · change it with the range buttons</small></h3>
      <p class="sub">Each multiple uses the per-share figure that was in force on the day: a figure takes effect when it is disclosed and holds until the next one. Percentile is the share of days in the window on which the multiple was at or below today's.</p>
      <div class="scroll"><table><tr><th class="l">Multiple</th><th class="l">Basis</th><th>Now</th><th>Mean</th><th>Median</th><th>−1σ</th><th>+1σ</th><th>Low</th><th>High</th><th>Against mean</th><th>Percentile</th><th class="l">Low → high</th></tr>${M.map(trow).join('')}</table></div></div>
    ${card('v1', 'P/E', `mean and ±1σ of the ${pe === 'pe_f' ? 'forecast' : 'actual'} basis over the window`, [['On the forecast: ' + esc(b.f_basis || ''), c.a], ['On actual earnings: ' + esc(b.a_basis || ''), c.c2]])}
    ${card('v2', 'P/B', 'price over the latest disclosed book value per share')}
    ${card('v3', 'Dividend yield', 'dividend per share over price')}
    ${card('v4', 'Earnings per share and price', 'per-share figures on today\'s split basis', [['Forecast EPS (left)', c.a], ['Actual EPS (left)', c.c2], ['Price (right)', c.b]])}
    <div class="card"><h3>Peers <small id="vpn">${esc(d.meta.sector || '')}</small></h3><div class="scroll" style="max-height:none"><table id="vp"><tr><td class="l mute">Loading…</td></tr></table></div></div>`;
  Charts.ts($('#v1'), { x, height: 220, fmtL: fx1, hlines: hl(S[pe]), empty: 'No positive earnings per share in this window', series: [{ name: 'On actual earnings', data: cut(v.pe_a), color: c.c2, width: 1.1, fmt: fx1 }, { name: 'On the forecast', data: cut(v.pe_f), color: c.a, fmt: fx1 }] });
  Charts.ts($('#v2'), { x, height: 220, fmtL: fx2, hlines: hl(S.pb), empty: 'No book value per share in this window', series: [{ name: 'P/B', data: cut(v.pb), color: c.c3, fmt: fx2 }] });
  Charts.ts($('#v3'), { x, height: 220, fmtL: u => F.pct(u, 1), zeroL: true, hlines: hl(S.dy), empty: 'No dividend on record in this window', series: [{ name: 'Dividend yield', data: cut(v.dy), color: c.c4, fmt: fp }] });
  Charts.ts($('#v4'), { x, height: 220, fmtL: u => F.n(u), fmtR: F.px, empty: 'No earnings per share in this window', series: [{ name: 'Forecast EPS', data: cut(v.eps_f), color: c.a, type: 'step', fmt: u => '¥' + F.n(u, 1) }, { name: 'Actual EPS', data: cut(v.eps_a), color: c.c2, type: 'step', width: 1.1, fmt: u => '¥' + F.n(u, 1) },
    { name: 'Price', data: px, color: c.b, axis: 'r', width: 1.2, connect: true, fmt: u => '¥' + F.px(u) }] });
  const code = d.code;
  screenData().then(sc => {
    const el = $('#vp'), me = sc.by.get(code);
    if (!el || !D || D.code !== code) return;
    const all = me && me.sector && me.sector !== 'Not in TSE-33' ? sc.list.filter(r => r.sector === me.sector && r.mcap != null).sort((p, q) => q.mcap - p.mcap) : [];
    if (all.length < 3) { el.innerHTML = '<tr><td class="l mute">No sector group with market capitalisation for this listing.</td></tr>'; return; }
    const i = all.indexOf(me), lo = Math.max(0, Math.min(i - 7, all.length - 15)), near = all.slice(lo, lo + 15);
    $('#vpn').textContent = `${me.sector} · the 15 listings nearest in market capitalisation, of ${all.length} · to ${sc.asof}`;
    const cols = [['mcap', 'Market cap', F.yen], ['per', 'P/E', fx1], ['pbr', 'P/B', fx2], ['dy', 'Dividend yield', fp], ['roe', 'ROE', u => F.pct(u)], ['opm', 'OP margin', u => F.pct(u)], ['sales_yoy', 'Sales growth', F.spct], ['r3m', '3M', F.spct], ['r1y', '1Y', F.spct]];
    el.innerHTML = `<tr><th class="l">Code</th><th class="l">Name</th>${cols.map(k => `<th>${k[1]}</th>`).join('')}</tr>` +
      near.map(r => `<tr class="rowlink${r === me ? ' self' : ''}" data-go="${r.code}" data-tab="val"><td class="l">${r.code}</td><td class="l el" title="${esc(r.name)}">${esc(r.name)}</td>${cols.map(([key, , f]) => `<td>${f(r[key])}</td>`).join('')}</tr>`).join('') +
      `<tr class="sum"><td class="l"></td><td class="l">Sector median (${all.length})</td>${cols.map(([key, , f]) => `<td>${f(median(all.map(r => r[key])))}</td>`).join('')}</tr>`;
  }).catch(() => { const el = $('#vp'); if (el) el.innerHTML = '<tr><td class="l mute">Peer figures are not available.</td></tr>'; });
}

/* ── Screener ── */
const pcf = dg => v => F.pct(v, dg), spf = dg => v => F.spct(v, dg);
const SGROUP = [['p', 'Price and momentum'], ['v', 'Valuation'], ['f', 'Fundamentals'], ['e', 'Analysts and earnings'], ['s', 'Supply and demand']];
/* k key · n header · g group · f cell format · u unit shown in the filter · s filter input × s = stored value · c colour by sign · t tooltip */
const SCOLS = [
  { k: 'mcap', n: 'Mkt cap', g: 'v', f: F.yen, u: '¥bn', s: 1e9, t: 'Market capitalisation' },
  { k: 'close', n: 'Close', g: 'p', f: F.px, u: '¥', s: 1, t: 'Last close' },
  { k: 'chg', n: '1D', g: 'p', f: spf(1), u: '%', s: 0.01, c: 1, t: 'Change on the last day' },
  { k: 'r1m', n: '1M', g: 'p', f: spf(1), u: '%', s: 0.01, c: 1, t: 'Return over 21 trading days' },
  { k: 'r3m', n: '3M', g: 'p', f: spf(1), u: '%', s: 0.01, c: 1, t: 'Return over 63 trading days' },
  { k: 'r6m', n: '6M', g: 'p', f: spf(1), u: '%', s: 0.01, c: 1, t: 'Return over 126 trading days' },
  { k: 'r1y', n: '1Y', g: 'p', f: spf(1), u: '%', s: 0.01, c: 1, t: 'Return over 252 trading days' },
  { k: 'ytd', n: 'YTD', g: 'p', f: spf(1), u: '%', s: 0.01, c: 1, t: 'Return since the last close of the previous year' },
  { k: 'adv', n: 'ADV 20d', g: 'p', f: F.yen, u: '¥mn', s: 1e6, t: 'Average daily traded value, 20 days' },
  { k: 'vol60', n: 'Vol 60d', g: 'p', f: pcf(0), u: '%', s: 0.01, t: 'Realized volatility, 60 days, annualized' },
  { k: 'beta', n: 'Beta', g: 'p', f: v => F.n(v, 2), u: '', s: 1, t: 'Beta to TOPIX, 250 days' },
  { k: 'hi52', n: 'vs 52w high', g: 'p', f: spf(1), u: '%', s: 0.01, c: 1, t: 'Close against the highest close of 252 days' },
  { k: 'ma25', n: 'vs 25d', g: 'p', f: spf(1), u: '%', s: 0.01, c: 1, t: 'Close against the 25-day average' },
  { k: 'ma200', n: 'vs 200d', g: 'p', f: spf(1), u: '%', s: 0.01, c: 1, t: 'Close against the 200-day average' },
  { k: 'rsi', n: 'RSI', g: 'p', f: v => F.n(v, 0), u: '', s: 1, t: 'RSI, 14 days' },
  { k: 'per', n: 'P/E', g: 'v', f: v => F.x(v, 1), u: '×', s: 1, t: 'Price over forecast EPS; over actual EPS when there is no forecast' },
  { k: 'pbr', n: 'P/B', g: 'v', f: v => F.x(v, 2), u: '×', s: 1, t: 'Price over book value per share' },
  { k: 'dy', n: 'Div yield', g: 'v', f: pcf(2), u: '%', s: 0.01, t: 'Dividend per share over price' },
  { k: 'roe', n: 'ROE', g: 'f', f: pcf(1), u: '%', s: 0.01, c: 1, t: 'Net income over average equity, last fiscal year' },
  { k: 'opm', n: 'OP margin', g: 'f', f: pcf(1), u: '%', s: 0.01, c: 1, t: 'Operating profit over sales, last fiscal year' },
  { k: 'sales_yoy', n: 'Sales growth', g: 'f', f: spf(1), u: '%', s: 0.01, c: 1, t: 'Sales, last fiscal year against the year before' },
  { k: 'op_yoy', n: 'OP growth', g: 'f', f: spf(1), u: '%', s: 0.01, c: 1, t: 'Operating profit, last fiscal year against the year before' },
  { k: 'op_fg', n: 'OP forecast', g: 'f', f: spf(1), u: '%', s: 0.01, c: 1, t: 'Company forecast of operating profit against the last fiscal year' },
  { k: 'eq_ratio', n: 'Equity ratio', g: 'f', f: pcf(1), u: '%', s: 0.01, t: 'Equity over total assets' },
  { k: 'eps_fg', n: 'EPS growth F', g: 'e', f: spf(1), u: '%', s: 0.01, c: 1, t: 'Consensus EPS for the current year against trailing EPS (symmetric change)' },
  { k: 'rev1m', n: 'EPS rev 1M', g: 'e', f: spf(1), u: '%', s: 0.01, c: 1, t: 'Consensus EPS for the current year, change over 4 weeks' },
  { k: 'rev3m', n: 'EPS rev 3M', g: 'e', f: spf(1), u: '%', s: 0.01, c: 1, t: 'Consensus EPS for the current year, change over 13 weeks' },
  { k: 'tp_up', n: 'Target upside', g: 'e', f: spf(0), u: '%', s: 0.01, c: 1, t: 'Mean target price of the analysts over the last close' },
  { k: 'rating', n: 'Rating', g: 'e', f: v => F.n(v, 2), u: '1–5', s: 1, t: 'Mean analyst rating, 5 = buy, 1 = sell' },
  { k: 'rating_chg', n: 'Rating chg 3M', g: 'e', f: v => v == null ? '–' : (v > 0 ? '+' : v < 0 ? '−' : '') + Math.abs(v).toFixed(2), u: '', s: 1, c: 1, t: 'Change of the mean rating over 13 weeks' },
  { k: 'n_est', n: 'Analysts', g: 'e', f: v => F.n(v, 0), u: '', s: 1, t: 'Number of EPS estimates in the consensus' },
  { k: 'surp', n: 'Last surprise', g: 'e', f: spf(0), u: '%', s: 0.01, c: 1, t: 'EPS of the last announcement against the consensus before it (symmetric change)' },
  { k: 'mlr', n: 'Margin L/S', g: 's', f: v => F.x(v, 2), u: '×', s: 1, t: 'Margin long balance over margin short balance' },
  { k: 'mdays', n: 'Margin long days', g: 's', f: v => F.n(v, 1), u: 'days', s: 1, t: 'Margin long balance over the 20-day average volume' },
];
const SCOL = Object.fromEntries(SCOLS.map(c => [c.k, c]));
const PRESETS = [
  ['Value', { per: ['', 12], pbr: ['', 1], dy: [3, ''], mcap: [30, ''] }, 'dy', -1, 'P/E up to 12, P/B up to 1, yield of 3% or more, market cap of ¥30bn or more'],
  ['High dividend', { dy: [4, ''], eq_ratio: [40, ''], mcap: [30, ''] }, 'dy', -1, 'Yield of 4% or more with an equity ratio of 40% or more'],
  ['Quality', { roe: [15, ''], opm: [10, ''], eq_ratio: [40, ''] }, 'roe', -1, 'ROE of 15% or more, operating margin of 10% or more, equity ratio of 40% or more'],
  ['Growth', { sales_yoy: [15, ''], op_yoy: [15, ''], op_fg: [10, ''] }, 'sales_yoy', -1, 'Sales and operating profit up 15% or more, and a forecast of 10% or more on top'],
  ['Upward revisions', { rev3m: [5, ''], rev1m: [0, ''], n_est: [3, ''] }, 'rev3m', -1, 'Consensus EPS raised 5% or more in 13 weeks and not cut in the last 4, three analysts or more'],
  ['Momentum', { r6m: [20, ''], ma200: [0, ''], adv: [100, ''] }, 'r6m', -1, 'Up 20% or more in six months, above the 200-day average, ¥100mn or more traded a day'],
  ['Oversold', { rsi: ['', 30], adv: [100, ''] }, 'rsi', 1, 'RSI of 30 or less'],
  ['Near 52-week high', { hi52: [-3, ''], adv: [100, ''] }, 'r1m', -1, 'Within 3% of the highest close of the year'],
];
const SDEF = () => ({ f: {}, mk: [], sec: '', size: '', q: '', sort: 'mcap', dir: -1, g: ['p', 'v', 'f'], preset: '' });
let SS = SDEF(), sLimit = 200, sTimer = 0;
try { SS = Object.assign(SDEF(), JSON.parse(localStorage.getItem('stocklab-screen') || '{}')); } catch (e) { SS = SDEF(); }
function setPreset(name) {                                 // also reachable as /?view=screen&preset=Value
  const p = PRESETS.find(u => u[0].toLowerCase() === String(name).toLowerCase()); if (!p) return;
  SS.preset = p[0]; SS.f = JSON.parse(JSON.stringify(p[1])); SS.sort = p[2]; SS.dir = p[3];
  for (const k of [p[2], ...Object.keys(p[1])]) if (!SS.g.includes(SCOL[k].g)) SS.g.push(SCOL[k].g);
}
const mkGroup = m => ['Prime', 'Standard', 'Growth'].includes(m) ? m : 'Other';
function screenRows(t) {
  const q = SS.q.trim().toLowerCase();
  const fl = Object.entries(SS.f).map(([k, [a, b]]) => [k, a === '' || a == null || isNaN(+a) ? null : +a * SCOL[k].s, b === '' || b == null || isNaN(+b) ? null : +b * SCOL[k].s]).filter(u => SCOL[u[0]] && (u[1] != null || u[2] != null));
  const rows = t.list.filter(r => (!SS.mk.length || SS.mk.includes(mkGroup(r.market))) && (!SS.sec || r.sector === SS.sec) && (!SS.size || r.size === SS.size)
    && (!q || r.code.toLowerCase().startsWith(q) || r.name.toLowerCase().includes(q) || r.name_jp.toLowerCase().includes(q))
    && fl.every(([k, lo, hi]) => r[k] != null && (lo == null || r[k] >= lo - 1e-12) && (hi == null || r[k] <= hi + 1e-12)));
  const k = SS.sort, dir = SS.dir, str = k === 'code' || k === 'name' || k === 'sector';
  rows.sort((p, r) => { const a = p[k], b = r[k]; if (a == null || a === '') return b == null || b === '' ? 0 : 1; if (b == null || b === '') return -1; return (str ? (a < b ? -1 : a > b ? 1 : 0) : a - b) * dir; });
  return rows;
}
const screenCols = () => SCOLS.filter(c => SS.g.includes(c.g));
function drawScreenTable() {
  const t = SCR; if (!t || !$('#st')) return;
  localStorage.setItem('stocklab-screen', JSON.stringify(SS));
  const rows = screenRows(t), cols = screenCols();
  const th = (k, n, cls, title) => `<th class="sort ${cls || ''}${SS.sort === k ? ' on' : ''}" data-s="${k}" title="${esc(title || '')}">${n}${SS.sort === k ? (SS.dir < 0 ? ' ▾' : ' ▴') : ''}</th>`;
  $('#st').innerHTML = `<tr>${th('code', 'Code', 'l')}${th('name', 'Name', 'l')}${th('sector', 'Sector', 'l')}${cols.map(c => th(c.k, c.n, '', c.t)).join('')}</tr>` +
    (rows.slice(0, sLimit).map(r => `<tr class="rowlink" data-go="${r.code}" data-tab="ov"><td class="l">${r.code}</td><td class="l el" title="${esc(r.name)} ${esc(r.name_jp)}">${esc(r.name)}</td><td class="l el mute" style="max-width:150px">${esc(r.sector)}</td>${cols.map(c => `<td class="${c.c ? F.cls(r[c.k]) : ''}">${c.f(r[c.k])}</td>`).join('')}</tr>`).join('')
      || `<tr><td class="l mute" colspan="${cols.length + 3}">Nothing matches. Loosen a filter, or press Reset.</td></tr>`);
  $('#sn').textContent = `${rows.length.toLocaleString()} of ${t.list.length.toLocaleString()} listings`;
  $('#smore').innerHTML = rows.length > sLimit ? `<button class="btn" id="smb">Show ${Math.min(200, rows.length - sLimit)} more (${sLimit.toLocaleString()} of ${rows.length.toLocaleString()} shown)</button>` : '';
}
function screenCsv() {
  const rows = screenRows(SCR), cols = screenCols(), q = v => v == null ? '' : /[",\n]/.test(String(v)) ? '"' + String(v).replace(/"/g, '""') + '"' : String(v);
  const lines = [['code', 'name', 'name_jp', 'sector', 'market', 'size', ...cols.map(c => c.k)].join(',')].concat(rows.map(r => [r.code, r.name, r.name_jp, r.sector, r.market, r.size, ...cols.map(c => r[c.k])].map(q).join(',')));
  const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob(['\ufeff' + lines.join('\r\n')], { type: 'text/csv' })); a.download = `stocklab_screen_${SCR.asof}.csv`; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}
async function screener() {
  document.title = 'Screener — EquityLab';
  if (!SCR) $('#main').innerHTML = '<div class="empty">Building the screener table… the first time after new data takes about ten seconds.</div>';
  const me = nav;
  let t;
  try { t = await screenData(); } catch (e) { if (me === nav) $('#main').innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  if (me !== nav) return;                                // the user moved on while it loaded
  const sectors = [...new Set(t.list.map(r => r.sector).filter(Boolean))].sort(), sizes = [...new Set(t.list.map(r => r.size).filter(Boolean))].sort();
  const chip = (attr, val, label, on, title) => `<button data-${attr}="${esc(val)}" class="${on ? 'on' : ''}" title="${esc(title || '')}">${label}</button>`;
  const fin = t.list.filter(r => r.per != null || r.pbr != null).length;
  $('#main').innerHTML = `
  <div class="grid">
    <div class="card"><h3>Screener <small>${esc(t.source)}, prices to ${t.asof} · <span id="sn"></span> · ${fin.toLocaleString()} with financials</small></h3>
      <div class="frow"><label>Presets</label><div class="chips" id="sp">${PRESETS.map(p => chip('p', p[0], p[0], SS.preset === p[0], p[4])).join('')}</div><span class="sp"></span><button class="btn" id="schart" title="Charts of the listings that match, in this order">Charts</button><button class="btn" id="sreset">Reset</button><button class="btn" id="scsv">CSV</button></div>
      <div class="frow"><label>Market</label><div class="chips" id="smk">${['Prime', 'Standard', 'Growth', 'Other'].map(m => chip('m', m, m, SS.mk.includes(m))).join('')}</div>
        <label style="margin-left:8px">Sector</label><select id="ssec"><option value="">All sectors</option>${sectors.map(s => `<option${s === SS.sec ? ' selected' : ''}>${esc(s)}</option>`).join('')}</select>
        <label style="margin-left:8px">Size</label><select id="ssize"><option value="">All</option>${sizes.map(s => `<option${s === SS.size ? ' selected' : ''}>${esc(s)}</option>`).join('')}</select>
        <input id="sq" placeholder="Code or name" value="${esc(SS.q)}" style="width:170px;margin-left:8px"></div>
      <div class="fgrid" id="sf">${SGROUP.map(([g, name]) => `<h4>${name}</h4>` + SCOLS.filter(c => c.g === g).map(c => { const f = SS.f[c.k] || ['', '']; return `<div title="${esc(c.t)}"><label>${c.n}<i>${c.u}</i></label><input data-f="${c.k}" data-i="0" placeholder="min" value="${esc(f[0])}" class="${f[0] !== '' ? 'set' : ''}"><input data-f="${c.k}" data-i="1" placeholder="max" value="${esc(f[1])}" class="${f[1] !== '' ? 'set' : ''}"></div>`; }).join('')).join('')}</div>
      <div class="frow" style="margin-top:10px"><label>Columns</label><div class="chips" id="sg">${SGROUP.map(([g, name]) => chip('g', g, name, SS.g.includes(g))).join('')}</div></div></div>
    <div class="card"><div class="scroll" style="max-height:72vh"><table id="st"></table></div><div class="more" id="smore"></div></div>
  </div>`;
  const again = () => { sLimit = 200; drawScreenTable(); };
  $('#sp').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return;
    if (SS.preset === b.dataset.p) { SS.preset = ''; SS.f = {}; } else setPreset(b.dataset.p);
    sLimit = 200; screener(); });
  $('#sreset').addEventListener('click', () => { const g = SS.g; SS = SDEF(); SS.g = g; sLimit = 200; screener(); });
  $('#scsv').addEventListener('click', screenCsv);
  $('#schart').addEventListener('click', () => { localStorage.setItem('stocklab-screen', JSON.stringify(SS)); history.pushState(null, '', '/?view=charts&list=screen'); route(); });
  $('#smk').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; const m = b.dataset.m; SS.mk = SS.mk.includes(m) ? SS.mk.filter(u => u !== m) : SS.mk.concat(m); b.classList.toggle('on'); again(); });
  $('#sg').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; const g = b.dataset.g; SS.g = SS.g.includes(g) ? SS.g.filter(u => u !== g) : SS.g.concat(g); b.classList.toggle('on'); again(); });
  $('#ssec').addEventListener('change', e => { SS.sec = e.target.value; again(); });
  $('#ssize').addEventListener('change', e => { SS.size = e.target.value; again(); });
  $('#sq').addEventListener('input', e => { SS.q = e.target.value; clearTimeout(sTimer); sTimer = setTimeout(again, 120); });
  $('#sf').addEventListener('input', e => { const el = e.target; if (!el.dataset.f) return; const f = SS.f[el.dataset.f] || ['', '']; f[+el.dataset.i] = el.value.trim(); if (f[0] === '' && f[1] === '') delete SS.f[el.dataset.f]; else SS.f[el.dataset.f] = f;
    el.classList.toggle('set', el.value.trim() !== ''); SS.preset = ''; document.querySelectorAll('#sp button.on').forEach(u => u.classList.remove('on')); clearTimeout(sTimer); sTimer = setTimeout(again, 150); });
  $('#st').addEventListener('click', e => { const h = e.target.closest('th[data-s]'); if (!h) return; e.stopPropagation(); const k = h.dataset.s; if (SS.sort === k) SS.dir = -SS.dir; else { SS.sort = k; SS.dir = k === 'code' || k === 'name' || k === 'sector' ? 1 : -1; } again(); });
  $('#smore').addEventListener('click', e => { if (e.target.closest('#smb')) { sLimit += 200; drawScreenTable(); } });
  drawScreenTable();
}

/* ── boot ── */
(async function boot() {
  const saved = localStorage.getItem('stocklab-theme'); if (saved) document.documentElement.dataset.theme = saved;
  $('#theme').addEventListener('click', () => { const t = document.documentElement.dataset.theme === 'light' ? '' : 'light'; if (t) document.documentElement.dataset.theme = t; else delete document.documentElement.dataset.theme; localStorage.setItem('stocklab-theme', t); if (D) render(); });
  initSearch();
  const first = new URLSearchParams(location.search).get('code'); if (first) loadStock(first).catch(() => {});      // alongside the two below; route() reports errors
  [U, ST] = await Promise.all([api('/api/universe'), api('/api/status')]);
  const old = d => d && (Date.now() - Date.parse(d)) / 864e5 > 6;
  const b = (label, d) => `${label} <b class="${old(d) ? 'old' : ''}">${d || '–'}</b>`;
  const px = [ST.archive.prices, ST.bbg].filter(Boolean).sort().pop();
  $('#fresh').innerHTML = [b('Prices to', px), b('Margin to', ST.collected.margin.last || ST.archive['margin balances'])].join(' · ');
  $('#foot').innerHTML = `<span>${U.length.toLocaleString()} listings</span><span>${ST.mode === 'bbg' ? 'Prices and financials: BloombergDB (' + esc(ST.paths.bbg) + ')' : 'Archive: ' + esc(ST.paths.archive)}</span><span>Collected: ${esc(ST.paths.store)}</span><span>Press / to search</span>`;
  route();
})();
