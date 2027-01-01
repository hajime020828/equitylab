/* Calendar: the dates a desk watches (central banks, data, SQ, index changes, rights, earnings, closures), a month at a time.
   Loaded before app.js; uses its helpers ($, F, api, esc, nav) and home.js (UNI, uniChips, uniPick, kpiBox). */
'use strict';
let CAL = null, calYM = '', calSel = '', calUni = '';
const calSet = k => new Set(JSON.parse(localStorage.getItem(k) || '[]'));
const calOff = calSet('equitylab-cal-off'), calRegOff = calSet('equitylab-cal-regoff');
let calImp = +(localStorage.getItem('equitylab-cal-imp') || 1);
const CAL_CATS = [['policy', 'Central banks'], ['econ', 'Data'], ['deriv', 'Derivatives'], ['index', 'Index'], ['corp', 'Rights'], ['earn', 'Earnings'], ['holiday', 'Closures'], ['other', 'Other']];
const CAL_REGS = [['JP', 'Japan'], ['US', 'US'], ['EU', 'Europe'], ['AS', 'Asia']];
const CAL_DOW = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'], CAL_MON = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
const cD = s => new Date(s + 'T00:00:00Z'), cI = d => d.toISOString().slice(0, 10), cAdd = (s, n) => { const d = cD(s); d.setUTCDate(d.getUTCDate() + n); return cI(d); };
const cOpen = s => { const w = cD(s).getUTCDay(); return w > 0 && w < 6 && !CAL.closed[s]; };
const cShort = s => { const d = cD(s); return `${CAL_MON[d.getUTCMonth()].slice(0, 3)} ${d.getUTCDate()} ${CAL_DOW[d.getUTCDay()]}`; };
/* sessions from today to the day: 0 = today, 3 = the third session after today */
function cSess(s) { const t = CAL.today; if (s < t) return null; let n = 0; for (let d = cAdd(t, 1); d <= s; d = cAdd(d, 1)) if (cOpen(d)) n++; return n; }
const cIn = s => { if (s === CAL.today) return 'today'; const n = cSess(s); return n == null ? '' : cOpen(s) ? `in ${n} session${n === 1 ? '' : 's'}` : `in ${Math.round((cD(s) - cD(CAL.today)) / 864e5)} days`; };
const cShow = e => !calOff.has(e.cat) && !calRegOff.has(e.region) && e.imp >= calImp;
const cTime = e => e.jst ? e.jst.replace(' +1d', '⁺¹') : '';
const cEarn = d => !CAL.earnings || calOff.has('earn') || calRegOff.has('JP') ? null : CAL.earnings[d];

