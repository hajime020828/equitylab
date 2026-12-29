/* BasketLab — Ideas tab (server: /api/ideas, ideas.py). Candidate baskets with the reason each is on the list and what its record says.
   Loaded before app.js; everything here runs later, from renderTab, and uses app.js's helpers ($, card, spark, setRows …). */
'use strict';
let IDEAS = null, idBusy = false;
const IDV = { kind: 'All', sort: 'rec' };
const ID_VERDICT = {
  held: ['Record supports it', 'The rule, run on past dates with the data known then, beat TOPIX consistently (t-statistic of 2 or more)'],
  open: ['Record inconclusive', 'The record is too short or too mixed to say the rule works or fails (t-statistic between -2 and 2)'],
  failed: ['Record does not support it', 'On past dates the rule lagged TOPIX consistently, or the sensitivity did not carry over to the newer half of the window'],
  '': ['No record', 'Nothing to test on past dates — see the card'],
};
const ID_RANK = { held: 0, open: 1, '': 2, failed: 3 };
const rowsSig = () => S.rows.filter((r) => r.c).map((r) => r.c + ':' + r.v).join(',');

// What the record says, in one sentence. The same text goes into the pitch page of the report.
function ideaRecord(d) {
  const t = d.tr, st = IDEAS ? IDEAS.step : 21;
  if (!t) return d.tr_note || '';
  if (t.kind === 'rule') return `Run on ${t.n} past dates (${t.first} to ${t.last}) with the data known on each: ${fs(t.avg, 2)}pt against TOPIX over the following ${st} days on average, ahead on ${f(t.hit, 0)}% of them (t ${f(t.t, 1)}). The whole universe, equal-weighted, did ${fs(t.ew, 2)}pt.`;
  if (t.kind === 'event') return `${t.n} past reactions like these (${t.first} to ${t.last}): ${fs(t.avg, 2)}pt against TOPIX over the following ${st} days on average, positive ${f(t.hit, 0)}% of the time (t ${f(t.t, 1)}; reactions cluster in results weeks, so this overstates it). All reporters: ${fs(t.ew, 2)}pt.`;
  return `Names picked on ${t.first} – ${t.mid} gained ${fs(t.ins, 1)}% against TOPIX per ${t.shock}. Measured on ${t.mid} – ${t.last}, the same names gained ${fs(t.oos, 1)}% (t ${f(t.t, 1)}).`;
}
const ideaName = (d) => `${d.title.replace(/[^\w\- .()&+]/g, ' ').replace(/\s+/g, ' ').trim()} ${IDEAS.asof}`.slice(0, 60);
const ideaPitch = (d) => ({ id: d.id, kind: d.kind, title: d.title, thesis: d.thesis, rule: d.rule, ev: d.ev, record: ideaRecord(d), verdict: d.verdict, verdict_txt: ID_VERDICT[d.verdict || ''][0],
  tr: d.tr, x1m: d.x1m, x3m: d.x3m, asof: IDEAS.asof, universe: `${IDEAS.uni_name}, ${IDEAS.universe_n} names trading ¥${f(IDEAS.adv_min, 0)}mn a day or more`, step: IDEAS.step });
