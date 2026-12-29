/* Start page: the market as of the last day held. Loaded before app.js; uses its helpers ($, F, api, esc, legend, screenData, median, C). */
'use strict';
let MK = null, HS = null;
const mkOpt = { secSel: null, secRange: 6, secRel: false, sel: ['0000', 'NKY Index'], idx: '0000', range: 6, mv: 'chg', act: 'va', sec: 'r1d', secDir: -1 };
/* the universe the movers and the chart wall rank within: without one, the largest moves are all small caps */
const UNIS = [['t100', 'TOPIX 100'], ['t500', 'TOPIX 500'], ['topix', 'TOPIX'], ['prime', 'Prime'], ['standard', 'Standard'], ['growth', 'Growth'], ['all', 'All listings']];
let UNI = localStorage.getItem('equitylab-universe') || 't500'; if (!UNIS.some(u => u[0] === UNI)) UNI = 't500';
const inUni = r => UNI === 'all' ? true : UNI === 'prime' ? r.market === 'Prime' : UNI === 'standard' ? r.market === 'Standard' : UNI === 'growth' ? r.market === 'Growth' : UNI === 'topix' ? /^TOPIX/.test(r.size || '') : UNI === 't500' ? /Core30|Large70|Mid400/.test(r.size || '') : /Core30|Large70/.test(r.size || '');
const uniBroad = () => UNI !== 't100' && UNI !== 't500';       // these also need the liquidity floor
const uniName = () => UNIS.find(u => u[0] === UNI)[1];
const uniChips = id => `<div class="chips" id="${id}">${UNIS.map(([k, n]) => `<button data-u="${k}" class="${k === UNI ? 'on' : ''}">${n}</button>`).join('')}</div>`;
const uniPick = (e, then) => { const b = e.target.closest('button[data-u]'); if (!b) return; UNI = b.dataset.u; localStorage.setItem('equitylab-universe', UNI); b.parentElement.querySelectorAll('button').forEach(u => u.classList.toggle('on', u === b)); then(); };
const uniRows = t => t.list.filter(r => r.sector && r.sector !== 'Not in TSE-33' && inUni(r) && (!uniBroad() || (r.adv != null && r.adv >= MK_LIQ)));
const MK_LIQ = 3e8;                                       // movers: 20-day average traded value of ¥300mn or more
const onHome = () => { const q = new URLSearchParams(location.search); return !q.get('code') && !q.get('view') && !!$('#mk'); };
const smaJs = (a, n) => { const out = new Array(a.length).fill(null); let s = 0; for (let i = 0; i < a.length; i++) { s += a[i]; if (i >= n) s -= a[i - n]; if (i >= n - 1) out[i] = s / n; } return out; };
const heat = (v, full) => v == null ? '' : `background:color-mix(in srgb, var(${v >= 0 ? '--pos' : '--neg'}) ${Math.round(Math.min(1, Math.abs(v) / full) * 46)}%, transparent)`;
const hcell = (v, full, d = 1) => `<td style="${heat(v, full)}">${F.spct(v, d)}</td>`;
const MK_COLS = [['r1d', '1D', 0.03], ['r1w', '1W', 0.06], ['r1m', '1M', 0.1], ['r3m', '3M', 0.18], ['ytd', 'YTD', 0.3], ['r1y', '1Y', 0.4]];
const kpiBox = (label, val, sub, cls) => `<div class="kpi"><label>${label}</label><b class="${cls || ''}">${val}</b><i>${sub || '&nbsp;'}</i></div>`;

