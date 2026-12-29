/* BasketLab charts — dependency-free Canvas rendering (DPR-aware, with hover). Colors are read from CSS variables. */
'use strict';
const cssv = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const FONT = '11px "Segoe UI","Yu Gothic UI",Meiryo,system-ui,sans-serif';

function niceTicks(lo, hi, n) {
  if (!(hi > lo)) { hi = lo + 1; }
  const raw = (hi - lo) / Math.max(1, n), p = Math.pow(10, Math.floor(Math.log10(raw))), f = raw / p;
  const step = (f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10) * p;
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) out.push(Math.abs(v) < step * 1e-9 ? 0 : v);
  return { ticks: out, step };
}

function setupCanvas(el, cv) {
  const r = el.getBoundingClientRect(), dpr = window.CHART_DPR || window.devicePixelRatio || 1;   // the report sets CHART_DPR=3 for print quality
  const w = Math.max(50, Math.floor(r.width)), h = Math.max(40, Math.floor(r.height));
  if (cv.width !== w * dpr || cv.height !== h * dpr) { cv.width = w * dpr; cv.height = h * dpr; }
  const ctx = cv.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  return { ctx, w, h };
}

// Touch: a tap or a sideways drag reads values like the mouse does (vertical drags still scroll the page: style.css sets touch-action: pan-y).
function touchMove(c) {
  const mv = (e) => { const t = e.touches[0]; if (t) c.onMove({ clientX: t.clientX, clientY: t.clientY }); };
  c.cv.addEventListener('touchstart', mv, { passive: true });
  c.cv.addEventListener('touchmove', mv, { passive: true });
}

