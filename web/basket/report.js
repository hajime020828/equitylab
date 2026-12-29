/* EquityLab report — sends the same analysis request as the screen to /api/analyze and lays it out on A4 portrait pages.
   Opened from: the "Report" button on the screen (via localStorage) / the server's PDF export (?token=). */
'use strict';
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const _nf = {};
const nf = (d) => _nf[d] || (_nf[d] = new Intl.NumberFormat('en-US', { minimumFractionDigits: d, maximumFractionDigits: d }));
const f = (v, d = 0) => (v == null ? '–' : nf(d).format(v));
const fs = (v, d = 2) => (v == null ? '–' : (v > 0 ? '+' : '') + nf(d).format(v));
function yen(v) {
  if (v == null) return '–';
  const a = Math.abs(v), s = v < 0 ? '-' : '';
  if (a >= 1e12) return `${s}¥${f(a / 1e12, 2)}tn`;
  if (a >= 1e9) return `${s}¥${f(a / 1e9, 1)}bn`;
  return `${s}¥${f(a / 1e6, 1)}mn`;
}
const days = (d) => (d == null ? 'more than 60 days' : d === 1 ? '1 day' : `${d} days`);
const xDate = (s) => s.slice(2, 7).replace('-', '/');
let A = null, JOB = null, NAME = '', NPAGES = 0;
const charts = new Map();
const LineChart = 'line', later = (id, K, data) => charts.set(id, [K, data]);

// ───────── building blocks ─────────
const dv = (v, max, hl) => `<div class="dv"><i class="${v >= 0 ? 'p' : 'm'}${hl ? ' hl' : ''}" style="width:${Math.min(50, Math.abs(v || 0) / (max || 1) * 50).toFixed(2)}%"></i></div>`;
const pb = (v, max, hl) => `<div class="pb"><i class="${hl ? 'hl' : ''}" style="width:${Math.min(100, Math.abs(v || 0) / (max || 1) * 100).toFixed(2)}%"></i></div>`;
const kv = (rows) => `<div class="kv">${rows.filter(Boolean).map((r) => `<span>${r[0]}</span><b>${r[1]}</b>`).join('')}</div>`;
const sub = (t, small, lg) => `<div class="subhead">${t}${small ? `<small>${small}</small>` : ''}${lg ? `<span class="lg">${lg}</span>` : ''}</div>`;
const lgi = (items) => items.map((q) => `<span><i style="background:var(${q[1]})"></i>${esc(q[0])}</span>`).join('');
const chartBox = (id, mm) => `<div class="chart" id="${id}" style="height:${mm}mm"></div>`;
const prelimTag = (m) => (m && m.prelim ? ` <span class="tag">Indicative · ${m.n_days}d est.</span>` : '');

// ───────── key points (built mechanically from the numbers) ─────────
function messages() {
  const k = A.kpi, R = A.rows, m = A.fm, bn = esc(A.bench_name), bw = esc(A.bench_w), out = [], ls = A.bt.ls;
  const ord = R.code.map((_, i) => i).sort((a, b) => R.contrib[b] - R.contrib[a]);
  const nm = (i) => `${esc(R.name[i])} (${fs(R.contrib[i], 1)}pt)`;
  const up = ord.slice(0, 2).filter((i) => R.contrib[i] > 0).map(nm), dn = ord.slice(-2).reverse().filter((i) => R.contrib[i] < 0).map(nm);
  out.push([ls ? `Period return was ${fs(k.bt_ret, 1)}%; the long − short spread was ${fs(ls.spread_last, 1)}pt (long leg ${fs(ls.long_ret, 1)}%, short leg ${fs(ls.short_ret, 1)}%)`
    : `Period return was ${fs(k.bt_ret, 1)}%, ${fs(k.excess, 1)}pt vs ${bn} (${bn} ${fs(k.bench_ret, 1)}%)`,
  [JOB && JOB.pitch ? 'These names were picked with this period already known: it is a look-back, not a track record (see "The case")' : '', up.length ? `Top contributors: ${up.join(', ')}` : '', dn.length ? `Bottom: ${dn.join(', ')}` : ''].filter(Boolean).join(' / ')]);
  if (m && m.attr) {
    const a = m.attr, s = a.styles.slice().sort((x, y) => Math.abs(y.v) - Math.abs(x.v))[0];
    out.push([`Excess return of ${fs(a.total, 1)}pt breaks down into style ${fs(a.style, 1)}pt, industry ${fs(a.ind, 1)}pt, specific &amp; other ${fs(a.spec, 1)}pt and market ${fs(a.mkt, 1)}pt`,
      `Within style, ${esc(s.name)} is the largest (${fs(s.v, 1)}pt). Period covered: ${a.first} to ${a.last}`]);
  }
  let rsub = '';
  if (m && m.te > 0.01) {
    const all = m.styles.map((x) => ({ n: x.name, rc: x.rc })).concat(m.inds.map((x) => ({ n: x.k, rc: x.rc }))).sort((x, y) => Math.abs(y.rc) - Math.abs(x.rc))[0];
    rsub = `In the model, ${f(m.share.factor, 0)}% of TE comes from factors and ${f(m.share.spec, 0)}% is stock-specific. The largest factor contributor is ${esc(all.n)} (${f(all.rc, 0)}%)`;
  }
  out.push([`Est. volatility is ${f(k.vol, 1)}%, beta vs ${bn} is ${f(k.beta, 2)} and tracking error is ${f(k.te, 1)}%`, rsub]);
  const sec = A.sectors.filter((s) => s.a != null).slice().sort((x, y) => y.a - x.a), st = (m ? m.styles : A.factors).slice().sort((x, y) => Math.abs(y.a) - Math.abs(x.a)).slice(0, 2);
  if (sec.length > 1) out.push([`By sector, ${esc(sec[0].k)} is ${fs(sec[0].a, 1)}pt vs ${bw} and ${esc(sec[sec.length - 1].k)} is ${fs(sec[sec.length - 1].a, 1)}pt`,
    st.length ? `Style tilts: ${st.map((x) => `${esc(x.name)} ${fs(x.a, 2)}σ`).join(', ')}` : '']);
  out.push([`At ${Math.round(A.params.part * 100)}% participation, execution completes in ${days(k.days100)} at an estimated cost of ${f(k.cost_bps, 1)}bp (${yen(k.cost_jpy)})`,
    `Wtd avg %ADV is ${f(k.padv_w, 1)}%, max ${f(k.padv_max, 1)}%. Names above the participation rate: ${k.n_over} / ${k.n}`]);
  return `<ul class="msg">${out.map((x) => `<li>${x[0]}${x[1] ? `<small>${x[1]}</small>` : ''}</li>`).join('')}</ul>`;
}

