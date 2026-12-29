/* Overview tab: the stock on one page — snapshot, price, earnings, guidance, profitability, balance sheet, cash flow, segments.
   Loaded before app.js; uses its helpers ($, F, D, ST, esc, legend, cut, priceChart, stat, screenData, typeEn, fcTitle, fcYear). */
'use strict';
function finUnit() {                                      // one unit for every yen amount of a stock: ¥mn for small companies, ¥bn otherwise
  const an = D.fin.annual || [], st = ((D.ar || {}).stm || {}).years || [];
  const top = Math.max(0, ...an.map(a => Math.abs(a.sales || 0)), ...st.map(a => Math.abs(a.sales || a.assets || 0)));
  const small = top < 2e10, div = small ? 1e6 : 1e9;
  return { un: small ? '¥mn' : '¥bn', M: v => v == null ? '–' : (v / div).toLocaleString('en-US', small ? { maximumFractionDigits: 0 } : { minimumFractionDigits: 1, maximumFractionDigits: 1 }) };
}
const fyLab = fy => fy ? fy.slice(2, 4) + '/' + fy.slice(5, 7) : '';
const xn = (v, d = 2) => v == null ? '–' : v.toFixed(d) + '×';
const avgOf = a => { const v = a.filter(u => u != null); return v.length ? v.reduce((p, q) => p + q, 0) / v.length : null; };

function dupont() {                                       // net margin × asset turnover × leverage, from the earnings summaries; else from the annual reports
  const an = D.fin.annual || [], st = ((D.ar || {}).stm || {}).years || [];
  if (an.filter(a => a.ta && a.eq).length >= 2) return an.map((a, i) => { const p = an[i - 1], ta = p && p.ta ? (a.ta + p.ta) / 2 : a.ta, eq = p && p.eq ? (a.eq + p.eq) / 2 : a.eq;
    return { fy: a.fy, roe: a.np != null && eq > 0 ? a.np / eq : null, net_m: a.np != null && a.sales ? a.np / a.sales : null, turnover: a.sales != null && ta ? a.sales / ta : null, leverage: ta && eq > 0 ? ta / eq : null }; });
  return st.map(y => ({ fy: y.fy, roe: y.roe, net_m: y.net_m, turnover: y.turnover, leverage: y.leverage }));
}

function ovPoints(ctx) {                                  // plain statements of what the figures say; nothing here is a view
  const { k, f, fc, an, sl, sp, trackNow, M, un } = ctx, out = [], last = an[an.length - 1], prev = an[an.length - 2];
  const add = (cls, t) => out.push(`<li class="${cls}">${t}</li>`);
  if (fc && fc.kind !== 'consensus' && fc.latest.op != null && last && last.op > 0) { const g = fc.latest.op / last.op - 1; add(g >= 0 ? 'up' : 'dn', `The company forecasts operating profit of ${F.yen(fc.latest.op)} for the year to ${fc.fy.slice(0, 7)}, ${F.spct(g)} on the last year.`); }
  if (trackNow && trackNow.n) add(trackNow.up >= trackNow.down ? 'up' : 'dn', `This year's ${trackNow.basis === 'op' ? 'operating profit' : 'net income'} forecast has been changed ${trackNow.n} time${trackNow.n === 1 ? '' : 's'}: raised ${trackNow.up}, cut ${trackNow.down}.`);
  if (fc && fc.progress && fc.progress.op != null) { const avg = avgOf((fc.past || []).map(p => p.op)); add(avg == null ? '' : fc.progress.op >= avg ? 'up' : 'dn', `At ${fc.progress.q}, operating profit is ${F.pct(fc.progress.op, 0)} of the full-year forecast` + (avg != null ? `; at the same point of the last ${fc.past.filter(p => p.op != null).length} years it was ${F.pct(avg, 0)} of the result on average.` : '.')); }
  if (last && prev && last.op != null && prev.op != null && last.sales && prev.sales) { const a = last.op / last.sales, b = prev.op / prev.sales; add(a >= b ? 'up' : 'dn', `Operating margin was ${F.pct(a)} in the last year against ${F.pct(b)} the year before; sales ${F.spct(last.sales_yoy)}.`); }
  if (sl && sl.net_cash != null && k.mcap) add(sl.net_cash >= 0 ? 'up' : '', sl.net_cash >= 0 ? `Net cash of ${F.yen(sl.net_cash)} equals ${F.pct(sl.net_cash / k.mcap, 0)} of the market capitalisation.` : `Net debt is ${F.yen(-sl.net_cash)}, ${xn(sl.net_de)} equity.`);
  if (sl && sl.returned != null && sl.np > 0) add('', `Returned ${F.yen(sl.returned)} to shareholders in the year to ${sl.fy.slice(0, 7)} (dividends ${F.yen(sl.div_paid)}, buybacks ${F.yen(sl.buyback)}), ${F.pct(sl.payout_total, 0)} of net income.`);
  if (sp) add(sp.pct <= 0.3 ? 'up' : sp.pct >= 0.7 ? 'dn' : '', `P/E of ${F.x(sp.now)} is at the ${F.pct(sp.pct, 0)} point of its range over the last five years (mean ${F.x(sp.mean)}).`);
  const rx = (f.reactions || []).slice(-1)[0];
  if (rx && rx.x1 != null) add(rx.x1 >= 0 ? 'up' : 'dn', `After the last results (${rx.disc}) the stock moved ${F.spct(rx.x1)} against TOPIX in the next session.`);
  return out;
}

