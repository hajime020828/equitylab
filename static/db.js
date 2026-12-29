/* Data: what the database holds. /api/db lists every dataset with its columns, dates and how full each column is;
   a dataset opens to its rows per day and its latest rows, for one security or series if a key is typed. */
let DBV = null, dbOpen = localStorage.getItem('equitylab-db-open') || 'prices_daily', dbKey = '', dbSeq = 0;
const onData = () => new URLSearchParams(location.search).get('view') === 'data' && !!$('#dbv');
const dbMB = b => b == null ? '–' : b >= 1e6 ? (b / 1e6).toFixed(1) + ' MB' : Math.max(1, Math.round(b / 1e3)) + ' kB';
const dbN = v => v == null ? '–' : v.toLocaleString();

async function dataPage() {
  document.title = 'Data — EquityLab';
  if (!$('#dbv')) $('#main').innerHTML = '<div id="dbv"><p class="sub">Reading the database…</p></div>';
  if (!DBV) { try { DBV = await api('/api/db'); } catch (e) { $('#dbv').innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; } }
  if (onData()) drawData();
}

function drawData() {
  const o = DBV, last = o.datasets.map(d => d.last).filter(Boolean).sort().pop() || '';
  const px = o.datasets.find(d => d.name === 'prices_daily') || {}, pxLast = px.last || last;
  const stale = d => d && pxLast && d < pxLast;
  const fillBar = v => `<span class="fb" title="${v == null ? '' : (v * 100).toFixed(1) + '% of rows hold a value'}"><i style="width:${Math.round((v || 0) * 100)}%;${v != null && v < 0.5 ? 'background:var(--warn)' : ''}"></i></span>`;
  const drow = d => `<tr class="rowlink${d.name === dbOpen ? ' self' : ''}" data-ds="${d.name}"><td class="l"><b>${d.name}</b></td><td class="l mute el" style="max-width:330px" title="${esc(d.about)}">${esc(d.about)}</td>
    ${d.error ? `<td class="l neg" colspan="8">${esc(d.error)}</td>` : `<td>${dbN(d.rows)}</td><td title="${esc(d.key_col || '')}">${dbN(d.keys)}</td><td class="${d.keys && d.keys_last != null && d.keys_last < d.keys * 0.5 ? 'mute' : ''}" title="How many of them have a row on the last date">${dbN(d.keys_last)}</td>
    <td class="l">${d.first || '–'}</td><td class="l ${stale(d.last) ? 'warnc' : ''}">${d.last || '–'}</td><td>${dbN(d.days)}</td><td>${d.columns.length}</td><td>${dbMB(d.bytes)}</td><td class="l mute">${(d.ingested || '').replace('T', ' ')}</td>`}</tr>`;
  const sgroups = {}; for (const s of o.series || []) (sgroups[s.group || '–'] = sgroups[s.group || '–'] || []).push(s);
  const smax = (o.series || []).map(s => s.last).sort().pop();
  const small = (title, sub, head, rows) => `<div class="card"><h3>${title} <small>${sub}</small></h3><div class="scroll" style="max-height:260px"><table><tr>${head.map((h, i) => `<th class="${i === 0 || h[0] === '<' ? 'l' : ''}">${h.replace(/^</, '')}</th>`).join('')}</tr>${rows.join('') || '<tr><td class="l mute">None</td></tr>'}</table></div></div>`;
  $('#dbv').innerHTML = `
  <div class="head"><h1>Data <small>BloombergDB · ${esc(o.root || '')} · published <b>${esc((o.published || '–').replace('T', ' '))}</b> · ${esc(o.run || '')}</small></h1></div>
  <div class="kpis">
    ${kpiBox('Prices to', px.last || '–', `${dbN(px.keys_last)} of ${dbN(px.keys)} listings on that day`)}
    ${kpiBox('Price history', dbN(px.days) + ' days', `from ${px.first || '–'}`)}
    ${kpiBox('Series', dbN((o.series || []).length), `${(o.series || []).filter(s => s.last < smax).length} behind the latest (${smax || '–'})`, (o.series || []).some(s => s.last < smax) ? 'warnc' : '')}
    ${(() => { const e = o.datasets.find(d => d.name === 'estimates') || {}, f = o.datasets.find(d => d.name === 'fundamentals') || {}; return kpiBox('Estimates / results', `${dbN(e.keys)} / ${dbN(f.keys)}`, `companies, of ${dbN(px.keys)} listings`, e.keys && px.keys && e.keys < px.keys * 0.6 ? 'warnc' : ''); })()}
    ${kpiBox('Size on disk', dbMB(o.datasets.reduce((a, d) => a + (d.bytes || 0), 0)), `${o.datasets.reduce((a, d) => a + (d.files || 0), 0)} files`)}
    ${kpiBox('Factor scores kept', (n => n + (n === 1 ? ' day' : ' days'))((o.factor_days || []).reduce((a, r) => Math.max(a, r.days), 0)), (o.factor_days || []).map(r => `${r.uni} ${r.days}`).join(' · ') || 'none yet')}
  </div>
  <div class="card"><h3>Datasets <small>click one to see its columns, rows per day and latest rows · a date in orange is behind the prices</small></h3>
    <div class="scroll" style="max-height:none"><table id="dbt"><tr><th class="l">Dataset</th><th class="l">Holds</th><th>Rows</th><th>Securities</th><th>On last date</th><th class="l">First</th><th class="l">Last</th><th>Dates</th><th>Columns</th><th>Size</th><th class="l">Last ingest</th></tr>${o.datasets.map(drow).join('')}</table></div></div>
  <div class="card" id="dbd" style="margin-top:8px"></div>
  <div class="mkg" style="margin-top:8px">
    <div class="mcol">
      <div class="card"><h3>Series <small>${(o.series || []).length} held · one value a day${(o.series_missing || []).length ? ` · listed but empty: ${esc(o.series_missing.join(', '))}` : ''}</small></h3><div class="scroll" style="max-height:520px"><table id="dbs"><tr><th class="l">Series</th><th>Days</th><th class="l">First</th><th class="l">Last</th></tr>
        ${Object.entries(sgroups).map(([g, rows]) => `<tr class="grp"><td class="l mute" colspan="4">${esc(g.toUpperCase())}</td></tr>` + rows.map(s => `<tr class="rowlink" data-series="${esc(s.id)}"><td class="l">${esc(s.id)}</td><td>${dbN(s.n)}</td><td class="l">${s.first}</td><td class="l ${s.last < smax ? 'warnc' : ''}">${s.last}</td></tr>`).join('')).join('')}</table></div></div>
    </div>
    <div class="mcol">
      ${small('Reference fields', 'latest value of each company (ref_facts)', ['Field', 'Companies', '<Kind', '<As of'], (o.ref_fields || []).map(r => `<tr><td class="l">${esc(r.field)}</td><td>${dbN(r.n)}</td><td class="l mute">${r.kind}</td><td class="l">${r.last || '–'}</td></tr>`))}
      ${small('Facts through time', 'facts_long, by field', ['Field', 'Rows', 'Companies', '<First', '<Last'], (o.facts || []).map(r => `<tr><td class="l">${esc(r.field)}</td><td>${dbN(r.rows)}</td><td>${dbN(r.n)}</td><td class="l">${r.first}</td><td class="l">${r.last}</td></tr>`))}
      ${small('Estimates', 'by forecast period', ['Period', 'Rows', 'Companies', '<First', '<Last'], (o.estimates || []).map(r => `<tr><td class="l">${esc(r.fperiod)}</td><td>${dbN(r.rows)}</td><td>${dbN(r.n)}</td><td class="l">${r.first}</td><td class="l">${r.last}</td></tr>`))}
      ${small('Events', 'by type', ['Type', 'Rows', 'Companies', '<First', '<Last'], (o.events || []).map(r => `<tr><td class="l">${esc(r.type)}</td><td>${dbN(r.rows)}</td><td>${dbN(r.n)}</td><td class="l">${r.first}</td><td class="l">${r.last}</td></tr>`))}
    </div>
    <div class="mcol">
      ${small('Securities', 'by market segment', ['Segment', '<Active', 'Listings'], (o.securities || []).map(r => `<tr><td class="l">${esc(r.segment)}</td><td class="l">${r.active ? 'active' : 'inactive'}</td><td>${dbN(r.n)}</td></tr>`))}
      ${small('Index members', 'current', ['Index', 'Members'], (o.members || []).map(r => `<tr><td class="l">${esc(r.index)}</td><td>${dbN(r.n)}</td></tr>`))}
      ${small('Ingest runs', 'latest first', ['Run at', '<Phase', 'Tried', 'OK', 'Seconds'], (o.runs || []).map(r => `<tr title="${esc(r.target || '')} ${esc(r.errors || '')}"><td class="l">${esc((r.run_at || '').replace('T', ' '))}</td><td class="l">${esc(r.phase || '')}</td><td>${dbN(r.attempted)}</td><td class="${r.attempted && r.ok < r.attempted ? 'warnc' : ''}">${dbN(r.ok)}</td><td>${r.elapsed_s == null ? '–' : r.elapsed_s.toFixed(0)}</td></tr>`))}
      ${small('Other tables', 'meta.sqlite', ['Table', 'Rows', '<Columns'], (o.tables || []).map(r => `<tr><td class="l">${esc(r.name)}</td><td>${dbN(r.rows)}</td><td class="l mute el" style="max-width:240px" title="${esc(r.columns.join(', '))}">${esc(r.columns.join(', '))}</td></tr>`))}
    </div>
  </div>
  <div class="card" style="margin-top:8px"><h3>Factor definitions <small>a factor is the mean of the percentile ranks of its parts within the universe, ranked again · ↑ higher is better, ↓ lower is better</small></h3>
    <table><tr><th class="l">Factor</th><th class="l">Part</th><th class="l"></th><th class="l">From the database</th></tr>${(o.factors || []).map(f => f.parts.map((p, i) => `<tr>${i ? '' : `<td class="l" rowspan="${f.parts.length}" style="vertical-align:top"><b>${esc(f.name)}</b></td>`}<td class="l">${esc(p.text)}</td><td class="l">${p.sign > 0 ? '↑' : '↓'}</td><td class="l mute">${esc(p.source)}</td></tr>`).join('')).join('')}</table>
    <p class="sub" style="margin-top:6px">Scores kept by day (data\\factors.db): ${(o.factor_days || []).map(r => `${esc(r.uni)} ${r.days} day${r.days === 1 ? '' : 's'}, ${r.first} to ${r.last}`).join(' · ') || 'none yet'}. A day is written when the Factors page is built for it; past days cannot be rebuilt exactly, since results and estimates are held as they stand now.</p></div>
  <div class="card" style="margin-top:8px"><h3>EquityLab's own files <small>kept beside the database</small></h3><table><tr><th class="l">What</th><th class="l">Path</th><th>Size</th><th class="l">Changed</th><th class="l"></th></tr>
    ${(o.app || []).map(r => `<tr><td class="l">${esc(r.name)}</td><td class="l mono mute">${esc(r.path)}</td><td>${r.exists ? dbMB(r.bytes) : '<span class="mute">absent</span>'}</td><td class="l">${r.modified || '–'}</td><td class="l mute">${esc(r.what)}</td></tr>`).join('')}</table></div>`;
  $('#dbt').onclick = e => { const r = e.target.closest('tr[data-ds]'); if (!r) return; dbOpen = r.dataset.ds; dbKey = ''; localStorage.setItem('equitylab-db-open', dbOpen); document.querySelectorAll('#dbt tr').forEach(t => t.classList.toggle('self', t === r)); dbDetail(); };
  $('#dbs').onclick = e => { const r = e.target.closest('tr[data-series]'); if (!r) return; dbOpen = 'series_daily'; dbKey = r.dataset.series; document.querySelectorAll('#dbt tr').forEach(t => t.classList.toggle('self', t.dataset.ds === dbOpen)); dbDetail(); $('#dbd').scrollIntoView({ block: 'nearest' }); };
  dbDetail();
}