/* Line chart: set({x:[label], series:[{name,color,data,width,fill,dash}], fmt, base, xfmt}) */
class LineChart {
  constructor(el) {
    this.el = el; this.hi = -1; this.d = null;
    this.cv = document.createElement('canvas'); el.appendChild(this.cv);
    this.tip = document.createElement('div'); this.tip.className = 'tip'; el.appendChild(this.tip);
    this.ro = new ResizeObserver(() => this.draw()); this.ro.observe(el);
    this.cv.addEventListener('mousemove', (e) => this.onMove(e)); touchMove(this);
    this.cv.addEventListener('mouseleave', () => { this.hi = -1; this.tip.style.display = 'none'; this.draw(); });
  }
  set(d) { this.d = d; this.hi = -1; this.tip.style.display = 'none'; this.draw(); }
  onMove(e) {
    if (!this.d || !this.g) return;
    const r = this.cv.getBoundingClientRect(), n = this.d.x.length, g = this.g;
    const i = Math.max(0, Math.min(n - 1, Math.round((e.clientX - r.left - g.l) / g.pw * (n - 1))));
    if (i === this.hi) return;
    this.hi = i; this.draw();
    const d = this.d, fmt = d.fmt || ((v) => v.toFixed(2));
    this.tip.innerHTML = `<div class="d">${d.x[i]}</div>` + d.series.map((s) =>
      `<div class="r"><i style="background:${cssv(s.color)}"></i>${s.name}<b>${s.data[i] == null ? '–' : fmt(s.data[i])}</b></div>`).join('') +
      (d.extra ? d.extra(i) : '');
    this.tip.style.display = 'block';
    const x = g.l + (n > 1 ? i / (n - 1) : 0) * g.pw, tw = this.tip.offsetWidth;
    this.tip.style.left = (x + 14 + tw > g.w ? x - tw - 14 : x + 14) + 'px';
    this.tip.style.top = '8px';
  }
  draw() {
    const d = this.d; if (!d || !this.el.isConnected) return;
    const { ctx, w, h } = setupCanvas(this.el, this.cv);
    const n = d.x.length; if (!n) return;
    let lo = Infinity, hi = -Infinity;
    for (const s of d.series) for (const v of s.data) if (v != null) { if (v < lo) lo = v; if (v > hi) hi = v; }
    if (d.base != null) { lo = Math.min(lo, d.base); hi = Math.max(hi, d.base); }
    if (!isFinite(lo)) return;
    const pad = (hi - lo) * 0.06 || 1; lo -= pad; hi += pad;
    const fmt = d.fmt || ((v) => v.toFixed(2)), tfmt = d.tfmt || fmt;
    const { ticks } = niceTicks(lo, hi, Math.max(2, Math.floor(h / 52)));
    ctx.font = FONT;
    const r = Math.ceil(Math.max(...ticks.map((t) => ctx.measureText(tfmt(t)).width))) + 10;
    const l = 6, t = 8, b = 20, pw = w - l - r, ph = h - t - b;
    this.g = { l, pw, w };
    const X = (i) => l + (n > 1 ? i / (n - 1) : 0.5) * pw, Y = (v) => t + (1 - (v - lo) / (hi - lo)) * ph;
    const grid = cssv('--grid'), axis = cssv('--axis'), ink2 = cssv('--text2');
    ctx.lineWidth = 1; ctx.textBaseline = 'middle'; ctx.textAlign = 'left'; ctx.fillStyle = ink2;
    for (const tk of ticks) {
      const y = Math.round(Y(tk)) + 0.5;
      ctx.strokeStyle = (d.base != null && tk === d.base) ? axis : grid;
      ctx.beginPath(); ctx.moveTo(l, y); ctx.lineTo(l + pw, y); ctx.stroke();
      ctx.fillText(tfmt(tk), l + pw + 6, y);
    }
    if (d.base != null && !ticks.includes(d.base)) {
      const y = Math.round(Y(d.base)) + 0.5; ctx.strokeStyle = axis; ctx.beginPath(); ctx.moveTo(l, y); ctx.lineTo(l + pw, y); ctx.stroke();
    }
    // x labels
    const xf = d.xfmt || ((s) => s), nx = Math.max(2, Math.min(n, Math.floor(pw / 90)));
    ctx.textBaseline = 'alphabetic';
    for (let k = 0; k < nx; k++) {
      const i = nx === 1 ? 0 : Math.round(k * (n - 1) / (nx - 1));
      ctx.textAlign = k === 0 ? 'left' : k === nx - 1 ? 'right' : 'center';
      ctx.fillText(xf(d.x[i]), X(i), h - 5);
    }
    // series
    ctx.lineJoin = 'round'; ctx.lineCap = 'round';
    for (const s of d.series) {
      const col = cssv(s.color);
      ctx.beginPath(); let started = false, first = -1, last = -1;
      for (let i = 0; i < n; i++) {
        const v = s.data[i]; if (v == null) continue;
        if (!started) { ctx.moveTo(X(i), Y(v)); started = true; first = i; } else ctx.lineTo(X(i), Y(v));
        last = i;
      }
      if (!started) continue;
      ctx.strokeStyle = col; ctx.lineWidth = s.width || 2; ctx.setLineDash(s.dash || []); ctx.stroke(); ctx.setLineDash([]);
      if (s.fill) {
        const y0 = Y(d.base != null ? d.base : lo);
        ctx.lineTo(X(last), y0); ctx.lineTo(X(first), y0); ctx.closePath();
        ctx.globalAlpha = 0.13; ctx.fillStyle = col; ctx.fill(); ctx.globalAlpha = 1;
      }
    }
    // event marks: [{i, color}] — a dashed vertical line with a small triangle on top
    for (const mk of d.marks || []) {
      if (mk.i < 0 || mk.i >= n) continue;
      const x = Math.round(X(mk.i)) + 0.5, col = cssv(mk.color || '--warn');
      ctx.strokeStyle = col; ctx.globalAlpha = 0.55; ctx.lineWidth = 1; ctx.setLineDash([3, 3]);
      ctx.beginPath(); ctx.moveTo(x, t + 6); ctx.lineTo(x, t + ph); ctx.stroke(); ctx.setLineDash([]); ctx.globalAlpha = 1;
      ctx.fillStyle = col; ctx.beginPath(); ctx.moveTo(x - 4, t); ctx.lineTo(x + 4, t); ctx.lineTo(x, t + 6); ctx.closePath(); ctx.fill();
    }
    // hover
    if (this.hi >= 0 && this.hi < n) {
      const x = Math.round(X(this.hi)) + 0.5;
      ctx.strokeStyle = axis; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(x, t); ctx.lineTo(x, t + ph); ctx.stroke();
      const surf = cssv('--panel');
      for (const s of d.series) {
        const v = s.data[this.hi]; if (v == null) continue;
        ctx.beginPath(); ctx.arc(X(this.hi), Y(v), 4, 0, 6.2832); ctx.fillStyle = cssv(s.color); ctx.fill();
        ctx.lineWidth = 2; ctx.strokeStyle = surf; ctx.stroke();
      }
    }
  }
}

