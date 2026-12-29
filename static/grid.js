/* Charts: a wall of small price charts for a list of listings or indices. Loaded before app.js; uses its helpers
   ($, F, api, esc, screenData, screenRows, setPreset, PRESETS, SS, ST, nav) and home.js (MK, MK_LIQ, smaJs). */
'use strict';
const G_PAGE = 24, G_MAX = 240;
const G_RANGES = [['3M', 63], ['6M', 126], ['1Y', 250], ['2Y', 500], ['5Y', 1260]];
const G_LISTS = [['gain', 'Gainers'], ['lose', 'Losers'], ['active', 'Most traded'], ['high', 'Near 52-week high'], ['sector', 'Sector'], ['size', 'Size'], ['preset', 'Preset'],
  ['screen', 'Screener filter'], ['mine', 'My list'], ['index', 'Indices'], ['secidx', 'Sector indices'],
  ['basket', 'Basket holdings'], ['baskets', 'Baskets'], ['panels', 'My panels']];
const G_PER = [['chg', '1D'], ['r1w', '1W'], ['r1m', '1M'], ['r3m', '3M']];
const G_SORT = [['', 'List order'], ['mcap', 'Market cap'], ['chg', '1D'], ['r1m', '1M'], ['r3m', '3M'], ['r1y', '1Y'], ['va', 'Traded value']];
const G_SIZE = { s: 210, m: 320, l: 480 };
const GDEF = () => ({ list: 'gain', per: 'chg', sec: '', size: '', preset: 'Momentum', codes: '', days: 250, type: 'candle', ma: true, vol: true, tile: 'm', sort: '', basket: '', panels: '', rel: false });
let GO = GDEF();
try { GO = Object.assign(GDEF(), JSON.parse(localStorage.getItem('stocklab-charts') || '{}')); } catch (e) { GO = GDEF(); }
const gBars = new Map();                                  // kind|days|code → { dates, lead, weekly, b: [o, h, l, c, v] }
const gDrawn = new WeakMap();                             // canvas → what was drawn, for the crosshair
let gItems = [], gShown = 0, gBusy = false, gSeen = null, gTimer = 0;
const onCharts = () => new URLSearchParams(location.search).get('view') === 'charts' && !!$('#gw');
const gKind = () => GO.list === 'index' || GO.list === 'secidx' ? 'index' : 'stock';
let GB = [];                                              // baskets: [{ id, name, source, n, long, short, positions: [{ code, w }] }]
const gPanelMode = () => GO.list === 'baskets' || GO.list === 'panels';
const G_PANELS_HELP = 'One panel a line: a title, a colon, then what to draw together. A listing code (7203), an index (TOPIX, NKY, TPNBNK, SPX) or a basket (b:name).';
const gPanelsDefault = () => ['Indices: TOPIX, NKY', 'Megabanks against the sector: 8306, 8316, 8411, TPNBNK'].concat(GB.length ? [`Baskets: ${GB.slice(0, 4).map(b => 'b:' + b.id).join(', ')}, TOPIX`] : []).join('\n');
function gPanels() {
  if (GO.list === 'baskets') return GB.map(b => ({ title: `${b.name}`, sub: `${b.n} names${b.short ? `, ${b.long} long / ${b.short} short` : ''} · ${b.source}`, tokens: ['b:' + b.id, 'TOPIX'], basket: b.id }));
  return (GO.panels || gPanelsDefault()).split('\n').map(l => l.trim()).filter(Boolean).map(l => { const k = l.indexOf(':'), named = k > 0 && !/^b$/i.test(l.slice(0, k).trim()) && !/^[0-9][0-9A-Z]{3}$/i.test(l.slice(0, k).trim());
    const body = named ? l.slice(k + 1) : l, tokens = body.split(/[,;]+|\s{2,}/).map(x => x.trim()).filter(Boolean); return { title: named ? l.slice(0, k).trim() : tokens.join(', '), sub: '', tokens }; }).filter(p => p.tokens.length);
}
const gCompany = r => r.sector && r.sector !== 'Not in TSE-33';