// ───────── pitch page (only for a basket that came from the Ideas tab: JOB.pitch) ─────────
function pitchBars(t) {
  const a = t.s || []; if (a.length < 2) return '';
  const W = 520, H = 92, pad = 26, bw = (W - pad) / a.length, mx = Math.max(0.5, ...a.map((v) => Math.abs(v || 0))), mid = H / 2 - 6, sc = (mid - 6) / mx;
  return `<svg class="pbars" viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;display:block">
    <line x1="${pad}" x2="${W}" y1="${mid}" y2="${mid}" class="ax"/><text x="${pad - 4}" y="${mid - mx * sc + 3}" class="tk" text-anchor="end">${fs(mx, 0)}</text><text x="${pad - 4}" y="${mid + 3}" class="tk" text-anchor="end">0</text><text x="${pad - 4}" y="${mid + mx * sc + 3}" class="tk" text-anchor="end">${fs(-mx, 0)}</text>
    ${a.map((v, i) => `<rect x="${(pad + i * bw + bw * 0.15).toFixed(1)}" width="${(bw * 0.7).toFixed(1)}" y="${(v >= 0 ? mid - v * sc : mid).toFixed(1)}" height="${Math.max(0.8, Math.abs(v) * sc).toFixed(1)}" class="${v >= 0 ? 'p' : 'm'}"/>`).join('')}
    <text x="${pad}" y="${H - 2}" class="tk">${t.first}</text><text x="${W}" y="${H - 2}" class="tk" text-anchor="end">${t.last}</text></svg>`;
}
function pagePitch() {
  const p = JOB.pitch, t = p.tr, k = A.kpi, R = A.rows;
  const ord = R.code.map((_, i) => i).sort((x, y) => Math.abs(R.w[y]) - Math.abs(R.w[x]) || R.code[x].localeCompare(R.code[y])).slice(0, 51);
  const facts = (p.ev || []).map((e) => [esc(e[0]), esc(e[1])]).concat([['Names', `${k.n}, equal weight`], ['Beta vs TOPIX', f(k.beta, 2)], ['Est. volatility', `${f(k.vol, 1)}%`],
    ['Days to trade at ' + Math.round(A.params.part * 100) + '% participation', days(k.days100)], ['Est. execution cost', `${f(k.cost_bps, 1)}bp`]]);
  const rec = t && t.kind === 'rule' ? `${sub('Each past date', `${p.step}-day return against TOPIX after forming the basket, pt`)}${pitchBars(t)}` : '';
  const limits = ['The record covers the dates shown and no more. A short record that looks good is not proof, and one that looks poor is not a refutation.',
    `The universe is ${esc(p.universe)}, as it stands today: names that left the index or were delisted are missing from the record, which flatters it slightly.`,
    'Returns are before trading costs and dividends, with equal weights and no rebalancing inside each holding period.',
    'The figures under "looking back" describe names chosen with the past already known. They are shown to describe the basket, not as evidence.',
    'This page describes a rule and its past. It is not a forecast and not investment advice.'];
  return `<div class="cover"><div><h1>${esc(p.title)}</h1><div class="sub">Basket idea · ${esc(p.kind)} | Data as of ${A.asof} | ${k.n} names, ${yen(k.gross)}</div></div></div>
    <p class="lead">${esc(p.thesis)}</p>
    <div class="cols c21"><div>
      ${sub('How the names are picked')}<p class="pp">${esc(p.rule)}</p>
      ${sub('What the record says', esc(p.verdict_txt || ''))}<p class="pp">${esc(p.record)}</p>
      ${rec}
      ${sub("Today's names, looking back", 'a description, not a test')}<p class="pp">Held at today's weights, these names are ${fs(p.x1m, 1)}pt against TOPIX over one month and ${fs(p.x3m, 1)}pt over three. The pages that follow analyse this basket as it stands today.</p>
    </div><div>${sub('Key facts')}${kv(facts)}</div></div>
    ${sub('The names', `${k.n} holdings · weight %`)}<div class="pnames">${ord.map((i) => `<div><span class="c">${R.code[i]}</span><span class="n">${esc(R.name[i])}</span><span class="s">${esc(R.sector[i])}</span><b>${f(R.w[i], 1)}</b></div>`).join('')}</div>${k.n > ord.length ? `<div class="pp" style="color:var(--note)">and ${k.n - ord.length} more — the full list is in the appendix</div>` : ''}
    ${sub('What this page does not show')}<ul class="notes">${limits.map((x) => `<li>${x}</li>`).join('')}</ul>`;
}