/* Correlation heat map: set({labels, codes, m}) — diverging (blue = positive, red = negative, neutral = surface color) */
class HeatMap {
  constructor(el) {
    this.el = el; this.d = null; this.hv = null;
    this.cv = document.createElement('canvas'); el.appendChild(this.cv);
    this.tip = document.createElement('div'); this.tip.className = 'tip'; el.appendChild(this.tip);
    new ResizeObserver(() => this.draw()).observe(el);
    this.cv.addEventListener('mousemove', (e) => this.onMove(e)); touchMove(this);
    this.cv.addEventListener('mouseleave', () => { this.hv = null; this.tip.style.display = 'none'; this.draw(); });
  }
  set(d) { this.d = d; this.draw(); }
  onMove(e) {
    const g = this.g; if (!g) return;
    const r = this.cv.getBoundingClientRect(), i = Math.floor((e.clientY - r.top - g.t) / g.c), j = Math.floor((e.clientX - r.left - g.l) / g.c);
    const n = this.d.labels.length;
    if (i < 0 || j < 0 || i >= n || j >= n) { this.hv = null; this.tip.style.display = 'none'; this.draw(); return; }
    this.hv = [i, j]; this.draw();
    const v = this.d.m[i][j];
    this.tip.innerHTML = `<div class="d">${this.d.labels[i]} × ${this.d.labels[j]}</div><div class="r">Correlation<b>${v == null ? '–' : v.toFixed(2)}</b></div>`;
    this.tip.style.display = 'block';
    const x = e.clientX - r.left, y = e.clientY - r.top, tw = this.tip.offsetWidth;
    this.tip.style.left = (x + 14 + tw > r.width ? x - tw - 10 : x + 14) + 'px';
    this.tip.style.top = Math.max(0, y - 34) + 'px';
  }
  draw() {
    const d = this.d; if (!d || !this.el.isConnected) return;
    const { ctx, w, h } = setupCanvas(this.el, this.cv);
    const n = d.labels.length; if (!n) return;
    ctx.font = FONT;
    const lw = Math.min(150, Math.max(...d.labels.map((s) => ctx.measureText(s).width)) + 8);
    const t = 34, c = Math.max(6, Math.floor(Math.min((w - lw - 4) / n, (h - t - 4) / n)));
    const l = Math.floor(lw); this.g = { l, t, c };
    const dark = document.documentElement.dataset.theme !== 'light';
    const mid = dark ? [56, 60, 68] : [236, 238, 241], pos = dark ? [51, 140, 237] : [37, 125, 224], neg = dark ? [235, 98, 99] : [220, 60, 61];
    const col = (v) => { const a = Math.min(1, Math.abs(v)), k = v >= 0 ? pos : neg; return `rgb(${mid.map((m, q) => Math.round(m + (k[q] - m) * a)).join(',')})`; };
    const ink = cssv('--text2'), inkHi = cssv('--text');
    ctx.textBaseline = 'middle';
    for (let i = 0; i < n; i++) {
      ctx.textAlign = 'right'; ctx.fillStyle = this.hv && this.hv[0] === i ? inkHi : ink;
      let s = d.labels[i]; while (ctx.measureText(s).width > lw - 8 && s.length > 2) s = s.slice(0, -1);
      if (c >= 11) ctx.fillText(s, l - 6, t + i * c + c / 2);
      for (let j = 0; j < n; j++) {
        const v = d.m[i][j]; if (v == null) continue;
        ctx.fillStyle = col(v); ctx.fillRect(l + j * c, t + i * c, c - 1, c - 1);
      }
    }
    if (c >= 15) {
      ctx.save(); ctx.fillStyle = ink; ctx.textAlign = 'left';
      for (let j = 0; j < n; j++) { ctx.save(); ctx.translate(l + j * c + c / 2, t - 4); ctx.rotate(-Math.PI / 2.6); ctx.fillText(d.codes[j], 0, 0); ctx.restore(); }
      ctx.restore();
    }
    if (c >= 26) {
      ctx.textAlign = 'center'; ctx.font = '10px "Segoe UI",system-ui,sans-serif';
      for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) {
        const v = d.m[i][j]; if (v == null || i === j) continue;
        ctx.fillStyle = Math.abs(v) > 0.55 ? '#fff' : ink; ctx.fillText(v.toFixed(1), l + j * c + c / 2, t + i * c + c / 2);
      }
    }
    if (this.hv) { ctx.strokeStyle = inkHi; ctx.lineWidth = 1.5; ctx.strokeRect(l + this.hv[1] * c - 0.5, t + this.hv[0] * c - 0.5, c, c); }
    // legend
    const gx = l + n * c + 14;
    if (w - gx > 40) {
      const gh = Math.min(120, n * c);
      for (let y = 0; y < gh; y++) { ctx.fillStyle = col(1 - 2 * y / gh); ctx.fillRect(gx, t + y, 10, 1.5); }
      ctx.fillStyle = ink; ctx.textAlign = 'left'; ctx.font = FONT;
      ctx.fillText('+1', gx + 15, t + 5); ctx.fillText('0', gx + 15, t + gh / 2); ctx.fillText('−1', gx + 15, t + gh - 4);
    }
  }
}

