/* Drawing tools for the pro chart: trend line, ray, horizontal level, rectangle, Fibonacci retracement and text.
   Drawings are anchored to (time, price), so they stay put when you switch timeframes, and they are painted by a
   Lightweight Charts "primitive" so they pan and zoom with the chart. */

export const TOOLS = [
  ['cursor', 'Select / move (Esc)', '<path d="M5 3l12 8-5.5 1.2L9 18z"/>'],
  ['trend', 'Trend line', '<path d="M4 18L18 5"/><circle cx="4" cy="18" r="1.8"/><circle cx="18" cy="5" r="1.8"/>'],
  ['ray', 'Ray (extends right)', '<path d="M4 17L21 6"/><circle cx="4" cy="17" r="1.8"/><circle cx="11" cy="12.5" r="1.8"/>'],
  ['hline', 'Horizontal level', '<path d="M2 11h18"/><circle cx="11" cy="11" r="1.8"/>'],
  ['rect', 'Rectangle zone', '<rect x="4" y="6" width="14" height="10" rx="1"/>'],
  ['fib', 'Fibonacci retracement', '<path d="M3 4h16M3 8.5h16M3 12h16M3 15.5h16M3 19h16" stroke-width="1.3"/>'],
  ['text', 'Text note', '<path d="M5 5h12M11 5v13"/>'],
];
export const COLORS = ['#38bdf8', '#f5c542', '#34d399', '#f472b6', '#fb923c', '#a78bfa', '#ff5a6e', '#e7edff'];
const FIB = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1];
const TWO = new Set(['trend', 'ray', 'rect', 'fib']);
const uid = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 7);

function segDist(px, py, a, b) {                 // distance from a point to segment a-b
  const dx = b.x - a.x, dy = b.y - a.y, L = dx * dx + dy * dy;
  const k = L ? Math.max(0, Math.min(1, ((px - a.x) * dx + (py - a.y) * dy) / L)) : 0;
  return Math.hypot(px - (a.x + k * dx), py - (a.y + k * dy));
}
const alpha = (hex, a) => hex + Math.round(a * 255).toString(16).padStart(2, '0');

export class DrawLayer {
  /* box: the element holding the chart; bar: element for the tool strip; opts: {fmt, onChange(items), confirm, ask} */
  constructor(box, bar, opts) {
    this.box = box; this.bar = bar; this.o = opts; this.items = []; this.tool = 'cursor'; this.color = COLORS[0];
    this.sel = null; this.pending = null; this.drag = null; this.chart = null;
    this.prim = {                                  // the Lightweight Charts primitive
      attached: p => { this.req = p.requestUpdate; },
      detached: () => { this.req = null; },
      updateAllViews: () => {},
      paneViews: () => [{zOrder: () => 'top', renderer: () => ({draw: t => t.useMediaCoordinateSpace(s => this.paint(s.context, s.mediaSize))})}],
      priceAxisViews: () => this.axisViews(),
    };
    this.renderBar(); this.wire();
  }

  /* ---------- chart hookup (called each time the chart is rebuilt) ---------- */
  attach(chart, series, times, step) {
    this.chart = chart; this.series = series; this.times = times; this.step = step;
    series.attachPrimitive(this.prim); this.applyMode();
  }
  detach() { this.chart = null; this.series = null; }
  update() { if (this.req) this.req(); }

  /* time <-> x through the bar list, so a line drawn on 5-minute bars lands in the right place on daily bars */
  tToL(t) {
    const T = this.times, n = T.length; if (!n) return 0;
    if (t <= T[0]) return (t - T[0]) / this.step;
    if (t >= T[n - 1]) return n - 1 + (t - T[n - 1]) / this.step;
    let lo = 0, hi = n - 1; while (hi - lo > 1) { const m = (lo + hi) >> 1; T[m] <= t ? lo = m : hi = m; }
    return lo + (t - T[lo]) / (T[hi] - T[lo]);
  }
  lToT(l) {
    const T = this.times, n = T.length;
    if (l <= 0) return T[0] + l * this.step;
    if (l >= n - 1) return T[n - 1] + (l - n + 1) * this.step;
    const i = Math.floor(l); return T[i] + (l - i) * (T[i + 1] - T[i]);
  }
  xy(pt) {
    const x = this.chart.timeScale().logicalToCoordinate(this.tToL(pt.t)), y = this.series.priceToCoordinate(pt.p);
    return x === null || y === null ? null : {x, y};
  }
  pt(x, y) {
    const l = this.chart.timeScale().coordinateToLogical(x), p = this.series.coordinateToPrice(y);
    return l === null || p === null ? null : {t: Math.round(this.lToT(l)), p: +p.toPrecision(10)};
  }
  local(e) {                                       // pointer position inside the price pane, or null outside it
    if (!this.chart) return null;
    const r = this.box.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
    const w = this.chart.timeScale().width(), h = this.chart.panes()[0].getHeight();
    return x >= 0 && y >= 0 && x <= w && y <= h ? {x, y} : null;
  }