// ───────── pages ─────────
function pageOverview() {
  const k = A.kpi, b = A.bt, ls = b.ls, R = A.rows, bn = A.bench_name;
  const K = (t, v, u, s) => `<div><div class="k">${t}</div><div class="v">${v}<small>${u || ''}</small></div><div class="s">${s || ''}</div></div>`;
  const kp = K(ls ? 'Gross notional' : 'Notional', yen(k.gross), '', ls ? `Net ${yen(k.net)}` : `Wtd avg mkt cap ${yen(k.mcap_w)}`) +
    K('# Names', f(k.n), '', ls ? `Long ${k.n_long} / Short ${k.n_short}` : `Effective N ${f(k.eff_n, 1)} · top 10 = ${f(k.top10, 0)}%`) +
    K('Period return', fs(k.bt_ret, 1), '%', `${esc(bn)} ${fs(k.bench_ret, 1)}%`) +
    K(ls ? 'Spread (L − S)' : 'Excess return', fs(ls ? ls.spread_last : k.excess, 1), 'pt', ls ? `Long ${fs(ls.long_ret, 1)}% / Short ${fs(ls.short_ret, 1)}%` : `Max drawdown ${f(k.mdd, 1)}%`) +
    K('Est. volatility', f(k.vol, 1), '%', `VaR 95% (1d) ${yen(k.var95)}`) +
    K(`Beta`, f(k.beta, 2), '', `vs ${esc(bn)} · corr. ${f(k.corr, 2)}`) +
    K('Tracking error', f(k.te, 1), '%', A.fm ? `Model ${f(A.fm.te, 1)}% (factor ${f(A.fm.share.factor, 0)}%)` : `Active share ${f(k.active_share, 0)}%`) +
    K('Est. execution cost', f(k.cost_bps, 1), 'bp', `${yen(k.cost_jpy)} · ${k.days100 == null ? '60+ days' : k.days100 === 1 ? '1 day' : k.days100 + ' days'} to complete`);
  const ser = [{ name: bn, color: '--bench', data: b.b, width: 1.4 }].concat(ls ? [{ name: 'Short leg', color: '--c3', data: ls.short, width: 1.2 }, { name: 'Long leg', color: '--c2', data: ls.long, width: 1.2 }] : [],
    [{ name: ls ? 'Basket (net)' : 'Basket', color: '--accent', data: b.p, width: 2.2 }]);
  later('r_perf', LineChart, { x: b.dates, xfmt: xDate, base: 100, tfmt: (v) => v.toFixed(0), series: ser });
  later('r_ex', LineChart, { x: b.dates, xfmt: xDate, base: 0, tfmt: (v) => v.toFixed(0), series: [{ name: 'x', color: '--accent', data: ls ? ls.spread : b.ex, width: 1.8, fill: true }] });
  const last = A.periods.length - 1, ds = A.desc, rd = factorRadar(A), has = rd.axes.length >= 3;
  if (has) later('r_radar', RadarChart, rd);
  // What kind of basket this is, in one line (detail.describe on the server: the same text as the screen)
  const desc = ds ? `<div class="desc"><b>${esc(ds.head)}</b>${ds.tags.map((t) => `<span>${esc(t)}</span>`).join('')}<small>tilts vs ${esc(A.bench_w)}</small></div>` : '';
  return `<div class="cover"><div><h1>${esc(NAME)}</h1><div class="sub">Basket analysis report | Data as of ${A.asof} | Benchmark ${esc(bn)} | Period ${b.dates[0]} to ${b.dates[b.dates.length - 1]}</div></div></div>
    ${desc}${messages()}<div class="kpis">${kp}</div>
    ${sub('Cumulative performance', ls ? 'start = 100' : 'start = 100 · current shares held throughout (no rebalancing, costs or dividends)', lgi(ser.slice().reverse().map((s) => [s.name, s.color])))}${chartBox('r_perf', has ? 50 : 62)}
    <div class="cols ${has ? 'c3r' : 'c21'}"><div>${sub(ls ? (has ? 'L − S spread' : 'Long − short spread') : `Excess return${has ? '' : ` (vs ${esc(bn)})`}`, has ? 'cum., pt' : 'cumulative, pt')}${chartBox('r_ex', has ? 52 : 44)}</div>
    ${has ? `<div>${sub(`Factor profile`, 'σ', lgi([['Basket', '--accent'], [A.bench_w, '--bench']]))}${chartBox('r_radar', 52)}</div>` : ''}
    <div>${sub('Period returns', '%')}<table><thead><tr><th class="l">Period</th><th>Basket</th><th>${esc(bn)}</th><th class="cur">Excess</th></tr></thead><tbody>${A.periods.map((p, i) =>
      `<tr${i === last ? ' class="total"' : ''}><td class="l">${p.k}</td><td>${fs(p.p, 2)}</td><td>${fs(p.b, 2)}</td><td class="b">${fs(p.a, 2)}</td></tr>`).join('')}</tbody></table></div></div>`;
}