async function calPage(keep) {
  document.title = 'Calendar — EquityLab';
  const me = nav;
  if (!CAL || calUni !== UNI) {
    if (!keep || !$('#cal')) $('#main').innerHTML = '<div class="empty">Reading the calendar…</div>';
    try { const r = await api(`/api/calendar?uni=${UNI}`); if (me !== nav) return; CAL = r; calUni = UNI; }
    catch (e) { if (me === nav) $('#main').innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  }
  if (!calYM || calYM < CAL.start.slice(0, 7) || calYM > CAL.end.slice(0, 7)) calYM = CAL.today.slice(0, 7);
  if (!calSel) calSel = CAL.today;
  drawCal();
}

function calText() {                                         // the month shown, with the filters applied, as text to paste
  const [y, m] = calYM.split('-').map(Number), out = [`${CAL_MON[m - 1]} ${y} — market calendar (times are Tokyo time; ⁺¹ = the next day in Tokyo)`];
  for (let d = calYM + '-01'; d.slice(0, 7) === calYM; d = cAdd(d, 1)) {
    const ev = CAL.events.filter(e => e.date === d && cShow(e)), er = cEarn(d), shut = CAL.closed[d];
    if (!ev.length && !er && !shut) continue;
    out.push(`${d.slice(5).replace('-', '/')} ${CAL_DOW[cD(d).getUTCDay()]}${shut ? `  TSE closed (${shut})` : ''}`);
    for (const e of ev) out.push(`  ${(cTime(e) || '').padEnd(6)} ${e.title}`);
    if (er) out.push(`         Earnings ${er.n}${er.est ? ' (≈ ' + er.est + ' estimated)' : ''}: ${er.names.slice(0, 6).map(n => n[1]).join(', ')}${er.n > 6 ? ' …' : ''}`);
  }
  return out.join('\n');
}

function drawCal() {
  const o = CAL, [y, m] = calYM.split('-').map(Number), first = calYM + '-01';
  const start = cAdd(first, -((cD(first).getUTCDay() + 6) % 7)), lastDay = cI(new Date(Date.UTC(y, m, 0))), end = cAdd(lastDay, (7 - cD(lastDay).getUTCDay()) % 7);
  const by = {}; for (const e of o.events) if (cShow(e)) (by[e.date] = by[e.date] || []).push(e);
  const ymPrev = cI(new Date(Date.UTC(y, m - 2, 1))).slice(0, 7), ymNext = cI(new Date(Date.UTC(y, m, 1))).slice(0, 7);
  const line = e => `<div class="ce i${e.imp}" title="${esc(e.title)}${e.jst ? ' · ' + esc(e.jst) + ' Tokyo' : ''}"><i class="cv-${e.cat}"></i>${cTime(e) ? `<em>${cTime(e)}</em>` : ''}<span>${esc(e.title)}</span></div>`;
  let cells = '';
  for (let d = start; d <= end; d = cAdd(d, 1)) {
    const dt = cD(d), w = dt.getUTCDay(), ev = by[d] || [], er = cEarn(d), shut = o.closed[d], MAX = 6;
    const cls = ['cday', d.slice(0, 7) !== calYM ? 'out' : '', w === 0 || w === 6 || shut ? 'shut' : '', d === o.today ? 'today' : '', d === calSel ? 'sel' : ''].join(' ');
    cells += `<div class="${cls}" data-d="${d}"><div class="cn"><b>${dt.getUTCDate() === 1 ? CAL_MON[dt.getUTCMonth()].slice(0, 3) + ' ' : ''}${dt.getUTCDate()}</b>${shut ? `<span title="TSE closed: ${esc(shut)}">${esc(shut)}</span>` : ''}</div>
      ${ev.slice(0, MAX).map(line).join('')}${ev.length > MAX ? `<div class="ce more">+${ev.length - MAX} more</div>` : ''}
      ${er ? `<div class="ce earn" title="Earnings announcements"><i class="cv-earn"></i><em>${er.n}${er.est ? '≈' : ''}</em><span>${esc(er.names.slice(0, 3).map(n => n[1].replace(/ (CORP|CO LTD|INC|HOLDINGS|GROUP|LTD)\b.*$/i, '')).join(', '))}</span></div>` : ''}</div>`;
  }
  const nextOf = f => o.events.find(e => e.date >= o.today && f(e));
  const kp = (label, e) => e ? kpiBox(label, cShort(e.date), `${cIn(e.date)}${e.jst ? ' · ' + cTime(e) : ''}`) : kpiBox(label, '–', 'not entered');
  let hol = ''; for (let d = cAdd(o.today, 1); d <= o.end; d = cAdd(d, 1)) if (o.closed[d]) { hol = d; break; }
  const soon = o.events.filter(e => e.date >= o.today && e.imp >= 3 && cShow(e)).slice(0, 16);
  const lim = cAdd(o.today, 60), thin = o.coverage.filter(c => c.last < lim);
  $('#main').innerHTML = `
  <div id="cal">
  <div class="head"><h1>Calendar <small>today ${cShort(o.today)} ${o.today.slice(0, 4)}${cOpen(o.today) ? '' : ' · TSE closed'} · times are Tokyo time</small></h1></div>
  <div class="kpis">
    ${kp('BOJ', nextOf(e => e.series === 'BOJ'))}${kp('FOMC', nextOf(e => e.series === 'FOMC'))}${kp('US jobs', nextOf(e => e.series === 'US jobs'))}${kp('US CPI', nextOf(e => e.series === 'US CPI'))}
    ${kp('SQ', nextOf(e => e.cat === 'deriv' && e.region === 'JP'))}${kp('Major SQ', nextOf(e => e.title === 'Major SQ'))}${kp('Index trade', nextOf(e => e.cat === 'index' && e.imp >= 3))}
    ${hol ? kpiBox('TSE closed', cShort(hol), `${esc(o.closed[hol])}`) : ''}
  </div>
  <div class="card gctl"><div class="frow" style="margin:0">
      <button class="btn" id="cp" ${ymPrev < o.start.slice(0, 7) ? 'disabled' : ''} title="Previous month">‹</button><b class="cym">${CAL_MON[m - 1]} ${y}</b>
      <button class="btn" id="cn" ${ymNext > o.end.slice(0, 7) ? 'disabled' : ''} title="Next month">›</button><button class="btn" id="ct">Today</button>
      <label class="gap">Show</label><div class="chips" id="cc">${CAL_CATS.map(([k, n]) => `<button data-k="${k}" class="${calOff.has(k) ? '' : 'on'}"><i class="cv-${k}"></i>${n}</button>`).join('')}</div>
      <label class="gap">Region</label><div class="chips" id="cr">${CAL_REGS.map(([k, n]) => `<button data-k="${k}" class="${calRegOff.has(k) ? '' : 'on'}">${n}</button>`).join('')}</div>
      <label class="gap">Weight</label><div class="chips" id="ci">${[[1, 'All'], [2, 'Watched'], [3, 'Key']].map(([v, n]) => `<button data-v="${v}" class="${v === calImp ? 'on' : ''}">${n}</button>`).join('')}</div>
      <span class="sp"></span><button class="btn" id="cy" title="The month shown, with these filters, as text">Copy month</button><span id="cm" class="mute" style="font-size:11.5px"></span></div>
    <div class="frow" style="margin:4px 0 0"><label>Earnings of</label>${uniChips('cu')}</div></div>
  <div class="calg">
    <div class="card cgrid"><div class="cdow">${['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map(d => `<div>${d}</div>`).join('')}</div><div class="cbody">${cells}</div></div>
    <div class="mcol">
      <div class="card" id="cday"></div>
      <div class="card"><h3>Coming up <small>key dates, with the filters above</small></h3><table>${soon.map(e => `<tr class="rowlink" data-cd="${e.date}"><td class="l mono">${cShort(e.date)}</td><td class="l mute">${cIn(e.date)}</td><td class="l el"><i class="dot cv-${e.cat}"></i>${esc(e.title)}</td></tr>`).join('') || '<tr><td class="l mute">None</td></tr>'}</table></div>
      <div class="card"><h3>Where the dates come from</h3>
        <p class="sub"><b>Rule</b>: computed from a standing rule (SQ, rights, TOPIX, Nikkei 225 and FTSE effective days, TSE holidays); an announcement can override it. <b>Published</b>: each institution's own page, re-read every week (MSCI and Tankan are entered by hand). <b>Data</b>: BloombergDB and the holiday watch.${o.basis.own ? ' <b>Own</b>: data\\calendar.csv.' : ' Your own dates go in data\\calendar.csv, in the same columns.'}</p>
        ${thin.length ? `<p class="sub warnc">Entered dates end soon: ${thin.map(c => `${esc(c.series)} to ${c.last}`).join(', ')}. Later dates were not published when the file was written.</p>` : ''}
        <table><tr><th class="l">Published series</th><th class="l">Entered to</th></tr>${o.coverage.map(c => `<tr><td class="l">${esc(c.series)}</td><td class="l ${c.last < lim ? 'warnc' : ''}">${c.last}</td></tr>`).join('')}</table>
        <p class="sub" style="margin-top:6px">Published: ${esc(o.basis.published || '')}<br>Earnings: ${esc(o.basis.earnings || '')}<br>Closures abroad: ${esc(o.basis.holidays || 'not held')}</p></div>
    </div>
  </div></div>`;
  drawCalDay();
  const save = () => { localStorage.setItem('equitylab-cal-off', JSON.stringify([...calOff])); localStorage.setItem('equitylab-cal-regoff', JSON.stringify([...calRegOff])); localStorage.setItem('equitylab-cal-imp', calImp); };
  const toggle = (id, set) => $(id).addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; set.has(b.dataset.k) ? set.delete(b.dataset.k) : set.add(b.dataset.k); save(); drawCal(); });
  toggle('#cc', calOff); toggle('#cr', calRegOff);
  $('#ci').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; calImp = +b.dataset.v; save(); drawCal(); });
  $('#cp').addEventListener('click', () => { calYM = ymPrev; drawCal(); });
  $('#cn').addEventListener('click', () => { calYM = ymNext; drawCal(); });
  $('#ct').addEventListener('click', () => { calYM = o.today.slice(0, 7); calSel = o.today; drawCal(); });
  $('#cu').addEventListener('click', e => uniPick(e, () => calPage(true)));
  const pick = d => { calSel = d; if (d.slice(0, 7) !== calYM && d >= o.start && d <= o.end) { calYM = d.slice(0, 7); return drawCal(); } document.querySelectorAll('.cday').forEach(c => c.classList.toggle('sel', c.dataset.d === d)); drawCalDay(); };
  $('.cbody').addEventListener('click', e => { const c = e.target.closest('.cday'); if (c) pick(c.dataset.d); });
  $('#cal').addEventListener('click', e => { const r = e.target.closest('[data-cd]'); if (r) pick(r.dataset.cd); });
  $('#cy').addEventListener('click', async () => {
    const t = calText(); let ok = false;
    try { await navigator.clipboard.writeText(t); ok = true; } catch (e) { const ta = document.createElement('textarea'); ta.value = t; document.body.append(ta); ta.select(); try { ok = document.execCommand('copy'); } catch (x) { /* no clipboard */ } ta.remove(); }
    $('#cm').textContent = ok ? `Copied (${t.split('\n').length} lines)` : 'Could not copy'; setTimeout(() => { if ($('#cm')) $('#cm').textContent = ''; }, 5000);
  });
}