function gridList(t) {
  const liquid = uniRows(t), U_ = `${uniName()}${uniBroad() ? ', trading ¥300mn a day or more' : ''}`;
  const by = (rows, k, dir = -1) => rows.filter(r => r[k] != null).sort((a, b) => (a[k] - b[k]) * dir);
  const item = r => ({ code: r.code, name: r.name, r });
  let rows = [], note = '';
  if (GO.list === 'gain') { rows = by(liquid, GO.per); note = `${U_}, largest rise first`; }
  else if (GO.list === 'lose') { rows = by(liquid, GO.per, 1); note = `${U_}, largest fall first`; }
  else if (GO.list === 'active') { rows = by(liquid, 'va'); note = `${U_}, by traded value on the last day`; }
  else if (GO.list === 'high') { rows = by(liquid.filter(r => r.hi52 != null && r.hi52 >= -0.03), 'hi52'); note = `${U_}, within 3% of the highest close of the year, nearest first`; }
  else if (GO.list === 'sector') { rows = by(liquid.filter(r => r.sector === GO.sec), 'mcap'); note = `${U_}, by market cap`; }
  else if (GO.list === 'size') { rows = by(t.list.filter(r => r.size === GO.size), 'mcap'); note = 'by market cap'; }
  else if (GO.list === 'preset') { const keep = JSON.stringify(SS); setPreset(GO.preset); const cur = SS.preset; Object.assign(SS, { mk: [], sec: '', size: '', q: '' }); rows = screenRows(t).filter(inUni); Object.keys(SS).forEach(k => delete SS[k]); Object.assign(SS, JSON.parse(keep));
    const p = PRESETS.find(u => u[0] === cur); note = p ? `${uniName()} · ${p[4]}` : ''; }
  else if (GO.list === 'screen') { rows = screenRows(t); note = 'the filter and order now set in the screener'; }
  else if (GO.list === 'basket') { const b = GB.find(x => x.id === GO.basket) || GB[0];
    if (!b) return { items: [], note: 'no basket files found', total: 0 };
    const it = b.positions.map(p => { const r = t.by.get(p.code); return { code: p.code, name: r ? r.name : (U.find(u => u[0] === p.code) || [])[1] || '', r, w: p.w }; });
    if (GO.sort) it.sort((x, y) => ((y.r || {})[GO.sort] ?? -Infinity) - ((x.r || {})[GO.sort] ?? -Infinity));
    return { items: it.slice(0, G_MAX), note: `${b.name} (${b.source}), ${GO.sort ? 'sorted' : 'largest weight first'}`, total: it.length }; }
  else if (GO.list === 'mine') { const codes = [...new Set(GO.codes.toUpperCase().split(/[^0-9A-Z]+/).filter(c => /^[0-9A-Z]{4}$/.test(c)))];
    return { items: codes.map(c => t.by.get(c) ? item(t.by.get(c)) : { code: c, name: (U.find(u => u[0] === c) || [])[1] || '', r: null }), note: 'codes separated by a space or a comma; kept in this browser', total: codes.length }; }
  if (GO.sort && GO.list !== 'mine') rows = by(rows, GO.sort);
  return { items: rows.slice(0, G_MAX).map(item), note, total: rows.length };
}
function gridIndices() {
  const m = MK || { indices: [], sectors: [] };
  if (GO.list === 'index') return { items: m.indices.map(i => ({ code: i.code, name: i.name, ix: i })), note: 'Japanese and global indices', total: m.indices.length };
  let rows = m.sectors.filter(s => s.code);
  if (GO.sort && rows.length && rows[0][GO.sort] != null) rows = rows.slice().sort((a, b) => b[GO.sort] - a[GO.sort]);
  return { items: rows.map(s => ({ code: s.code, name: s.name, ix: s })), note: 'TOPIX sector indices', total: rows.length };
}