function pageExposure(lim) {
  const k = A.kpi, bw = esc(A.bench_w), m = A.fm, R = A.rows;
  const sec = A.sectors.filter((s) => Math.abs(s.w) > 1e-9 || s.b > 0.3), smax = Math.max(1, ...sec.map((s) => Math.abs(s.a)));
  const grp = (rows) => { const mx = Math.max(1, ...rows.map((s) => Math.abs(s.a)));
    return `<div class="bars" style="grid-template-columns:19mm 10mm 12mm 1fr 10mm"><div class="h"></div><div class="h n">Basket</div><div class="h n">${bw}</div><div class="h">Active</div><div class="h n">pt</div>${rows.map((s) =>
      `<div class="l">${esc(s.k || 'Unknown')}</div><div class="n">${f(s.w, 1)}</div><div class="n">${f(s.b, 1)}</div>${dv(s.a, mx)}<div class="n">${fs(s.a, 1)}</div>`).join('')}</div>`; };
  const fa = m ? m.styles : A.factors, fmax = Math.max(0.5, ...fa.map((x) => Math.abs(x.a))), half = Math.ceil(fa.length / 2);
  const fcol = (list) => `<div class="bars" style="grid-template-columns:30mm 12mm 13mm 1fr 11mm"><div class="h">Factor</div><div class="h n">Basket</div><div class="h n">${bw}</div><div class="h">Active (σ)</div><div class="h n"></div>${list.map((x) =>
    `<div class="l" title="${esc(x.desc)}">${esc(x.name)}</div><div class="n">${fs(x.p, 2)}</div><div class="n">${fs(x.b, 2)}</div>${dv(x.a, fmax, Math.abs(x.a) === fmax)}<div class="n">${fs(x.a, 2)}</div>`).join('')}</div>`;
  return `<div class="cols c21"><div>${sub('Sector', `TSE-33 sectors · % · vs ${bw}`)}
      <div class="bars" style="grid-template-columns:36mm 11mm 12mm 1fr 10mm 12mm"><div class="h"></div><div class="h n">Basket</div><div class="h n">${bw}</div><div class="h">Active</div><div class="h n">pt</div><div class="h n">Risk %</div>${sec.map((s) =>
        `<div class="l">${esc(s.k)}</div><div class="n">${f(s.w, 1)}</div><div class="n">${f(s.b, 1)}</div>${dv(s.a, smax, Math.abs(s.a) === smax)}<div class="n">${fs(s.a, 1)}</div><div class="n">${f(s.rc, 1)}</div>`).join('')}</div></div>
    <div>${sub('Size segment', '%')}${grp(A.sizes.filter((s) => Math.abs(s.w) > 1e-9 || s.b > 0.05))}${sub('Market segment', '%')}${grp(A.segments.filter((s) => Math.abs(s.w) > 1e-9 || s.b > 0.05))}
      ${sub('Characteristics', `weighted average · basket vs ${bw}`)}<table><thead><tr><th class="l"></th><th class="cur">Basket</th><th>${bw}</th><th>Diff</th></tr></thead><tbody>${(A.chars || []).map((c) => {
        const cv = (v) => (v == null ? '–' : c.unit === 'jpy' ? yen(v) : f(v, c.d) + (c.unit === 'x' ? 'x' : c.unit === '%' ? '%' : ''));
        const df = c.p == null || c.b == null ? '' : c.unit === 'jpy' ? (c.b ? f(c.p / c.b, 2) + '×' : '') : fs(c.p - c.b, c.d) + (c.unit === '%' ? 'pt' : '');
        return `<tr><td class="l">${esc(c.name)}</td><td class="b">${cv(c.p)}</td><td>${cv(c.b)}</td><td>${df}</td></tr>`; }).join('')}</tbody></table>
      ${kv([['Effective N / max weight', `${f(k.eff_n, 1)} / ${f(k.max_w, 1)}%`], ['Active share', f(k.active_share, 1) + '%'], [`Names in ${bw}`, `${k.in_topix} / ${k.n}`]])}</div></div>
    ${sub(`Factor exposure${prelimTag(null)}`, m ? `factor model · ${m.styles.length} styles · as of ${m.last} · cap-weighted mean 0 / std dev 1 · red = largest tilt` : 'z-scores standardized within TOPIX constituents (simplified)')}
    <div class="cols c2"><div>${fcol(fa.slice(0, half))}</div><div>${fcol(fa.slice(half))}</div></div>
    ${sub('Top holdings', `by weight · full list on the last page`)}<table><thead><tr><th class="l">Code</th><th class="l">Name</th><th class="l">Sector</th><th class="cur">Weight %</th><th>Active</th><th>Notional (¥mn)</th><th>%ADV</th><th>β</th><th>1M %</th><th>Contrib. pt</th></tr></thead><tbody>${R.code.map((_, i) => i).sort((x, y) => Math.abs(R.w[y]) - Math.abs(R.w[x])).slice(0, lim || 10).map((i) =>
      `<tr><td class="l">${R.code[i]}</td><td class="l nm">${esc(R.name[i])}</td><td class="l">${esc(R.sector[i])}</td><td class="b">${f(R.w[i], 2)}</td><td>${fs(R.aw[i], 2)}</td><td>${f(R.notional[i] / 1e6, 1)}</td><td>${f(R.padv[i], 1)}</td><td>${f(R.beta[i], 2)}</td><td>${fs(R.r1m[i], 1)}</td><td>${fs(R.contrib[i], 2)}</td></tr>`).join('')}</tbody></table>`;
}