/* Stacked bar (positives stack up, negatives stack down): set({x:[label], series:[{name,color,data}], total:[..]|null, fmt, tfmt}) */
class StackedBar {
  constructor(el) {
    this.el = el; this.d = null; this.hi = -1;
    this.cv = document.createElement('canvas'); el.appendChild(this.cv);
    this.tip = document.createElement('div'); this.tip.className = 'tip'; el.appendChild(this.tip);
    new ResizeObserver(() => this.draw()).observe(el);
    this.cv.addEventListener('mousemove', (e) => this.onMove(e)); touchMove(this);
    this.cv.addEventListener('mouseleave', () => { this.hi = -1; this.tip.style.display = 'none'; this.draw(); });
  }
  set(d) { this.d = d; this.hi = -1; this.tip.style.display = 'none'; this.draw(); }
  onMove(e) {
    const d = this.d, g = this.g; if (!d || !g) return;
    const r = this.cv.getBoundingClientRect(), n = d.x.length;
    const i = Math.max(0, Math.min(n - 1, Math.floor((e.clientX - r.left - g.l) / g.pw * n)));
    if (i === this.hi) return;
    this.hi = i; this.draw();
    const fmt = d.fmt || ((v) => v.toFixed(2));
    this.tip.innerHTML = `<div class="d">${d.x[i]}</div>` + d.series.map((s) => `<div class="r"><i style="background:${cssv(s.color)}"></i>${s.name}<b>${fmt(s.data[i] || 0)}</b></div>`).join('') +
      (d.total ? `<div class="r" style="margin-top:3px;border-top:1px solid var(--line);padding-top:3px">Total<b>${fmt(d.total[i] || 0)}</b></div>` : '');
    this.tip.style.display = 'block';
    const x = g.l + (i + 0.5) / n * g.pw, tw = this.tip.offsetWidth;
    this.tip.style.left = (x + 14 + tw > g.w ? x - tw - 14 : x + 14) + 'px'; this.tip.style.top = '8px';
  }
  draw() {
    const d = this.d; if (!d || !this.el.isConnected) return;
    const { ctx, w, h } = setupCanvas(this.el, this.cv);
    const n = d.x.length; if (!n) return;
    let lo = 0, hi = 0;
    for (let i = 0; i < n; i++) { let p = 0, m = 0; for (const s of d.series) { const v = s.data[i] || 0; if (v >= 0) p += v; else m += v; } if (p > hi) hi = p; if (m < lo) lo = m; }
    const pad = (hi - lo) * 0.08 || 1; hi += pad; lo -= pad;
    const fmt = d.fmt || ((v) => v.toFixed(2)), tfmt = d.tfmt || fmt;
    const { ticks } = niceTicks(lo, hi, Math.max(2, Math.floor(h / 48)));
    ctx.font = FONT;
    const r = Math.ceil(Math.max(...ticks.map((t) => ctx.measureText(tfmt(t)).width))) + 10;
    const l = 6, t = 8, b = 20, pw = w - l - r, ph = h - t - b;
    this.g = { l, pw, w };
    const Y = (v) => t + (1 - (v - lo) / (hi - lo)) * ph, grid = cssv('--grid'), axis = cssv('--axis'), ink2 = cssv('--text2');
    ctx.lineWidth = 1; ctx.textBaseline = 'middle'; ctx.textAlign = 'left'; ctx.fillStyle = ink2;
    for (const tk of ticks) { const y = Math.round(Y(tk)) + 0.5; ctx.strokeStyle = tk === 0 ? axis : grid; ctx.beginPath(); ctx.moveTo(l, y); ctx.lineTo(l + pw, y); ctx.stroke(); ctx.fillText(tfmt(tk), l + pw + 6, y); }
    const slot = pw / n, bw = Math.max(3, Math.min(46, slot * 0.62)), step = Math.max(1, Math.ceil(n / Math.max(2, Math.floor(pw / 62))));
    ctx.textBaseline = 'alphabetic'; ctx.textAlign = 'center';
    for (let i = 0; i < n; i++) {
      const cx = l + (i + 0.5) * slot; let p = 0, m = 0;
      if (this.hi === i) { ctx.fillStyle = grid; ctx.fillRect(cx - slot / 2, t, slot, ph); }
      for (const s of d.series) {
        const v = s.data[i] || 0; if (!v) continue;
        const y0 = Y(v >= 0 ? p : m), y1 = Y(v >= 0 ? p + v : m + v);
        ctx.fillStyle = cssv(s.color); ctx.fillRect(Math.round(cx - bw / 2), Math.min(y0, y1), Math.round(bw), Math.max(1, Math.abs(y1 - y0) - 1));
        if (v >= 0) p += v; else m += v;
      }
      if (d.total) { const y = Y(d.total[i] || 0); ctx.fillStyle = cssv('--text'); ctx.strokeStyle = cssv('--panel'); ctx.lineWidth = 1.5; ctx.beginPath(); ctx.arc(cx, y, 3.2, 0, 6.2832); ctx.fill(); ctx.stroke(); }
      if (i % step === 0 || i === n - 1 && (n - 1) % step > step / 2) { ctx.fillStyle = ink2; ctx.fillText(d.x[i], cx, h - 5); }
    }
  }
}