  /* ---------- painting ---------- */
  shapes(d) {                                      // pixel geometry of one drawing
    const P = d.pts.map(p => this.xy(p)); if (P.some(p => !p)) return null;
    return P;
  }
  paint(ctx, size) {
    if (!this.chart) return;
    const all = this.pending ? [...this.items, this.pending] : this.items;
    for (const d of all) {
      const P = this.shapes(d); if (!P) continue;
      const on = d.id === this.sel || d === this.pending;
      ctx.save(); ctx.strokeStyle = d.color; ctx.fillStyle = d.color; ctx.lineWidth = on ? 2 : 1.6; ctx.lineCap = 'round';
      ctx.font = '600 11px Inter, ui-sans-serif, system-ui, sans-serif';
      const [a, b] = P;
      if (d.type === 'trend') { ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke(); }
      else if (d.type === 'ray') {
        let ex = b.x, ey = b.y; const dx = b.x - a.x, dy = b.y - a.y;
        if (Math.abs(dx) > 0.01 || Math.abs(dy) > 0.01) { const k = 4 * (size.width + size.height) / Math.hypot(dx, dy); ex = a.x + dx * k; ey = a.y + dy * k; }
        ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(ex, ey); ctx.stroke();
      }
      else if (d.type === 'hline') {
        ctx.setLineDash([6, 4]); ctx.beginPath(); ctx.moveTo(0, a.y); ctx.lineTo(size.width, a.y); ctx.stroke(); ctx.setLineDash([]);
        if (d.text) { ctx.fillText(d.text, 6, a.y - 5); }
      }
      else if (d.type === 'rect') {
        const x = Math.min(a.x, b.x), y = Math.min(a.y, b.y), w = Math.abs(b.x - a.x), h = Math.abs(b.y - a.y);
        ctx.fillStyle = alpha(d.color, 0.12); ctx.fillRect(x, y, w, h); ctx.strokeRect(x, y, w, h);
      }
      else if (d.type === 'fib') {
        const x1 = Math.min(a.x, b.x), x2 = Math.max(Math.max(a.x, b.x), x1 + 60), p1 = d.pts[0].p, p2 = d.pts[1].p;
        ctx.lineWidth = 1; ctx.textBaseline = 'bottom';
        FIB.forEach((r, i) => {
          const price = p2 + (p1 - p2) * r, y = this.series.priceToCoordinate(price); if (y === null) return;
          if (i) { const y0 = this.series.priceToCoordinate(p2 + (p1 - p2) * FIB[i - 1]); if (y0 !== null) { ctx.fillStyle = alpha(d.color, i % 2 ? 0.07 : 0.12); ctx.fillRect(x1, y0, x2 - x1, y - y0); } }
          ctx.strokeStyle = d.color; ctx.beginPath(); ctx.moveTo(x1, y); ctx.lineTo(x2, y); ctx.stroke();
          ctx.fillStyle = d.color; ctx.fillText(`${r} (${this.o.fmt(price)})`, x1 + 3, y - 2);
        });
        ctx.setLineDash([4, 4]); ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke(); ctx.setLineDash([]);
      }
      else if (d.type === 'text') {
        const t = d.text || 'Note', w = ctx.measureText(t).width + 12;
        ctx.fillStyle = alpha(d.color, 0.18); ctx.beginPath(); ctx.roundRect(a.x, a.y - 11, w, 22, 6); ctx.fill();
        ctx.lineWidth = 1; ctx.stroke(); ctx.fillStyle = d.color; ctx.textBaseline = 'middle'; ctx.fillText(t, a.x + 6, a.y);
      }
      if (on && d.type !== 'text') for (const p of (d.type === 'hline' ? [] : P)) {
        ctx.beginPath(); ctx.arc(p.x, p.y, 4.5, 0, 7); ctx.fillStyle = '#0b1120'; ctx.fill(); ctx.lineWidth = 2; ctx.stroke(); }
      ctx.restore();
    }
  }
  axisViews() {
    if (!this.chart) return [];
    return this.items.filter(d => d.type === 'hline' || d.id === this.sel).flatMap(d => d.type === 'hline' || d.type === 'text' ? [d.pts[0]] : d.pts)
      .map((p, i, arr) => { const d = this.items.find(x => x.pts.includes(p)), y = this.series.priceToCoordinate(p.p);
        return {coordinate: () => y ?? -100, text: () => this.o.fmt(p.p), textColor: () => '#04101f', backColor: () => d.color, visible: () => y !== null}; });
  }