function pageRisk() {
  const k = A.kpi, m = A.fm, R = A.rows, bn = esc(A.bench_name), bw = esc(A.bench_w);
  const riskKv = kv([['Est. volatility (ann.)', f(k.vol, 2) + '%'], [`Beta (vs ${bn})`, f(k.beta, 3)], ['Tracking error', f(k.te, 2) + '%'], ['Correlation / R²', `${f(k.corr, 2)} / ${f(k.r2, 2)}`],
    ['VaR 95% (1d)', `${yen(k.var95)} · ${f(k.var95_pct, 2)}%`], ['Diversification ratio', f(k.div_ratio, 2)], ['Avg pairwise corr. (top names)', f(k.avg_corr, 2)], ['Max drawdown in period', f(k.mdd, 1) + '%']]);
  const ord = R.code.map((_, i) => i).sort((a, b) => Math.abs(R.rc[b]) - Math.abs(R.rc[a])).slice(0, 10), rmax = Math.max(1, ...ord.map((i) => Math.abs(R.rc[i])));
  const stockRc = `<div class="bars" style="grid-template-columns:minmax(34mm,1.4fr) 1fr 12mm 14mm"><div class="h"></div><div class="h"></div><div class="h n">Risk %</div><div class="h n">Weight %</div>${ord.map((i, q) =>
    `<div class="l">${esc(R.name[i])}</div>${pb(R.rc[i], rmax, q === 0)}<div class="n">${f(R.rc[i], 1)}</div><div class="n">${f(R.w[i], 1)}</div>`).join('')}</div>`;
  if (!m) return `<div class="cols c2"><div>${sub('Risk metrics', `sample covariance, last ${A.params.lookback} business days`)}${riskKv}</div><div>${sub('Risk contribution by stock', 'top 10')}${stockRc}</div></div>`;
  const sh = m.share, gr = [['Style', sh.style], ['Industry', sh.ind], ['Market (net)', sh.mkt], ['Stock-specific', sh.spec]], gmax = Math.max(1, ...gr.map((g) => Math.abs(g[1] || 0)));
  const all = m.styles.map((x) => ({ n: x.name, a: fs(x.a, 2) + 'σ', rc: x.rc })).concat(m.inds.map((x) => ({ n: x.k, a: fs(x.a, 1) + '%', rc: x.rc })));
  const top = all.filter((x) => x.rc).sort((x, y) => Math.abs(y.rc) - Math.abs(x.rc)).slice(0, 10), tmax = Math.max(1, ...top.map((x) => Math.abs(x.rc)));
  const smax = Math.max(1, ...m.spec_top.map((x) => x.rc));
  let attr = `${sub('Excess return attribution')}<div class="notes" style="list-style:none;padding:0">${esc(m.attr_note || '')}</div>`;
  if (m.attr) {
    const a = m.attr, G = [['style', 'Style', '--accent'], ['ind', 'Industry', '--c2'], ['spec', 'Specific & other', '--c3'], ['mkt', 'Market (net)', '--bench']];
    const i0 = Math.max(0, a.series.total.findIndex((v) => v != null));
    later('r_attr', LineChart, { x: A.bt.dates.slice(i0), xfmt: xDate, base: 0, tfmt: (v) => v.toFixed(0),
      series: [{ name: 'Total', color: '--text', data: a.series.total.slice(i0), width: 1.3, dash: [4, 3] }].concat(G.map((q) => ({ name: q[1], color: q[2], data: a.series[q[0]].slice(i0), width: q[0] === 'mkt' ? 1.1 : 1.9 }))) });
    const bk = bucketize(A.bt.dates, a.series, ['total', 'style', 'ind', 'spec', 'mkt']);
    later('r_attr_bar', StackedBar, { x: bk.x, total: bk.v.total, tfmt: (v) => v.toFixed(0), series: G.map((q) => ({ name: q[1], color: q[2], data: bk.v[q[0]] })) });
    const rows = a.styles.filter((x) => x.v).sort((x, y) => Math.abs(y.v) - Math.abs(x.v)).slice(0, 7).map((x) => ({ n: x.name, v: x.v }));
    const it = a.inds.filter((x) => x.v).sort((x, y) => Math.abs(y.v) - Math.abs(x.v)).slice(0, 7).map((x) => ({ n: x.k, v: x.v }));
    const mx = Math.max(0.01, ...rows.concat(it).map((x) => Math.abs(x.v)));
    const bl = (list, h) => `<div class="bars" style="grid-template-columns:minmax(36mm,1fr) 1fr 12mm"><div class="h">${h}</div><div class="h"></div><div class="h n">pt</div>${list.map((x, q) => `<div class="l">${esc(x.n)}</div>${dv(x.v, mx, q === 0)}<div class="n">${fs(x.v, 2)}</div>`).join('')}</div>`;
    attr = `${sub(`Attribution${prelimTag(m)}`, `excess return, cum. pt · ${a.first} to ${a.last}`, lgi(G.map((q) => [q[1], q[2]]).concat([['Total', '--text']])))}${chartBox('r_attr', 42)}
      <div class="cols c21"><div>${sub(`${bk.monthly ? 'Monthly' : 'Weekly'} attribution`, 'excess per period (pt), stacked · ● = total')}${chartBox('r_attr_bar', 44)}</div>
      <div>${sub('Contribution by group', 'pt')}<table><tbody>${[['Style', a.style], ['Industry', a.ind], ['Specific &amp; other', a.spec], ['Market (net)', a.mkt]].map((x) => `<tr><td class="l">${x[0]}</td><td>${fs(x[1], 2)}</td></tr>`).join('')}<tr class="total"><td class="l">Excess return, total</td><td>${fs(a.total, 2)}</td></tr></tbody></table></div></div>
      <div class="cols c2"><div>${bl(rows, 'Style detail (top)')}</div><div>${bl(it, 'Industry detail (top)')}</div></div>`;
  }
  return `<div class="cols c2"><div>${sub('Risk metrics', `sample covariance, last ${A.params.lookback} business days`)}${riskKv}</div>
    <div>${sub(`Factor risk decomposition${prelimTag(m)}`, `vs ${bw}`)}${kv([['TE (model)', f(m.te, 2) + '%'], ['&emsp;of which factor', `${f(m.te_factor, 2)}% · ${f(sh.factor, 0)}%`], ['&emsp;of which stock-specific', `${f(m.te_spec, 2)}% · ${f(sh.spec, 0)}%`], ['Total risk, model / sample', `${f(m.vol, 1)}% / ${f(k.vol, 1)}%`]])}
      <div class="bars" style="grid-template-columns:22mm 1fr 11mm;margin-top:4px"><div class="h">TE² breakdown</div><div class="h"></div><div class="h n">%</div>${gr.map((g) => `<div class="l">${g[0]}</div>${dv(g[1], gmax, Math.abs(g[1]) === gmax)}<div class="n">${f(g[1], 1)}</div>`).join('')}</div></div></div>
    <div class="cols c2"><div>${sub('Top factors by TE', '% of TE² · negative = reduces variance')}<div class="bars" style="grid-template-columns:minmax(36mm,1.4fr) 1fr 11mm 14mm"><div class="h"></div><div class="h"></div><div class="h n">% TE²</div><div class="h n">Active</div>${top.map((x, q) =>
        `<div class="l">${esc(x.n)}</div>${dv(x.rc, tmax, q === 0)}<div class="n">${f(x.rc, 1)}</div><div class="n">${x.a}</div>`).join('') || '<div class="l">No active risk</div>'}</div></div>
    <div>${sub('Top stock-specific risk', '% of TE²')}<div class="bars" style="grid-template-columns:minmax(32mm,1.6fr) 1fr 11mm 13mm 14mm"><div class="h"></div><div class="h"></div><div class="h n">% TE²</div><div class="h n">Active %</div><div class="h n">Spec. σ %</div>${m.spec_top.map((x, q) =>
        `<div class="l">${esc(x.name)}</div>${pb(x.rc, smax, q === 0)}<div class="n">${f(x.rc, 1)}</div><div class="n">${fs(x.a, 2)}</div><div class="n">${f(x.s, 0)}</div>`).join('')}</div></div></div>
    ${attr}`;
}

