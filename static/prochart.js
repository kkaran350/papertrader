/* Pro chart: candlesticks with volume, indicators, your own trades as arrows, and a live last candle.
   Built on TradingView's open-source Lightweight Charts (Apache 2.0, static/vendor). Loaded on demand. */
import {createChart, CandlestickSeries, LineSeries, AreaSeries, HistogramSeries, createSeriesMarkers, CrosshairMode, LineStyle}
  from '/static/vendor/lightweight-charts.mjs';
import {DrawLayer} from '/static/draw.js';

export const TFS = ['1m', '5m', '15m', '1h', '1D', '1W'];
const STEP = {'1m': 60, '5m': 300, '15m': 900, '1h': 3600, '1D': 86400, '1W': 604800};
export const INDICATORS = [
  ['vol', 'Volume', null], ['sma20', 'SMA 20', '#f5c542'], ['sma50', 'SMA 50', '#38bdf8'], ['sma200', 'SMA 200', '#c084fc'],
  ['ema9', 'EMA 9', '#fb923c'], ['ema21', 'EMA 21', '#34d399'], ['bb', 'Bollinger Bands (20, 2)', '#94a3b8'],
  ['vwap', 'VWAP (intraday)', '#f472b6'], ['rsi', 'RSI 14', '#a78bfa'], ['macd', 'MACD (12, 26, 9)', '#38bdf8']];
const COLOR = Object.fromEntries(INDICATORS.map(([k, , c]) => [k, c]));

/* ---------- indicator maths (arrays aligned with bars; null where not enough data yet) ---------- */
const sma = (v, n) => { const o = Array(v.length).fill(null); let s = 0; v.forEach((x, i) => { s += x; if (i >= n) s -= v[i - n]; if (i >= n - 1) o[i] = s / n; }); return o; };
function ema(v, n) { const o = Array(v.length).fill(null), k = 2 / (n + 1); let e = null, s = 0, c = 0;
  v.forEach((x, i) => { if (x === null) return; if (e === null) { s += x; c++; if (c === n) { e = s / n; o[i] = e; } } else { e = x * k + e * (1 - k); o[i] = e; } }); return o; }
function bands(v, n = 20, m = 2) { const mid = sma(v, n); return mid.map((a, i) => { if (a === null) return null;
  let s = 0; for (let j = i - n + 1; j <= i; j++) s += (v[j] - a) ** 2; const d = Math.sqrt(s / n) * m; return [a + d, a, a - d]; }); }
function rsi(v, n = 14) { const o = Array(v.length).fill(null); let up = 0, dn = 0;
  for (let i = 1; i < v.length; i++) { const d = v[i] - v[i - 1], u = Math.max(d, 0), w = Math.max(-d, 0);
    if (i <= n) { up += u / n; dn += w / n; if (i === n) o[i] = dn ? 100 - 100 / (1 + up / dn) : 100; }
    else { up = (up * (n - 1) + u) / n; dn = (dn * (n - 1) + w) / n; o[i] = dn ? 100 - 100 / (1 + up / dn) : 100; } } return o; }
function macd(v) { const f = ema(v, 12), s = ema(v, 26), m = f.map((a, i) => a === null || s[i] === null ? null : a - s[i]);
  const sig = ema(m, 9); return m.map((a, i) => a === null || sig[i] === null ? null : [a, sig[i], a - sig[i]]); }
function vwap(bars, day) { let pv = 0, vv = 0, d = null;
  return bars.map(b => { const k = day(b.t); if (k !== d) { d = k; pv = vv = 0; } const tp = (b.h + b.l + b.c) / 3; pv += tp * b.v; vv += b.v; return vv ? pv / vv : null; }); }
export const _math = {sma, ema, bands, rsi, macd, vwap};   // for tests

/* ---------- time zones: the chart shows exchange time ---------- */
function zoneShift(tz) {
  if (tz === 'Asia/Kolkata') return () => 19800;
  const f = new Intl.DateTimeFormat('en-US', {timeZone: tz, hourCycle: 'h23', year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: 'numeric'}), memo = {};
  return t => { const k = Math.floor(t / 86400); if (memo[k] !== undefined) return memo[k];
    const p = Object.fromEntries(f.formatToParts(new Date(t * 1000)).map(x => [x.type, x.value]));
    return memo[k] = (Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute) / 1000 - Math.floor(t / 60) * 60); };
}

