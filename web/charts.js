/* Canvas charts, no library.
   Charts.ts(canvas, {x, series, marks, hlines, fmtL, fmtR, rangeL, height})   time series on a shared index axis
     series type: line (default) | step | area | bar (colorNeg for bars below zero) | band (data = upper, lo = lower)
                  | candle (data = close, with o, h, l, up, down; drawn as a line when more than 320 bars are shown)
     hlines: [{v, color, label, dash, axis}]   horizontal reference lines
   Charts.cat(canvas, {cats, bars, line, fmt, height, stack})   grouped bars by category with an optional line (right axis);
                                                                stack: true piles the bars up (negatives pile downwards)
   Charts.spark(canvas, data, color)                            a line with no axes, for a table cell */
const Charts = (() => {
  const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const live = new Set();
  const tip = () => document.getElementById('tip') || document.body.appendChild(Object.assign(document.createElement('div'), { id: 'tip', hidden: true }));

  // Charts are drawn together at the end of the current task, before the browser paints: all heights are set first and all
  // widths read after that, so a page of eight charts costs one layout instead of eight.
  const queue = new Map();
  const height = cv => cv._cfg.o.height || (cv._cfg.kind === 'ts' ? 240 : 220);
  function later(cv, kind, o) {
    cv._cfg = { kind, o }; live.add(cv);
    if (!queue.size) queueMicrotask(flush);
    queue.set(cv, 1);
  }
  function flush() {
    const cvs = [...queue.keys()].filter(cv => cv.isConnected); queue.clear();
    for (const cv of cvs) cv.style.height = height(cv) + 'px';
    for (const cv of cvs) cv._w = cv.clientWidth || cv.parentElement.clientWidth || 600;
    for (const cv of cvs) (cv._cfg.kind === 'ts' ? drawTs : drawCat)(cv, cv._cfg.o);
  }

  function setup(cv, h) {
    const dpr = window.CHART_DPR || window.devicePixelRatio || 1, w = cv._w;       // the printed report sets CHART_DPR
    cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr);
    const g = cv.getContext('2d');
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, w, h);
    g.font = '11px "Segoe UI", system-ui, sans-serif';
    return { g, w, h };
  }

  function ticks(lo, hi, n) {
    if (!(hi > lo)) return [lo];
    const raw = (hi - lo) / n, p = Math.pow(10, Math.floor(Math.log10(raw))), m = raw / p;
    const step = (m >= 5 ? 10 : m >= 2 ? 5 : m >= 1 ? 2 : 1) * p, out = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) out.push(Math.abs(v) < step * 1e-9 ? 0 : v);
    return out;
  }

  function range(series, zero, base) {
    let lo = Infinity, hi = -Infinity;
    for (const s of series) for (const a of [s.data, s.h, s.l, s.lo]) if (a) for (const v of a) if (v != null) { if (v < lo) lo = v; if (v > hi) hi = v; }
    if (lo === Infinity) return null;
    if (base != null) { lo = Math.min(lo, base); hi = Math.max(hi, base); }
    else if (zero || series.some(s => s.type === 'bar' || s.type === 'area')) { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
    if (hi === lo) { hi += Math.abs(hi) * 0.1 || 1; lo -= Math.abs(lo) * 0.1 || 0; }
    const pad = (hi - lo) * 0.06;
    return [lo === 0 ? 0 : lo - pad, hi === 0 ? 0 : hi + pad];
  }

  function xTicks(x, width) {                              // as many labels as the width holds, nine at most
    const n = x.length, out = [];
    if (n < 2) return out;
    const years = (Date.parse(x[n - 1]) - Date.parse(x[0])) / 31557600000;
    const key = years > 3 ? d => d.slice(0, 4) : d => d.slice(0, 7);
    let prev = key(x[0]);
    for (let i = 1; i < n; i++) { const k = key(x[i]); if (k !== prev) { out.push([i, k]); prev = k; } }
    const keep = Math.ceil(out.length / Math.max(2, Math.min(9, Math.floor((width || 600) / 62))));
    return out.filter((_, j) => j % keep === 0);
  }

  // the crosshair is drawn over a copy of the finished chart, so moving the pointer does not redraw the series
  function hover(cv, i) {
    const g = cv.getContext('2d');
    if (!cv._snap) { const s = cv._snap = document.createElement('canvas'); s.width = cv.width; s.height = cv.height; s.getContext('2d').drawImage(cv, 0, 0); }
    g.save(); g.setTransform(1, 0, 0, 1, 0, 0); g.clearRect(0, 0, cv.width, cv.height); g.drawImage(cv._snap, 0, 0); g.restore();
    if (i != null) cv._over(i);
  }

  function drawTs(cv, o) {
    cv._snap = null;
    const { g, w, h } = setup(cv, o.height || 240);
    const x = o.x, n = x.length;
    const sl = o.series.filter(s => s.axis !== 'r'), sr = o.series.filter(s => s.axis === 'r');
    const L = 54, R = sr.length ? 54 : 12, T = 8, B = 20, W = w - L - R, H = h - T - B;
    const rl = o.rangeL || range(sl, o.zeroL, o.base), rr = range(sr, o.zeroR);
    const text3 = css('--text3'), grid = css('--grid'), axis = css('--axis');
    if (!n || (!rl && !rr)) { g.fillStyle = text3; g.textAlign = 'center'; g.fillText(o.empty || 'No data', w / 2, h / 2); cv._hit = null; return; }
    const px = i => L + (n === 1 ? W / 2 : W * i / (n - 1));
    const mk = r => r ? (v => T + H - (v - r[0]) / (r[1] - r[0]) * H) : null;
    const yl = mk(rl), yr = mk(rr);
    const fl = o.fmtL || (v => String(v)), fr = o.fmtR || (v => String(v));
    g.lineWidth = 1; g.strokeStyle = grid; g.fillStyle = text3; g.textBaseline = 'middle';
    const main = rl ? [rl, yl, fl, 'right', L - 6] : [rr, yr, fr, 'left', L + W + 6];
    for (const v of ticks(main[0][0], main[0][1], 4)) {
      const y = Math.round(main[1](v)) + 0.5;
      g.beginPath(); g.moveTo(L, y); g.lineTo(L + W, y); g.stroke();
      g.textAlign = main[3]; g.fillText(main[2](v), main[4], y);
    }
    if (rl && rr) { g.textAlign = 'left'; for (const v of ticks(rr[0], rr[1], 4)) g.fillText(fr(v), L + W + 6, yr(v)); }
    g.textAlign = 'center'; g.textBaseline = 'top';
    for (const [i, lab] of xTicks(x, W)) { const X = Math.round(px(i)) + 0.5; g.strokeStyle = grid; g.beginPath(); g.moveTo(X, T); g.lineTo(X, T + H); g.stroke(); g.fillText(lab, X, T + H + 5); }
    g.strokeStyle = axis; g.beginPath(); g.moveTo(L, T + H + 0.5); g.lineTo(L + W, T + H + 0.5); g.stroke();
    g.save(); g.beginPath(); g.rect(L - 1, T, W + 2, H + 1); g.clip();
    const bw = Math.max(1, Math.min(14, W / n * 0.7));
    for (const s of o.series) {
      const y = s.axis === 'r' ? yr : yl, r = s.axis === 'r' ? rr : rl;
      if (!y) continue;
      const d = s.data, y0 = y(Math.max(r[0], Math.min(r[1], (s.axis !== 'r' && o.base) || 0)));
      g.strokeStyle = g.fillStyle = s.color; g.lineWidth = s.width || 1.5; g.globalAlpha = s.alpha || 1;
      if (s.type === 'band') {
        g.globalAlpha = s.alpha || 0.13;
        let seg = [];
        const flush = () => {
          if (seg.length > 1) { g.beginPath(); seg.forEach((p, j) => j ? g.lineTo(p[0], p[1]) : g.moveTo(p[0], p[1])); for (let j = seg.length - 1; j >= 0; j--) g.lineTo(seg[j][0], seg[j][2]); g.closePath(); g.fill(); }
          seg = [];
        };
        for (let i = 0; i < n; i++) { if (d[i] == null || s.lo[i] == null) flush(); else seg.push([px(i), y(d[i]), y(s.lo[i])]); }
        flush();
      } else if (s.type === 'candle' && n <= 320) {
        const cw = Math.max(1, Math.min(9, W / n * 0.62));
        g.lineWidth = 1;
        for (let i = 0; i < n; i++) {
          if (d[i] == null) continue;
          const op = s.o[i] ?? d[i], hi = s.h[i] ?? d[i], lw = s.l[i] ?? d[i], X = Math.round(px(i)) + 0.5;
          g.strokeStyle = g.fillStyle = d[i] >= op ? s.up : s.down;
          g.beginPath(); g.moveTo(X, y(hi)); g.lineTo(X, y(lw)); g.stroke();
          const y1 = y(Math.max(op, d[i])), y2 = y(Math.min(op, d[i]));
          g.fillRect(X - cw / 2, y1, cw, Math.max(1, y2 - y1));
        }
      } else if (s.type === 'bar') {
        g.globalAlpha = s.alpha || 0.55;
        for (let i = 0; i < n; i++) if (d[i] != null) { const Y = y(d[i]); g.fillStyle = d[i] < 0 && s.colorNeg ? s.colorNeg : s.color; g.fillRect(px(i) - bw / 2, Math.min(Y, y0), bw, Math.abs(Y - y0) || 1); }
      } else {
        const step = s.type === 'step' || s.type === 'area';
        let open = false, lastX = 0, lastY = 0, firstX = 0;
        g.setLineDash(s.dash || []);
        const close = () => { if (!open) return; g.stroke(); if (lastX === firstX) { g.beginPath(); g.arc(lastX, lastY, 2.5, 0, 7); g.fill(); g.beginPath(); } if (s.type === 'area') { g.lineTo(lastX, y0); g.lineTo(firstX, y0); g.closePath(); g.globalAlpha = 0.18; g.fill(); g.globalAlpha = s.alpha || 1; } open = false; };
        g.beginPath();
        for (let i = 0; i < n; i++) {
          if (d[i] == null) { if (!s.connect) { close(); g.beginPath(); } continue; }
          const X = px(i), Y = y(d[i]);
          if (!open) { g.moveTo(X, Y); firstX = X; open = true; } else { if (step) g.lineTo(X, lastY); g.lineTo(X, Y); }
          lastX = X; lastY = Y;
        }
        close(); g.setLineDash([]);
      }
      g.globalAlpha = 1;
    }
    if (o.base != null && yl) { const Y = Math.round(yl(o.base)) + 0.5; g.strokeStyle = axis; g.lineWidth = 1; g.beginPath(); g.moveTo(L, Y); g.lineTo(L + W, Y); g.stroke(); }
    for (const hl of o.hlines || []) {
      const y = hl.axis === 'r' ? yr : yl;
      if (!y || hl.v == null) continue;
      const Y = Math.round(y(hl.v)) + 0.5;
      g.strokeStyle = g.fillStyle = hl.color || text3; g.globalAlpha = hl.alpha || 0.85; g.setLineDash(hl.dash || [4, 3]); g.lineWidth = 1;
      g.beginPath(); g.moveTo(L, Y); g.lineTo(L + W, Y); g.stroke(); g.setLineDash([]);
      if (hl.label) { g.textAlign = 'left'; g.textBaseline = 'bottom'; g.fillText(hl.label, L + 4, Y - 2); }
      g.globalAlpha = 1;
    }
    for (const m of o.marks || []) {
      const X = Math.round(px(m.i)) + 0.5;
      g.strokeStyle = g.fillStyle = m.color || text3; g.globalAlpha = 0.5; g.setLineDash([2, 3]); g.lineWidth = 1;
      g.beginPath(); g.moveTo(X, T); g.lineTo(X, T + H); g.stroke(); g.setLineDash([]); g.globalAlpha = 0.9;
      g.beginPath(); g.moveTo(X - 4, T); g.lineTo(X + 4, T); g.lineTo(X, T + 6); g.closePath(); g.fill(); g.globalAlpha = 1;
    }
    g.restore();
    cv._over = i => {
      const X = Math.round(px(i)) + 0.5;
      g.strokeStyle = text3; g.lineWidth = 1; g.beginPath(); g.moveTo(X, T); g.lineTo(X, T + H); g.stroke();
      for (const s of o.series) { const y = s.axis === 'r' ? yr : yl, v = s.data[i]; if (y && v != null && s.type !== 'bar' && s.type !== 'band') { g.fillStyle = s.color; g.beginPath(); g.arc(X, y(v), 3, 0, 7); g.fill(); } }
    };
    cv._hit = mx => Math.max(0, Math.min(n - 1, Math.round((mx - L) / W * (n - 1))));
    if (!cv._bound) {
      cv._bound = true;
      cv.addEventListener('mousemove', e => {
        const c = cv._cfg.o; if (!cv._hit) return;
        const b = cv.getBoundingClientRect(), i = cv._hit(e.clientX - b.left);
        if (c.hover !== i) { c.hover = i; hover(cv, i); }
        const marks = (c.marks || []).filter(m => m.i === i && m.label).map(m => `<span>${m.label}</span>`).join('');
        const val = s => { const f = s.fmt || (s.axis === 'r' ? c.fmtR : c.fmtL) || String; return s.type === 'band' ? f(s.lo[i]) + ' – ' + f(s.data[i]) : s.type === 'candle' && s.o[i] != null ? `O ${f(s.o[i])}  H ${f(s.h[i])}  L ${f(s.l[i])}  C ${f(s.data[i])}` : f(s.data[i]); };
        const rows = c.series.filter(s => s.data[i] != null && s.tip !== false).map(s => `<div><i style="background:${s.color}"></i><span>${s.name}</span>${val(s)}</div>`).join('');
        show(e, `<b>${c.x[i]}</b>${rows}${marks ? '<div>' + marks + '</div>' : ''}${c.extra ? c.extra(i) : ''}`);
      });
      cv.addEventListener('mouseleave', () => { const c = cv._cfg.o; c.hover = null; if (cv._hit) hover(cv, null); tip().hidden = true; });
      const touch = e => { const t = e.touches[0]; if (t) cv.dispatchEvent(new MouseEvent('mousemove', { clientX: t.clientX, clientY: t.clientY })); };
      cv.addEventListener('touchstart', touch, { passive: true }); cv.addEventListener('touchmove', touch, { passive: true });
      cv.addEventListener('touchend', () => cv.dispatchEvent(new MouseEvent('mouseleave')));
    }
  }

  function show(e, html) {
    const t = tip(); t.innerHTML = html; t.hidden = false;
    const r = t.getBoundingClientRect();
    t.style.left = Math.min(window.innerWidth - r.width - 8, e.clientX + 14) + 'px';
    t.style.top = Math.max(8, Math.min(window.innerHeight - r.height - 8, e.clientY - r.height - 10)) + 'px';
  }

  function drawCat(cv, o) {
    const { g, w, h } = setup(cv, o.height || 220);
    const n = o.cats.length, L = 54, R = o.line ? 60 : 12, T = 8, B = 20, W = w - L - R, H = h - T - B;
    const text3 = css('--text3'), grid = css('--grid');
    let rb = range(o.bars.map(b => ({ data: b.data, type: 'bar' })), true);
    const rl = o.line ? range([{ data: o.line.data }], o.line.zero) : null;
    if (o.stack && rb) {
      const pos = o.cats.map((_, i) => o.bars.reduce((a, b) => a + Math.max(0, b.data[i] || 0), 0)), neg = o.cats.map((_, i) => o.bars.reduce((a, b) => a + Math.min(0, b.data[i] || 0), 0));
      rb = range([{ data: pos.concat(neg), type: 'bar' }], true);
    }
    if (!n || !rb) { g.fillStyle = text3; g.textAlign = 'center'; g.fillText('No data', w / 2, h / 2); return; }
    const y = v => T + H - (v - rb[0]) / (rb[1] - rb[0]) * H, yl = rl ? (v => T + H - (v - rl[0]) / (rl[1] - rl[0]) * H) : null;
    const fmt = o.fmt || String, slot = W / n, gw = slot * 0.72, bw = gw / o.bars.length;
    g.strokeStyle = grid; g.fillStyle = text3; g.textBaseline = 'middle'; g.textAlign = 'right';
    for (const v of ticks(rb[0], rb[1], 4)) { const Y = Math.round(y(v)) + 0.5; g.beginPath(); g.moveTo(L, Y); g.lineTo(L + W, Y); g.stroke(); g.fillText(fmt(v), L - 6, Y); }
    if (rl) { g.textAlign = 'left'; for (const v of ticks(rl[0], rl[1], 4)) g.fillText((o.line.fmt || String)(v), L + W + 6, yl(v)); }
    g.textAlign = 'center'; g.textBaseline = 'top';
    const skip = Math.ceil(n / Math.max(1, Math.floor(W / 52)));
    o.cats.forEach((c, i) => { if (i % skip === 0 || i === n - 1) g.fillText(c, L + slot * (i + 0.5), T + H + 5); });
    if (o.stack) {
      const sw = Math.min(gw, 46), up = o.cats.map(() => 0), dn = o.cats.map(() => 0);
      o.bars.forEach(b => {
        g.fillStyle = b.color;
        b.data.forEach((v, i) => { if (!v) return; const base = v > 0 ? up[i] : dn[i], Y0 = y(base), Y = y(base + v); if (v > 0) up[i] += v; else dn[i] += v;
          g.globalAlpha = o.hover === i ? 1 : 0.82; g.fillRect(L + slot * i + (slot - sw) / 2, Math.min(Y, Y0), sw, Math.max(1, Math.abs(Y - Y0) - 1)); });
      });
    } else o.bars.forEach((b, j) => {
      b.data.forEach((v, i) => { if (v == null) return; const X = L + slot * i + (slot - gw) / 2 + bw * j, Y = y(v), Y0 = y(0); g.fillStyle = v < 0 && b.colorNeg ? b.colorNeg : b.color; g.globalAlpha = (o.hover === i ? 1 : 0.8) * (b.fade && b.fade[i] ? 0.45 : 1); g.fillRect(X, Math.min(Y, Y0), Math.max(1, bw - 1), Math.abs(Y - Y0) || 1); });
    });
    if (rb[0] < 0) { const Y = Math.round(y(0)) + 0.5; g.globalAlpha = 1; g.strokeStyle = css('--axis'); g.beginPath(); g.moveTo(L, Y); g.lineTo(L + W, Y); g.stroke(); }
    g.globalAlpha = 1;
    if (o.line && yl) {
      g.strokeStyle = g.fillStyle = o.line.color; g.lineWidth = 1.5; g.beginPath(); let open = false;
      o.line.data.forEach((v, i) => { if (v == null) return; const X = L + slot * (i + 0.5), Y = yl(v); open ? g.lineTo(X, Y) : g.moveTo(X, Y); open = true; });
      g.stroke();
      o.line.data.forEach((v, i) => { if (v == null) return; g.beginPath(); g.arc(L + slot * (i + 0.5), yl(v), 2.5, 0, 7); g.fill(); });
    }
    if (!cv._bound) {
      cv._bound = true;
      cv.addEventListener('mousemove', e => {
        const c = cv._cfg.o, b = cv.getBoundingClientRect(), i = Math.max(0, Math.min(c.cats.length - 1, Math.floor((e.clientX - b.left - L) / ((b.width - L - (c.line ? 60 : 12)) / c.cats.length))));
        if (c.hover !== i) { c.hover = i; drawCat(cv, c); }
        const rows = c.bars.filter(s => s.data[i] != null).map(s => `<div><i style="background:${s.color}"></i><span>${s.name}</span>${(c.fmt || String)(s.data[i])}</div>`).join('');
        const ln = c.line && c.line.data[i] != null ? `<div><i style="background:${c.line.color}"></i><span>${c.line.name}</span>${(c.line.fmt || String)(c.line.data[i])}</div>` : '';
        show(e, `<b>${c.cats[i]}</b>${rows}${ln}`);
      });
      cv.addEventListener('mouseleave', () => { const c = cv._cfg.o; c.hover = null; drawCat(cv, c); tip().hidden = true; });
    }
  }

  function redraw() {
    for (const cv of [...live]) {
      if (!cv.isConnected) { live.delete(cv); continue; }
      later(cv, cv._cfg.kind, cv._cfg.o);
    }
  }
  let timer = 0;
  window.addEventListener('resize', () => { clearTimeout(timer); timer = setTimeout(redraw, 80); });
  function spark(cv, data, color) {
    const v = data.filter(u => u != null), w = cv.clientWidth || 80, h = cv.clientHeight || 20, dpr = window.devicePixelRatio || 1;
    cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr);
    const g = cv.getContext('2d'); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, h);
    if (v.length < 2) return;
    const lo = Math.min(...v), hi = Math.max(...v), y = u => h - 2 - (hi > lo ? (u - lo) / (hi - lo) : 0.5) * (h - 4);
    g.strokeStyle = color; g.lineWidth = 1.2; g.beginPath(); v.forEach((u, i) => { const X = 1 + (w - 2) * i / (v.length - 1); i ? g.lineTo(X, y(u)) : g.moveTo(X, y(u)); }); g.stroke();
  }
  // Lines in a box whose height the page's CSS sets: colours may be given as CSS variables ('--accent'), fill shades down to the base
  function line(el, d) {
    let cv = el.querySelector('canvas'); if (!cv) { el.textContent = ''; cv = el.appendChild(document.createElement('canvas')); }
    const col = c => c && c.startsWith('--') ? css(c) : c;
    later(cv, 'ts', { x: d.x, height: el.clientHeight || 220, base: d.base, fmtL: d.tfmt || d.fmt, extra: d.extra,
      marks: (d.marks || []).map(m => ({ i: m.i, color: col(m.color || '--warn') })),
      series: d.series.map(s => ({ name: s.name, data: s.data, color: col(s.color), width: s.width || 2, dash: s.dash, type: s.fill ? 'area' : 'line', fmt: d.fmt })) });
  }
  return { ts: (cv, o) => later(cv, 'ts', o), cat: (cv, o) => later(cv, 'cat', o), line, spark, css, redraw };
})();