function ideaBars(a) {
  if (!a || a.length < 2) return '';
  const w = 4, h = 22, mx = Math.max(0.5, ...a.map((v) => Math.abs(v || 0))), mid = h / 2;
  return `<svg class="idb" width="${a.length * w}" height="${h}" viewBox="0 0 ${a.length * w} ${h}"><line x1="0" x2="${a.length * w}" y1="${mid}" y2="${mid}"/>${a.map((v, i) => {
    const y = Math.abs(v || 0) / mx * (mid - 1); return `<rect class="${v >= 0 ? 'p' : 'm'}" x="${i * w + 0.5}" width="${w - 1}" y="${(v >= 0 ? mid - y : mid).toFixed(1)}" height="${Math.max(0.6, y).toFixed(1)}"><title>${fs(v, 1)}pt</title></rect>`;
  }).join('')}</svg>`;
}
function ideaCard(d) {
  const v = ID_VERDICT[d.verdict || ''], cap = d.cap == null ? '' : ` · up to ${yen(d.cap)} a day at 10% of ADV`;
  return `<div class="card c4 idc ${d.verdict || 'none'}"><h3>${esc(d.title)}<span class="tag vd ${d.verdict || 'none'}" title="${esc(v[1])}">${v[0]}</span></h3><div class="body">
    <p class="th">${esc(d.thesis)}</p>
    <div class="ev">${d.ev.map((e) => `<span><i>${esc(e[0])}</i>${esc(e[1])}</span>`).join('')}</div>
    <div class="rec">${d.tr && d.tr.s && d.tr.s.length ? ideaBars(d.tr.s) : ''}<div><b>Record</b> ${esc(ideaRecord(d))}</div></div>
    <div class="now" title="The line is the cumulative return of today's names against TOPIX over the last 250 days. They were picked knowing how that year went, so this is a description, not a test">${spark(d.spark)}<span>Today's names, looking back: 1M <b class="${cls(d.x1m)}">${fs(d.x1m, 1)}</b> · 3M <b class="${cls(d.x3m)}">${fs(d.x3m, 1)}</b>pt vs TOPIX <em>not a test</em></span></div>
    <div class="meta">${d.n} names · β ${f(d.beta, 2)}${cap} · ${d.sectors.map((s) => `${esc(s[0])} ${f(s[1], 0)}%`).join(', ')}</div>
    <div class="nm">${d.top.map((x) => `<span data-code="${esc(x[0])}">${esc(x[1])}</span>`).join('')}${d.n > d.top.length ? `<span class="more">+${d.n - d.top.length}</span>` : ''}</div>
    <details><summary>How the names are picked</summary>${esc(d.rule)}</details>
    <div class="act"><button class="btn pri" data-iopen="${esc(d.id)}" title="Load these names into the editor and analyse them">Open</button><button class="btn" data-irep="${esc(d.id)}" title="Open the report with a pitch page in front: the case, how the names are picked and what the record says">Pitch report</button></div>
  </div></div>`;
}
async function vIdea(el) {
  const uni = S.iuni || 't500', n = S.inum || 30, key = `${uni}|${n}|${U ? U.version : ''}`;
  if (!IDEAS || IDEAS._k !== key) {
    if (idBusy) return; idBusy = true;
    el.innerHTML = '<div class="empty">Building ideas … a few seconds the first time after new data</div>';
    const r = await getj(`api/ideas?uni=${uni}&n=${n}`); idBusy = false;
    if (r.error) { el.innerHTML = `<div class="empty">${esc(r.error)}</div>`; return; }
    IDEAS = r; IDEAS._k = key;
    if (S.tab !== 'idea') return;
  }
  const I = IDEAS, cnt = {}; I.ideas.forEach((d) => (cnt[d.kind] = (cnt[d.kind] || 0) + 1));
  const ord = (a, b) => (IDV.sort === 'rec' ? (ID_RANK[a.verdict || ''] - ID_RANK[b.verdict || '']) || Math.abs((b.tr && b.tr.t) || 0) - Math.abs((a.tr && a.tr.t) || 0) || (b.x3m || 0) - (a.x3m || 0)
    : IDV.sort === 'm1' ? (b.x1m || 0) - (a.x1m || 0) : (b.x3m || 0) - (a.x3m || 0));
  const seg = (id, items, cur) => `<div class="seg" id="${id}">${items.map(([v, t]) => `<button data-v="${v}" class="${String(v) === String(cur) ? 'on' : ''}">${t}</button>`).join('')}</div>`;
  const KD = { Theme: 'a fixed list of names per theme', Factor: 'the top names of the universe on a style', Event: 'names picked by something that happened', Macro: 'names that moved with a market driver beyond what TOPIX explains' };
  const notes = [`<b>Record</b> = the rule run on each of ${I.forms} past dates (every ${I.step} business days since ${I.first_form}) using only what was known that day, then the following ${I.step} days against TOPIX. With this much history most records stay inconclusive; a longer database makes them sharper.`,
    `<b>Looking back</b> = what today's names did. They were picked knowing the outcome, so it describes the basket and proves nothing.`,
    `Universe: today's ${I.universe_n} ${esc(I.uni_name)} members trading ¥${f(I.adv_min, 0)}mn a day or more. Names that left the index or were delisted are not in the record, which flatters it a little.`]
    .concat(I.skipped || [], I.themes_missing && I.themes_missing.length ? [`Codes in the themes file that are not in the database: ${esc(I.themes_missing.join(', '))}`] : [],
      [`Themes come from <b>${esc(I.themes_file)}</b> (columns: theme, code, note). Edit it to add your own; the list refreshes with the data.`]);
  let h = `<div class="card c12 idbar"><div class="body"><div class="row">${seg('idKind', [['All', `All <small>${I.ideas.length}</small>`]].concat(I.kinds.filter((k) => cnt[k]).map((k) => [k, `${k} <small>${cnt[k]}</small>`])), IDV.kind)}
    <span class="lbl">Universe</span>${seg('idUni', [['t500', 'TOPIX500'], ['topix', 'TOPIX']], uni)}<span class="lbl">Names</span>${seg('idNum', [[20, '20'], [30, '30'], [50, '50']], n)}
    <span class="lbl">Order</span>${seg('idSort', [['rec', 'Record'], ['m1', '1M'], ['m3', '3M']], IDV.sort)}<span class="sp"></span><span class="lbl">as of ${I.asof}</span></div>
    <details class="how"><summary>How to read this page</summary><ul>${notes.map((x) => `<li>${x}</li>`).join('')}</ul></details></div></div>`;
  const kinds = IDV.kind === 'All' ? I.kinds.filter((k) => cnt[k]) : [IDV.kind];
  kinds.forEach((k) => {
    const list = I.ideas.filter((d) => d.kind === k).sort(ord);
    h += `<div class="idh c12"><b>${k}</b><span>${KD[k] || ''}</span></div>` + list.map(ideaCard).join('');
  });
  el.innerHTML = h;
  const bind = (id, fn) => { const s = $('#' + id, el); if (s) s.onclick = (e) => { const b = e.target.closest('button'); if (b) { fn(b.dataset.v); vIdea(el); } }; };
  bind('idKind', (v) => { IDV.kind = v; $('#views').scrollTop = 0; });
  bind('idSort', (v) => { IDV.sort = v; });
  bind('idUni', (v) => { S.iuni = v; persist(); });
  bind('idNum', (v) => { S.inum = +v; persist(); });
  $$('[data-iopen]', el).forEach((b) => (b.onclick = () => openIdea(I.ideas.find((d) => d.id === b.dataset.iopen))));
  $$('[data-irep]', el).forEach((b) => (b.onclick = () => ideaReport(I.ideas.find((d) => d.id === b.dataset.irep))));
  $$('.nm [data-code]', el).forEach((s) => (s.onclick = () => openStock(s.dataset.code, $$('[data-code]', s.parentNode).map((x) => x.dataset.code))));
}
// Load an idea into the editor. It carries the data date as its weights date, so once newer data arrives the chart shows
// what the basket did after it was built next to the look-back.
function openIdea(d) {
  if (!d) return;
  if (isDirty()) { DRAFT = stash(); toast('Unsaved edits set aside as a draft at the top of the list', 2800); }
  LOADED.id = null; LOADED.sig = '';
  S.leg = 'net'; S.wat = 'date'; S.wdate = IDEAS.asof;
  setRows(d.pos.map((p) => ({ c: p[0], v: String(p[1]) })), 'weight', ideaName(d));
  S.pitch = { sig: rowsSig(), p: ideaPitch(d) }; persist();
  setTab('ov');
  toast(`Opened "${d.title}" — ${d.n} names, equal weight. Save keeps it in the library`, 3200);
}
function ideaReport(d) {
  if (!d) return;
  const req = { positions: d.pos.map((p) => [p[0], p[1]]), unit: 'weight', notional: (+S.notional || 1000) * 1e6, bench: 'TPX Index', period: 252, part: +S.part || 0.1, asof: IDEAS.asof };
  try { localStorage.setItem('bl.report', JSON.stringify({ name: ideaName(d), req, pitch: ideaPitch(d) })); } catch (e) { return toast('Could not open the report'); }
  window.open('report.html', '_blank');
}
// The pitch that belongs to the basket in the editor, while its names and weights are still the idea's
const currentPitch = () => (S.pitch && S.pitch.sig === rowsSig() ? S.pitch.p : null);