function pageLiquidity(lim) {
  const k = A.kpi, R = A.rows, bk = A.buckets, nmax = Math.max(1, ...bk.map((b) => b.w)), part = Math.round(A.params.part * 100), c = A.liq_curve;
  later('r_liq', LineChart, { x: c.d.map((d) => d + 'd'), base: 0, tfmt: (v) => v.toFixed(0) + '%', series: [{ name: 'Completed', color: '--accent', data: c.done, width: 1.8, fill: true }] });
  const LIM = lim || 30, ord = R.code.map((_, i) => i).sort((x, y) => Math.abs(R.w[y]) - Math.abs(R.w[x])), show = ord.slice(0, LIM), rest = ord.slice(LIM);
  const restW = rest.reduce((q, i) => q + Math.abs(R.w[i]), 0);
  const dd = (d) => (d == null ? '60+' : d);
  const m = A.fm, notes = [
    `Data as of ${A.asof}. Prices, turnover and fundamentals are from BloombergDB.${A.unknown && A.unknown.length ? ` Names excluded for lack of data: ${esc(A.unknown.slice(0, 10).join(', '))}.` : ''}`,
    'Performance is a simulation that assumes the current shares were held throughout the period; it excludes rebalancing, trading costs and dividends. It is not a track record and does not indicate future results.',
    A.bench_has_w ? (A.bench_group === 'Index' ? `The benchmark is ${esc(A.bench_name)} (actual index series). Sector and factor comparisons use its current constituent weights.` : `The benchmark ${esc(A.bench_name)} is not an official index; it is synthesized from stock prices assuming the current constituent weights were held throughout.`)
      : `${esc(A.bench_name)} has no constituent weights, so sector, factor and risk-decomposition comparisons are made against ${esc(A.bench_w)}. Attribution is not shown.`,
    `Risk metrics use the sample covariance of the last ${A.params.lookback} business days.${m ? ` Factor risk decomposition and attribution use a factor model (estimated on ${m.n_days} business days, ${m.first} to ${m.last})${m.prelim ? ' and are indicative because the estimation window is short' : ''}.` : ''}`,
    `Execution cost is a rough estimate: spread/2 + ${A.params.impact_k} × daily σ × √(notional ÷ ADV). The coefficient is a common rule of thumb and is not calibrated to execution data. Days to complete assume trading at ${part}% of 20-day average daily turnover.`,
    A.short_hist && A.short_hist.length ? `For names listed during the period (${esc(A.short_hist.slice(0, 8).join(', '))}), the contribution before listing is taken as 0.` : '',
    A.equal ? 'No quantities were given, so equal weight is assumed.' : '',
  ].filter(Boolean);
  return `<div class="cols c2"><div>${sub('Liquidity &amp; execution cost', `participation ${part}%`)}${kv([['Wtd avg %ADV', f(k.padv_w, 2) + '%'], ['Median / max', `${f(k.padv_med, 1)}% / ${f(k.padv_max, 1)}%`], [`Names above participation rate`, `${k.n_over} / ${k.n}`], ['Completed on day 1', f(k.day1, 1) + '%'],
      ['Days to complete 90% / 100%', `${dd(k.days90)} / ${dd(k.days100)}`], ['Half spread', f(k.spread_bps, 2) + ' bp'], ['Market impact', f(k.impact_bps, 2) + ' bp'], ['Est. cost, total', `${f(k.cost_bps, 2)} bp · ${yen(k.cost_jpy)}`]])}</div>
    <div>${sub('%ADV distribution', '% of notional')}<div class="bars" style="grid-template-columns:16mm 1fr 10mm 9mm"><div class="h">%ADV</div><div class="h"></div><div class="h n">%</div><div class="h n">Names</div>${bk.map((b) => `<div class="l">${b.k}</div>${pb(b.w, nmax, b.w === nmax)}<div class="n">${f(b.w, 1)}</div><div class="n">${b.n}</div>`).join('')}</div>
      ${sub('Liquidation curve', 'cumulative completion')}${chartBox('r_liq', 26)}</div></div>
    ${sub('Holdings', rest.length ? `by weight · top ${LIM} of ${k.n} names${k.n > 20 ? ' · full list in the appendix' : ''}` : `by weight · all ${k.n} names`)}
    <table class="hold"><thead><tr><th class="l">Code</th><th class="l">Name</th><th class="l">Sector</th><th>Side</th><th>Shares</th><th>Notional (¥mn)</th><th class="cur">Weight %</th><th>Active</th><th>%ADV</th><th>Cost bp</th><th>β</th><th>Risk %</th><th>Contrib. pt</th></tr></thead><tbody>${show.map((i) =>
      `<tr><td class="l">${R.code[i]}</td><td class="l nm">${esc(R.name[i])}</td><td class="l sc">${esc(R.sector[i])}</td><td>${R.side[i] > 0 ? 'Buy' : 'Sell'}</td><td>${f(Math.abs(R.shares[i]), 0)}</td><td>${f(R.notional[i] / 1e6, 1)}</td><td class="b">${f(R.w[i], 2)}</td><td>${fs(R.aw[i], 2)}</td><td>${f(R.padv[i], 1)}</td><td>${f(R.cost[i], 1)}</td><td>${f(R.beta[i], 2)}</td><td>${f(R.rc[i], 1)}</td><td>${fs(R.contrib[i], 2)}</td></tr>`).join('')}
      ${rest.length ? `<tr class="total"><td class="l" colspan="6">Other ${rest.length} names</td><td>${f(restW, 2)}</td><td colspan="6"></td></tr>` : ''}</tbody></table>
    ${sub('Assumptions &amp; notes')}<ul class="notes">${notes.map((n) => `<li>${n}</li>`).join('')}</ul>`;
}