function tabOverview(c) {
  const d = D, k = d.kpi, sd = d.sd, x = cut(d.cal), f = d.fin, fc = f.forecast, ar = d.ar || {}, an = f.annual || [], qs = f.quarterly || [], az = f.analyst && (f.analyst.dates || []).length ? f.analyst : null;
  const stm = ar.stm || {}, sy = stm.years || [], sl = sy[sy.length - 1], last = an[an.length - 1], { un, M } = finUnit();
  const track = f.track || [], trackNow = fc ? track.find(t => t.fy === fc.fy) : null;
  const pe = d.val.pe_f.some(v => v != null) ? d.val.pe_f : d.val.pe_a, sp = stat(pe.slice(-1260));
  const ret = Object.entries(k.ret).map(([p, r]) => { const diff = r.stock != null && r.topix != null ? r.stock - r.topix : null; return `<tr><td class="l">${p}</td><td class="${F.cls(r.stock)}">${F.spct(r.stock)}</td><td>${F.spct(r.topix)}</td><td class="${F.cls(diff)}">${F.spct(diff)}</td></tr>`; }).join('');
  const disc = d.disc.filter(r => r.lang !== 'en').slice(0, 8).map(r => `<tr><td class="l">${r.d}</td><td class="l"><span class="pill">${typeEn(r.type)}</span></td><td class="wrap">${esc(r.title)}</td></tr>`).join('');
  const hasFin = an.length || sy.length;

  /* snapshot */
  const cagr = an.length >= 4 && an[an.length - 4].sales > 0 && last.sales > 0 ? Math.pow(last.sales / an[an.length - 4].sales, 1 / 3) - 1 : null;
  const opfg = fc && fc.latest.op != null && last && last.op > 0 ? fc.latest.op / last.op - 1 : null;
  const r3 = k.ret['3M'], rel3 = r3 && r3.stock != null && r3.topix != null ? r3.stock - r3.topix : null;
  const ebitda = last && last.op != null && sl && sl.dep != null ? last.op + sl.dep : null, ev = k.mcap != null && sl && sl.net_cash != null ? k.mcap - sl.net_cash : null;
  const prog = fc && fc.progress && fc.progress.op != null ? fc.progress.op - (avgOf((fc.past || []).map(p => p.op)) ?? fc.progress.op) : null;
  const sg = v => F.spct(v), pc = v => F.pct(v);
  const mrow = (label, val, cls, sk, lowBetter, title) => `<div class="mrow" title="${esc(title || '')}"><span>${label}</span><b class="${cls || ''}">${val}</b>${sk ? `<div class="pbar" data-sk="${sk}" data-low="${lowBetter ? 1 : 0}"></div>` : '<div></div>'}</div>`;
  const blocks = [
    ['Growth', [mrow('Sales, last year', sg(last && last.sales_yoy), F.cls(last && last.sales_yoy), 'sales_yoy'), mrow('Operating profit, last year', sg(last && last.op_yoy), F.cls(last && last.op_yoy), 'op_yoy'),
      mrow(fc && fc.kind === 'consensus' ? 'OP, consensus on last year' : 'OP forecast on last year', sg(opfg), F.cls(opfg), 'op_fg'), mrow('Sales, 3-year annual rate', sg(cagr), F.cls(cagr))]],
    ['Profitability', [mrow('Operating margin', pc(k.opm), '', 'opm'), mrow('ROE', pc(k.roe), '', 'roe'), mrow('ROIC', pc(sl && sl.roic), '', '', 0, 'Operating profit after tax over average equity plus debt, last annual report'), mrow('Gross margin', pc(sl && sl.gross_m))]],
    ['Balance sheet', [mrow('Equity ratio', pc(last && last.eq_ratio != null ? last.eq_ratio : sl && sl.eq_ratio), '', 'eq_ratio'),
      mrow(sl && sl.net_cash != null && sl.net_cash < 0 ? 'Net debt' : 'Net cash', sl && sl.net_cash != null ? F.yen(Math.abs(sl.net_cash)) : '–', '', '', 0, 'Cash and short-term securities less loans and bonds, last annual report'),
      mrow('Net debt / equity', xn(sl && sl.net_de), '', '', 0, 'Negative when cash exceeds debt'), mrow('Net cash / market cap', pc(sl && sl.net_cash != null && k.mcap ? sl.net_cash / k.mcap : null))]],
    ['Cash flow and returns', [mrow('Free cash flow', sl && sl.fcf != null ? F.yen(sl.fcf) : '–', F.cls(sl && sl.fcf), '', 0, 'Operating cash flow less capital expenditure, last annual report'),
      mrow('FCF yield', pc(sl && sl.fcf != null && k.mcap ? sl.fcf / k.mcap : null)), mrow('Returned / net income', F.pct(sl && sl.payout_total, 0), '', '', 0, 'Dividends paid plus buybacks, over net income'), mrow('Dividend yield', F.pct(k.dy, 2), '', 'dy')]],
    ['Valuation', [mrow('P/E', F.x(k.per), '', 'per', 1, k.per_basis || ''), mrow('P/E in its 5-year range', sp ? F.pct(sp.pct, 0) : '–', '', '', 0, 'Share of days on which the multiple was at or below today\'s'), mrow('P/B', F.x(k.pbr, 2), '', 'pbr', 1),
      mrow('EV / EBITDA', ev != null && ebitda > 0 ? F.x(ev / ebitda) : '–', '', '', 0, 'Market cap less net cash, over operating profit plus depreciation of the last year')]],
    ['Momentum', [mrow('3 months against TOPIX', sg(rel3), F.cls(rel3), 'r3m'), mrow('Forecast changes this year', trackNow ? `↑${trackNow.up} ↓${trackNow.down}` : '–', trackNow ? F.cls(trackNow.up - trackNow.down) : ''),
      mrow('Progress against the usual', prog == null ? '–' : (prog > 0 ? '+' : prog < 0 ? '−' : '') + Math.abs(prog * 100).toFixed(0) + 'pt', F.cls(prog), '', 0, 'Share of the forecast earned so far, less the average share at this quarter in past years'), mrow('Reported shorts', F.pct(k.short_total, 2), '', 'short', 1)]]];
  const points = hasFin ? ovPoints({ k, f, fc, an, sl, sp, trackNow, M, un }) : [];

  /* guidance */
  const tr = track.slice().reverse().map(t => { const b = t.basis, a = t[b + '_act'], f0 = t[b + '_first'], miss = a != null && f0 ? a / Math.abs(f0) - f0 / Math.abs(f0) : null;
    return `<tr><td class="l">${t.fy.slice(0, 7)}</td><td>${M(f0)}</td><td>${M(t[b + '_last'])}</td><td>${a == null ? '<span class="mute">running</span>' : M(a)}</td><td class="${F.cls(miss)}">${F.spct(miss)}</td><td><span class="pos">↑${t.up}</span> <span class="neg">↓${t.down}</span></td></tr>`; }).join('');
  const pbar = (label, v, key) => { const avg = fc ? avgOf((fc.past || []).map(p => p[key])) : null;
    return `<tr><td class="l">${label}</td><td>${F.pct(v, 0)}</td><td style="width:50%"><div class="bar mk"><i style="width:${Math.max(0, Math.min(100, (v || 0) * 100))}%"></i>${avg != null ? `<em style="left:${Math.max(0, Math.min(100, avg * 100))}%"></em>` : ''}</div></td><td class="mute">${avg != null ? 'usual ' + F.pct(avg, 0) : ''}</td></tr>`; };
  const qy = Object.fromEntries(qs.map(q => [q.disc, q]));
  const rx = (f.reactions || []).slice(-8).reverse(), rxAll = (f.reactions || []).filter(r => r.x1 != null);
  const rxr = rx.map(r => { const q = qy[r.disc]; return `<tr><td class="l">${r.disc} <span class="mute">${r.time || ''}</span></td><td class="l">${fyLab(r.fy)} ${r.q}</td><td class="${F.cls(q && q.op_yoy)}">${F.spct(q && q.op_yoy)}</td><td class="${F.cls(r.r1)}">${F.spct(r.r1)}</td><td class="${F.cls(r.x1)}">${F.spct(r.x1)}</td><td class="${F.cls(r.x5)}">${F.spct(r.x5)}</td></tr>`; }).join('');

  /* statements */
  const yh = sy.map(y => `<th>${fyLab(y.fy)}</th>`).join(''), srow = (label, fn, cls) => `<tr><td class="l">${label}</td>${sy.map(y => { const v = fn(y); return `<td class="${cls ? cls(y) : ''}">${v}</td>`; }).join('')}</tr>`;
  const sh = ar.seg_hist || { years: [], rows: [] }, segLast = sh.years.length - 1;
  const segKey = sh.rows.some(r => r.sales[segLast] != null) ? 'sales' : 'profit', segTot = sh.rows.reduce((a, r) => a + Math.max(0, r[segKey][segLast] || 0), 0);
  const segRows = sh.rows.filter(r => r.sales[segLast] != null || r.profit[segLast] != null).map(r => { const s1 = r.sales[segLast], s0 = r.sales[segLast - 1], p1 = r.profit[segLast], g = s1 != null && s0 > 0 ? s1 / s0 - 1 : null;
    return `<tr><td class="l el" style="max-width:190px" title="${esc(r.name)}">${esc(r.name)}</td><td>${M(s1)}</td><td>${segTot && r[segKey][segLast] > 0 ? F.pct(r[segKey][segLast] / segTot, 0) : '–'}</td><td class="${F.cls(g)}">${F.spct(g)}</td><td>${M(p1)}</td><td>${p1 != null && s1 ? F.pct(p1 / s1) : '–'}</td></tr>`; }).join('');
  const SEGC = [c.a, c.c2, c.c3, c.c4, c.c5, c.c6, c.b, c.warn];

  $('#body').innerHTML = `
    ${hasFin ? `<div class="card"><h3>Snapshot <small>latest figures · the marker shows where the stock stands in its sector (<span id="snsec">${esc(d.meta.sector || '')}</span>), right = better</small></h3>
      <div class="snap">${blocks.map(([name, rows]) => `<div><h4>${name}</h4>${rows.join('')}</div>`).join('')}</div>
      ${points.length ? `<ul class="points">${points.join('')}</ul>` : ''}</div>` : ''}
    <div class="card s8"><h3>Price <small>split-adjusted close, TOPIX rebased to the first day shown; ▼ earnings announcements</small></h3>${legend([[d.code, c.a], ['TOPIX', c.b]])}<canvas id="c1"></canvas><canvas id="c2"></canvas></div>
    <div class="card s4"><h3>Returns <small>to ${k.date}, price return</small></h3><table><tr><th class="l">Period</th><th>${d.code}</th><th>TOPIX</th><th>Relative</th></tr>${ret}</table>
      <h3 style="margin-top:14px">${fcTitle(fc)} ${fc ? `<small>${fcYear(fc)}, as of ${fc.latest.disc}</small>` : ''}</h3>
      ${fc ? `<dl class="kv"><dt>Sales</dt><dd>${F.yen(fc.latest.sales)}</dd><dt>Operating profit</dt><dd>${F.yen(fc.latest.op)}</dd><dt>Net income</dt><dd>${F.yen(fc.latest.np)}</dd><dt>EPS</dt><dd>¥${F.n(fc.latest.eps, 1)}</dd><dt>Dividend per share</dt><dd>${fc.dps != null ? '¥' + F.n(fc.dps, 1) : '–'}</dd>
        ${fc.target != null ? `<dt>Target price, analysts</dt><dd>¥${F.px(fc.target)} · ${F.n(fc.analysts)}</dd>` : ''}</dl>` : '<p class="sub">No current forecast in the data.</p>'}</div>
    ${az ? `<div class="card"><h3>Analysts and earnings <small>consensus for the current fiscal year, weekly, to ${az.asof || '–'} · Bloomberg</small></h3>
      <div class="three">
        <div><dl class="kv"><dt>Consensus EPS</dt><dd>${az.eps_now != null ? '¥' + F.n(az.eps_now, 1) : '–'} · ${F.n(az.n_now, 0)} analysts</dd>
          <dt>Revision, 4 weeks</dt><dd class="${F.cls(az.rev4)}">${F.spct(az.rev4, 1)}</dd><dt>Revision, 13 weeks</dt><dd class="${F.cls(az.rev13)}">${F.spct(az.rev13, 1)}</dd>
          <dt>Target price</dt><dd>${az.tp_now != null ? '¥' + F.px(az.tp_now) : '–'} <span class="${F.cls(az.tp_up)}">${F.spct(az.tp_up, 0)}</span></dd>
          <dt>Target price, 13 weeks</dt><dd class="${F.cls(az.tp_rev13)}">${F.spct(az.tp_rev13, 1)}</dd>
          <dt title="5 = buy, 1 = sell">Rating (1–5)</dt><dd>${F.n(az.rating_now, 2)}${az.rating_chg13 ? ` <span class="${F.cls(az.rating_chg13)}">${az.rating_chg13 > 0 ? '+' : '−'}${Math.abs(az.rating_chg13).toFixed(2)}</span>` : ''}</dd>
          <dt>Last announcement</dt><dd>${az.last_earn ? `${az.last_earn.date} ${az.last_earn.time}` : '–'}</dd>
          <dt title="${az.next_earn ? esc(az.next_earn.basis) : ''}">Next announcement</dt><dd>${az.next_earn ? (az.next_earn.basis.startsWith('estimated') ? '≈ ' : '') + az.next_earn.date : '–'}</dd></dl></div>
        <div><h3 class="mini">Consensus EPS <span style="color:${c.c2}">and target price (right)</span></h3><canvas id="oa1"></canvas></div>
        <div><h3 class="mini">Earnings against the consensus before them</h3><table><tr><th class="l">Announced</th><th class="l">Period</th><th>EPS</th><th>Expected</th><th>Surprise</th></tr>
          ${(az.surprises || []).slice().reverse().map(e => `<tr><td class="l">${e.date}</td><td class="l">${esc(e.period)}</td><td>${F.n(e.actual, 1)}</td><td>${e.est != null ? F.n(e.est, 1) : '–'}</td><td class="${F.cls(e.surprise)}">${F.spct(e.surprise, 0)}</td></tr>`).join('')}</table></div>
      </div></div>` : ''}
    ${hasFin ? `
    <div class="card s6"><h3>Earnings by year <small>${un}${fc && fc.kind !== 'consensus' ? ' · the last bar is the company forecast' : ''}</small></h3>${legend([['Sales', c.b], ['Operating profit', c.a], ['Operating margin (right)', c.c2]])}<canvas id="o2"></canvas></div>
    <div class="card s6"><h3>Earnings by quarter <small id="o3t"></small></h3>${legend([['<span id="o3l">Operating profit</span>', c.a], ['Change on a year earlier (right, capped at ±100%)', c.c2]])}<canvas id="o3"></canvas></div>
    <div class="card s6"><h3>Guidance <small>${fc && fc.kind === 'consensus' ? 'consensus' : 'company forecasts'}, ${un}</small></h3>
      ${fc && fc.progress ? `<table>${pbar('Sales, ' + fc.progress.q, fc.progress.sales, 'sales')}${pbar('Operating profit', fc.progress.op, 'op')}${pbar('Net income', fc.progress.np, 'np')}</table>
        <p class="sub" style="margin-top:4px">Cumulative to ${fc.progress.end} over the latest full-year forecast. The tick is the average share of the full-year result reached at the same quarter in earlier years.</p>` : ''}
      ${tr ? `<div class="scroll" style="max-height:230px"><table><tr><th class="l">Year to</th><th>First forecast</th><th>Last forecast</th><th>Result</th><th>Result on first</th><th>Changes</th></tr>${tr}</table></div>
        <p class="sub" style="margin-top:4px">${track[0].basis === 'op' ? 'Operating profit' : 'Net income'}. A year's first forecast usually comes with the previous year's results.</p>` : '<p class="sub">No forecast history in the data.</p>'}</div>
    <div class="card s6"><h3>After earnings <small>price move from the last close before the announcement</small></h3>
      ${rxr ? `<table><tr><th class="l">Announced</th><th class="l">Period</th><th>Quarter OP, YoY</th><th>Next session</th><th>vs TOPIX</th><th>5 sessions vs TOPIX</th></tr>${rxr}</table>
        <p class="sub" style="margin-top:4px">${rxAll.length} announcements on record: up against TOPIX the next session ${rxAll.filter(r => r.x1 > 0).length} times, average absolute move ${F.pct(avgOf(rxAll.map(r => Math.abs(r.x1))))}. An announcement at or after the close counts from that day's close.</p>` : '<p class="sub">No announcement times in the data.</p>'}</div>
    <div class="card s6"><h3>ROE and its parts <small>ROE = net margin × asset turnover × leverage</small></h3>${legend([['ROE (left)', c.a], ['Net margin (left)', c.c2], ['Asset turnover (right)', c.c3], ['Leverage (right)', c.c4]])}<canvas id="o5"></canvas></div>
    <div class="card s6"><h3>Margins <small>share of sales${sy.length ? ' · gross margin and SG&A from the annual reports' : ''}</small></h3>${legend([['Gross', c.b], ['SG&A', c.c4], ['Operating', c.a], ['Net', c.c2]])}<canvas id="o6"></canvas></div>
    ${sy.length ? `
    <div class="card s6"><h3>Balance sheet <small>${un}, ${esc(stm.basis || '')} · annual reports to ${fyLab(sl.fy)}</small></h3>
      ${stm.financial ? '<p class="sub">Financial company: cash, debt and working capital are not comparable with other sectors and are left out.</p>' : legend([['Cash and securities', c.a], ['Receivables', c.c3], ['Inventories', c.c2], ['Property and equipment', c.c4], ['Intangibles', c.c5], ['Other', c.b]])}
      <canvas id="o7"></canvas><div class="scroll"><table><tr><th class="l"></th>${yh}</tr>
        ${stm.financial ? '' : srow('Net cash', y => M(y.net_cash), y => F.cls(y.net_cash)) + srow('Net debt / equity', y => xn(y.net_de)) + srow('Current ratio', y => xn(y.current))}
        ${srow('Equity ratio', y => F.pct(y.eq_ratio))}${stm.financial ? srow('Leverage', y => xn(y.leverage, 1)) : srow('Cash conversion cycle, days', y => F.n(y.ccc, 0)) + srow('&nbsp; receivables / inventories / payables', y => y.dso == null ? '–' : `${F.n(y.dso, 0)} / ${F.n(y.dio, 0)} / ${F.n(y.dpo, 0)}`)}
        ${srow('ROIC', y => F.pct(y.roic))}</table></div></div>
    <div class="card s6"><h3>Cash flow and shareholder returns <small>${un}</small></h3>${legend([['Operating cash flow', c.b], ['Free cash flow', c.a], ['Returned to shareholders', c.c2]])}<canvas id="o8"></canvas>
      <div class="scroll"><table><tr><th class="l"></th>${yh}</tr>${srow('Capital expenditure', y => M(y.capex))}${srow('Capex / depreciation', y => xn(y.capex_dep))}${srow('Dividends paid', y => M(y.div_paid))}${srow('Buybacks', y => M(y.buyback))}
        ${srow('Returned / net income', y => F.pct(y.payout_total, 0))}${srow('R&D / sales', y => F.pct(y.rd_r))}</table></div></div>` : `<div class="card"><p class="sub">No annual report in the EDINET database for this code: the balance sheet, cash flow items and segments are not available.</p></div>`}
    ${sh.rows.length ? `<div class="card s8"><h3>Segments <small>${segKey === 'sales' ? 'external sales' : esc(sh.profit || 'profit')} by year, ${un} · a renamed or reorganised segment starts a new series</small></h3>
      ${legend(sh.rows.slice(0, 8).map((r, i) => [esc(r.name), SEGC[i]]))}<canvas id="o9"></canvas>
      <div class="scroll"><table><tr><th class="l">Segment, ${fyLab(sh.years[segLast])}</th><th>Sales</th><th>Share</th><th>YoY</th><th>${esc((sh.profit || 'profit').replace(/^./, u => u.toUpperCase()))}</th><th>Margin</th></tr>${segRows}</table></div></div>` : ''}` : `<div class="card"><p class="sub">No earnings summaries or annual report for this listing (ETFs, REITs and some listings have none).</p></div>`}
    <div class="card ${hasFin && sh.rows.length ? 's4' : ''}"><h3>Supply and demand <small>details on the next tab</small></h3>
      <h3 class="mini">Margin balances, shares</h3>${legend([['Long (buy)', c.a], ['Short (sell)', c.neg]])}<canvas id="c4"></canvas></div>
    <div class="card"><h3>Latest disclosures <small>TDnet, to ${ST.tdnet || '–'}</small></h3><table>${disc || '<tr><td class="l mute">None</td></tr>'}</table></div>`;

  priceChart('#c1', c, 230);
  Charts.ts($('#c2'), { x, height: 70, fmtL: F.yen, series: [{ name: 'Turnover', data: cut(d.px.va), color: c.b, type: 'bar' }] });
  Charts.ts($('#c4'), { x, height: 140, fmtL: F.sh, zeroL: true, series: [{ name: 'Long', data: cut(sd.m_long), color: c.a, connect: true }, { name: 'Short', data: cut(sd.m_short), color: c.neg, connect: true }] });
  if (az && $('#oa1')) Charts.ts($('#oa1'), { x: az.dates, height: 170, fmtL: v => F.n(v, 0), fmtR: v => F.px(v), series: [{ name: 'Consensus EPS', data: az.eps, color: c.a, fmt: v => '¥' + F.n(v, 1) }, { name: 'Target price', data: az.tp, color: c.c2, axis: 'r', fmt: v => '¥' + F.px(v) }] });
  if (!hasFin) return;

  const fcBar = fc && fc.kind !== 'consensus' && last && fc.fy > last.fy && fc.latest.sales != null;
  const cats = an.map(a => fyLab(a.fy)).concat(fcBar ? [fyLab(fc.fy) + ' F'] : []), fade = an.map(() => 0).concat(fcBar ? [1] : []);
  Charts.cat($('#o2'), { cats, height: 230, fmt: M, bars: [{ name: 'Sales', data: an.map(a => a.sales).concat(fcBar ? [fc.latest.sales] : []), color: c.b, fade }, { name: 'Operating profit', data: an.map(a => a.op).concat(fcBar ? [fc.latest.op] : []), color: c.a, colorNeg: c.neg, fade }],
    line: { name: 'Operating margin', data: an.map(a => a.op != null && a.sales ? a.op / a.sales : null).concat(fcBar ? [fc.latest.op != null && fc.latest.sales ? fc.latest.op / fc.latest.sales : null] : []), color: c.c2, fmt: v => F.pct(v, 1) } });
  const qk = qs.some(q => q.op != null) ? 'op' : 'np', q12 = qs.slice(-12), cap = v => v == null ? null : Math.max(-1, Math.min(1, v));
  $('#o3t').textContent = `the quarter alone, ${un} · ${q12.length} quarters`; $('#o3l').textContent = qk === 'op' ? 'Operating profit' : 'Net income';
  Charts.cat($('#o3'), { cats: q12.map(q => fyLab(q.end)), height: 230, fmt: M, bars: [{ name: qk === 'op' ? 'Operating profit' : 'Net income', data: q12.map(q => q[qk]), color: c.a, colorNeg: c.neg }],
    line: { name: 'Change on a year earlier', data: q12.map(q => cap(q[qk + '_yoy'])), color: c.c2, fmt: v => F.spct(v, 0), zero: true } });
  const dp = dupont(), dx = dp.map(y => y.fy), p1 = v => F.pct(v, 1);
  Charts.ts($('#o5'), { x: dx, height: 220, fmtL: v => F.pct(v, 0), fmtR: v => xn(v, 1), zeroR: true, empty: 'Needs total assets and equity', series: [{ name: 'Leverage', data: dp.map(y => y.leverage), color: c.c4, axis: 'r', width: 1.2, connect: true, fmt: v => xn(v) },
    { name: 'Asset turnover', data: dp.map(y => y.turnover), color: c.c3, axis: 'r', width: 1.2, connect: true, fmt: v => xn(v) }, { name: 'Net margin', data: dp.map(y => y.net_m), color: c.c2, connect: true, fmt: p1 }, { name: 'ROE', data: dp.map(y => y.roe), color: c.a, width: 2, connect: true, fmt: p1 }] });
  const fys = [...new Set(an.map(a => a.fy).concat(sy.map(y => y.fy)))].sort(), am = Object.fromEntries(an.map(a => [a.fy, a])), sm = Object.fromEntries(sy.map(y => [y.fy, y]));
  const mg = (fa, fs) => fys.map(fy => { const a = am[fy], s = sm[fy]; return a && fa(a) != null ? fa(a) : s ? fs(s) : null; });
  Charts.ts($('#o6'), { x: fys, height: 220, fmtL: v => F.pct(v, 0), series: [{ name: 'Gross', data: fys.map(fy => sm[fy] ? sm[fy].gross_m : null), color: c.b, connect: true, fmt: p1 }, { name: 'SG&A', data: fys.map(fy => sm[fy] ? sm[fy].sga_r : null), color: c.c4, connect: true, fmt: p1 },
    { name: 'Net', data: mg(a => a.np != null && a.sales ? a.np / a.sales : null, s => s.net_m), color: c.c2, connect: true, fmt: p1 }, { name: 'Operating', data: mg(a => a.op != null && a.sales ? a.op / a.sales : null, s => s.op_m), color: c.a, width: 2, connect: true, fmt: p1 }] });
  if (sy.length) {
    const sc = sy.map(y => fyLab(y.fy)), other = y => y.assets == null ? null : Math.max(0, y.assets - ['cash', 'recv', 'inv', 'ppe', 'intang'].reduce((a, key) => a + (y[key] || 0), 0));
    Charts.cat($('#o7'), stm.financial ? { cats: sc, height: 200, fmt: M, bars: [{ name: 'Total assets', data: sy.map(y => y.assets), color: c.b }, { name: 'Equity', data: sy.map(y => y.equity), color: c.a }] }
      : { cats: sc, height: 200, fmt: M, stack: true, bars: [{ name: 'Cash and securities', data: sy.map(y => y.cash), color: c.a }, { name: 'Receivables', data: sy.map(y => y.recv), color: c.c3 }, { name: 'Inventories', data: sy.map(y => y.inv), color: c.c2 },
        { name: 'Property and equipment', data: sy.map(y => y.ppe), color: c.c4 }, { name: 'Intangibles', data: sy.map(y => y.intang), color: c.c5 }, { name: 'Other', data: sy.map(other), color: c.b }], line: { name: 'Equity ratio', data: sy.map(y => y.eq_ratio), color: c.warn, fmt: v => F.pct(v, 0), zero: true } });
    Charts.cat($('#o8'), { cats: sc, height: 200, fmt: M, bars: [{ name: 'Operating cash flow', data: sy.map(y => y.cfo), color: c.b }, { name: 'Free cash flow', data: sy.map(y => y.fcf), color: c.a, colorNeg: c.neg }, { name: 'Returned to shareholders', data: sy.map(y => y.returned), color: c.c2 }] });
  }
  if ($('#o9')) Charts.cat($('#o9'), { cats: sh.years.map(fyLab), height: 220, fmt: M, stack: true, bars: sh.rows.slice(0, 8).map((r, i) => ({ name: r.name, data: r[segKey], color: SEGC[i] })) });

  const code = d.code;
  screenData().then(t => {
    if (!D || D.code !== code || !$('#snsec')) return;
    const me = t.by.get(code), peers = me && me.sector && me.sector !== 'Not in TSE-33' ? t.list.filter(r => r.sector === me.sector) : [];
    if (peers.length < 5) { $('#snsec').textContent = 'no sector group'; return; }
    $('#snsec').textContent = `${me.sector}, ${peers.length} listings`;
    document.querySelectorAll('.pbar[data-sk]').forEach(el => {
      const key = el.dataset.sk, low = el.dataset.low === '1', mine = me[key], v = peers.map(r => r[key]).filter(u => u != null);
      if (mine == null || v.length < 5) return;
      const better = v.filter(u => (low ? u > mine : u < mine)).length / Math.max(1, v.length - 1), rank = v.filter(u => (low ? u < mine : u > mine)).length + 1;
      el.innerHTML = `<i style="left:${(Math.min(1, better) * 100).toFixed(1)}%"></i>`; el.title = `Rank ${rank} of ${v.length} in the sector · sector median ${SCOL[key] ? SCOL[key].f(median(v)) : ''}`;
    });
  }).catch(() => {});
}