async function chartWall() {
  document.title = 'Charts — EquityLab';
  const me = nav, qs = new URLSearchParams(location.search);
  if (qs.get('list') && G_LISTS.some(l => l[0] === qs.get('list'))) { GO.list = qs.get('list'); if (qs.get('sec')) GO.sec = qs.get('sec'); if (qs.get('codes')) GO.codes = qs.get('codes'); history.replaceState(null, '', '/?view=charts'); }
  if (!SCR) $('#main').innerHTML = '<div class="empty">Loading…</div>';
  let t;
  try { [t] = await Promise.all([screenData(), !MK ? api('/api/market').then(m => { MK = m; }) : null, api('/api/baskets').then(b => { GB = b; }).catch(() => { GB = []; })]); }
  catch (e) { if (me === nav) $('#main').innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  if (me !== nav) return;
  const sectors = [...new Set(t.list.map(r => r.sector).filter(x => x && x !== 'Not in TSE-33'))].sort(), sizes = [...new Set(t.list.map(r => r.size).filter(Boolean))].sort();
  if (!sectors.includes(GO.sec)) GO.sec = sectors[0] || '';
  if (!sizes.includes(GO.size)) GO.size = sizes.find(s => /Core30/i.test(s)) || sizes[0] || '';
  const chip = (attr, val, label, on) => `<button data-${attr}="${esc(val)}" class="${on ? 'on' : ''}">${label}</button>`;
  const sel = (id, opts, cur) => `<select id="${id}">${opts.map(o => { const [v, n] = Array.isArray(o) ? o : [o, o]; return `<option value="${esc(v)}"${v === cur ? ' selected' : ''}>${esc(n)}</option>`; }).join('')}</select>`;
  const lists = G_LISTS;
  $('#main').innerHTML = `
  <div id="gw">
    <div class="card gctl">
      <h3>Charts <small>${esc(t.source)}, prices to ${t.asof} · <span id="gn"></span></small></h3>
      <p class="sub">The figure beside the price is the change over the period shown. Candles turn weekly when daily ones would be too thin; an index held as a close only is a line. Averages: <span style="color:var(--c2)">25 days</span> and <span style="color:var(--c3)">75 days</span> (13 and 26 weeks on weekly bars). A chart opens the stock.</p>
      <div class="frow"><label>List</label><div class="chips" id="gl">${lists.map(([k, n]) => chip('l', k, n, GO.list === k)).join('')}</div></div>
      <div class="frow" id="guni"><label>Universe</label>${uniChips('gu')}</div>
      <div class="frow" id="garg"></div>
      <div class="frow"><label>Period</label><div class="chips" id="gr">${G_RANGES.map(([n, d]) => chip('d', d, n, GO.days === d)).join('')}</div>
        <label class="gap">Chart</label><div class="chips" id="gt">${chip('t', 'candle', 'Candles', GO.type === 'candle')}${chip('t', 'line', 'Line', GO.type === 'line')}${chip('o', 'ma', 'Averages', GO.ma)}${chip('o', 'vol', 'Volume', GO.vol)}</div>
        <label class="gap">Size</label><div class="chips" id="gs">${[['s', 'Small'], ['m', 'Medium'], ['l', 'Large']].map(([k, n]) => chip('z', k, n, GO.tile === k)).join('')}</div>
        <label class="gap">Order</label>${sel('gsort', G_SORT, GO.sort)}</div>
    </div>
    <div class="gwall" id="gg"></div>
    <div class="more" id="gmore"></div>
  </div>`;
  const again = () => { localStorage.setItem('stocklab-charts', JSON.stringify(GO)); gridArgs(sectors, sizes); gridFill(t); };
  $('#gl').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; GO.list = b.dataset.l; document.querySelectorAll('#gl button').forEach(u => u.classList.toggle('on', u === b)); again(); });
  $('#gr').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; GO.days = +b.dataset.d; document.querySelectorAll('#gr button').forEach(u => u.classList.toggle('on', u === b)); again(); });
  $('#gt').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return;
    if (b.dataset.t) { GO.type = b.dataset.t; document.querySelectorAll('#gt button[data-t]').forEach(u => u.classList.toggle('on', u === b)); } else { GO[b.dataset.o] = !GO[b.dataset.o]; b.classList.toggle('on'); }
    localStorage.setItem('stocklab-charts', JSON.stringify(GO)); gridRedraw(); });
  $('#gs').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; GO.tile = b.dataset.z; document.querySelectorAll('#gs button').forEach(u => u.classList.toggle('on', u === b));
    localStorage.setItem('stocklab-charts', JSON.stringify(GO)); $('#gg').style.setProperty('--gw', G_SIZE[GO.tile] + 'px'); gridRedraw(); });
  $('#gu').addEventListener('click', e => uniPick(e, again));
  $('#gsort').addEventListener('change', e => { GO.sort = e.target.value; again(); });
  $('#garg').addEventListener('change', e => { const el = e.target; if (el.id === 'gsec') GO.sec = el.value; else if (el.id === 'gsize') GO.size = el.value; else if (el.id === 'gpre') GO.preset = el.value; else if (el.id === 'gcodes') GO.codes = el.value; else if (el.id === 'gbk') GO.basket = el.value; else if (el.id === 'gpan') GO.panels = el.value; else return; again(); });
  $('#garg').addEventListener('click', e => { const b = e.target.closest('button[data-p]'), x = e.target.closest('button[data-x]'); if (x) { if (x.dataset.x === 'rel') GO.rel = !GO.rel; else GO.panels = ''; again(); return; } if (!b) return; GO.per = b.dataset.p; again(); });
  $('#garg').addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.id === 'gcodes') e.target.blur(); });
  $('#gmore').addEventListener('click', e => { if (e.target.closest('button')) gridMore(); });
  const gg = $('#gg');
  gg.addEventListener('pointermove', e => { const cv = e.target.closest('canvas'); if (cv) gridCross(cv, e.clientX); });
  gg.addEventListener('pointerleave', () => gridCross(null), true);
  gg.addEventListener('pointerout', e => { const cv = e.target.closest && e.target.closest('canvas'); if (cv) gridCross(cv, null); });
  gg.style.setProperty('--gw', G_SIZE[GO.tile] + 'px');
  if (gSeen) gSeen.disconnect();
  gSeen = 'IntersectionObserver' in window ? new IntersectionObserver(es => { if (es.some(x => x.isIntersecting)) gridMore(); }, { root: $('#main'), rootMargin: '600px' }) : null;
  if (gSeen) gSeen.observe($('#gmore'));
  again();
}