async function home() {
  document.title = 'EquityLab — Market';
  const me = nav;
  if (!MK) $('#main').innerHTML = '<div class="empty">Loading the market…</div>';
  try { const r = await (MK || api('/api/market')); if (me !== nav) return; MK = r; }      // the user moved on while it loaded
  catch (e) { if (me === nav) $('#main').innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  drawHome();
  screenData().then(t => { if (me === nav && onHome()) fillHome(t); }).catch(e => { if (onHome()) document.querySelectorAll('[data-wait]').forEach(el => { el.innerHTML = `<p class="sub">Not available: ${esc(e.message)}</p>`; }); });
}

function drawHome() {
  const m = MK, c = C(), ix = Object.fromEntries(m.indices.map(i => [i.code, i]));
  const old = m.asof && (Date.now() - Date.parse(m.asof)) / 864e5 > 6;
  const tile = code => { const i = ix[code]; return i ? kpiBox(i.name, F.n(i.last, 2), `<span class="${F.cls(i.r1d)}">${F.spct(i.r1d, 2)}</span> · 1W ${F.spct(i.r1w)}`) : ''; };
  const fl = m.flows, sh = m.short, mg = m.margin, lastW = fl ? fl.end.length - 1 : -1;
  const flv = name => fl ? (fl.series.find(s => s.name === name) || { data: [] }).data[lastW] : null;
  const sh20 = sh ? smaJs(sh.ratio.map(v => v || 0), 20) : [];
  const groups = { broad: 'Broad', market: 'Market segments', size: 'Size', style: 'Style', other: 'Other', global: 'Global' };
  let lastG = '';
  const irow = i => { const head = i.group !== lastG ? `<tr class="grp"><td class="l" colspan="8">${groups[i.group] || ''}</td></tr>` : ''; lastG = i.group;
    return head + `<tr class="rowlink${mkOpt.sel.includes(i.code) ? ' self' : ''}" data-ix="${i.code}"><td class="l">${esc(i.name)}</td><td>${F.n(i.last, 2)}</td>${MK_COLS.map(([k, , full]) => hcell(i[k], full)).join('')}</tr>`; };
  const wrow = w => `<tr><td class="l">${esc(w.name)}</td><td>${F.n(w.last, 2)}</td>` + [w.c1, w.c2, w.c3].map(v => `<td class="${F.cls(v)}">${v == null ? '–' : w.kind === 'yield' ? (v > 0 ? '+' : v < 0 ? '−' : '') + Math.abs(v).toFixed(2) + 'pt' : F.spct(v)}</td>`).join('') + `<td><canvas class="spark" data-spark="${esc(w.name)}"></canvas></td><td class="l mute">${w.date}</td></tr>`;
  const chipsR = (id, cur) => `<div class="chips" id="${id}">${[['1W', 6], ['1M', 22], ['3M', 63], ['6M', 126], ['1Y', 252], ['3Y', 756], ['5Y', 1260]].map(([n, v]) => `<button data-r="${v}" class="${v === cur ? 'on' : ''}">${n}</button>`).join('')}</div>`;
  $('#main').innerHTML = `
  <div id="mk">
  <div class="head"><h1>Market <small>as of <b class="${old ? 'warnc' : ''}">${m.asof || '–'}</b> · ${esc(m.source)}${old ? ' · the latest day held, not today' : ''}</small></h1></div>
  <div class="kpis">
    ${tile('0000')}${tile('NKY Index')}${tile('0500')}${tile('0501')}${tile('0070')}
    <div class="kpi" id="k-ad" data-wait><label>Advancers / decliners</label><b>…</b><i>&nbsp;</i></div>
    <div class="kpi" id="k-va" data-wait><label>Turnover</label><b>…</b><i>&nbsp;</i></div>
    <div class="kpi" id="k-hl" data-wait><label>New highs / lows</label><b>…</b><i>&nbsp;</i></div>
    <div class="kpi" id="k-ma" data-wait><label>Above 25-day average</label><b>…</b><i>&nbsp;</i></div>
    ${sh ? kpiBox('Short-sale ratio', F.pct(lastOf(sh.ratio)), `20-day average ${F.pct(lastOf(sh20))}`) : ''}
    ${fl ? kpiBox('Foreigners, week', F.yen(flv('Foreigners')), `to ${fl.end[lastW]} · individuals ${F.yen(flv('Individuals'))}`, F.cls(flv('Foreigners'))) : ''}
    ${mg && mg.dates.length ? kpiBox('Margin long balance', F.yen(lastOf(mg.long)), `short ${F.yen(lastOf(mg.short))} · ${mg.dates[mg.dates.length - 1]}`) : ''}
  </div>
  <div class="mkg">
    <div class="mcol">
      <div class="card"><div class="frow tight"><h3>Indices</h3>${chipsR('ixr', mkOpt.range)}<span class="mute" title="Each index is set to 100 at the start of the period. Click a row of the index table to add or remove an index.">start = 100</span></div>
        <div id="ixl"></div><canvas id="m1"></canvas></div>
      ${Object.keys(m.sector_series || {}).length ? `<div class="card"><div class="frow tight"><h3 title="${esc(m.sector_basis)}. Each sector is set to 100 at the start of the period. Click a row of the sector table to add or remove a sector.">Sectors</h3>${chipsR('scr', mkOpt.secRange)}
        <div class="chips" id="sco"><button data-o="auto" title="The three best and the three worst over the period">Best / worst</button><button data-o="rel" class="${mkOpt.secRel ? 'on' : ''}" title="Each sector divided by TOPIX">vs TOPIX</button></div></div>
        <div id="scl"></div><canvas id="m3"></canvas></div>` : ''}
      <div class="card"><h3 title="How widely the market is moving: the number of stocks rising or falling, whatever the index does.">Breadth <small id="brn">all listed companies</small></h3>
        <div class="two tightc"><div><h3 class="mini">Advancers less decliners</h3><canvas id="b1"></canvas></div>
          <div><h3 class="mini">Above the <span style="color:${c.a}">25-day</span> and <span style="color:${c.c2}">75-day</span> average</h3><canvas id="b2"></canvas></div></div>
        <div class="two tightc" style="margin-top:4px"><div><h3 class="mini">New 52-week <span style="color:${c.a}">highs</span> and <span style="color:${c.neg}">lows</span></h3><canvas id="b3"></canvas></div>
        <div><h3 class="mini">Turnover, with the <span style="color:${c.c2}">20-day average</span></h3><canvas id="m2"></canvas></div></div>
        <div id="bwait" data-wait><p class="sub">Building the price panel… about ten seconds the first time.</p></div></div>
    </div>
    <div class="mcol">
      <div class="card"><h3>Index table <small>click a row to chart it</small></h3><div class="scroll" style="max-height:none"><table id="ixt"><tr><th class="l">Index</th><th>Last</th>${MK_COLS.map(k => `<th>${k[1]}</th>`).join('')}</tr>${m.indices.map(irow).join('')}</table></div></div>
      ${m.world.length ? `<div class="card"><h3>Rates, currencies, commodities <small>${m.source === 'BloombergDB' ? 'Bloomberg' : 'FRED'} · each line has its own date</small></h3><div class="scroll" style="max-height:none"><table><tr><th class="l"></th><th>Last</th><th>1D</th><th>1M</th><th>1Y</th><th class="l">1Y</th><th class="l">Date</th></tr>${m.world.map(wrow).join('')}</table></div></div>` : ''}
      <div class="card"><h3>Factors <small id="fcn">best fifth less worst fifth</small> <a href="/?view=factors" data-view="factors" style="float:right;font-weight:400;font-size:11px">cross and combine ›</a></h3><div id="fct"><p class="sub">Loading…</p></div></div>
    </div>
    <div class="mcol">
      <div class="card"><h3>Sector table <small>click a header to sort, a row to chart it, › for the screener</small></h3><div class="scroll" style="max-height:none"><table id="sect"></table></div></div>
    </div>
  </div>
  <div class="grid" style="margin-top:8px">
    <div class="card"><div class="frow tight"><h3>Movers</h3><label>Universe</label>${uniChips('mvu')}<label>Period</label><div class="chips" id="mvp">${[['chg', '1D'], ['r1w', '1W'], ['r1m', '1M'], ['r3m', '3M']].map(([k, n]) => `<button data-k="${k}" class="${k === mkOpt.mv ? 'on' : ''}">${n}</button>`).join('')}</div>
        <label>Activity</label><div class="chips" id="mva">${[['va', 'Most traded'], ['surge', 'Unusual turnover']].map(([k, n]) => `<button data-k="${k}" class="${k === mkOpt.act ? 'on' : ''}">${n}</button>`).join('')}</div><span class="mute" id="mvs"></span></div>
      <div class="three"><div><h3 class="mini">Gainers</h3><div data-wait id="mv1"><p class="sub">Loading…</p></div></div><div><h3 class="mini">Losers</h3><div data-wait id="mv2"><p class="sub">Loading…</p></div></div><div><h3 class="mini">Activity, last day</h3><div data-wait id="mv3"><p class="sub">Loading…</p></div></div></div></div>
    ${fl ? `<div class="card s6"><h3>Net buying by investor type <small>${esc(fl.section)}, weekly, cash equities · latest week ${fl.start[lastW]} to ${fl.end[lastW]}</small></h3>
      ${legend(fl.series.map((s, i) => [s.name, [c.a, c.c2, c.c3, c.c4, c.c5, c.c6][i]]))}<canvas id="f1"></canvas>
      <table><tr><th class="l"></th><th>Latest week</th><th>4 weeks</th><th>13 weeks</th><th>52 weeks</th></tr>${fl.series.map(s => { const sum = n => s.data.slice(-n).reduce((a, b) => a + (b || 0), 0); return `<tr><td class="l">${s.name}</td>${[1, 4, 13, 52].map(n => { const v = sum(n); return `<td class="${F.cls(v)}">${F.yen(v)}</td>`; }).join('')}</tr>`; }).join('')}</table></div>` : ''}
    ${sh ? `<div class="card s6"><h3>Short selling <small>share of sell value sold short, all sectors · to ${sh.dates[sh.dates.length - 1]}</small></h3>${legend([['Daily', c.b], ['20-day average', c.c2]])}<canvas id="s1"></canvas>
      ${mg && mg.dates.length > 5 ? `<h3 style="margin-top:10px">Margin balances <small>value, all issues · from ${mg.dates[0]}</small></h3>${legend([['Long (left)', c.a], ['Short (right)', c.neg]])}<canvas id="s2"></canvas>` : ''}</div>` : ''}
    <div class="card"><h3>Valuation by group <small>medians of the listed companies in each group · from the screener table</small></h3><div data-wait id="vg"><p class="sub">Loading…</p></div></div>
    ${sdLists()}
  </div></div>`;
  drawIndex(); drawSecChart(); drawSectors();
  if ($('#scr')) { $('#scr').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; mkOpt.secRange = +b.dataset.r; document.querySelectorAll('#scr button').forEach(u => u.classList.toggle('on', u === b)); drawSecChart(); drawSectors(); });
    $('#sco').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; if (b.dataset.o === 'auto') mkOpt.secSel = null; else { mkOpt.secRel = !mkOpt.secRel; b.classList.toggle('on'); } drawSecChart(); drawSectors(); }); }
  if (fl) { const n = Math.min(26, fl.end.length); Charts.cat($('#f1'), { cats: fl.end.slice(-n).map(d => d.slice(5)), height: 230, stack: true, fmt: F.yen, bars: fl.series.map((s, i) => ({ name: s.name, data: s.data.slice(-n), color: [c.a, c.c2, c.c3, c.c4, c.c5, c.c6][i] })) }); }
  if (sh) { const n = 250; Charts.ts($('#s1'), { x: sh.dates.slice(-n), height: 190, fmtL: v => F.pct(v, 0), series: [{ name: 'Daily', data: sh.ratio.slice(-n), color: c.b, width: 1, alpha: 0.7, fmt: v => F.pct(v, 1) }, { name: '20-day average', data: sh20.slice(-n), color: c.c2, fmt: v => F.pct(v, 1) }] }); }
  if ($('#s2')) Charts.ts($('#s2'), { x: mg.dates, height: 150, fmtL: F.yen, fmtR: F.yen, series: [{ name: 'Long', data: mg.long, color: c.a, fmt: F.yen }, { name: 'Short', data: mg.short, color: c.neg, axis: 'r', fmt: F.yen }] });
  document.querySelectorAll('canvas[data-spark]').forEach(cv => { const w = m.world.find(u => u.name === cv.dataset.spark); if (w) Charts.spark(cv, w.spark, c.b); });
  $('#ixr').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; mkOpt.range = +b.dataset.r; document.querySelectorAll('#ixr button').forEach(u => u.classList.toggle('on', u === b)); drawIndex(); });
  $('#ixt').addEventListener('click', e => { const r = e.target.closest('tr[data-ix]'); if (!r || !m.series[r.dataset.ix]) return; const k = r.dataset.ix; mkOpt.sel = mkOpt.sel.includes(k) ? (mkOpt.sel.length > 1 ? mkOpt.sel.filter(u => u !== k) : mkOpt.sel) : mkOpt.sel.concat(k).slice(-6); document.querySelectorAll('#ixt tr[data-ix]').forEach(u => u.classList.toggle('self', mkOpt.sel.includes(u.dataset.ix))); drawIndex(); });
  $('#sect').addEventListener('click', e => {
    const h = e.target.closest('th[data-s]');
    if (h) { if (mkOpt.sec === h.dataset.s) mkOpt.secDir = -mkOpt.secDir; else { mkOpt.sec = h.dataset.s; mkOpt.secDir = h.dataset.s === 'name' ? 1 : -1; } return drawSectors(); }
    const go = e.target.closest('[data-scr]'); if (go) { const g = SS.g; SS = SDEF(); SS.g = g; SS.sec = go.dataset.scr; history.pushState(null, '', '/?view=screen'); return route(); }
    const r = e.target.closest('tr[data-sec]'); if (r && r.dataset.code) { const k = r.dataset.code, cur = secSel(); mkOpt.secSel = cur.includes(k) ? cur.filter(u => u !== k) : cur.concat(k).slice(-8); drawSecChart(); drawSectors(); }
  });
  $('#mvu').addEventListener('click', e => uniPick(e, () => { if (SCR) drawMovers(SCR); homeFactors(); }));
  homeFactors();
  $('#mvp').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; mkOpt.mv = b.dataset.k; document.querySelectorAll('#mvp button').forEach(u => u.classList.toggle('on', u === b)); if (SCR) drawMovers(SCR); });
  $('#mva').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; mkOpt.act = b.dataset.k; document.querySelectorAll('#mva button').forEach(u => u.classList.toggle('on', u === b)); if (SCR) drawMovers(SCR); });
}