const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const store = {get: (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } }, set: (k, v) => localStorage.setItem(k, JSON.stringify(v))};

/* One chart in el. opts: {api, symbol, fmt(price) -> text, avg (your average price, optional), onState()} */
export class ProChart {
  constructor(el, opts) {
    this.el = el; this.o = opts; this.tf = store.get('pt-tf', '5m'); this.type = store.get('pt-ctype', 'candles');
    this.on = new Set(store.get('pt-ind', ['vol', 'sma50'])); this.data = null; this.gen = 0;
    this.layer = new DrawLayer(el.querySelector('.pcbox'), el.querySelector('.pcdraw'), {fmt: opts.fmt, onChange: items => this.saveDrawings(items),
      confirm: m => confirm(m), ask: (m, v) => prompt(m, v)});
  }
  saveDrawings(items) {                          // saved to your account a moment after the last change
    clearTimeout(this.saveT); const sym = this.o.symbol;
    this.saveNow = () => { this.saveNow = null; return this.o.api('/api/drawings', {quiet: true, method: 'PUT', keepalive: true, headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({symbol: sym, items})}).catch(e => this.o.onError && this.o.onError('Drawings not saved: ' + e.message)); };
    this.saveT = setTimeout(() => this.saveNow && this.saveNow(), 600);
  }
  set(k, v) {
    if (k === 'tf') { this.tf = v; store.set('pt-tf', v); return this.load(); }
    if (k === 'type') { this.type = v; store.set('pt-ctype', v); }
    if (k === 'ind') { this.on.has(v) ? this.on.delete(v) : this.on.add(v); store.set('pt-ind', [...this.on]); }
    this.draw();
  }
  async load() {
    const g = ++this.gen, sym = this.o.symbol, tf = this.tf; this.el.classList.add('loading');
    let d = null;
    for (let k = 0; k < 2 && !(d && d.bars.length > 1); k++) {        // Yahoo sometimes hiccups: try once more
      try { d = await this.o.api(`/api/candles?symbol=${encodeURIComponent(sym)}&tf=${tf}`, {quiet: true}); } catch { d = null; }
      if (g !== this.gen) return;
      if (!(d && d.bars.length > 1) && !k) await new Promise(r => setTimeout(r, 1200));
    }
    this.el.classList.remove('loading');
    this.data = d && d.bars.length > 1 ? d : null; this.fetched = Date.now();
    if (d && !this.drawLoaded) { this.layer.items = d.drawings || []; this.drawLoaded = true; this.layer.renderBar(); }
    this.draw();
  }
  destroy() { this.gen++; clearTimeout(this.saveT); if (this.saveNow) this.saveNow(); this.layer.detach(); if (this.chart) this.chart.remove(); this.chart = null; }