function gridArgs(sectors, sizes) {
  const sel = (id, opts, cur) => `<select id="${id}">${opts.map(o => `<option${o === cur ? ' selected' : ''}>${esc(o)}</option>`).join('')}</select>`;
  const l = GO.list;
  $('#garg').innerHTML = l === 'gain' || l === 'lose' ? `<label>Move over</label><div class="chips">${G_PER.map(([k, n]) => `<button data-p="${k}" class="${GO.per === k ? 'on' : ''}">${n}</button>`).join('')}</div>`
    : l === 'sector' ? `<label>Sector</label>${sel('gsec', sectors, GO.sec)}`
    : l === 'size' ? `<label>Size</label>${sel('gsize', sizes, GO.size)}`
    : l === 'preset' ? `<label>Preset</label>${sel('gpre', PRESETS.map(p => p[0]), GO.preset)}`
    : l === 'mine' ? `<label>Codes</label><input id="gcodes" value="${esc(GO.codes)}" placeholder="7203 6758 9984 …" spellcheck="false" autocomplete="off">`
    : l === 'basket' ? `<label>Basket</label><select id="gbk">${GB.map(b => `<option value="${esc(b.id)}"${b.id === GO.basket ? ' selected' : ''}>${esc(b.name)} (${b.n}) · ${esc(b.source)}</option>`).join('')}</select>${GB.length ? '' : '<span class="mute">no basket files found</span>'}`
    : l === 'baskets' ? `<label></label><span class="mute">Each basket as one line from 100, the positions held from the first day shown, against TOPIX.</span><div class="chips"><button data-x="rel" class="${GO.rel ? 'on' : ''}" title="Every line divided by the last one of its panel">Relative to the last line</button></div>`
    : l === 'panels' ? `<label title="${esc(G_PANELS_HELP)}">Panels</label><textarea id="gpan" rows="${Math.min(10, Math.max(3, (GO.panels || gPanelsDefault()).split('\n').length + 1))}" spellcheck="false" placeholder="${esc(G_PANELS_HELP)}">${esc(GO.panels || gPanelsDefault())}</textarea>
        <div class="chips"><button data-x="rel" class="${GO.rel ? 'on' : ''}" title="Every line divided by the last one of its panel">Relative to the last line</button><button data-x="reset" title="Back to the example">Example</button></div><span class="mute">${esc(G_PANELS_HELP)} Leave the box to draw.</span>`
    : l === 'screen' ? `<label></label><a href="/?view=screen" data-view="screen">Change the filter in the screener</a>` : '';
  $('#garg').hidden = !$('#garg').innerHTML;
  $('#guni').style.display = ['size', 'screen', 'mine', 'index', 'secidx', 'basket', 'baskets', 'panels'].includes(l) ? 'none' : '';
  $('#guni').hidden = ['size', 'screen', 'mine', 'index', 'secidx', 'basket', 'baskets', 'panels'].includes(l);
  $('#gsort').disabled = l === 'mine' || l === 'index' || gPanelMode();
  $('#gt').style.opacity = gPanelMode() ? .35 : 1;
}

function gridFill(t) {
  if (gPanelMode()) return panelFill();
  const L = gKind() === 'index' ? gridIndices() : gridList(t);
  gItems = L.items; gShown = 0;
  $('#gn').textContent = `${L.total.toLocaleString()} ${gKind() === 'index' ? 'indices' : 'listings'}${L.total > gItems.length ? `, first ${gItems.length}` : ''}${L.note ? ' · ' + L.note : ''}`;
  $('#gg').innerHTML = gItems.length ? '' : `<div class="empty">${GO.list === 'mine' ? 'Type the codes to chart above.' : 'Nothing in this list.'}</div>`;
  $('#main').scrollTop = 0;
  gridMore();
}