function drawIndex() {                                   // the chosen indices on one chart, each rebased to 100 at the start of the period
  const m = MK, c = C(), cols = [c.a, c.c2, c.c3, c.c4, c.c5, c.c6];
  let sel = mkOpt.sel.filter(k => m.series[k]); if (!sel.length) sel = Object.keys(m.series).slice(0, 1); if (!sel.length) return;
  const base = m.series['0000'] || m.series[sel[0]], x = base.d.slice(-Math.min(mkOpt.range, base.d.length));
  const lines = sel.map((k, j) => {
    const s = m.series[k], at = new Map(s.d.map((d, i) => [d, s.c[i]]));
    let p = null; for (let i = s.d.length - 1; i >= 0; i--) if (s.d[i] < x[0]) { p = s.c[i]; break; }      // other calendars: carry the last close
    const v = x.map(d => { const u = at.get(d); if (u != null) p = u; return p; }), v0 = v.find(u => u != null);
    const data = v.map(u => u == null || !v0 ? null : u / v0 * 100), last = data[data.length - 1];
    return { name: (m.indices.find(u => u.code === k) || { name: k }).name, data, color: cols[j % cols.length], chg: last == null ? null : last / 100 - 1, fmt: u => F.n(u, 1) };
  });
  $('#ixl').innerHTML = `<div class="legend">${lines.map(l => `<span><i style="background:${l.color}"></i>${esc(l.name)} <b class="${F.cls(l.chg)}">${F.spct(l.chg)}</b></span>`).join('')}</div>`;
  Charts.ts($('#m1'), { x, height: 190, fmtL: v => F.n(v), hlines: [{ v: 100 }], series: lines.map(l => ({ name: l.name, data: l.data, color: l.color, fmt: l.fmt, connect: true })) });
  drawTurnover();
}
function drawTurnover() {
  const b = SCR && SCR.breadth, c = C(); if (!b || !$('#m2')) return;
  const n = Math.min(120, b.dates.length), va = b.va.map(v => v || null);
  Charts.ts($('#m2'), { x: b.dates.slice(-n), height: 96, fmtL: F.yen, series: [{ name: 'Turnover', data: va.slice(-n), color: c.b, type: 'bar', fmt: F.yen }, { name: '20-day average', data: smaJs(b.va, 20).slice(-n), color: c.c2, width: 1.2, fmt: F.yen }] });
}