function drawCalDay() {
  const o = CAL, d = calSel, dt = cD(d), ev = o.events.filter(e => e.date === d && cShow(e)), er = cEarn(d), shut = o.closed[d] || (dt.getUTCDay() % 6 === 0 ? 'Weekend' : '');
  const SRC = { rule: 'Rule', file: 'Published', data: 'Data', own: 'Own' };
  const row = e => `<tr><td class="l mono ctm">${cTime(e) || ''}${e.time && e.tz !== 'JST' ? `<br><span class="mute">${e.time} ${e.tz}</span>` : ''}</td>
    <td class="wrap"><i class="dot cv-${e.cat}"></i><b>${esc(e.title)}</b> <span class="pill${e.imp >= 3 ? ' a' : ''}">${e.imp >= 3 ? 'Key' : e.imp === 2 ? 'Watched' : 'Minor'}</span>
      <div class="mute cnote">${esc(e.note)} <span class="csrc">${e.url ? `<a href="${esc(e.url)}" target="_blank" rel="noopener">${SRC[e.src]} ›</a>` : SRC[e.src]}</span></div></td></tr>`;
  const nm = n => `<a data-go="${n[0]}" data-tab="ov" title="${n[2] === 'est' ? "≈ estimated from last year's date" : n[2] === 'exp' ? 'the date Bloomberg expects' : 'announced'}">${n[0]} ${esc(n[1])}${n[2] === 'est' ? ' ≈' : ''}</a>`;
  $('#cday').innerHTML = `<h3>${CAL_DOW[dt.getUTCDay()]} ${dt.getUTCDate()} ${CAL_MON[dt.getUTCMonth()]} ${dt.getUTCFullYear()} <small>${cIn(d)}${shut ? ` · TSE closed (${esc(shut)})` : ''}</small></h3>
    <table class="cdt">${ev.map(row).join('') || '<tr><td class="l mute">Nothing entered for this day with the filters above.</td></tr>'}</table>
    ${er ? `<h3 class="mini">Earnings (${er.n}${er.est ? `, ${er.est} ≈ estimated` : ''}) <span class="mute">largest first${er.n > er.names.length ? `, first ${er.names.length}` : ''}</span></h3><p class="names">${er.names.map(nm).join(', ')}</p>` : ''}`;
}
