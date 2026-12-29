/* Day: what happened on one market day, and the same facts as text for an AI to write a wrap from.
   Loaded before app.js; uses its helpers ($, F, api, esc, nav) and home.js (UNI, uniChips, uniPick, uniName, kpiBox). */
'use strict';
let DY = null, dyDate = '', dyLang = localStorage.getItem('stocklab-day-lang') || 'ja';
const onDay = () => new URLSearchParams(location.search).get('view') === 'day' && !!$('#dy');
const DY_PROMPT = {
  ja: d => `あなたは日本株のマーケットコメントを書くストラテジストです。下の「事実」だけを使って、${d} の東京株式市場のマーケットラップを日本語で書いてください。

ルール:
- 数字は「事実」にあるものだけを使う。計算し直さない(小数点以下の桁を減らすのはよい)。
- 値動きの理由(ニュース、決算、政策、経済指標)は「事実」に含まれていない。理由を推測で断定しない。業種や銘柄の動きから読み取れる傾向(例: 半導体関連が下げを主導した)は、事実の範囲で述べてよい。
- 銘柄名は日本語名で書き、初出時に証券コードを括弧で添える。
- TOPIX への寄与度は概算なので「約」を付ける。
- 構成: 見出し(1行)／総括(2〜3文)／指数・売買代金・騰落／業種／個別銘柄／海外市場・為替・金利。全体で500〜700字。
- 見通しや投資助言は書かない。

事実:
`,
  en: d => `You are a strategist writing a market comment on Japanese equities. Using only the facts below, write a market wrap of the Tokyo session of ${d}.

Rules:
- Use only the figures given. Do not recompute them (fewer decimals are fine).
- The facts do not hold the reasons for the moves (news, earnings, policy, economic releases). Do not state a reason as fact. A pattern that the sector and stock moves themselves show (chip-related names led the fall, for one) may be described.
- Give the securities code in brackets the first time a company is named.
- Contributions to TOPIX are approximate: say "about".
- Structure: a headline (one line) / the day in two or three sentences / indices, turnover and breadth / sectors / stocks / overseas markets, currencies and rates. 250 to 350 words.
- No outlook and no investment advice.

Facts:
`,
};
const dyPrompt = () => DY ? DY_PROMPT[dyLang](DY.date) + DY.brief : '';
async function dyCopy(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch (e) { /* not a secure context (a phone on the LAN): select and copy */ }
  const ta = $('#dyt'); if (!ta) return false; ta.focus(); ta.select(); ta.setSelectionRange(0, text.length);
  try { return document.execCommand('copy'); } catch (e) { return false; }
}