/* sector charts: the chosen sector indices on one chart, rebased to 100 (or divided by TOPIX first) */
function secLines() {
  const m = MK, ss = m.sector_series || {}, tp = m.series['0000']; if (!tp) return { x: [], all: [] };
  const x = tp.d.slice(-Math.min(mkOpt.secRange, tp.d.length)), tpx = tp.c.slice(-x.length);
  const all = m.sectors.filter(s => ss[s.code]).map(s => { const u = ss[s.code], at = new Map(u.d.map((d, i) => [d, u.c[i]])); let p = null;
    const v = x.map((d, i) => { const w = at.get(d); if (w != null) p = w; return p == null ? null : mkOpt.secRel ? p / tpx[i] : p; }), v0 = v.find(w => w != null);
    const data = v.map(w => w == null || !v0 ? null : w / v0 * 100), last = data[data.length - 1];
    return { code: s.code, name: s.name, data, chg: last == null ? null : last / 100 - 1 }; });
  return { x, all, tpx: tpx.map(w => w / tpx[0] * 100) };
}
function secSel() {                                       // the user's choice, or the three best and three worst of the period
  if (mkOpt.secSel) return mkOpt.secSel;
  const r = secLines().all.filter(l => l.chg != null).sort((p, q) => q.chg - p.chg);
  return r.length <= 6 ? r.map(l => l.code) : r.slice(0, 3).concat(r.slice(-3)).map(l => l.code);
}
function drawSecChart() {
  if (!$('#m3')) return;
  const c = C(), cols = [c.a, c.c2, c.c3, c.c4, c.c5, c.c6, c.neg, c.b], L = secLines(), on = secSel();
  const lines = on.map(k => L.all.find(l => l.code === k)).filter(Boolean).sort((p, q) => (q.chg ?? -9) - (p.chg ?? -9)).map((l, j) => Object.assign(l, { color: cols[j % cols.length] }));
  const tpxChg = L.tpx && L.tpx.length ? L.tpx[L.tpx.length - 1] / 100 - 1 : null;
  $('#scl').innerHTML = `<div class="legend">${lines.map(l => `<span><i style="background:${l.color}"></i>${esc(l.name)} <b class="${F.cls(l.chg)}">${F.spct(l.chg)}</b></span>`).join('')}${mkOpt.secRel ? '' : `<span><i style="background:${Charts.css('--text3')}"></i>TOPIX <b class="${F.cls(tpxChg)}">${F.spct(tpxChg)}</b></span>`}</div>`;
  const series = lines.map(l => ({ name: l.name, data: l.data, color: l.color, connect: true, fmt: v => F.n(v, 1) }));
  if (!mkOpt.secRel && L.tpx) series.unshift({ name: 'TOPIX', data: L.tpx, color: Charts.css('--text3'), width: 2.2, connect: true, fmt: v => F.n(v, 1) });
  Charts.ts($('#m3'), { x: L.x, height: 215, fmtL: v => F.n(v), hlines: [{ v: 100 }], series });
}