async function dbDetail() {
  const d = DBV.datasets.find(x => x.name === dbOpen) || DBV.datasets[0], me = ++dbSeq, box = $('#dbd'); if (!d || !box) return;
  const fill = v => `<span class="fb"><i style="width:${Math.round((v || 0) * 100)}%;${v != null && v < 0.5 ? 'background:var(--warn)' : ''}"></i></span>`;
  box.innerHTML = `<div class="frow tight"><h3>${d.name}</h3><span class="mute">${esc(d.about)}</span><span class="sp"></span>
      ${d.key_col ? `<label>${d.key_col === 'ticker' ? 'Code' : 'Series'}</label><input id="dbk" value="${esc(dbKey)}" placeholder="${d.key_col === 'ticker' ? '7203' : 'NKY Index'}" spellcheck="false" autocomplete="off" style="width:150px">` : ''}</div>
    <div class="dbg"><div><h3 class="mini">Columns <span class="mute">share of rows that hold a value</span></h3><table>${d.columns.map(c => `<tr><td class="l">${esc(c.name)}</td><td class="l mute">${esc(c.type.toLowerCase())}</td><td>${fill(c.filled)}</td><td>${c.filled == null ? '–' : (c.filled * 100).toFixed(c.filled > 0.995 && c.filled < 1 ? 2 : 0) + '%'}</td></tr>`).join('')}</table></div>
      <div><h3 class="mini">Rows per date <span class="mute" id="dbdn"></span></h3><canvas id="dbc"></canvas><h3 class="mini" style="margin-top:6px">Latest rows <span class="mute" id="dbsn"></span></h3><div class="scroll" style="max-height:330px" id="dbr"><p class="sub">Loading…</p></div></div></div>`;
  if ($('#dbk')) { const k = $('#dbk'); k.onchange = () => { dbKey = k.value.trim(); dbDetail(); }; k.onkeydown = e => { if (e.key === 'Enter') k.blur(); }; }
  const [dates, smp] = await Promise.all([d.date_col ? api(`/api/db/dates?dataset=${d.name}&n=250`).catch(() => null) : null, api(`/api/db/sample?dataset=${d.name}&key=${encodeURIComponent(dbKey)}&n=60`).catch(e => ({ error: e.message }))]);
  if (me !== dbSeq || !onData()) return;
  if (dates && dates.dates.length) { const c = C(), med = dates.rows.slice().sort((a, b) => a - b)[dates.rows.length >> 1], thin = dates.rows.filter(v => v < med * 0.5).length;
    $('#dbdn').textContent = `last ${dates.dates.length} dates · median ${med.toLocaleString()}${thin ? ` · ${thin} date${thin === 1 ? '' : 's'} with under half of that` : ''}`;
    Charts.ts($('#dbc'), { x: dates.dates, height: 110, fmtL: v => F.n(v), zeroL: true, series: [{ name: 'Rows', data: dates.rows, color: c.b, type: 'bar', fmt: v => v.toLocaleString() }] }); }
  else $('#dbc').hidden = true;
  if (smp.error) { $('#dbr').innerHTML = `<p class="sub">${esc(smp.error)}</p>`; return; }
  $('#dbsn').textContent = `${smp.rows.length} rows${smp.key ? ' of ' + smp.key : ''}, newest first`;
  const cell = v => v == null ? '<td class="mute">–</td>' : typeof v === 'number' ? `<td>${Math.abs(v) >= 1e6 ? v.toLocaleString(undefined, { maximumFractionDigits: 0 }) : +v.toFixed(4)}</td>` : `<td class="l">${esc(String(v))}</td>`;
  $('#dbr').innerHTML = smp.rows.length ? `<table><tr>${smp.columns.map(c => `<th class="l">${esc(c)}</th>`).join('')}</tr>${smp.rows.map(r => `<tr>${r.map(cell).join('')}</tr>`).join('')}</table>` : `<p class="sub">No rows${smp.key ? ' for ' + esc(smp.key) : ''}.</p>`;
}