/* Convert cumulative series (daily, leading nulls allowed) into monthly (weekly for short periods) increments. Weekly labels are the Monday of the week (MM/DD). keys: array of series keys */
function bucketize(dates, series, keys) {
  const tot = series[keys[0]], i0 = Math.max(0, tot.findIndex((v) => v != null)), n = dates.length;
  const monthly = n - i0 > 45;
  const key = (s) => { if (monthly) return s.slice(0, 7); const d = new Date(s + 'T00:00:00'); d.setDate(d.getDate() - ((d.getDay() + 6) % 7)); return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); };
  const ends = [];
  for (let i = i0 + 1; i < n; i++) { const k = key(dates[i]); if (ends.length && ends[ends.length - 1].k === k) ends[ends.length - 1].i = i; else ends.push({ k, i }); }
  const out = { x: ends.map((e) => (monthly ? e.k.slice(2).replace('-', '/') : e.k.slice(5).replace('-', '/'))), monthly, v: {} };
  for (const q of keys) { let prev = series[q][i0] || 0; out.v[q] = ends.map((e) => { const c = series[q][e.i] || 0, dlt = c - prev; prev = c; return Math.round(dlt * 1000) / 1000; }); }
  return out;
}

/* Radar: set({axes:[{name, tip}], series:[{name, color, data, fill}], max, fmt})
   Values are signed (σ). The radius runs from -max at the centre to +max at the rim; the zero ring is drawn stronger,
   so "inside the ring" reads as negative and "outside" as positive. Values beyond ±max are drawn at the rim/centre
   and the label still shows the true number. */