async function gridMore() {
  if (gBusy || gShown >= gItems.length || !onCharts()) { gridFoot(); return; }
  gBusy = true;
  const items = gItems, batch = items.slice(gShown, gShown + G_PAGE), kind = gKind(), days = GO.days, key = c => `${kind}|${days}|${c}`;
  $('#gg').insertAdjacentHTML('beforeend', batch.map(gridTile).join(''));
  gShown += batch.length; gridFoot();
  const need = batch.map(i => i.code).filter(c => !gBars.has(key(c)));
  try {
    if (need.length) {
      const r = await api(`/api/bars?codes=${need.map(encodeURIComponent).join(',')}&days=${days}&kind=${kind}`);
      for (const c of need) gBars.set(key(c), r.rows[c] ? { dates: r.dates, lead: r.lead, weekly: r.weekly, b: r.rows[c] } : null);
    }
  } catch (e) { for (const c of need) gBars.set(key(c), { error: e.message }); }
  gBusy = false;
  if (items !== gItems || !onCharts()) return;            // the list changed while this was loading
  for (const i of batch) gridPaint(i.code);
  gridFoot();
  const m = $('#gmore'), box = $('#main');                // the screen is not full yet: fetch the next batch
  if (gShown < gItems.length && m && m.getBoundingClientRect().top < box.getBoundingClientRect().bottom + 400) gridMore();
}
function gridFoot() {
  const m = $('#gmore'); if (!m) return;
  m.innerHTML = gShown < gItems.length ? `<button class="btn">Show ${Math.min(G_PAGE, gItems.length - gShown)} more (${gShown} of ${gItems.length} shown)</button>` : gItems.length > G_PAGE ? `<span class="mute">${gItems.length} charts</span>` : '';
}

function gridTile(i) {
  const mk = GO.list === 'gain' || GO.list === 'lose' ? GO.per : ['chg', 'r1m', 'r3m', 'r1y'].includes(GO.sort) ? GO.sort : '', mkName = { chg: '1D', r1w: '1W', r1m: '1M', r3m: '3M', r1y: '1Y' }[mk];
  const r = i.r, sub = r ? [i.w != null ? `<b>${(i.w * 100).toFixed(1)}%</b>` : '', mk && r[mk] != null ? `<span class="${F.cls(r[mk])}">${mkName} ${F.spct(r[mk])}</span>` : '', esc(r.sector), F.yen(r.mcap), r.per != null ? 'P/E ' + F.x(r.per) : '', r.pbr != null ? 'P/B ' + F.x(r.pbr, 2) : ''].filter(Boolean).join(' · ')
    : i.ix ? ['1D ' + F.spct(i.ix.r1d), '1M ' + F.spct(i.ix.r1m), '1Y ' + F.spct(i.ix.r1y)].join(' · ') : '';
  const stock = gKind() === 'stock';
  return `<div class="gtile${stock ? ' rowlink' : ''}" id="gt-${i.code.replace(/\W/g, '_')}"${stock ? ` data-go="${i.code}" data-tab="tech"` : ''}>
    <div class="gh">${stock ? `<b>${i.code}</b>` : ''}<span class="el" title="${esc(i.name)}">${esc(i.name)}</span><span class="gv"></span></div>
    <canvas></canvas><div class="gf" data-sub="${esc(sub)}" title="${esc(sub.replace(/<[^>]+>/g, ''))}">${sub || '&nbsp;'}</div></div>`;
}

function gridPaint(code) {
  const el = document.getElementById('gt-' + code.replace(/\W/g, '_')); if (!el) return;
  const s = gBars.get(`${gKind()}|${GO.days}|${code}`), cv = el.querySelector('canvas');
  if (!s || s.error) { cv.hidden = true; el.querySelector('.gf').innerHTML = `<span class="mute">${s ? esc(s.error) : 'No prices held for this code.'}</span>`; el.classList.add('none'); return; }
  const c = s.b[3], from = s.lead;
  let first = null, last = null;
  for (let k = from; k < c.length; k++) if (c[k] != null) { if (first == null) first = c[k]; last = c[k]; }
  const chg = first ? last / first - 1 : null, dg = gKind() === 'index' ? 2 : null;
  el.querySelector('.gv').innerHTML = last == null ? '' : `${dg ? F.n(last, dg) : F.px(last)} <i class="${F.cls(chg)}" title="Change over the period shown">${(G_RANGES.find(u => u[1] === GO.days) || [''])[0]} ${F.spct(chg)}</i>`;
  gridDraw(cv, s);
}
function gridRedraw() { if (!onCharts()) return; if (gPanelMode()) return panelDraw(); gItems.slice(0, gShown).forEach(i => gridPaint(i.code)); }
window.addEventListener('resize', () => { clearTimeout(gTimer); gTimer = setTimeout(gridRedraw, 150); });