function drawSectors() {
  const on = secSel();
  const m = MK, k = mkOpt.sec, dir = mkOpt.secDir, sr = Object.fromEntries(((m.short || {}).sectors || []).map(s => [s.name, s.avg20]));
  const rows = m.sectors.map(s => Object.assign({ sr: sr[s.name] }, s)).sort((p, q) => k === 'name' ? (p.name < q.name ? -1 : 1) * dir : ((p[k] ?? -9) - (q[k] ?? -9)) * dir);
  const th = (key, n, cls, title) => `<th class="sort ${cls || ''}${k === key ? ' on' : ''}" data-s="${key}" title="${title || ''}">${n}${k === key ? (dir < 0 ? ' ▾' : ' ▴') : ''}</th>`;
  $('#sect').innerHTML = `<tr>${th('name', 'Sector', 'l')}${MK_COLS.map(u => th(u[0], u[1])).join('')}${m.short ? th('sr', 'Short ratio', '', 'Share of sell value sold short, 20-day average') : ''}<th></th></tr>` +
    rows.map(s => `<tr class="rowlink${on.includes(s.code) ? ' self' : ''}" data-sec="${esc(s.name)}" data-code="${esc(s.code || '')}"><td class="l el" style="max-width:170px" title="${esc(s.name)}">${esc(s.name)}</td>${MK_COLS.map(([key, , full]) => hcell(s[key], full)).join('')}${m.short ? `<td>${F.pct(s.sr)}</td>` : ''}<td><a data-scr="${esc(s.name)}" title="Open the sector in the screener">›</a></td></tr>`).join('');
}