// Scenarios, tail risk and hedge (same numbers as the Risk tab)
function pageScenario() {
  const s = A.scen, k = A.kpi;
  if (!s) return '<div class="notes" style="list-style:none;padding:0">Scenario analysis is not available.</div>';
  const dr = s.drivers, max = Math.max(0.5, ...dr.map((d) => Math.abs(d.imp || 0))), top = dr.reduce((q, d) => (Math.abs(d.imp || 0) > Math.abs(q.imp || 0) ? d : q), dr[0] || {});
  const sc = `<table><thead><tr><th class="l">Driver</th><th>Shock</th><th class="l" style="width:34mm">Basket impact</th><th class="cur">Basket %</th><th>P&amp;L</th><th>Active pt</th><th>Ex-market %</th><th>t-stat</th></tr></thead><tbody>${dr.map((d) =>
    `<tr><td class="l">${esc(d.name)}</td><td>${d.shock}</td><td>${dv(d.imp, max, d === top)}</td><td class="b">${fs(d.imp, 2)}</td><td>${yen(d.imp_jpy)}</td><td>${fs(d.act, 2)}</td><td>${d.imp_x == null ? '–' : fs(d.imp_x, 2)}</td><td>${f(d.t, 1)}</td></tr>`).join('')}</tbody></table>`;
  const v = s.var, w = v.worst || [];
  const tail = kv([['Parametric VaR 95% (1d)', `${f(k.var95_pct, 2)}% · ${yen(k.var95)}`], ['Historical VaR 95% (1d)', `${f(v.hist95, 2)}% · ${yen(v.hist95_jpy)}`], ['Expected shortfall 95% (1d)', `${f(v.es95, 2)}% · ${yen(v.es95_jpy)}`]]
    .concat(w.map((x) => [`Worst ${x.k}-day run`, `${f(x.v, 2)}% · ${x.k > 1 ? x.d0 + ' to ' : ''}${x.d1}`])));
  const wd = `<table><thead><tr><th class="l">Date</th><th>${esc(s.bench)}</th><th class="cur">Basket</th><th>Active</th></tr></thead><tbody>${s.worst.map((x) =>
    `<tr><td class="l">${x.d}</td><td>${fs(x.b, 2)}</td><td class="b">${fs(x.p, 2)}</td><td>${fs(x.a, 2)}</td></tr>`).join('')}</tbody></table>`;
  const hd = s.hedge.length ? `<table><thead><tr><th class="l">Instrument</th><th>Hedge ratio</th><th class="cur">Futures notional</th><th>Vol before %</th><th>Vol after %</th><th>R²</th></tr></thead><tbody>${s.hedge.map((h) =>
    `<tr><td class="l">${esc(h.name)}</td><td>${f(h.ratio, 2)}</td><td class="b">${h.notional < 0 ? 'Short' : 'Long'} ${yen(Math.abs(h.notional))}</td><td>${f(h.vol_before, 1)}</td><td>${f(h.vol_after, 1)}</td><td>${f(h.r2, 2)}</td></tr>`).join('')}</tbody></table>` : '<div class="notes" style="list-style:none;padding:0">No hedge instrument series available.</div>';
  const lg = s.legs, legs = lg ? `${sub('Long / short legs', 'vs TOPIX')}${kv([['Beta long / short', `${f(lg.beta_long, 2)} / ${f(lg.beta_short, 2)}`], ['Volatility long / short', `${f(lg.vol_long, 1)}% / ${f(lg.vol_short, 1)}%`], ['Correlation between legs', f(lg.corr, 2)],
    ['Net beta (per unit of gross)', fs(lg.net_beta, 3)], ['Long / short notional', `${yen(lg.long_jpy)} / ${yen(lg.short_jpy)}`], ['Beta-neutral short notional', lg.neutral_short_jpy == null ? '–' : `${yen(lg.neutral_short_jpy)} (${f(lg.neutral_ratio, 2)}× long)`]])}` : '';
  return `${sub('Scenarios', `impact of a standard shock to each driver · historical beta of the current holdings, last ${s.n} business days · red = largest`)}${sc}
    <div class="cols c2"><div>${sub('Tail risk', `last ${v.n} business days`)}${tail}</div><div>${sub(`Worst ${esc(s.bench)} days`, 'daily return %')}${wd}</div></div>
    ${sub('Hedge with index futures', `minimum-variance hedge ratio · notional for the current gross of ${yen(k.gross)}`)}${hd}
    ${lg ? `<div class="cols c2"><div>${legs}</div><div></div></div>` : ''}
    ${sub('How to read this page')}<ul class="notes">
      <li>Scenario impact = beta × shock. Beta is the slope of a regression of the basket's daily return (current weights held fixed) on the driver's daily change; US drivers use the previous US session. "Active" is the same for the return versus the benchmark; "Ex-market" is the slope when TOPIX is included as a second regressor.</li>
      <li>It is a read-out of historical sensitivity, not a forecast. A t-statistic below 2 in absolute value means the sensitivity is not statistically reliable.</li>
      <li>Historical VaR and expected shortfall come from the same ${v.n} daily returns; parametric VaR assumes a normal distribution.</li>
      <li>Hedge ratio = cov(basket, index) ÷ var(index) on daily returns. Index returns stand in for futures: basis, roll and margin are ignored.</li></ul>`;
}

// Appendix: every holding, PER rows a page
const PER = 45;
function pageAppendix(from) {
  const R = A.rows, k = A.kpi, ord = R.code.map((_, i) => i).sort((x, y) => Math.abs(R.w[y]) - Math.abs(R.w[x])), show = ord.slice(from, from + PER);
  return `${sub('All holdings', `by weight · ${from + 1}–${from + show.length} of ${k.n}`)}
    <table class="hold"><thead><tr><th class="l">Code</th><th class="l">Name</th><th class="l">Sector</th><th>Side</th><th>Shares</th><th>Notional (¥mn)</th><th class="cur">Weight %</th><th>Active</th><th>%ADV</th><th>Cost bp</th><th>β</th><th>Risk %</th><th>Contrib. pt</th></tr></thead><tbody>${show.map((i) =>
      `<tr><td class="l">${R.code[i]}</td><td class="l nm">${esc(R.name[i])}</td><td class="l sc">${esc(R.sector[i])}</td><td>${R.side[i] > 0 ? 'Buy' : 'Sell'}</td><td>${f(Math.abs(R.shares[i]), 0)}</td><td>${f(R.notional[i] / 1e6, 1)}</td><td class="b">${f(R.w[i], 2)}</td><td>${fs(R.aw[i], 2)}</td><td>${f(R.padv[i], 1)}</td><td>${f(R.cost[i], 1)}</td><td>${f(R.beta[i], 2)}</td><td>${f(R.rc[i], 1)}</td><td>${fs(R.contrib[i], 2)}</td></tr>`).join('')}</tbody></table>`;
}