const gFill = a => { const out = a.slice(); let p = null; for (let i = 0; i < out.length; i++) { if (out[i] == null) out[i] = p; else p = out[i]; } return out; };
function gSma(a, n) {                                     // over the closes carried forward; null until n values exist
  const f = gFill(a), out = new Array(a.length).fill(null); let s = 0, k = 0;
  for (let i = 0; i < f.length; i++) { if (f[i] == null) continue; s += f[i]; k++; if (k > n) s -= f[i - n]; if (k >= n) out[i] = s / n; }
  return out;
}
function gStep(span, n) { const raw = span / n, p = Math.pow(10, Math.floor(Math.log10(raw))), m = raw / p; return (m < 1.5 ? 1 : m < 3.5 ? 2 : m < 7.5 ? 5 : 10) * p; }

function gWeek(s) {                                      // daily bars → weekly, when daily candles would be too thin to read
  if (s.w) return s.w;
  const [o, h, l, c, v] = s.b, w = [[], [], [], [], []], dates = []; let lead = 0, last = null, cur = -1;
  for (let i = 0; i < c.length; i++) {
    const k = Math.floor((Date.parse(s.dates[i]) / 864e5 + 3) / 7);            // weeks start on Monday
    if (k !== last) { last = k; cur++; dates.push(s.dates[i]); w.forEach(a => a.push(null)); if (i < s.lead) lead = cur + 1; }
    dates[cur] = s.dates[i]; if (i < s.lead) lead = cur + 1;
    if (c[i] == null) continue;
    if (w[0][cur] == null) w[0][cur] = o[i] ?? c[i];
    const hi = h[i] ?? c[i], lo = l[i] ?? c[i];
    w[1][cur] = w[1][cur] == null ? hi : Math.max(w[1][cur], hi); w[2][cur] = w[2][cur] == null ? lo : Math.min(w[2][cur], lo);
    w[3][cur] = c[i]; if (v[i] != null) w[4][cur] = (w[4][cur] || 0) + v[i];
  }
  return (s.w = { dates, lead: Math.min(lead, dates.length - 1), weekly: true, ohlc: true, b: w });
}