function drawMovers(t) {
  const liq = uniRows(t), k = mkOpt.mv;
  const tab = (rows, cols) => `<table><tr><th class="l">Code</th><th class="l">Name</th>${cols.map(u => `<th>${u[0]}</th>`).join('')}</tr>` +
    rows.map(r => `<tr class="rowlink" data-go="${r.code}" data-tab="ov"><td class="l">${r.code}</td><td class="l el" style="max-width:150px" title="${esc(r.name)} · ${esc(r.sector)}">${esc(r.name)}</td>${cols.map(u => `<td class="${u[2] ? F.cls(u[1](r)) : ''}">${u[3](u[1](r))}</td>`).join('')}</tr>`).join('') + '</table>';
  const mv = [['Move', r => r[k], 1, v => F.spct(v)], ['Close', r => r.close, 0, F.px], ['ADV', r => r.adv, 0, F.yen]];
  const has = liq.filter(r => r[k] != null);
  $('#mvs').textContent = `${liq.length.toLocaleString()} companies${uniBroad() ? `, trading ¥${MK_LIQ / 1e6}mn a day or more` : ''}`;
  $('#mv1').innerHTML = tab(has.slice().sort((p, q) => q[k] - p[k]).slice(0, 10), mv);
  $('#mv2').innerHTML = tab(has.slice().sort((p, q) => p[k] - q[k]).slice(0, 10), mv);
  const act = mkOpt.act === 'va' ? liq.filter(r => r.va != null).sort((p, q) => q.va - p.va) : liq.filter(r => r.va != null && r.adv).sort((p, q) => q.va / q.adv - p.va / p.adv);
  $('#mv3').innerHTML = tab(act.slice(0, 10), [['Turnover', r => r.va, 0, F.yen], ['× average', r => r.va / r.adv, 0, v => F.x(v, 1)], ['1D', r => r.chg, 1, v => F.spct(v)]]);
}