  draw(keepRange) {
    const range = keepRange && this.chart ? this.chart.timeScale().getVisibleLogicalRange() : null;
    if (this.chart) { this.chart.remove(); this.chart = null; }
    const box = this.el.querySelector('.pcbox'); box.innerHTML = '';
    if (!this.data) { this.layer.detach(); box.innerHTML = `<div class="pcempty">Chart unavailable right now. Pick a timeframe to try again.</div>`; return; }
    const up = css('--up'), dn = css('--dn'), text = css('--muted'), line = css('--line'), intraday = STEP[this.tf] < 86400;
    const shift = zoneShift(this.data.tz), T = t => t + shift(t);
    const bars = this.data.bars, closes = bars.map(b => b.c), times = bars.map(b => T(b.t));
    const chart = this.chart = createChart(box, {
      autoSize: true,
      layout: {background: {color: 'transparent'}, textColor: text, fontFamily: 'Inter, ui-sans-serif, system-ui, sans-serif', fontSize: 11,
        panes: {separatorColor: line, separatorHoverColor: line}, attributionLogo: true},
      grid: {vertLines: {color: line}, horzLines: {color: line}},
      rightPriceScale: {borderColor: line}, timeScale: {borderColor: line, timeVisible: intraday, secondsVisible: false, rightOffset: 4},
      crosshair: {mode: CrosshairMode.Normal}, localization: {priceFormatter: this.o.fmt},
    });
    const main = this.type === 'line'
      ? chart.addSeries(AreaSeries, {lineColor: css('--accent') || '#38bdf8', topColor: 'rgba(56,189,248,.28)', bottomColor: 'rgba(56,189,248,0)', lineWidth: 2})
      : chart.addSeries(CandlestickSeries, {upColor: up, downColor: dn, borderVisible: false, wickUpColor: up, wickDownColor: dn});
    main.setData(this.type === 'line' ? bars.map((b, i) => ({time: times[i], value: b.c}))
      : bars.map((b, i) => ({time: times[i], open: b.o, high: b.h, low: b.l, close: b.c})));
    this.main = main; this.T = T; this.series = {};
    this.layer.attach(chart, main, bars.map(b => b.t), STEP[this.tf]);
    if (this.on.has('vol')) main.priceScale().applyOptions({scaleMargins: {top: 0.08, bottom: 0.22}});   // leave room for volume
    const add = (key, type, opts, pane = 0) => (this.series[key] = chart.addSeries(type, {lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false, ...opts}, pane));
    const put = (s, vals) => s.setData(vals.map((v, i) => v === null ? {time: times[i]} : {time: times[i], value: v}));
    const has = k => this.on.has(k) && !(k === 'vwap' && !intraday);
    if (has('vol') && bars.some(b => b.v)) {
      const v = add('vol', HistogramSeries, {priceFormat: {type: 'volume'}, priceScaleId: 'vol'});
      v.priceScale().applyOptions({scaleMargins: {top: 0.82, bottom: 0}});
      v.setData(bars.map((b, i) => ({time: times[i], value: b.v, color: (b.c >= b.o ? up : dn) + '55'})));
    }
    for (const k of ['sma20', 'sma50', 'sma200']) if (has(k)) put(add(k, LineSeries, {color: COLOR[k], lineWidth: 1.5}), sma(closes, +k.slice(3)));
    for (const k of ['ema9', 'ema21']) if (has(k)) put(add(k, LineSeries, {color: COLOR[k], lineWidth: 1.5}), ema(closes, +k.slice(3)));
    if (has('bb')) { const b = bands(closes);
      [0, 1, 2].forEach(j => put(add('bb' + j, LineSeries, {color: COLOR.bb, lineWidth: 1, lineStyle: j === 1 ? LineStyle.Dashed : LineStyle.Solid}), b.map(x => x && x[j]))); }
    if (has('vwap')) put(add('vwap', LineSeries, {color: COLOR.vwap, lineWidth: 1.5}), vwap(bars, t => Math.floor(T(t) / 86400)));
    let pane = 1;
    if (has('rsi')) { const s = add('rsi', LineSeries, {color: COLOR.rsi, lineWidth: 1.5, lastValueVisible: true}, pane++); put(s, rsi(closes));
      for (const [p, c] of [[70, dn], [30, up]]) s.createPriceLine({price: p, color: c, lineStyle: LineStyle.Dashed, lineWidth: 1, axisLabelVisible: false}); }
    if (has('macd')) { const m = macd(closes), p = pane++;
      const h = add('macdh', HistogramSeries, {}, p); h.setData(m.map((x, i) => x ? {time: times[i], value: x[2], color: (x[2] >= 0 ? up : dn) + '99'} : {time: times[i]}));
      put(add('macd', LineSeries, {color: COLOR.macd, lineWidth: 1.5}, p), m.map(x => x && x[0]));
      put(add('macds', LineSeries, {color: '#fb923c', lineWidth: 1.2}, p), m.map(x => x && x[1])); }
    const panes = chart.panes(); panes.forEach((p, i) => p.setStretchFactor(i ? 1 : panes.length > 2 ? 3.2 : 3.6));   // price pane ~70%

    // your trades: arrows on the bar each one happened in
    const fills = (this.data.fills || []).filter(f => f.ts >= bars[0].t), mk = [];
    let j = 0;
    for (const f of fills) { while (j + 1 < bars.length && bars[j + 1].t <= f.ts) j++;
      mk.push(f.side === 'BUY' ? {time: times[j], position: 'belowBar', color: up, shape: 'arrowUp', text: `B ${f.qty}`}
        : {time: times[j], position: 'aboveBar', color: dn, shape: 'arrowDown', text: `S ${f.qty}`}); }
    createSeriesMarkers(main, mk);
    if (this.o.avg) main.createPriceLine({price: this.o.avg, color: css('--accent') || '#38bdf8', lineStyle: LineStyle.Dashed, lineWidth: 1, title: 'Your avg'});

    // legend: OHLC and indicator values under the crosshair (latest bar otherwise)
    const leg = this.el.querySelector('.pcleg'), f = this.o.fmt, ind = this.data.tz === 'Asia/Kolkata',
      vf = v => ind ? (v >= 1e7 ? (v / 1e7).toFixed(2) + ' cr' : v >= 1e5 ? (v / 1e5).toFixed(2) + ' lakh' : v >= 1e3 ? (v / 1e3).toFixed(1) + 'K' : String(v))
        : v >= 1e9 ? (v / 1e9).toFixed(2) + 'B' : v >= 1e6 ? (v / 1e6).toFixed(2) + 'M' : v >= 1e3 ? (v / 1e3).toFixed(1) + 'K' : String(v);
    const show = i => { if (i == null || i < 0 || i >= bars.length) i = bars.length - 1; const b = bars[i], p = i ? bars[i - 1].c : b.o, ch = b.c - p;
      const iv = Object.entries(this.series).filter(([k]) => !['vol', 'macdh', 'macds', 'bb0', 'bb2'].includes(k)).map(([k, s]) => {
        const d = s.dataByIndex(i); if (!d || d.value === undefined) return '';
        const name = {bb1: 'BB', macd: 'MACD'}[k] || INDICATORS.find(x => x[0] === k)[1];
        return `<span style="color:${COLOR[k.replace(/\d$/, '')] || COLOR[k]}">${name} ${k === 'rsi' ? d.value.toFixed(1) : f(d.value)}</span>`; }).join('');
      leg.innerHTML = `<span>O <b>${f(b.o)}</b></span><span>H <b>${f(b.h)}</b></span><span>L <b>${f(b.l)}</b></span><span>C <b>${f(b.c)}</b></span>
        <span class="${ch >= 0 ? 'up' : 'dn'}">${ch >= 0 ? '+' : ''}${f(ch)} (${(ch / p * 100).toFixed(2)}%)</span>${b.v ? `<span>Vol <b>${vf(b.v)}</b></span>` : ''}${iv}`; };
    chart.subscribeCrosshairMove(p => show(p.logical));
    this.show = show; show();
    if (range) chart.timeScale().setVisibleLogicalRange(range);
    else { const n = intraday ? Math.min(bars.length, this.tf === '1m' ? 180 : 150) : Math.min(bars.length, this.tf === '1W' ? 156 : 180);
      chart.timeScale().setVisibleLogicalRange({from: bars.length - n, to: bars.length + 3}); }
  }

  /* A new price: grow the latest candle, and fetch fresh bars once a minute on intraday timeframes. */
  live(price) {
    if (!this.data || !this.chart || !price) return;
    const bars = this.data.bars, b = bars[bars.length - 1], now = Date.now() / 1000;
    if (STEP[this.tf] < 86400 && Date.now() - this.fetched > 60000 && !this.refetching) { this.refetch(); return; }
    if (now >= b.t + STEP[this.tf] || now < b.t) return;
    if (b.c === price) return;
    b.c = price; b.h = Math.max(b.h, price); b.l = Math.min(b.l, price);
    this.main.update(this.type === 'line' ? {time: this.T(b.t), value: price} : {time: this.T(b.t), open: b.o, high: b.h, low: b.l, close: price});
    this.show();
  }
  async refetch() {
    this.refetching = true; const g = this.gen;
    try { const d = await this.o.api(`/api/candles?symbol=${encodeURIComponent(this.o.symbol)}&tf=${this.tf}`, {quiet: true});
      if (g === this.gen && d.bars.length > 1) { this.data = d; this.fetched = Date.now(); this.draw(true); } }
    catch { this.fetched = Date.now(); }
    finally { this.refetching = false; }
  }
}