function gridDraw(cv, s, cross) {
  const css = k => Charts.css(k), dpr = window.devicePixelRatio || 1;
  const W = cv.clientWidth || 300, H = Math.round(Math.max(110, Math.min(330, W * 0.5)));
  if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) { cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); cv.style.height = H + 'px'; }
  const g = cv.getContext('2d'); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H);
  const ohlc = s.ohlc ?? (s.ohlc = s.b[0].some(x => x != null)), candle = GO.type === 'candle' && ohlc;
  if (candle && !s.weekly && (W - 42) / (s.b[3].length - s.lead) < 2.4) s = gWeek(s);
  const [o, h, l, c, v] = s.b, from = s.lead, n = c.length - from;
  const hasVol = GO.vol && v.some(x => x != null), padR = 40, padB = 14, padT = 4;
  const volH = hasVol ? Math.round((H - padB - padT) * 0.2) : 0, ph = H - padB - padT - volH - (hasVol ? 3 : 0), pw = W - padR - 2;
  const ma = GO.ma ? (s.weekly ? [gSma(c, 13), gSma(c, 26)] : [gSma(c, 25), gSma(c, 75)]) : [];
  let lo = Infinity, hi = -Infinity;
  for (let k = from; k < c.length; k++) { const a = candle ? l[k] ?? c[k] : c[k], b = candle ? h[k] ?? c[k] : c[k]; if (a != null && a < lo) lo = a; if (b != null && b > hi) hi = b; }
  if (!isFinite(lo)) return;
  if (hi === lo) { hi *= 1.01; lo *= 0.99; }
  const padY = (hi - lo) * 0.04; lo -= padY; hi += padY;
  const step = n > 1 ? pw / n : pw, X = k => 2 + (k - from + 0.5) * step, Y = p => padT + (hi - p) / (hi - lo) * ph;
  const text3 = css('--text3'), line = css('--line'), pos = css('--pos'), neg = css('--neg');
  g.font = '10px system-ui, sans-serif'; g.textBaseline = 'middle'; g.lineWidth = 1;
  const ys = gStep(hi - lo, 3), dg = ys < 1 ? 2 : ys < 10 && hi < 1000 ? 1 : 0;
  for (let p = Math.ceil(lo / ys) * ys; p <= hi; p += ys) { const y = Math.round(Y(p)) + 0.5; g.strokeStyle = line; g.beginPath(); g.moveTo(2, y); g.lineTo(2 + pw, y); g.stroke();
    g.fillStyle = text3; g.textAlign = 'left'; g.fillText(p.toLocaleString('en-US', { minimumFractionDigits: dg, maximumFractionDigits: dg }), 2 + pw + 4, y); }
  g.textAlign = 'center'; let lastX = -99;                 // a label where the month (the year, past two years) changes
  for (let k = from + 1; k < c.length; k++) { const a = s.dates[k], b = s.dates[k - 1], yr = n * (s.weekly ? 5 : 1) > 520;
    if ((yr ? a.slice(0, 4) !== b.slice(0, 4) : a.slice(0, 7) !== b.slice(0, 7))) { const x = X(k) - step / 2; g.strokeStyle = line; g.beginPath(); g.moveTo(Math.round(x) + 0.5, padT); g.lineTo(Math.round(x) + 0.5, H - padB); g.stroke();
      if (x - lastX > 34 && x < pw - 12) { g.fillStyle = text3; g.fillText(yr ? a.slice(0, 4) : a.slice(2, 7).replace('-', '/'), x + 14, H - padB / 2 + 1); lastX = x; } } }
  if (hasVol) { let vm = 0; for (let k = from; k < v.length; k++) if (v[k] > vm) vm = v[k];
    if (vm) { g.globalAlpha = 0.45; for (let k = from; k < v.length; k++) { if (!v[k]) continue; const up = c[k] != null && o[k] != null ? c[k] >= o[k] : true, bh = Math.max(1, v[k] / vm * volH);
      g.fillStyle = up ? pos : neg; g.fillRect(X(k) - Math.max(0.5, step * 0.35), H - padB - bh, Math.max(1, step * 0.7), bh); } g.globalAlpha = 1; } }
  if (candle && step >= 2.4) {
    const bw = Math.max(1, Math.min(9, step * 0.68));
    for (let k = from; k < c.length; k++) { if (c[k] == null) continue; const op = o[k] ?? c[k], up = c[k] >= op, x = X(k); g.strokeStyle = g.fillStyle = up ? pos : neg;
      g.beginPath(); g.moveTo(Math.round(x) + 0.5, Y(h[k] ?? c[k])); g.lineTo(Math.round(x) + 0.5, Y(l[k] ?? c[k])); g.stroke();
      const y0 = Y(Math.max(op, c[k])), y1 = Y(Math.min(op, c[k])); g.fillRect(x - bw / 2, y0, bw, Math.max(1, y1 - y0)); }
  } else { g.strokeStyle = css('--accent'); g.lineWidth = 1.4; g.beginPath(); let pen = false; for (let k = from; k < c.length; k++) { if (c[k] == null) continue; if (pen) g.lineTo(X(k), Y(c[k])); else { g.moveTo(X(k), Y(c[k])); pen = true; } } g.stroke(); g.lineWidth = 1; }
  ma.forEach((m, j) => { g.strokeStyle = css(j ? '--c3' : '--c2'); g.lineWidth = 1.1; g.beginPath(); let pen = false;
    for (let k = from; k < c.length; k++) { if (m[k] == null || m[k] < lo || m[k] > hi) { pen = false; continue; } if (pen) g.lineTo(X(k), Y(m[k])); else { g.moveTo(X(k), Y(m[k])); pen = true; } } g.stroke(); g.lineWidth = 1; });
  if (cross != null && c[cross] != null) { const x = Math.round(X(cross)) + 0.5; g.strokeStyle = css('--text2'); g.setLineDash([3, 3]); g.beginPath(); g.moveTo(x, padT); g.lineTo(x, H - padB); g.stroke(); g.setLineDash([]); }
  gDrawn.set(cv, { s, from, step, n });
}

function gridCross(cv, clientX) {
  if (!cv) return;
  const d = gDrawn.get(cv); if (!d) return;
  const foot = cv.parentElement.querySelector('.gf');
  if (clientX == null) { gridDraw(cv, d.s); foot.innerHTML = foot.dataset.sub || '&nbsp;'; return; }
  const k = d.from + Math.max(0, Math.min(d.n - 1, Math.floor((clientX - cv.getBoundingClientRect().left - 2) / d.step)));
  const [o, h, l, c, v] = d.s.b; if (c[k] == null) return;
  gridDraw(cv, d.s, k);
  const p = x => x == null ? '–' : gKind() === 'index' ? F.n(x, 2) : F.px(x);
  let prev = null; for (let j = k - 1; j >= 0; j--) if (c[j] != null) { prev = c[j]; break; }
  const ch = prev ? c[k] / prev - 1 : null;
  foot.innerHTML = `<b>${d.s.dates[k]}</b>${d.s.weekly ? ' wk' : ''} · ${o[k] != null ? `O ${p(o[k])} H ${p(h[k])} L ${p(l[k])} C ` : ''}${p(c[k])} <span class="${F.cls(ch)}">${F.spct(ch)}</span>${v[k] ? ' · ' + F.sh(v[k]) : ''}`;
}