class RadarChart {
  constructor(el) {
    this.el = el; this.d = null; this.hi = -1;
    this.cv = document.createElement('canvas'); el.appendChild(this.cv);
    this.tip = document.createElement('div'); this.tip.className = 'tip'; el.appendChild(this.tip);
    new ResizeObserver(() => this.draw()).observe(el);
    this.cv.addEventListener('mousemove', (e) => this.onMove(e)); touchMove(this);
    this.cv.addEventListener('mouseleave', () => { this.hi = -1; this.tip.style.display = 'none'; this.draw(); });
  }
  set(d) { this.d = d; this.hi = -1; this.tip.style.display = 'none'; this.draw(); }
  onMove(e) {
    const d = this.d, g = this.g; if (!d || !g) return;
    const r = this.cv.getBoundingClientRect(), x = e.clientX - r.left - g.cx, y = e.clientY - r.top - g.cy, n = d.axes.length;
    let a = Math.atan2(x, -y); if (a < 0) a += 2 * Math.PI;
    const i = Math.round(a / (2 * Math.PI) * n) % n;
    if (i !== this.hi) { this.hi = i; this.draw(); }
    const fmt = d.fmt || ((v) => (v > 0 ? '+' : '') + v.toFixed(2));
    this.tip.innerHTML = `<div class="d">${d.axes[i].name}${d.axes[i].tip ? ` <span style="opacity:.7">· ${d.axes[i].tip}</span>` : ''}</div>` +
      d.series.map((s) => `<div class="r"><i style="background:${cssv(s.color)}"></i>${s.name}<b>${s.data[i] == null ? '–' : fmt(s.data[i])}</b></div>`).join('');
    this.tip.style.display = 'block';
    const tw = this.tip.offsetWidth, px = e.clientX - r.left, py = e.clientY - r.top;
    this.tip.style.left = Math.max(0, px + 14 + tw > r.width ? px - tw - 12 : px + 14) + 'px'; this.tip.style.top = Math.max(0, py - 40) + 'px';
  }
  draw() {
    const d = this.d; if (!d || !this.el.isConnected) return;
    const { ctx, w, h } = setupCanvas(this.el, this.cv);
    const n = d.axes.length; if (n < 3) return;
    const max = d.max || 2, cx = w / 2, cy = h / 2, R = Math.max(20, Math.min(w / 2 - 92, h / 2 - 36));
    this.g = { cx, cy };
    const ang = (i) => -Math.PI / 2 + i * 2 * Math.PI / n;
    const rad = (v) => Math.max(0, Math.min(1, ((v == null ? 0 : v) + max) / (2 * max))) * R;
    const pt = (i, v) => [cx + Math.cos(ang(i)) * rad(v), cy + Math.sin(ang(i)) * rad(v)];
    const grid = cssv('--line2'), axis = cssv('--text3'), ink = cssv('--text'), ink2 = cssv('--text2'), ink3 = cssv('--text3');
    ctx.font = FONT; ctx.lineWidth = 1;
    for (let v = -max; v <= max + 1e-9; v += 1) {                 // rings every 1σ
      ctx.beginPath();
      for (let i = 0; i <= n; i++) { const [x, y] = pt(i % n, v); if (i) ctx.lineTo(x, y); else ctx.moveTo(x, y); }
      ctx.strokeStyle = Math.abs(v) < 1e-9 ? axis : grid; ctx.lineWidth = Math.abs(v) < 1e-9 ? 1.4 : 1; ctx.stroke();
    }
    ctx.lineWidth = 1; ctx.strokeStyle = grid;
    for (let i = 0; i < n; i++) { const [x, y] = pt(i, max); ctx.beginPath(); ctx.moveTo(cx, cy); ctx.lineTo(x, y); ctx.stroke(); }
    ctx.fillStyle = ink3; ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
    { const a = ang(0) + Math.PI / n; for (const v of [0, max]) { const r_ = rad(v); ctx.fillText((v > 0 ? '+' : '') + v + 'σ', cx + Math.cos(a) * r_ + 3, cy + Math.sin(a) * r_ - 6); } }
    for (const s of d.series) {                                    // polygons
      const col = cssv(s.color);
      ctx.beginPath();
      for (let i = 0; i <= n; i++) { const [x, y] = pt(i % n, s.data[i % n]); if (i) ctx.lineTo(x, y); else ctx.moveTo(x, y); }
      if (s.fill) { ctx.globalAlpha = 0.18; ctx.fillStyle = col; ctx.fill(); ctx.globalAlpha = 1; }
      ctx.strokeStyle = col; ctx.lineWidth = s.width || 2; ctx.setLineDash(s.dash || []); ctx.stroke(); ctx.setLineDash([]);
      if (s.dots) for (let i = 0; i < n; i++) { const [x, y] = pt(i, s.data[i]); ctx.beginPath(); ctx.arc(x, y, this.hi === i ? 4 : 2.6, 0, 6.2832); ctx.fillStyle = col; ctx.fill(); }
    }
    const main = d.series[d.series.length - 1], fmt = d.fmt || ((v) => (v > 0 ? '+' : '') + v.toFixed(2));
    for (let i = 0; i < n; i++) {                                  // axis labels with the main series' value
      const c = Math.cos(ang(i)), sn = Math.sin(ang(i)), x = cx + c * (R + 9), y = cy + sn * (R + 9);
      ctx.textAlign = Math.abs(c) < 0.25 ? 'center' : c > 0 ? 'left' : 'right';
      ctx.textBaseline = 'middle';
      // A name that does not fit between the rim and the edge of the canvas is broken at the space nearest its middle
      const name = d.axes[i].name, avail = ctx.textAlign === 'left' ? w - x - 2 : ctx.textAlign === 'right' ? x - 2 : w - 4;
      let rows = [name];
      if (ctx.measureText(name).width > avail && name.includes(' ')) {
        let cut = -1; for (let q = name.indexOf(' '); q >= 0; q = name.indexOf(' ', q + 1)) if (cut < 0 || Math.abs(q - name.length / 2) < Math.abs(cut - name.length / 2)) cut = q;
        rows = [name.slice(0, cut), name.slice(cut + 1)];
      }
      const v = main.data[i], LH = 13, H = (rows.length + 1) * LH, top = sn < -0.5 ? y - H : sn > 0.5 ? y : y - H / 2;
      ctx.fillStyle = this.hi === i ? ink : ink2; rows.forEach((s, q) => ctx.fillText(s, x, top + LH / 2 + q * LH));
      ctx.fillStyle = v == null ? ink3 : v > 0 ? cssv('--pos') : v < 0 ? cssv('--neg') : ink3;
      ctx.fillText(v == null ? '–' : fmt(v), x, top + LH / 2 + rows.length * LH);
    }
  }
}

