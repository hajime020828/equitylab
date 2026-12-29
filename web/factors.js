/* Factors: what each factor earned in the universe, two factors crossed, and a combined score with its list.
   /api/factors?uni= gives today's scores and, for four horizons, the scores of that many sessions ago with the return
   since: every return shown is that of groups formed before it. */
let FA = null, faUni = '';
const FO = Object.assign({ lag: 'm1', a: 'value', b: 'momentum', on: { value: 1, quality: 1, revision: 1 }, cell: null, side: 'top' }, JSON.parse(localStorage.getItem('equitylab-factors') || '{}'));
const faSave = () => localStorage.setItem('equitylab-factors', JSON.stringify(FO));
const FA_LAGS = [['d1', '1D'], ['w1', '1W'], ['m1', '1M'], ['m3', '3M']];
const onFactors = () => new URLSearchParams(location.search).get('view') === 'factors' && !!$('#fa');
const faIdx = k => FA.factors.findIndex(f => f.key === k);
const faMean = a => a.length ? a.reduce((x, y) => x + y, 0) / a.length : null;
const faCol = v => v == null ? '' : heat(v - 0.5, 0.5);

async function factorPage() {
  if (!$('#fa')) $('#main').innerHTML = '<div id="fa"><p class="sub">Loading…</p></div>';
  if (!FA || faUni !== UNI) { const u = UNI; const r = await fetch('/api/factors?uni=' + u); if (!r.ok) { $('#fa').innerHTML = '<p class="sub">Factors could not be built.</p>'; return; } FA = await r.json(); faUni = u; }
  if (onFactors()) drawFactors();
}

/* composite of the chosen factors: mean of the scores present (at least half of them), ranked again within the universe */
function faCombo(scoreOf, n) {
  const keys = FA.factors.map(f => f.key).filter(k => FO.on[k]), raw = [];
  for (let i = 0; i < n; i++) { const v = keys.map(k => scoreOf(i, faIdx(k))).filter(x => x != null); raw.push(keys.length && v.length * 2 >= keys.length ? faMean(v) : null); }
  const ord = raw.map((v, i) => [v, i]).filter(x => x[0] != null).sort((x, y) => x[0] - y[0]), out = new Array(n).fill(null);
  ord.forEach(([, i], r) => { out[i] = (r + 1) / ord.length; });
  return out;
}
const faFifth = s => Math.min(4, Math.ceil(s * 5) - 1);