async function dayPage(keep) {
  document.title = 'Day — EquityLab';
  const me = nav;
  if (!DY || !keep) { if (!$('#dy')) $('#main').innerHTML = '<div class="empty">Reading the day… the first time takes about ten seconds.</div>'; }
  try { const r = await api(`/api/day?uni=${UNI}${dyDate ? '&date=' + dyDate : ''}`); if (me !== nav) return; DY = r; dyDate = r.date; }
  catch (e) { if (me === nav) $('#main').innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  drawDay();
}

function drawDay() {
  const o = DY, er = o.earnings, b = o.breadth, i0 = o.dates.indexOf(o.date);
  const ix = Object.fromEntries(o.indices.map(x => [x.code, x]));
  const sp = (v, d = 1) => `<td class="${F.cls(v)}">${F.spct(v, d)}</td>`;
  const ord = n => n + (n % 100 >= 10 && n % 100 <= 20 ? 'th' : ({ 1: 'st', 2: 'nd', 3: 'rd' }[n % 10] || 'th'));
  const tile = (code) => { const x = ix[code]; return x ? kpiBox(x.name, F.n(x.last, 2), `<span class="${F.cls(x.chg)}">${F.spct(x.chg, 2)}</span> · ${ord(x.rank)} largest ${x.chg >= 0 ? 'rise' : 'fall'} in ${x.rank_of}`, '') : ''; };
  const fx = o.macro.find(x => x.name === 'USD/JPY');
  const irow = x => `<tr><td class="l">${esc(x.name)}</td><td>${F.n(x.last, 2)}</td>${sp(x.chg, 2)}${sp(x.r1w)}${sp(x.r1m)}${sp(x.ytd)}<td class="mute">${ord(x.rank)} ${x.chg >= 0 ? 'rise' : 'fall'} / ${x.rank_of}</td><td class="${F.cls(x.streak)}">${x.streak > 0 ? '+' : ''}${x.streak}</td>${sp(x.ma25)}${sp(x.ma200)}${sp(x.from_high)}</tr>`;
  const orow = x => `<tr><td class="l">${esc(x.name)}</td><td>${F.n(x.last, 2)}</td>${sp(x.chg, 2)}${sp(x.r1w)}<td class="l mute">${x.date}</td></tr>`;
  const mrow = x => { const y = x.kind === 'yield', f = v => v == null ? '–' : y ? (v > 0 ? '+' : v < 0 ? '−' : '') + Math.abs(v).toFixed(2) + 'pt' : F.spct(v, 2);
    return `<tr><td class="l">${esc(x.name)}</td><td>${F.n(x.last, y ? 3 : 2)}</td><td class="${F.cls(x.chg)}">${f(x.chg)}</td><td class="${F.cls(x.w)}">${f(x.w)}</td><td class="l mute">${x.date}</td></tr>`; };
  const smax = Math.max(0.01, ...o.sectors.map(s => Math.abs(s.r || 0)));
  const dbar = (v, max) => `<div class="dbar"><i class="${v >= 0 ? 'p' : 'n'}" style="width:${Math.min(50, Math.abs(v || 0) / max * 50).toFixed(1)}%"></i></div>`;
  const cpt = v => `<td class="${F.cls(v)}">${v == null ? '–' : (v >= 0 ? '+' : '−') + Math.abs(v * 100).toFixed(2) + 'pt'}</td>`;
  const secC = Object.fromEntries((o.contrib.sectors || []).map(x => [x.name, x.contrib]));
  const srow = s => `<tr><td class="l">${esc(s.name)}</td><td class="dcell">${dbar(s.r, smax)}</td>${sp(s.r, 2)}${sp(s.w)}<td>${F.pct(s.up_share, 0)}</td>${cpt(secC[s.name])}</tr>`;
  const grow = g => `<tr><td class="l">${esc(g.name)}</td>${sp(g.r, 2)}<td>${F.pct(g.up_share, 0)}</td><td>${g.n.toLocaleString()}</td></tr>`;
  const stk = (x, cols) => `<tr class="rowlink" data-go="${x.code}" data-tab="tech"><td class="l">${x.code}</td><td class="l el" style="max-width:190px" title="${esc(x.name)} ${esc(x.name_jp)} · ${esc(x.sector)}">${esc(x.name)}</td>${cols(x)}</tr>`;
  const stab = (rows, head, cols, none) => `<table><tr><th class="l">Code</th><th class="l">Name</th>${head.map(h => `<th>${h}</th>`).join('')}</tr>${rows.map(x => stk(x, cols)).join('') || `<tr><td class="l mute" colspan="${head.length + 2}">${none || 'None'}</td></tr>`}</table>`;
  const mvc = x => `${sp(x.r)}<td>${F.px(x.close)}</td><td>${F.yen(x.va)}</td>`;
  const mv = o.movers, c = o.contrib;
  const names = rows => rows.map(x => `<a data-go="${x.code}" data-tab="tech" title="${esc(x.name_jp)}">${x.code} ${esc(x.name)}</a>`).join(', ') || '<span class="mute">none</span>';
  $('#main').innerHTML = `
  <div id="dy">
  <div class="head"><h1>Day <small>${esc(o.source)}</small></h1></div>
  <div class="card gctl"><div class="frow" style="margin:0"><label>Date</label>
      <button class="btn" id="dyp" ${i0 <= 0 ? 'disabled' : ''} title="Previous day">‹</button>
      <select id="dys">${o.dates.slice().reverse().map(d => `<option${d === o.date ? ' selected' : ''}>${d}</option>`).join('')}</select>
      <button class="btn" id="dyn" ${i0 >= o.dates.length - 1 ? 'disabled' : ''} title="Next day">›</button>
      <label class="gap">Universe for stocks</label>${uniChips('dyu')}<span class="sp"></span>
      <button class="btn" id="dyc" title="The instruction and the facts, to paste into an AI">Copy for AI</button><span id="dym" class="mute" style="font-size:11.5px"></span></div></div>
  <div class="kpis">
    ${tile('0000')}${tile('NKY Index')}
    ${kpiBox('Advancers / decliners', `${b.up.toLocaleString()} / ${b.down.toLocaleString()}`, `${F.pct(b.up_share, 0)} rising · ${b.n.toLocaleString()} companies`, b.up >= b.down ? 'pos' : 'neg')}
    ${kpiBox('Turnover', F.yen(b.va), b.va_vs20 == null ? '' : `${F.spct(b.va_vs20, 0)} on the 20-day average`)}
    ${b.hi == null ? '' : kpiBox('New highs / lows', `${b.hi} / ${b.lo}`, `52-week · above the 25-day average ${F.pct(b.above25, 0)}`)}
    ${fx ? kpiBox('USD/JPY', F.n(fx.last, 2), `<span class="${F.cls(fx.chg)}">${F.spct(fx.chg, 2)}</span> · ${fx.date}`) : ''}
  </div>
  <div class="mkg">
    <div class="mcol">
      <div class="card"><h3 title="Rank = how large the day's move is among the last 250 sessions. Streak = sessions in a row the same way.">Indices <small>rank among 250 sessions · streak</small></h3><div class="scroll" style="max-height:none"><table>
        <tr><th class="l">Index</th><th>Last</th><th>1D</th><th>1W</th><th>1M</th><th>YTD</th><th>Rank</th><th title="Sessions in a row the same way">Run</th><th>vs 25d</th><th>vs 200d</th><th>vs high</th></tr>${o.indices.map(irow).join('')}</table></div></div>
      ${o.overnight.length ? `<div class="card"><h3>Overseas <small>the last close before the Tokyo session</small></h3><table><tr><th class="l">Index</th><th>Last</th><th>1D</th><th>1W</th><th class="l">Date</th></tr>${o.overnight.map(orow).join('')}</table></div>` : ''}
      <div class="card"><h3>Rates, currencies, commodities <small>latest held on or before the day</small></h3><table><tr><th class="l"></th><th>Last</th><th>1D</th><th>1W</th><th class="l">Date</th></tr>${o.macro.map(mrow).join('') || '<tr><td class="l mute" colspan="5">Not held</td></tr>'}</table></div>
      <div class="card"><h3>Size and market segment <small>constituents, capitalisation-weighted</small></h3><table><tr><th class="l">Group</th><th>1D</th><th>Rising</th><th>Companies</th></tr>${o.groups.map(grow).join('')}</table></div>
      ${o.factors ? `<div class="card"><h3>Factors <small>${esc(mv.universe)} · best fifth less worst fifth, formed the day before</small> <a href="/?view=factors" data-view="factors" style="float:right;font-weight:400;font-size:11px">cross and combine ›</a></h3>
        <table><tr><th class="l">Factor</th><th>1D</th><th>Best fifth</th><th>Worst fifth</th><th>1W</th><th>1M</th></tr>${o.factors.map(x => `<tr><td class="l">${x.name}</td>${sp(x.d1, 2)}${sp(x.top)}${sp(x.bottom)}${sp(x.w1)}${sp(x.m1)}</tr>`).join('')}</table></div>` : ''}
    </div>
    <div class="mcol">
      <div class="card"><h3 title="${esc(o.sector_basis)}. Rising = share of the sector's companies that rose. Contribution to TOPIX is approximate: return × share of the members' market cap at the previous close.">Sectors <small>best to worst · contribution to TOPIX is approximate</small></h3><div class="scroll" style="max-height:none"><table class="dtab"><tr><th class="l">Sector</th><th></th><th>1D</th><th>1W</th><th>Rising</th><th>Contribution</th></tr>${o.sectors.map(srow).join('')}</table></div></div>
    </div>
    <div class="mcol">
      <div class="card"><h3 title="Approximate: return × share of the members' market cap at the previous close">What moved TOPIX <small>approximate contribution, points of the index return</small></h3>
        <h3 class="mini">Largest drags</h3>${stab(c.down, ['1D', 'Contribution', 'Traded'], x => `${sp(x.r)}${cpt(x.contrib)}<td>${F.yen(x.va)}</td>`)}
        <h3 class="mini">Largest supports</h3>${stab(c.up, ['1D', 'Contribution', 'Traded'], x => `${sp(x.r)}${cpt(x.contrib)}<td>${F.yen(x.va)}</td>`)}</div>
      <div class="card"><h3>New 52-week highs and lows <small>${esc(mv.universe)}, largest first</small></h3>
        <h3 class="mini">Highs (${mv.n_hi})</h3><p class="names">${names(mv.hi)}</p><h3 class="mini">Lows (${mv.n_lo})</h3><p class="names">${names(mv.lo)}</p></div>
    </div>
  </div>
  <div class="grid" style="margin-top:8px">
    <div class="card"><h3>Stocks <small>${esc(mv.universe)}${mv.floor ? ', ¥300mn a day or more' : ''} (${mv.n.toLocaleString()} companies)</small></h3>
      <div class="four"><div><h3 class="mini">Largest rises</h3>${stab(mv.up, ['1D', 'Close', 'Traded'], mvc)}</div><div><h3 class="mini">Largest falls</h3>${stab(mv.down, ['1D', 'Close', 'Traded'], mvc)}</div>
        <div><h3 class="mini">Most traded</h3>${stab(mv.active, ['1D', 'Close', 'Traded'], mvc)}</div><div><h3 class="mini">Unusual turnover <span class="mute">× 20-day average</span></h3>${stab(mv.surge, ['× avg', '1D', 'Traded'], x => `<td>${F.x(x.times, 1)}</td>${sp(x.r)}<td>${F.yen(x.va)}</td>`)}</div></div></div>
    ${er ? `<div class="card"><h3>Earnings <small>${esc(mv.universe)}, largest first · surprise = EPS against the consensus before the announcement</small></h3>
      <div class="two"><div><h3 class="mini">Results the day's prices answered (${er.n_react}) <span class="mute">announced in the session or after the previous close</span></h3>
        ${stab(er.react.slice(0, 12), ['1D', 'Period', 'EPS', 'Expected', 'Surprise', 'Announced'], x => `${sp(x.r)}<td>${esc(x.period)}</td><td>${F.n(x.eps, 1)}</td><td>${x.est != null ? F.n(x.est, 1) : '–'}</td>${sp(x.surprise, 0)}<td class="mute">${x.date.slice(5)} ${x.time}</td>`, 'No results')}
        <h3 class="mini">Announced after the close (${er.n_after}) <span class="mute">the price answers next session</span></h3><p class="names">${names(er.after)}</p></div>
      <div>${er.next && er.next.length ? `<h3 class="mini">Expected next <span class="mute">${esc(er.next_basis || '')}</span></h3>
        <table>${er.next.slice(0, 10).map(d => `<tr><td class="l mono" style="white-space:nowrap">${d.date.slice(5)}</td><td>${d.n}</td><td class="l names" style="white-space:normal">${names(d.names.slice(0, 8))}</td></tr>`).join('')}</table>` : ''}</div></div></div>` : ''}
    <div class="card"><h3>For an AI <small>an instruction and the facts above as text · paste it into the AI you use and it writes the wrap</small></h3>
      <div class="frow"><label>Wrap in</label><div class="chips" id="dyl"><button data-l="ja" class="${dyLang === 'ja' ? 'on' : ''}">Japanese</button><button data-l="en" class="${dyLang === 'en' ? 'on' : ''}">English</button></div>
        <button class="btn" id="dyc2">Copy</button><span id="dym2" class="mute" style="font-size:11.5px"></span></div>
      <textarea id="dyt" readonly spellcheck="false"></textarea></div>
  </div></div>`;
  $('#dyt').value = dyPrompt();
  const move = d => { dyDate = d; dayPage(true); };
  $('#dys').addEventListener('change', e => move(e.target.value));
  $('#dyp').addEventListener('click', () => move(o.dates[i0 - 1]));
  $('#dyn').addEventListener('click', () => move(o.dates[i0 + 1]));
  $('#dyu').addEventListener('click', e => uniPick(e, () => dayPage(true)));
  $('#dyl').addEventListener('click', e => { const bt = e.target.closest('button'); if (!bt) return; dyLang = bt.dataset.l; localStorage.setItem('stocklab-day-lang', dyLang); document.querySelectorAll('#dyl button').forEach(u => u.classList.toggle('on', u === bt)); $('#dyt').value = dyPrompt(); });
  const copy = async msg => { const t = dyPrompt(), ok = await dyCopy(t); $(msg).textContent = ok ? `Copied (${t.length.toLocaleString()} characters, wrap in ${dyLang === 'ja' ? 'Japanese' : 'English'})` : 'Could not copy: select the text in the box at the foot of the page'; setTimeout(() => { if ($(msg)) $(msg).textContent = ''; }, 6000); };
  $('#dyc').addEventListener('click', () => copy('#dym'));
  $('#dyc2').addEventListener('click', () => copy('#dym2'));
}