function fillHome(t) {
  const b = t.breadth, c = C(), n = b.dates.length, L = n - 1, set = (id, val, sub, cls) => { const el = $(id); if (!el) return; el.removeAttribute('data-wait'); el.querySelector('b').textContent = val; el.querySelector('b').className = cls || ''; el.querySelector('i').innerHTML = sub; };
  const va20 = smaJs(b.va, 20)[L];
  set('#k-ad', `${b.up[L].toLocaleString()} / ${b.down[L].toLocaleString()}`, `${b.flat[L].toLocaleString()} unchanged · ${b.n.toLocaleString()} companies`, b.up[L] >= b.down[L] ? 'pos' : 'neg');
  set('#k-va', F.yen(b.va[L]), va20 ? `${F.spct(b.va[L] / va20 - 1, 0)} on the 20-day average` : '');
  set('#k-hl', b.hi[L] == null ? '–' : `${b.hi[L]} / ${b.lo[L]}`, '52-week, on the close');
  set('#k-ma', F.pct(b.above25[L], 0), `above the 75-day ${F.pct(b.above75[L], 0)}`);
  $('#bwait').remove();
  $('#brn').textContent = `${b.n.toLocaleString()} listed companies, ETFs and REITs left out · to ${b.dates[L]}`;
  const w = 120, x = b.dates.slice(-w), ad = b.up.map((u, i) => u - b.down[i]);
  Charts.ts($('#b1'), { x, height: 96, fmtL: v => F.n(v), series: [{ name: 'Advancers less decliners', data: ad.slice(-w), color: c.a, colorNeg: c.neg, type: 'bar', alpha: 0.75, fmt: v => F.n(v) }] });
  Charts.ts($('#b2'), { x, height: 96, fmtL: v => F.pct(v, 0), rangeL: [0, 1], hlines: [{ v: 0.5 }], series: [{ name: '25-day', data: b.above25.slice(-w), color: c.a, fmt: v => F.pct(v, 0) }, { name: '75-day', data: b.above75.slice(-w), color: c.c2, fmt: v => F.pct(v, 0) }] });
  const h0 = b.hi.findIndex(v => v != null), hx = h0 < 0 ? [] : b.dates.slice(h0);
  Charts.ts($('#b3'), { x: hx, height: 96, fmtL: v => F.n(Math.abs(v)), empty: 'Needs 253 days of prices', series: h0 < 0 ? [] : [{ name: 'Highs', data: b.hi.slice(h0), color: c.a, type: 'bar', alpha: 0.75, fmt: v => F.n(v) }, { name: 'Lows', data: b.lo.slice(h0).map(v => -v), color: c.neg, type: 'bar', alpha: 0.75, fmt: v => F.n(-v) }] });
  drawTurnover(); drawMovers(t);
  for (const id of ['#mv1', '#mv2', '#mv3', '#vg']) $(id).removeAttribute('data-wait');
  const co = t.list.filter(r => r.sector && r.sector !== 'Not in TSE-33');
  const grp = [['All listed companies', () => true], ['Prime', r => r.market === 'Prime'], ['Standard', r => r.market === 'Standard'], ['Growth', r => r.market === 'Growth'],
    ['TOPIX Core30', r => r.size === 'TOPIX Core30'], ['TOPIX Large70', r => r.size === 'TOPIX Large70'], ['TOPIX Mid400', r => r.size === 'TOPIX Mid400'], ['TOPIX Small', r => /^TOPIX Small/.test(r.size)]];
  const med = (rows, k) => median(rows.map(r => r[k])), fx = (v, d) => F.x(v, d);
  $('#vg').innerHTML = `<div class="scroll"><table><tr><th class="l">Group</th><th>Companies</th><th>Market cap</th><th>P/E</th><th>P/B</th><th>Dividend yield</th><th>ROE</th><th>OP margin</th><th>Sales growth</th><th>OP forecast</th><th>1D</th><th>1M</th><th>YTD</th><th>Above 200-day</th><th>P/B below 1</th></tr>` +
    grp.map(([name, f]) => { const rows = co.filter(f); if (rows.length < 3) return ''; const a200 = rows.filter(r => r.ma200 != null), pb = rows.filter(r => r.pbr != null);
      return `<tr><td class="l">${name}</td><td>${rows.length.toLocaleString()}</td><td>${F.yen(rows.reduce((a, r) => a + (r.mcap || 0), 0))}</td><td>${fx(med(rows, 'per'), 1)}</td><td>${fx(med(rows, 'pbr'), 2)}</td><td>${F.pct(med(rows, 'dy'), 2)}</td><td>${F.pct(med(rows, 'roe'))}</td><td>${F.pct(med(rows, 'opm'))}</td>`
        + ['sales_yoy', 'op_fg', 'chg', 'r1m', 'ytd'].map(k => { const v = med(rows, k); return `<td class="${F.cls(v)}">${F.spct(v)}</td>`; }).join('')
        + `<td>${a200.length ? F.pct(a200.filter(r => r.ma200 > 0).length / a200.length, 0) : '–'}</td><td>${pb.length ? F.pct(pb.filter(r => r.pbr < 1).length / pb.length, 0) : '–'}</td></tr>`; }).join('') + '</table></div>';
}