  /* ---------- hit testing ---------- */
  hit(x, y, tol) {
    for (let k = this.items.length - 1; k >= 0; k--) {
      const d = this.items[k], P = this.shapes(d); if (!P) continue;
      const [a, b] = P, near = (p) => Math.hypot(x - p.x, y - p.y) <= tol + 2;
      if (TWO.has(d.type)) { const h = P.findIndex(near); if (h >= 0) return {d, h}; }
      let body = false;
      if (d.type === 'trend') body = segDist(x, y, a, b) <= tol;
      else if (d.type === 'ray') { const dx = b.x - a.x, dy = b.y - a.y, k2 = 1e4 / (Math.hypot(dx, dy) || 1); body = segDist(x, y, a, {x: a.x + dx * k2, y: a.y + dy * k2}) <= tol; }
      else if (d.type === 'hline') body = Math.abs(y - a.y) <= tol;
      else if (d.type === 'rect' || d.type === 'fib') { const x1 = Math.min(a.x, b.x), x2 = Math.max(a.x, b.x, x1 + (d.type === 'fib' ? 60 : 0)), y1 = Math.min(a.y, b.y), y2 = Math.max(a.y, b.y);
        body = x >= x1 - tol && x <= x2 + tol && y >= y1 - tol && y <= y2 + tol; }
      else if (d.type === 'text') body = x >= a.x - tol && x <= a.x + 12 + 7 * (d.text || 'Note').length + tol && Math.abs(y - a.y) <= 11 + tol;
      if (body) return {d, h: -1};
    }
    return null;
  }

  /* ---------- tool strip ---------- */
  renderBar() {
    const svg = p => `<svg viewBox="0 0 22 22" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${p}</svg>`;
    this.bar.innerHTML = TOOLS.map(([k, l, p]) => `<button data-tool="${k}" title="${l}" aria-label="${l}" class="${k === this.tool ? 'on' : ''}">${svg(p)}</button>`).join('') +
      `<span class="dsep"></span><button data-dact="color" title="Colour" aria-label="Colour"><i class="dot" style="background:${this.color}"></i></button>
       <div class="dcolors" hidden>${COLORS.map(c => `<button data-color="${c}" style="background:${c}" aria-label="${c}"></button>`).join('')}</div>
       <button data-dact="del" title="Delete selected (Del)" aria-label="Delete selected" ${this.sel ? '' : 'disabled'}>${svg('<path d="M5 7h12M9 7V5h4v2M7 7l1 11h6l1-11"/>')}</button>
       <button data-dact="clear" title="Clear all drawings on this stock" aria-label="Clear all" ${this.items.length ? '' : 'disabled'}>${svg('<path d="M4 4l14 14M18 4L4 18"/>')}</button>`;
  }
  setTool(t) {
    this.tool = t; this.pending = null;
    this.bar.querySelectorAll('[data-tool]').forEach(b => b.classList.toggle('on', b.dataset.tool === t));
    this.applyMode(); this.update();
  }
  applyMode() {
    const drawing = this.tool !== 'cursor';
    this.box.classList.toggle('drawing', drawing);
    if (this.chart) this.chart.applyOptions({handleScroll: !drawing, handleScale: !drawing});
  }
  changed() { this.renderBar(); this.update(); this.o.onChange(this.items); }
  select(id) { this.sel = id; this.renderBar(); this.update(); }
  remove(id) { this.items = this.items.filter(d => d.id !== id); if (this.sel === id) this.sel = null; this.changed(); }