function drawFactors() {
  const f = FA, c = C(), K = Object.fromEntries(f.keys.map((k, i) => [k, i])), nF = f.factors.length, s0 = K[f.factors[0].key];
  const cols = [c.a, c.c2, c.c3, c.c4, c.c5, c.c6, c.neg];
  const h = f.hist[FO.lag] || f.hist.d1, lagName = (FA_LAGS.find(l => l[0] === FO.lag) || FA_LAGS[0])[1];
  const sp = (v, d = 1) => `<td style="${heat(v, 0.1)}">${F.spct(v, d)}</td>`;
  const qmax = Math.max(0.005, ...f.factors.flatMap(x => (x.q[FO.lag] || []).map(v => Math.abs(v || 0))));
  const qbars = q => `<div class="qb">${(q || []).map(v => `<i class="${v >= 0 ? 'p' : 'n'}" style="height:${Math.max(1, Math.abs(v || 0) / qmax * 16).toFixed(0)}px" title="${F.spct(v, 1)}"></i>`).join('')}</div>`;
  const frow = (x, i) => `<tr><td class="l"><i class="dot" style="background:${cols[i]}"></i><b>${x.name}</b> <span class="mute">${esc(x.parts.join(' · '))}</span></td>${FA_LAGS.map(([k]) => sp(x.ls[k], 1)).join('')}<td>${qbars(x.q[FO.lag])}</td>${(x.q[FO.lag] || []).map(v => `<td class="${F.cls(v)}">${F.spct(v, 1)}</td>`).join('')}</tr>`;

  // two factors crossed: thirds of each, by the scores of the start of the period
  const ia = faIdx(FO.a), ib = faIdx(FO.b), third = s => Math.min(2, Math.ceil(s * 3) - 1), cell = [0, 1, 2].map(() => [0, 1, 2].map(() => []));
  h.rows.forEach(r => { const a = r[1 + ia], b = r[1 + ib]; if (a != null && b != null && r[0] != null) cell[third(a)][third(b)].push(r[0]); });
  const all = faMean(h.rows.map(r => r[0]).filter(v => v != null)), T3 = ['Low', 'Mid', 'High'];
  const xt = [2, 1, 0].map(a => `<tr><th class="l">${f.factors[ia].name} ${T3[a].toLowerCase()}</th>${[0, 1, 2].map(b => { const m = faMean(cell[a][b]), on = FO.cell && FO.cell[0] === a && FO.cell[1] === b;
    return `<td class="xc${on ? ' on' : ''}" data-c="${a},${b}" style="${m == null ? '' : heat(m - all, 0.08)}"><b>${m == null ? '–' : F.spct(m, 1)}</b><span>${cell[a][b].length}</span></td>`; }).join('')}</tr>`).join('');

  // the combined score: what its fifths earned over each horizon, and today's list
  const keysOn = f.factors.filter(x => FO.on[x.key]);
  const comboQ = FA_LAGS.map(([k]) => { const hh = f.hist[k]; if (!hh) return null; const sc = faCombo((i, j) => hh.rows[i][1 + j], hh.rows.length), g = [[], [], [], [], []];
    sc.forEach((s, i) => { if (s != null && hh.rows[i][0] != null) g[faFifth(s)].push(hh.rows[i][0]); }); return g.map(faMean); });
  const now = faCombo((i, j) => f.rows[i][s0 + j], f.rows.length);
  let list = f.rows.map((r, i) => [r, now[i]]).filter(x => x[1] != null);
  if (FO.cell) list = list.filter(([r]) => { const a = r[s0 + ia], b = r[s0 + ib]; return a != null && b != null && third(a) === FO.cell[0] && third(b) === FO.cell[1]; });
  list.sort((x, y) => FO.side === 'top' ? y[1] - x[1] : x[1] - y[1]);
  const shown = list.slice(0, 40);
  const sc = v => `<td style="${faCol(v)}">${v == null ? '–' : Math.round(v * 100)}</td>`;
  const lrow = ([r, s]) => `<tr class="rowlink" data-code="${r[0]}"><td class="l mono">${r[0]}</td><td class="l el" style="max-width:210px" title="${esc(r[2] || r[1])}">${esc(r[1])}</td><td class="l mute el" style="max-width:130px">${esc(r[3])}</td><td>${F.yen(r[K.mcap])}</td>
    <td class="${F.cls(r[K.chg])}">${F.spct(r[K.chg], 1)}</td><td class="${F.cls(r[K.r1m])}">${F.spct(r[K.r1m], 1)}</td><td>${F.x(r[K.per], 1)}</td><td>${F.x(r[K.pbr], 2)}</td><td>${F.pct(r[K.roe], 1)}</td><td class="${F.cls(r[K.rev3m])}">${F.spct(r[K.rev3m], 1)}</td><td class="${F.cls(r[K.tp_up])}">${F.spct(r[K.tp_up], 0)}</td>
    <td style="${faCol(s)}"><b>${Math.round(s * 100)}</b></td>${f.factors.map((_, j) => sc(r[s0 + j])).join('')}</tr>`;

  $('#fa').innerHTML = `
  <div class="head"><h1>Factors <small>as of <b>${f.asof}</b> · ${esc(f.source)} · ${f.n.toLocaleString()} companies</small></h1></div>
  <div class="card"><div class="frow tight"><label>Universe</label>${uniChips('fau')}<label>Period</label><div class="chips" id="fal">${FA_LAGS.map(([k, n]) => `<button data-k="${k}" class="${k === FO.lag ? 'on' : ''}">${n}</button>`).join('')}</div>
    <span class="mute" title="A score is the percentile rank within the universe, 100 = best. Returns are equal-weighted and belong to groups formed at the start of the period from what was known then; valuation uses the latest reported figures at that day's price.">scores rank within the universe · groups are formed at the start of the period</span></div></div>
  <div class="mkg" style="margin-top:8px">
    <div class="mcol" style="grid-column:span 2">
      <div class="card"><h3>What each factor earned <small>best fifth less worst fifth, equal-weighted · fifths over ${lagName}, worst → best</small></h3>
        <div class="scroll" style="max-height:none"><table><tr><th class="l">Factor</th>${FA_LAGS.map(([, n]) => `<th>${n}</th>`).join('')}<th>${lagName}</th><th>Q1</th><th>Q2</th><th>Q3</th><th>Q4</th><th>Q5</th></tr>${f.factors.map(frow).join('')}</table></div></div>
      <div class="card"><h3>Combine <small>click the factors to include · the combined score is the mean of their scores, ranked again</small></h3>
        <div class="frow tight"><div class="chips" id="fao">${f.factors.map(x => `<button data-k="${x.key}" class="${FO.on[x.key] ? 'on' : ''}" title="${esc(x.parts.join(' · '))}">${x.name}</button>`).join('')}</div></div>
        ${keysOn.length ? `<table><tr><th class="l">Fifth of the combined score</th>${FA_LAGS.map(([, n]) => `<th>${n}</th>`).join('')}</tr>
          ${[4, 3, 2, 1, 0].map(q => `<tr><td class="l">${['Q1 worst', 'Q2', 'Q3', 'Q4', 'Q5 best'][q]}</td>${comboQ.map(g => g ? sp(g[q], 1) : '<td>–</td>').join('')}</tr>`).join('')}
          <tr><td class="l"><b>Best less worst</b></td>${comboQ.map(g => g && g[4] != null && g[0] != null ? `<td class="${F.cls(g[4] - g[0])}"><b>${F.spct(g[4] - g[0], 1)}</b></td>` : '<td>–</td>').join('')}</tr></table>` : '<p class="sub">Choose at least one factor.</p>'}</div>
    </div>
    <div class="mcol">
      ${f.path ? `<div class="card"><h3>Best less worst, last three months <small>fifths formed ${f.path.dates[0]}</small></h3><div id="fapl" class="legend"></div><canvas id="fap"></canvas></div>` : ''}
      <div class="card"><h3>Two factors crossed <small>mean return over ${lagName}, companies · colour is against the universe (${F.spct(all, 1)})</small></h3>
        <div class="frow tight"><select id="faa">${f.factors.map(x => `<option value="${x.key}"${x.key === FO.a ? ' selected' : ''}>${x.name}</option>`).join('')}</select><span class="mute">×</span><select id="fab">${f.factors.map(x => `<option value="${x.key}"${x.key === FO.b ? ' selected' : ''}>${x.name}</option>`).join('')}</select>
          ${FO.cell ? '<button class="btn" id="fax">Clear the cell</button>' : '<span class="mute">click a cell to list its companies</span>'}</div>
        <table class="xt" id="fat"><tr><th></th>${T3.map(t => `<th>${f.factors[ib].name} ${t.toLowerCase()}</th>`).join('')}</tr>${xt}</table></div>
    </div>
  </div>
  <details class="card" style="margin-top:8px"><summary>Definitions</summary><table><tr><th class="l">Factor</th><th class="l">Part</th><th class="l"></th><th class="l">From the database</th></tr>${f.factors.map(x => (x.defs || []).map((p, i) => `<tr>${i ? '' : `<td class="l" rowspan="${x.defs.length}" style="vertical-align:top"><b>${x.name}</b> <span class="mute">${x.n}</span></td>`}<td class="l">${esc(p.text)}</td><td class="l">${p.sign > 0 ? '↑' : '↓'}</td><td class="l mute">${esc(p.source)}</td></tr>`).join('')).join('')}</table>
    <p class="sub" style="margin-top:4px">A factor is the mean of the percentile ranks of its parts within the universe, ranked again (100 = best). ↑ higher is better, ↓ lower is better. The figure beside a name is the number of companies scored. <a href="/?view=data" data-view="data">Data</a> shows what the database holds for each source.</p></details>
  <div class="card" style="margin-top:8px"><div class="frow tight"><h3>Companies</h3><div class="chips" id="fas"><button data-k="top" class="${FO.side === 'top' ? 'on' : ''}">Highest combined score</button><button data-k="bottom" class="${FO.side === 'bottom' ? 'on' : ''}">Lowest</button></div>
      <span class="mute">${keysOn.map(x => x.name).join(' + ') || 'no factor chosen'}${FO.cell ? ` · within ${f.factors[ia].name} ${T3[FO.cell[0]].toLowerCase()} × ${f.factors[ib].name} ${T3[FO.cell[1]].toLowerCase()}` : ''} · ${shown.length} of ${list.length} · scores 0–100</span></div>
    <div class="scroll" style="max-height:none"><table id="falist"><tr><th class="l">Code</th><th class="l">Name</th><th class="l">Sector</th><th>Mkt cap</th><th>1D</th><th>1M</th><th>P/E</th><th>P/B</th><th>ROE</th><th title="Consensus EPS, 13-week change">EPS rev 3M</th><th title="Mean target price over the close">Target</th><th>Combined</th>${f.factors.map(x => `<th title="${esc(x.parts.join(' · '))}">${x.name}</th>`).join('')}</tr>${shown.map(lrow).join('')}</table></div></div>`;

  if (f.path) {
    const last = f.path.dates.length - 1;
    $('#fapl').innerHTML = f.factors.map((x, i) => `<span><i style="background:${cols[i]}"></i>${x.name} <b class="${F.cls(f.path[x.key][last])}">${F.spct(f.path[x.key][last], 1)}</b></span>`).join('');
    Charts.ts($('#fap'), { x: f.path.dates, height: 200, fmtL: v => F.spct(v, 0), hlines: [{ v: 0 }], series: f.factors.map((x, i) => ({ name: x.name, data: f.path[x.key], color: cols[i], width: 1.4, fmt: v => F.spct(v, 1) })) });
  }
  const re = () => { faSave(); drawFactors(); };
  $('#fau').onclick = e => uniPick(e, () => { FA = null; factorPage(); });
  $('#fal').onclick = e => { const b = e.target.closest('button[data-k]'); if (b) { FO.lag = b.dataset.k; re(); } };
  $('#fao').onclick = e => { const b = e.target.closest('button[data-k]'); if (b) { FO.on[b.dataset.k] = FO.on[b.dataset.k] ? 0 : 1; re(); } };
  $('#fas').onclick = e => { const b = e.target.closest('button[data-k]'); if (b) { FO.side = b.dataset.k; re(); } };
  $('#faa').onchange = e => { FO.a = e.target.value; FO.cell = null; re(); };
  $('#fab').onchange = e => { FO.b = e.target.value; FO.cell = null; re(); };
  $('#fat').onclick = e => { const t = e.target.closest('td[data-c]'); if (t) { const [a, b] = t.dataset.c.split(',').map(Number); FO.cell = FO.cell && FO.cell[0] === a && FO.cell[1] === b ? null : [a, b]; re(); } };
  if ($('#fax')) $('#fax').onclick = () => { FO.cell = null; re(); };
  $('#falist').onclick = e => { const r = e.target.closest('tr[data-code]'); if (r) go(r.dataset.code, 'ov'); };
}