/* the lists the start page showed before the dashboard: positions, fees, regulations, data held */
async function homeFactors() {
  const u = UNI, r = await fetch('/api/factors?uni=' + u).catch(() => null);
  if (!$('#fct') || u !== UNI) return;
  if (!r || !r.ok) { $('#fct').innerHTML = '<p class="sub">Not available.</p>'; return; }
  const f = await r.json();
  $('#fcn').textContent = `${f.universe} · best fifth less worst fifth, equal-weighted`;
  $('#fct').innerHTML = `<table><tr><th class="l">Factor</th><th>1D</th><th>1W</th><th>1M</th><th>3M</th></tr>${f.factors.map(x => `<tr title="${esc(x.parts.join(' · '))}"><td class="l">${x.name}</td>${['d1', 'w1', 'm1', 'm3'].map(k => hcell(x.ls[k], 0.1)).join('')}</tr>`).join('')}</table>`;
}

function sdLists() {
  const st = ST;
  const arc = Object.entries(st.archive).map(([k, v]) => `<tr><td class="l">${k}</td><td class="l">J-Quants archive (frozen)</td><td>${v || '–'}</td></tr>`).join('');
  const names = { short_pos: 'short positions', margin: 'margin balances', jsf_balance: 'JSF balances', jsf_fee: 'JSF lending fee', daily_pub: 'daily-publication list', margin_reg: 'margin regulations', jsf_restrict: 'JSF restrictions' };
  const col = Object.entries(st.collected).filter(([k]) => k !== 'short_pos').map(([k, v]) => `<tr><td class="l">${names[k] || k}</td><td class="l">collected (collect.py)</td><td>${v.last || '–'}</td></tr>`).join('');
  return `
    <details class="card"><summary>Data held</summary><p class="sub">${st.mode === 'bbg' ? 'Prices and financials come from BloombergDB.' : 'The archive ends on the dates shown and is no longer updated.'} Collected data continues from there when <code>python collect.py daily</code> is run.</p>
      <table><tr><th class="l">Dataset</th><th class="l">Source</th><th>Last date</th></tr>${arc}${col}
      <tr><td class="l">annual securities reports</td><td class="l">EDINET database</td><td>${st.edinet || '–'}</td></tr><tr><td class="l">timely disclosures</td><td class="l">TDnet store</td><td>${st.tdnet || '–'}</td></tr>
      <tr><td class="l">prices${st.mode === 'bbg' ? '' : ' (extension)'}</td><td class="l">BloombergDB${st.mode === 'bbg' ? '' : ', used when newer than the archive'}</td><td>${st.bbg || 'not available'}</td></tr></table></details>`;
}