  /* ---------- pointer handling ---------- */
  wire() {
    this.bar.addEventListener('click', e => {
      const b = e.target.closest('button'); if (!b) return;
      if (b.dataset.tool) return this.setTool(b.dataset.tool === this.tool && b.dataset.tool !== 'cursor' ? 'cursor' : b.dataset.tool);
      if (b.dataset.color) { this.color = b.dataset.color; const d = this.items.find(x => x.id === this.sel); if (d) d.color = this.color;
        this.renderBar(); if (d) this.changed(); return; }
      if (b.dataset.dact === 'color') { this.bar.querySelector('.dcolors').hidden = !this.bar.querySelector('.dcolors').hidden; return; }
      if (b.dataset.dact === 'del' && this.sel) return this.remove(this.sel);
      if (b.dataset.dact === 'clear' && this.items.length && this.o.confirm(`Remove all ${this.items.length} drawing${this.items.length > 1 ? 's' : ''} on this stock?`)) {
        this.items = []; this.sel = null; this.changed(); }
    });
    const stop = e => { if (this.grab) { e.stopPropagation(); if (e.cancelable && e.type !== 'pointerdown') e.preventDefault(); } };
    for (const ev of ['mousedown', 'touchstart', 'touchmove', 'mousemove', 'wheel']) this.box.addEventListener(ev, stop, {capture: true, passive: false});
    this.box.addEventListener('pointerdown', e => this.down(e), {capture: true});
    this.box.addEventListener('pointermove', e => this.move(e), {capture: true});
    addEventListener('pointerup', e => this.up(e));
    this.box.addEventListener('dblclick', e => {
      const p = this.local(e), h = p && this.hit(p.x, p.y, 8);
      if (h && (h.d.type === 'text' || h.d.type === 'hline')) { const t = this.o.ask(h.d.type === 'text' ? 'Note text' : 'Label for this level (optional)', h.d.text || '');
        if (t !== null) { h.d.text = t.slice(0, 80); this.changed(); } }
    });
    addEventListener('keydown', e => {
      if (!this.chart || !this.box.isConnected || /INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName)) return;
      if ((e.key === 'Delete' || e.key === 'Backspace') && this.sel) { e.preventDefault(); this.remove(this.sel); }
      else if (e.key === 'Escape' && (this.pending || this.tool !== 'cursor' || this.sel)) { this.sel = null; this.setTool('cursor'); this.renderBar(); }
    });
  }
  down(e) {
    const p = this.local(e); this.grab = false; if (!p || e.button > 0) return;
    const tol = e.pointerType === 'touch' ? 14 : 7;
    if (this.tool === 'cursor') {
      const h = this.hit(p.x, p.y, tol);
      if (!h) { if (this.sel) this.select(null); return; }
      this.grab = true; e.stopPropagation(); this.select(h.d.id);
      this.drag = {d: h.d, h: h.h, start: this.pt(p.x, p.y), orig: h.d.pts.map(q => ({...q})), moved: false};
      return;
    }
    this.grab = true; e.stopPropagation();
    const q = this.pt(p.x, p.y); if (!q) return;
    if (this.pending) { this.pending.pts[1] = q; return this.finish(); }
    if (!TWO.has(this.tool)) {
      let text = '';
      if (this.tool === 'text') { text = this.o.ask('Note text', ''); if (!text) { this.grab = false; return this.setTool('cursor'); } }
      this.items.push({id: uid(), type: this.tool, pts: [q], color: this.color, text: text.slice(0, 80)});
      this.sel = this.items[this.items.length - 1].id; this.setTool('cursor'); return this.changed();
    }
    this.pending = {id: uid(), type: this.tool, pts: [q, {...q}], color: this.color, text: ''};
    this.drag = {creating: true, x: p.x, y: p.y}; this.update();
  }
  move(e) {
    const p = this.local(e);
    if (!p) return;
    if (this.pending) { const q = this.pt(p.x, p.y); if (q) { this.pending.pts[1] = q; this.update(); } if (this.grab) e.stopPropagation(); return; }
    if (this.drag && !this.drag.creating) {
      e.stopPropagation(); const q = this.pt(p.x, p.y); if (!q || !this.drag.start) return;
      const {d, h, orig, start} = this.drag; this.drag.moved = true;
      if (h >= 0) d.pts[h] = q;
      else d.pts = orig.map(o => ({t: Math.round(o.t + q.t - start.t), p: +(o.p + q.p - start.p).toPrecision(10)}));
      this.update(); return;
    }
    if (this.tool === 'cursor' && e.pointerType === 'mouse') {
      const h = this.hit(p.x, p.y, 7); this.box.style.cursor = h ? (h.h >= 0 ? 'grab' : 'move') : '';
    }
  }
  up(e) {
    if (this.drag && this.drag.creating && this.pending) {
      const p = this.local(e) || {x: this.drag.x, y: this.drag.y};
      if (Math.hypot(p.x - this.drag.x, p.y - this.drag.y) > 6) this.finish();   // dragged: done. Clicked: wait for the 2nd click
      this.drag = null;
    } else if (this.drag) { const moved = this.drag.moved; this.drag = null; if (moved) this.changed(); }
    this.grab = false;
  }
  finish() {
    const d = this.pending; this.pending = null; this.drag = null;
    const [a, b] = d.pts, A = this.xy(a), B = this.xy(b);
    if (A && B && Math.hypot(A.x - B.x, A.y - B.y) < 4) { this.update(); return; }   // too small: ignore
    this.items.push(d); this.sel = d.id; this.setTool('cursor'); this.changed();
  }
}