function render() {
  const pages = [['Overview', pageOverview], ['Holdings &amp; exposure', pageExposure], ['Risk &amp; attribution', pageRisk], ['Scenarios &amp; hedge', pageScenario], ['Liquidity, cost &amp; holdings', pageLiquidity]];
  if (JOB.pitch) pages.unshift(['The case', pagePitch]);
  const P0 = JOB.pitch ? 1 : 0, liqIdx = pages.length - 1, MAXAPP = 12;
  // Appendix with every holding when the basket is too long for the table on the liquidity page (up to MAXAPP pages)
  if (A.kpi.n > 20) for (let from = 0, q = 0; from < A.kpi.n && q < MAXAPP; from += PER, q++) pages.push([`Appendix — holdings${A.kpi.n > PER ? ` (${q + 1})` : ''}`, ((f0) => () => pageAppendix(f0))(from)]);
  NPAGES = pages.length;
  const meta = `${esc(NAME)} | As of ${A.asof} | Bench ${esc(A.bench_name)}`;
  const wrap = (p, i, arg) => `<div class="ph"><span class="t">${p[0]}</span><span class="m">${meta}</span></div>${p[1](arg)}
    <div class="pf"><span>Produced with EquityLab. Figures are estimates; see "Assumptions &amp; notes" on page ${liqIdx + 1}.</span><span class="n">${i + 1} / ${pages.length}</span></div>`;
  $('#pages').innerHTML = pages.map((p, i) => `<section class="page">${wrap(p, i)}</section>`).join('');
  // On pages with a table, shrink the table to the rows that fit (page 2 = top holdings, last page = holdings; the remainder becomes "Other n names")
  const pgs = document.querySelectorAll('.page');
  for (const [pi, start, min] of [[1 + P0, 10, 3], [liqIdx, 30, 5]]) {
    const pg = pgs[pi];
    for (let lim = start, tries = 0; pg.scrollHeight > pg.clientHeight + 2 && lim > min && tries < 6; tries++) {
      const tr = pg.querySelector('tbody tr'), rh = tr ? tr.getBoundingClientRect().height || 18 : 18;
      lim = Math.max(min, lim - Math.ceil((pg.scrollHeight - pg.clientHeight) / rh));
      pg.innerHTML = wrap(pages[pi], pi, lim);
    }
  }
  for (const [id, [K, data]] of charts) { const el = document.getElementById(id); if (el) if (K === LineChart) Charts.line(el, data); else new K(el).set(data); }
  // Does any page overflow? (overflow gets cut off in print.) Exposed as an attribute so it can be detected during development
  document.querySelectorAll('.page').forEach((p, i) => { if (p.scrollHeight > p.clientHeight + 2) { p.dataset.overflow = String((i + 1) * 10000 + p.scrollHeight - p.clientHeight); console.warn('page overflow', i + 1, p.dataset.overflow); } });
  document.body.dataset.ready = '1';
}
function fail(msg) { $('#pages').innerHTML = `<div class="err">${esc(msg)}</div>`; $('#rstat').textContent = ''; }

async function main() {
  const qs = new URLSearchParams(location.search);
  try {
    if (qs.get('token')) JOB = await (await fetch('api/report/req?token=' + encodeURIComponent(qs.get('token')))).json();
    else if (qs.get('open')) {      // e.g. report.html?open=core10&bench=syn:t100&period=126 opens a saved basket straight into the report
      const bk = await (await fetch('api/basket?id=' + encodeURIComponent(qs.get('open')))).json(), k = bk.unit === 'jpy' ? 1e6 : 1;
      JOB = { name: bk.name, req: { positions: bk.positions.map((p) => { const v = parseFloat(String(p[1]).replace(/,/g, '')); return [p[0], isFinite(v) ? v * k : null]; }), unit: bk.unit,
        notional: (+qs.get('notional') || 1000) * 1e6, bench: qs.get('bench') || 'TPX Index', period: qs.get('period') == null ? 252 : +qs.get('period'), part: +qs.get('part') || 0.1 } };
    } else JOB = JSON.parse(localStorage.getItem('equitylab-basket-report') || 'null');
  } catch (e) { JOB = null; }
  if (!JOB || JOB.error || !JOB.req) return fail('Nothing to report. Open this page with the "Report" button in EquityLab.');
  NAME = JOB.name || 'Basket';
  let res;
  try { res = await (await fetch('api/analyze', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(JOB.req) })).json(); }
  catch (e) { return fail('Cannot connect to the server.'); }
  if (res.error) return fail('Error: ' + res.error);
  if (res.empty) return fail('The basket is empty.');
  A = res; document.title = `${NAME}_${A.asof}`;
  render();
  $('#rstat').textContent = `${NAME} · as of ${A.asof} · A4 portrait, ${NPAGES} pages`;
  $('#btnPrint').onclick = () => window.print();
  $('#btnPdf').onclick = async () => {
    const b = $('#btnPdf'); b.disabled = true; b.textContent = 'Creating PDF …';
    try {
      const r = await fetch('api/report/pdf', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: NAME, req: JOB.req, pitch: JOB.pitch || null }) });
      if (!r.ok) throw new Error((await r.json()).error || 'Could not create the PDF');
      const a = document.createElement('a'); a.href = URL.createObjectURL(await r.blob()); a.download = `${NAME}_${A.asof}.pdf`; a.click(); URL.revokeObjectURL(a.href);
    } catch (e) { alert(e.message + '\nYou can also save as PDF via "Print".'); }
    b.disabled = false; b.textContent = 'Save PDF';
  };
}
main();