/* Daily bars with volume underneath: set({x:[date], o, h, l, c, v, xfmt, fmt, marks:[{i}]})
   A bar is drawn as a candle when there is room (4px a day or more), otherwise as a high-low stroke coloured by the day's direction. */
class CandleChart {
  constructor(el) {
    this.el = el; this.hi = -1; this.d = null;
    this.cv = document.createElement('canvas'); el.appendChild(this.cv);
    this.tip = document.createElement('div'); this.tip.className = 'tip'; el.appendChild(this.tip);
    new ResizeObserver(() => this.draw()).observe(el);
    this.cv.addEventListener('mousemove', (e) => this.onMove(e)); touchMove(this);
    this.cv.addEventListener('mouseleave', () => { this.hi = -1; this.tip.style.display = 'none'; this.draw(); });
  }
  set(d) { this.d = d; this.hi = -1; this.tip.style.display = 'none'; this.draw(); }
  onMove(e) {
    const d = this.d, g = this.g; if (!d || !g) return;
    const r = this.cv.getBoundingClientRect(), n = d.x.length;
    const i = Math.max(0, Math.min(n - 1, Math.floor((e.clientX - r.left - g.l) / g.pw * n)));
    if (i === this.hi) return;
    this.hi = i; this.draw();
    const fmt = d.fmt || ((v) => v.toFixed(1)), row = (k, v) => `<div class="r">${k}<b>${v}</b></div>`;
    let prev = null; for (let j = i - 1; j >= 0; j--) if (d.c[j] != null) { prev = d.c[j]; break; }
    const ch = d.c[i] != null && prev ? (d.c[i] / prev - 1) * 100 : null;
    this.tip.innerHTML = `<div class="d">${d.x[i]}</div>` + (d.c[i] == null ? row('No trade', '') :
      row('Open', fmt(d.o[i])) + row('High', fmt(d.h[i])) + row('Low', fmt(d.l[i])) + row('Close', fmt(d.c[i])) +
      (ch == null ? '' : `<div class="r">Change<b style="color:${cssv(ch >= 0 ? '--pos' : '--neg')}">${(ch > 0 ? '+' : '') + ch.toFixed(2)}%</b></div>`) +
      (d.v && d.v[i] != null ? row('Volume', (d.v[i] / 1e6).toFixed(2) + 'm') : '')) + (d.extra ? d.extra(i) : '');
    this.tip.style.display = 'block';
    const x = g.l + (i + 0.5) / n * g.pw, tw = this.tip.offsetWidth;
    this.tip.style.left = (x + 14 + tw > g.w ? x - tw - 14 : x + 14) + 'px'; this.tip.style.top = '8px';
  }
  draw() {
    const d = this.d; if (!d || !this.el.isConnected) return;
    const { ctx, w, h } = setupCanvas(this.el, this.cv);
    const n = d.x.length; if (!n) return;
    let lo = Infinity, hi = -Infinity, vmax = 0;
    for (let i = 0; i < n; i++) { if (d.h[i] != null && d.h[i] > hi) hi = d.h[i]; if (d.l[i] != null && d.l[i] < lo) lo = d.l[i]; if (d.v && d.v[i] > vmax) vmax = d.v[i]; }
    if (!isFinite(lo)) return;
    const pad = (hi - lo) * 0.05 || 1; lo -= pad; hi += pad;
    const fmt = d.fmt || ((v) => v.toFixed(1)), tfmt = d.tfmt || fmt;
    ctx.font = FONT;
    const vh = vmax > 0 ? Math.round(h * 0.2) : 0, l = 6, t = 8, b = 20, ph = h - t - b - vh - (vh ? 6 : 0);
    const { ticks } = niceTicks(lo, hi, Math.max(2, Math.floor(ph / 48)));
    const r = Math.ceil(Math.max(...ticks.map((q) => ctx.measureText(tfmt(q)).width))) + 10, pw = w - l - r;
    this.g = { l, pw, w };
    const slot = pw / n, X = (i) => l + (i + 0.5) * slot, Y = (v) => t + (1 - (v - lo) / (hi - lo)) * ph;
    const grid = cssv('--grid'), axis = cssv('--axis'), ink2 = cssv('--text2'), up = cssv('--pos'), dn = cssv('--neg');
    ctx.lineWidth = 1; ctx.textBaseline = 'middle'; ctx.textAlign = 'left'; ctx.fillStyle = ink2;
    for (const tk of ticks) { const y = Math.round(Y(tk)) + 0.5; ctx.strokeStyle = grid; ctx.beginPath(); ctx.moveTo(l, y); ctx.lineTo(l + pw, y); ctx.stroke(); ctx.fillText(tfmt(tk), l + pw + 6, y); }
    const xf = d.xfmt || ((s) => s), nx = Math.max(2, Math.min(n, Math.floor(pw / 90)));
    ctx.textBaseline = 'alphabetic';
    for (let k = 0; k < nx; k++) {
      const i = nx === 1 ? 0 : Math.round(k * (n - 1) / (nx - 1));
      ctx.textAlign = k === 0 ? 'left' : k === nx - 1 ? 'right' : 'center';
      ctx.fillText(xf(d.x[i]), k === 0 ? l : k === nx - 1 ? l + pw : X(i), h - 5);
    }
    if (this.hi >= 0) { ctx.fillStyle = grid; ctx.fillRect(l + this.hi * slot, t, Math.max(1, slot), h - t - b); }
    const bw = slot >= 4 ? Math.max(2, Math.floor(slot * 0.66)) : 0, v0 = h - b;
    let prev = null;
    for (let i = 0; i < n; i++) {
      if (d.c[i] == null || d.h[i] == null || d.l[i] == null) continue;
      const o = d.o[i] == null ? d.c[i] : d.o[i], c = d.c[i], x = Math.round(X(i)) + 0.5;
      const col = (bw ? c >= o : prev == null || c >= prev) ? up : dn;
      ctx.strokeStyle = col; ctx.fillStyle = col; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(x, Y(d.h[i])); ctx.lineTo(x, Y(d.l[i])); ctx.stroke();
      if (bw) { const y0 = Y(Math.max(o, c)), y1 = Y(Math.min(o, c)); ctx.fillRect(Math.round(x - bw / 2), y0, bw, Math.max(1, y1 - y0)); }
      if (vh && d.v[i] > 0) { const bh = Math.max(1, d.v[i] / vmax * vh); ctx.globalAlpha = 0.45; ctx.fillRect(Math.round(x - Math.max(1, bw || 1) / 2), v0 - bh, Math.max(1, bw || 1), bh); ctx.globalAlpha = 1; }
      prev = c;
    }
    for (const mk of d.marks || []) {
      if (mk.i < 0 || mk.i >= n) continue;
      const x = Math.round(X(mk.i)) + 0.5, col = cssv(mk.color || '--warn');
      ctx.strokeStyle = col; ctx.globalAlpha = 0.55; ctx.lineWidth = 1; ctx.setLineDash([3, 3]);
      ctx.beginPath(); ctx.moveTo(x, t + 6); ctx.lineTo(x, t + ph); ctx.stroke(); ctx.setLineDash([]); ctx.globalAlpha = 1;
      ctx.fillStyle = col; ctx.beginPath(); ctx.moveTo(x - 4, t); ctx.lineTo(x + 4, t); ctx.lineTo(x, t + 6); ctx.closePath(); ctx.fill();
    }
    if (vh) { ctx.strokeStyle = axis; ctx.beginPath(); ctx.moveTo(l, v0 + 0.5); ctx.lineTo(l + pw, v0 + 0.5); ctx.stroke(); }
  }
}