/* ── panels: several lines in one chart, each from 100 on the first day shown; a wall of such charts ── */
let gPan = [], gPanRun = 0;
const gPanData = new Map();                               // days|tokens → answer of /api/lines
async function panelFill() {
  const run = ++gPanRun, days = GO.days;
  gItems = []; gShown = 0; gridFoot();
  gPan = gPanels().slice(0, 60);
  $('#gn').textContent = `${gPan.length} panel${gPan.length === 1 ? '' : 's'} · every line starts at 100 on the first day shown${GO.rel ? ', then divided by the last line of the panel' : ''}`;
  $('#gg').innerHTML = gPan.length ? gPan.map((p, k) => `<div class="gtile gpanel" id="gp-${k}"><div class="gh"><span class="el" title="${esc(p.title)}"><b>${esc(p.title)}</b></span>${p.basket ? `<a class="gv" data-bk="${esc(p.basket)}" title="Chart every holding">holdings ›</a>` : ''}</div>
    <div class="legend gpl"></div><canvas></canvas><div class="gf">${esc(p.sub) || '&nbsp;'}</div></div>`).join('') : '<div class="empty">No panel. Write one a line above.</div>';
  $('#main').scrollTop = 0;
  $('#gg').onclick = e => { const a = e.target.closest('a[data-bk]'); if (!a) return; GO.list = 'basket'; GO.basket = a.dataset.bk; localStorage.setItem('stocklab-charts', JSON.stringify(GO)); chartWall(); };
  for (let k = 0; k < gPan.length; k += 6) {              // six panels at a time
    await Promise.all(gPan.slice(k, k + 6).map(async p => { const key = days + '|' + p.tokens.join(',');
      if (!gPanData.has(key)) { try { gPanData.set(key, await api(`/api/lines?items=${p.tokens.map(encodeURIComponent).join(',')}&days=${days}`)); } catch (e) { gPanData.set(key, { error: e.message }); } } }));
    if (run !== gPanRun || !onCharts() || !gPanelMode()) return;
    panelDraw(k, k + 6);
  }
}
function panelDraw(a = 0, b = gPan.length) {
  const c = C(), cols = [c.a, c.c2, c.c3, c.c4, c.c5, c.c6, c.neg, c.b];
  gPan.slice(a, b).forEach((p, j) => {
    const el = document.getElementById('gp-' + (a + j)), d = gPanData.get(GO.days + '|' + p.tokens.join(',')); if (!el || !d) return;
    const cv = el.querySelector('canvas'), lg = el.querySelector('.gpl');
    if (d.error || !d.lines.length) { cv.hidden = true; lg.innerHTML = `<span class="mute">${esc(d.error || 'Nothing held for: ' + p.tokens.join(', '))}</span>`; return; }
    const base = x => { const f = x.find(v => v != null); return x.map(v => v == null || !f ? null : v / f * 100); };
    let L = d.lines.map((l, i) => ({ name: l.name, key: l.key, kind: l.kind, data: base(l.c), color: l.kind === 'index' && d.lines.length > 1 && /^(TOPIX|TPX|0000)$/i.test(l.key) ? c.b : cols[i % cols.length] }));
    if (GO.rel && L.length > 1) { const ref = L[L.length - 1].data; L = L.slice(0, -1).map(l => ({ ...l, data: l.data.map((v, i) => v == null || !ref[i] ? null : v / ref[i] * 100) })); }
    const lastOf = x => { for (let i = x.length - 1; i >= 0; i--) if (x[i] != null) return x[i]; return null; };
    lg.innerHTML = L.map(l => { const v = lastOf(l.data); return `<span title="${esc(l.key)}"><i style="background:${l.color}"></i>${esc(l.name)} <b class="${F.cls(v - 100)}">${F.spct(v / 100 - 1)}</b></span>`; }).join('') + (d.missing.length ? `<span class="mute">not held: ${esc(d.missing.join(', '))}</span>` : '');
    const W = cv.clientWidth || 300;
    Charts.ts(cv, { x: d.dates, height: Math.round(Math.max(130, Math.min(330, W * 0.5))), fmtL: v => F.n(v, 0), hlines: [{ v: 100 }], series: L.map(l => ({ name: l.name, data: l.data, color: l.color, width: l.color === c.b ? 1.1 : 1.5, connect: true, fmt: v => F.n(v, 1) })) });
  });
}