/* Data for the factor-profile radar from an analysis result (used by the screen and the report).
   Eight headline axes, neighbours chosen so related tilts sit next to each other. */
const RADAR_FM = ['SIZE', 'BP', 'EY', 'ROE', 'GROWTH', 'MOM', 'BETA', 'RESVOL'];
const RADAR_SIMPLE = ['size', 'value', 'ey', 'quality', 'dy', 'mom', 'beta', 'vol'];
function factorRadar(a) {
  const m = a.fm, src = m ? m.styles : a.factors, want = m ? RADAR_FM : RADAR_SIMPLE;
  let ax = want.map((k) => src.find((x) => x.key === k)).filter(Boolean);
  if (ax.length < 5) ax = src.slice(0, 8);                         // a bundle with other style names: take what is there
  const mx = Math.max(2, Math.min(4, Math.ceil(Math.max(...ax.map((x) => Math.max(Math.abs(x.p || 0), Math.abs(x.b || 0)))))));
  return { axes: ax.map((x) => ({ name: x.name, tip: x.desc })), max: mx,
    series: [{ name: a.bench_w, color: '--bench', data: ax.map((x) => x.b), width: 1.5, dash: [4, 3] }, { name: 'Basket', color: '--accent', data: ax.map((x) => x.p), fill: true, dots: true }] };
}
