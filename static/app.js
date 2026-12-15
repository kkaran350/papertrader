/* PaperTrader front end. Plain JS module, no build step. */
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const inr = (n, d = 2) => (n < 0 ? '-' : '') + '₹' + Math.abs(n).toLocaleString('en-IN', {minimumFractionDigits: d, maximumFractionDigits: d});
const num = (n, d = 2) => (Math.abs(n) < 0.5 / 10 ** d ? 0 : Number(n)).toLocaleString('en-IN', {minimumFractionDigits: d, maximumFractionDigits: d});
const sgn = n => n > 0 ? 'up' : n < 0 ? 'dn' : '';
const sg = (n, d = 2) => (n >= 0.5 / 10 ** d ? '+' : '') + num(n, d);
const disp = s => esc(s.replace(/\.(NS|BO)$/, '')), exc = s => s.endsWith('.BO') ? 'BSE' : 'NSE';
function toast(m, k) { const t = document.createElement('div'); t.className = 'toast ' + (k || ''); t.textContent = m; $('#toasts').append(t); setTimeout(() => t.remove(), 4500); }

/* ---------- auth ---------- */
const cfg = await (await fetch('/api/config')).json();
let sb = null;
if (cfg.auth_mode === 'supabase') {
  if (!cfg.supabase_url || !cfg.supabase_anon_key) document.body.innerHTML = '<p style="padding:40px;font:15px system-ui">Server is missing SUPABASE_URL / SUPABASE_ANON_KEY. See README.</p>';
  const { createClient } = await import('https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2/+esm');
  sb = createClient(cfg.supabase_url, cfg.supabase_anon_key);
}
async function token() {
  if (sb) { const { data } = await sb.auth.getSession(); return data.session?.access_token; }
  return localStorage.devEmail ? 'dev:' + localStorage.devEmail : null;
}
async function api(u, o = {}) {
  const t = await token();
  const r = await fetch(u, {...o, headers: {...(o.headers || {}), ...(t ? {Authorization: 'Bearer ' + t} : {})}});
  let j = null; try { j = await r.json(); } catch (e) {}
  if (r.status === 401) { await logout(true); throw new Error('Please log in again'); }
  if (!r.ok) throw new Error(j && (typeof j.detail === 'string' ? j.detail : j.detail?.[0]?.msg) || 'Request failed');
  return j;
}
const send = (m, u, b) => api(u, {method: m, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b || {})});
const post = (u, b) => send('POST', u, b);

function authView(view, note) {
  const v = $('#authview'), m = note ? `<div class="msg ${note[1] || ''}">${esc(note[0])}</div>` : '';
  const google = sb ? `<button class="oauth" data-auth="google"><svg width="16" height="16" viewBox="0 0 48 48"><path fill="#EA4335" d="M24 9.5c3.5 0 6.6 1.2 9.1 3.6l6.8-6.8C35.8 2.4 30.3 0 24 0 14.6 0 6.6 5.4 2.7 13.3l7.9 6.2C12.4 13.6 17.7 9.5 24 9.5z"/><path fill="#4285F4" d="M46.1 24.5c0-1.6-.1-3.1-.4-4.5H24v9h12.4c-.5 2.9-2.2 5.3-4.6 6.9l7.4 5.7c4.3-4 6.9-9.9 6.9-17.1z"/><path fill="#FBBC05" d="M10.6 28.5c-.5-1.4-.8-2.9-.8-4.5s.3-3.1.8-4.5l-7.9-6.2C1 16.6 0 20.2 0 24s1 7.4 2.7 10.7l7.9-6.2z"/><path fill="#34A853" d="M24 48c6.5 0 11.9-2.1 15.9-5.8l-7.4-5.7c-2.1 1.4-4.8 2.3-8.5 2.3-6.3 0-11.6-4.1-13.5-9.8l-7.9 6.2C6.6 42.6 14.6 48 24 48z"/></svg>Continue with Google</button><div class="or">or with email</div>` : '';
  if (!sb) v.innerHTML = `<h1>Log in (dev mode)</h1><div class="sub">Local development login: no password needed.</div>${m}
    <form data-form="dev"><div class="devnote">AUTH_MODE=dev: anyone can log in as anyone. Never deploy like this.</div><input name="email" type="email" placeholder="you@example.com" required><button class="go">Continue</button></form>`;
  else if (view === 'signup') v.innerHTML = `<h1>Create your free account</h1><div class="sub">Start with ₹10,00,000 of virtual money.</div>${m}${google}
    <form data-form="signup"><input name="email" type="email" placeholder="Email" autocomplete="email" required><input name="password" type="password" placeholder="Password (min. 8 characters)" minlength="8" autocomplete="new-password" required>
    <label class="check"><input type="checkbox" name="agree" required> <span>I agree to the <a href="/terms" target="_blank">Terms</a> and <a href="/privacy" target="_blank">Privacy Policy</a>, and understand this is virtual money for practice only.</span></label>
    <button class="go">Create account</button></form><div class="links"><span class="mut">Already have an account?</span><button class="link" data-auth="login">Log in</button></div>`;
  else if (view === 'forgot') v.innerHTML = `<h1>Reset your password</h1><div class="sub">We'll email you a reset link.</div>${m}
    <form data-form="forgot"><input name="email" type="email" placeholder="Email" required><button class="go">Send reset link</button></form><div class="links"><button class="link" data-auth="login">Back to log in</button></div>`;
  else if (view === 'newpass') v.innerHTML = `<h1>Choose a new password</h1><div class="sub">&nbsp;</div>${m}
    <form data-form="newpass"><input name="password" type="password" placeholder="New password (min. 8 characters)" minlength="8" autocomplete="new-password" required><button class="go">Save password</button></form>`;
  else v.innerHTML = `<h1>Welcome back</h1><div class="sub">Log in to your practice account.</div>${m}${google}
    <form data-form="login"><input name="email" type="email" placeholder="Email" autocomplete="email" required><input name="password" type="password" placeholder="Password" autocomplete="current-password" required><button class="go">Log in</button></form>
    <div class="links"><button class="link" data-auth="forgot">Forgot password?</button><button class="link" data-auth="signup">Create account</button></div>`;
}
function showAuth(view = 'login', note) { stopApp(); $('#app').hidden = true; $('#auth').hidden = false; authView(view, note); }

$('#auth').addEventListener('click', async e => {
  const b = e.target.closest('[data-auth]'); if (!b) return; e.preventDefault();
  if (b.dataset.auth === 'google') { const { error } = await sb.auth.signInWithOAuth({provider: 'google', options: {redirectTo: location.origin}}); if (error) authView('login', [error.message, 'bad']); }
  else authView(b.dataset.auth);
});
$('#auth').addEventListener('submit', async e => {
  e.preventDefault(); const f = e.target, kind = f.dataset.form, d = Object.fromEntries(new FormData(f)), btn = f.querySelector('button.go');
  btn.disabled = true;
  try {
    if (kind === 'dev') { localStorage.devEmail = d.email.trim().toLowerCase(); return startApp(); }
    if (kind === 'login') { const { error } = await sb.auth.signInWithPassword({email: d.email, password: d.password}); if (error) throw error; return startApp(); }
    if (kind === 'signup') {
      const { data, error } = await sb.auth.signUp({email: d.email, password: d.password, options: {emailRedirectTo: location.origin}});
      if (error) throw error;
      if (data.session) return startApp();
      return authView('login', ['Check your inbox: we sent a confirmation link to ' + d.email + '. Click it, then log in.', 'good']);
    }
    if (kind === 'forgot') { const { error } = await sb.auth.resetPasswordForEmail(d.email, {redirectTo: location.origin}); if (error) throw error; return authView('login', ['If that email has an account, a reset link is on its way.', 'good']); }
    if (kind === 'newpass') { const { error } = await sb.auth.updateUser({password: d.password}); if (error) throw error; toast('Password updated', 'good'); return startApp(); }
  } catch (err) { authView(kind === 'newpass' ? 'newpass' : kind, [err.message || 'Something went wrong', 'bad']); }
  finally { btn.disabled = false; }
});
async function logout(expired) {
  if (sb) await sb.auth.signOut().catch(() => {}); else delete localStorage.devEmail;
  showAuth('login', expired ? ['Your session ended. Please log in again.'] : null);
}

/* ---------- state ---------- */
let D = null, tab = 'positions', sel = null, range = '1D', prevPx = {}, eqData = [], timers = [], started = false, ticket = null, me = null;
const theme = localStorage.theme || (matchMedia('(prefers-color-scheme:dark)').matches ? 'dark' : 'light');
document.documentElement.dataset.theme = theme;
$('#theme').onclick = () => { const t = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'; document.documentElement.dataset.theme = t; localStorage.theme = t; drawAll(); };

async function startApp() {
  if (started) return; started = true;
  $('#auth').hidden = true; $('#app').hidden = false;
  try { me = await api('/api/profile'); } catch (e) { started = false; return; }
  setUser();
  await refresh(); sel = sel || D?.watchlist[0] || null; drawEquity();
  timers.push(setInterval(refresh, 5000), setInterval(drawEquity, 60000),
    setInterval(() => $('#clock').textContent = new Date().toLocaleTimeString('en-IN', {hour12: false, timeZone: 'Asia/Kolkata'}) + ' IST', 1000));
}
function stopApp() { timers.forEach(clearInterval); timers = []; started = false; D = null; closeModal(); }
function setUser() {
  const n = me?.display_name || 'Account';
  $('#uname').textContent = n; $('#av').textContent = n.replace(/[^A-Za-z0-9]/g, '').slice(0, 2).toUpperCase() || '?';
  $('#uemail').textContent = me?.email || '';
}

/* ---------- charts ---------- */
function lineChart(cv, pts, {fmt = inr, timefmt} = {}) {
  const dpr = devicePixelRatio || 1, W = cv.clientWidth, H = +cv.getAttribute('height'); cv.width = W * dpr; cv.height = H * dpr;
  const c = cv.getContext('2d'); c.scale(dpr, dpr); c.clearRect(0, 0, W, H);
  const css = getComputedStyle(document.documentElement), muted = css.getPropertyValue('--muted'), line = css.getPropertyValue('--line');
  if (pts.length < 2) { c.fillStyle = muted; c.font = '13px system-ui'; c.textAlign = 'center'; c.fillText('Not enough data yet: the curve fills in as you trade.', W / 2, H / 2); cv._pts = null; return; }
  const ys = pts.map(p => p[1]); let lo = Math.min(...ys), hi = Math.max(...ys); if (hi === lo) { hi += 1; lo -= 1; } const pad = (hi - lo) * .12; lo -= pad; hi += pad;
  const L = 8, R = 62, T = 10, B = 22, x = i => L + (W - L - R) * i / (pts.length - 1), y = v => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
  const col = css.getPropertyValue(ys[ys.length - 1] >= ys[0] ? '--up' : '--dn').trim();
  c.strokeStyle = line; c.fillStyle = muted; c.font = '11px system-ui'; c.textAlign = 'left'; c.lineWidth = 1;
  for (let k = 0; k <= 3; k++) { const v = lo + (hi - lo) * k / 3, yy = y(v); c.beginPath(); c.moveTo(L, yy); c.lineTo(W - R, yy); c.stroke(); c.fillText(num(v, v > 1000 ? 0 : 2), W - R + 6, yy + 4); }
  const g = c.createLinearGradient(0, T, 0, H - B); g.addColorStop(0, col + '40'); g.addColorStop(1, col + '00');
  c.beginPath(); pts.forEach((p, i) => i ? c.lineTo(x(i), y(p[1])) : c.moveTo(x(i), y(p[1]))); c.strokeStyle = col; c.lineWidth = 1.8; c.stroke();
  c.lineTo(x(pts.length - 1), H - B); c.lineTo(x(0), H - B); c.fillStyle = g; c.fill();
  c.fillStyle = muted; c.textAlign = 'left'; c.fillText(timefmt(pts[0][0]), L, H - 6); c.textAlign = 'right'; c.fillText(timefmt(pts[pts.length - 1][0]), W - R, H - 6);
  Object.assign(cv, {_pts: pts, _geo: {x, y, L, R, W, H, T, B}, _img: c.getImageData(0, 0, cv.width, cv.height), _fmt: fmt, _tf: timefmt, _col: col});
}
function hover(cv) {
  cv.onmousemove = e => {
    if (!cv._pts) return; const r = cv.getBoundingClientRect(), mx = e.clientX - r.left, {x, y, L, W, R, H, T, B} = cv._geo, n = cv._pts.length;
    let i = Math.round((mx - L) / (W - L - R) * (n - 1)); i = Math.max(0, Math.min(n - 1, i));
    const c = cv.getContext('2d'), dpr = devicePixelRatio || 1, css = getComputedStyle(document.documentElement); c.setTransform(1, 0, 0, 1, 0, 0); c.putImageData(cv._img, 0, 0); c.scale(dpr, dpr);
    const p = cv._pts[i], px = x(i), py = y(p[1]); c.strokeStyle = cv._col; c.setLineDash([3, 3]); c.beginPath(); c.moveTo(px, T); c.lineTo(px, H - B); c.stroke(); c.setLineDash([]);
    c.beginPath(); c.arc(px, py, 4, 0, 7); c.fillStyle = cv._col; c.fill();
    const t = cv._fmt(p[1]) + '  ·  ' + cv._tf(p[0]); c.font = '12px system-ui'; const w = c.measureText(t).width + 16, bx = Math.min(Math.max(px - w / 2, 4), W - R - w);
    c.fillStyle = css.getPropertyValue('--text'); c.fillRect(bx, 2, w, 22); c.fillStyle = css.getPropertyValue('--bg'); c.textAlign = 'left'; c.fillText(t, bx + 8, 17);
  };
  cv.onmouseleave = () => { if (cv._img) { const c = cv.getContext('2d'); c.setTransform(1, 0, 0, 1, 0, 0); c.putImageData(cv._img, 0, 0); } };
}
const tf = t => new Date(t * 1000).toLocaleString('en-IN', {day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'Asia/Kolkata'});
const tfd = t => new Date(t * 1000).toLocaleDateString('en-IN', {day: '2-digit', month: 'short', year: '2-digit', timeZone: 'Asia/Kolkata'});
async function drawEquity() {
  if (!started) return; try { eqData = await api('/api/equity'); } catch (e) { return; }
  if (D) eqData.push([D.now, D.funds.equity]);
  const cv = $('#eqc'); lineChart(cv, eqData, {timefmt: tf}); hover(cv);
}
function drawAll() { drawEquity(); if (tab === 'chart') drawStock(); }

/* ---------- render ---------- */
function renderHeader() {
  $('#mkt').className = 'pill ' + (D.market_open ? 'open' : ''); $('#mkt span').textContent = D.market_open ? 'Market open' : 'Market closed';
  $('#idx').innerHTML = Object.values(D.indices).map(i => `<div class="num"><b>${esc(i.name)}</b>${num(i.price)} <span class="${sgn(i.chg)}">${sg(i.chg)} (${sg(i.chg_pct)}%)</span></div>`).join('');
  $('#banner').innerHTML = D.market_open ? '' : `<div class="banner">🕘 NSE/BSE are closed (open Mon–Fri, 09:15–15:30 IST). Orders you place now are queued as <b>after-market orders</b> and execute when the market opens. Prices shown are the last available close.</div>`;
}
function renderStats() {
  const f = D.funds, c = (l, v, s, cl) => `<div class="card stat"><div class="l">${l}</div><div class="v num ${cl || ''}">${v}</div><div class="s mut">${s || '&nbsp;'}</div></div>`;
  $('#stats').innerHTML = c('Portfolio value', inr(f.equity), `${sg(f.total_pnl_pct)}% since start`) + c('Available cash', inr(f.available), `Margin used ${inr(f.margin_used, 0)}`) +
    c('Total P&L', inr(f.total_pnl), `Realized ${inr(f.realized)} · Unreal. ${inr(f.unrealized)}`, sgn(f.total_pnl)) + c("Today's P&L", inr(f.day_pnl), '', sgn(f.day_pnl)) +
    c('Invested (holdings)', inr(f.invested), `Current ${inr(f.holdings_value)}`) + c('Charges paid', inr(f.charges), 'brokerage, STT, taxes');
}
function renderWL() {
  const wl = D.watchlist, box = $('#wl'); $('#wlcount').textContent = `(${wl.length})`;
  const key = wl.join();
  if (box.dataset.key !== key) {
    box.dataset.key = key;
    box.innerHTML = wl.map(s => `<div class="row" data-s="${esc(s)}"><div><span class="sym">${disp(s)}</span><span class="exch">${exc(s)}</span></div><div class="px num"><span class="p"></span><small class="c"></small></div>
      <div class="act"><button class="b" data-a="buy">B</button><button class="s" data-a="sell">S</button><button class="x" data-a="chart" title="Chart">⌁</button><button class="x" data-a="rm" title="Remove">✕</button></div></div>`).join('') ||
      '<div class="empty"><b>Watchlist is empty</b>Search above to add stocks.</div>';
  }
  box.querySelectorAll('.row').forEach(r => {
    const s = r.dataset.s, q = D.quotes[s]; r.classList.toggle('sel', s === sel); if (!q) return;
    r.querySelector('.p').textContent = num(q.price);
    const cc = r.querySelector('.c'); cc.textContent = `${sg(q.chg)} (${sg(q.chg_pct)}%)`; cc.className = 'c ' + sgn(q.chg);
    if (prevPx[s] && prevPx[s] !== q.price) { r.classList.remove('flash-up', 'flash-dn'); void r.offsetWidth; r.classList.add(q.price > prevPx[s] ? 'flash-up' : 'flash-dn'); }
    prevPx[s] = q.price;
  });
}
const empty = (t, s) => `<div class="empty"><b>${t}</b>${s}</div>`;
function posTable(rows, kind) {
  if (!rows.length) return kind === 'MIS' ? empty('No open intraday positions', 'Place an Intraday (MIS) order. It is auto squared-off at 15:15 IST.') : empty('No holdings yet', 'Buy shares with product “Delivery (CNC)” and they will show up here.');
  let tp = 0, tv = 0, tc = 0, td = 0;
  const body = rows.map(r => { tp += r.pnl; tv += r.value; tc += r.cost; td += r.day_pnl;
    return `<tr><td class="l"><b>${disp(r.symbol)}</b> <span class="exch mut">${exc(r.symbol)}</span> ${kind === 'MIS' ? `<span class="st">${r.qty < 0 ? 'SHORT' : 'LONG'}</span>` : ''}</td><td class="num">${r.qty}</td><td class="num">${num(r.avg)}</td><td class="num">${num(r.ltp)}</td><td class="num">${num(Math.abs(r.value))}</td>
    <td class="num ${sgn(r.pnl)}">${sg(r.pnl)}</td><td class="num ${sgn(r.pnl)}">${sg(r.pnl_pct)}%</td><td class="num ${sgn(r.day_pnl)}">${sg(r.day_pnl)}</td>
    <td><button class="mini b" data-a="buy" data-s="${esc(r.symbol)}" data-p="${r.product}">Buy</button> <button class="mini s" data-a="${kind === 'MIS' ? 'exit' : 'sell'}" data-s="${esc(r.symbol)}" data-p="${r.product}">${kind === 'MIS' ? 'Exit' : 'Sell'}</button></td></tr>`; }).join('');
  return `<table><thead><tr><th>Instrument</th><th>Qty</th><th>Avg</th><th>LTP</th><th>${kind === 'MIS' ? 'Exposure' : 'Cur. value'}</th><th>P&L</th><th>Return</th><th>Day P&L</th><th></th></tr></thead><tbody>${body}</tbody>
  <tfoot><tr><td class="l">Total</td><td></td><td></td><td></td><td class="num">${num(tv)}</td><td class="num ${sgn(tp)}">${sg(tp)}</td><td class="num ${sgn(tp)}">${tc ? sg(tp / tc * 100) + '%' : ''}</td><td class="num ${sgn(td)}">${sg(td)}</td><td>${kind === 'MIS' ? '<button class="mini" data-a="exitall">Exit all</button>' : ''}</td></tr></tfoot></table>`;
}
const pt = t => new Date(t * 1000).toLocaleTimeString('en-IN', {hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false, timeZone: 'Asia/Kolkata'});
function orderTable() {
  const o = D.orders; if (!o.length) return empty('No orders yet', 'Orders you place will be listed here.');
  return `<table><thead><tr><th>Time</th><th class="l">Side</th><th class="l">Instrument</th><th>Product</th><th>Type</th><th>Qty</th><th>Price / Trigger</th><th>Status</th><th></th></tr></thead><tbody>${o.map(r => `<tr><td class="l mut num">${pt(r.ts)}</td><td class="l"><span class="tag ${r.side}">${r.side}</span></td><td class="l"><b>${disp(r.symbol)}</b> <span class="mut">${exc(r.symbol)}</span></td><td>${r.product === 'MIS' ? 'Intraday' : 'Delivery'}</td><td>${esc(r.type)}</td><td class="num">${r.qty}</td>
  <td class="num">${r.filled_price ? num(r.filled_price) : [r.limit_price && num(r.limit_price), r.trigger_price && 'trg ' + num(r.trigger_price)].filter(Boolean).join(' · ') || 'MKT'}</td>
  <td><span class="st ${r.status}">${r.status}</span>${r.reason && r.status !== 'FILLED' ? `<div class="mut" style="font-size:11.5px;white-space:normal;max-width:260px;margin-left:auto">${esc(r.reason)}</div>` : ''}</td>
  <td>${r.status === 'OPEN' ? `<button class="mini" data-a="cancel" data-id="${r.id}">Cancel</button>` : ''}</td></tr>`).join('')}</tbody></table>`;
}
function tradeTable() {
  const f = D.fills; if (!f.length) return empty('No trades yet', 'Executed trades appear here with charges and P&L.');
  return `<table><thead><tr><th>Time</th><th class="l">Side</th><th class="l">Instrument</th><th>Product</th><th>Qty</th><th>Price</th><th>Charges</th><th>Net realized P&L</th></tr></thead><tbody>${f.map(r => `<tr><td class="l mut num">${tf(r.ts)}</td><td class="l"><span class="tag ${r.side}">${r.side}</span></td><td class="l"><b>${disp(r.symbol)}</b></td><td>${r.product === 'MIS' ? 'Intraday' : 'Delivery'}</td><td class="num">${r.qty}</td><td class="num">${num(r.price)}</td><td class="num">${num(r.charges)}</td><td class="num ${r.is_close ? sgn(r.realized) : 'mut'}">${r.is_close ? sg(r.realized) : '— (opening)'}</td></tr>`).join('')}</tbody></table>`;
}
async function analyticsView() {
  const a = await api('/api/analytics'), k = (l, v, c) => `<div><div class="l">${l}</div><div class="v num ${c || ''}">${v}</div></div>`;
  return `<div class="kpis">${k('Win rate', a.closed ? a.win_rate + '%' : '—')}${k('Closed trades', a.closed)}${k('Total orders filled', a.trades)}${k('Avg. win', inr(a.avg_win), 'up')}${k('Avg. loss', inr(a.avg_loss), 'dn')}${k('Profit factor', a.profit_factor === null ? '—' : a.profit_factor)}${k('Best trade', inr(a.best), sgn(a.best))}${k('Worst trade', inr(a.worst), sgn(a.worst))}${k('Max drawdown', a.max_drawdown_pct + '%', 'dn')}${k('Total charges', inr(a.charges))}</div>`;
}
async function leaderboardView() {
  const lb = await api('/api/leaderboard'), medal = r => r <= 3 ? `<span class="medal">${['🥇', '🥈', '🥉'][r - 1]}</span>` : r;
  const row = r => `<tr class="${r.me ? 'me' : ''}"><td class="l num">${medal(r.rank)}</td><td class="l"><b>${esc(r.name)}</b>${r.me ? ' <span class="mut">(you)</span>' : ''}</td><td class="num ${sgn(r.return_pct)}">${sg(r.return_pct)}%</td><td class="num">${inr(r.equity, 0)}</td><td class="num">${r.trades}</td></tr>`;
  const mine = lb.me && !lb.top.some(r => r.me) ? `<tr><td colspan="5" class="l mut">…</td></tr>` + row(lb.me) : '';
  const note = `<div class="mut" style="padding:10px 16px;font-size:12.5px">Ranked by return since each trader's last reset. Updated every minute. ${lb.me ? '' : 'Make your first trade to appear here.'} You can hide yourself in <button class="link" data-a="profile">Profile &amp; settings</button>.</div>`;
  if (!lb.top.length) return empty('No one on the leaderboard yet', 'Make a trade to be the first.') + note;
  return `<table><thead><tr><th class="l">Rank</th><th class="l">Trader</th><th>Return</th><th>Portfolio value</th><th>Trades</th></tr></thead><tbody>${lb.top.map(row).join('')}${mine}</tbody></table>${note}`;
}
function chartView() {
  return `<div style="padding:14px 16px"><div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px"><div><b style="font-size:17px" id="cs"></b> <span class="mut" id="cx"></span><div class="num" style="font-size:22px;font-weight:650" id="cp"></div></div>
  <div style="display:flex;align-items:center;gap:8px"><div class="ranges">${['1D', '5D', '1M', '6M', '1Y'].map(r => `<button data-a="range" data-r="${r}" class="${r === range ? 'on' : ''}">${r}</button>`).join('')}</div><button class="mini b" data-a="buy" data-s="${esc(sel)}">Buy</button><button class="mini s" data-a="sell" data-s="${esc(sel)}">Sell</button></div></div>
  <canvas id="sc" height="320" style="margin-top:10px"></canvas></div>`;
}
function chartPrice() { const q = D.quotes[sel]; if ($('#cp')) $('#cp').innerHTML = q ? `${inr(q.price)} <span class="${sgn(q.chg)}" style="font-size:14px">${sg(q.chg)} (${sg(q.chg_pct)}%)</span>` : ''; }
async function drawStock() {
  if (!sel || !$('#cs')) return; $('#cs').innerHTML = disp(sel); $('#cx').textContent = exc(sel); chartPrice();
  try { const h = await api(`/api/history?symbol=${encodeURIComponent(sel)}&range=${range}`), cv = $('#sc'); if (!cv) return; lineChart(cv, h.map(p => [p.t, p.c]), {timefmt: ['1D', '5D'].includes(range) ? tf : tfd}); hover(cv); } catch (e) {}
}
async function renderTabs() {
  const T = [['positions', 'Positions', D.positions.length], ['holdings', 'Holdings', D.holdings.length], ['orders', 'Orders', D.orders.filter(o => o.status === 'OPEN').length], ['trades', 'Trades', D.fills.length], ['chart', 'Chart'], ['analytics', 'Analytics'], ['leaderboard', '🏆 Leaderboard']];
  $('#tabs').innerHTML = T.map(([k, l, c]) => `<button class="tab ${tab === k ? 'on' : ''}" data-tab="${k}">${l}${c ? `<span class="c">${c}</span>` : ''}</button>`).join('');
  const box = $('#tbl');
  if (tab === 'positions') box.innerHTML = posTable(D.positions, 'MIS');
  else if (tab === 'holdings') box.innerHTML = posTable(D.holdings, 'CNC');
  else if (tab === 'orders') box.innerHTML = orderTable();
  else if (tab === 'trades') box.innerHTML = tradeTable();
  else if (tab === 'analytics' || tab === 'leaderboard') { if (box.dataset.static !== tab || Date.now() - (+box.dataset.at || 0) > 30000) { box.innerHTML = await (tab === 'analytics' ? analyticsView() : leaderboardView()); box.dataset.static = tab; box.dataset.at = Date.now(); } }
  else if (tab === 'chart') { if (!$('#sc') || box.dataset.sel !== sel) { box.innerHTML = chartView(); box.dataset.sel = sel; drawStock(); } else chartPrice(); }
  if (tab !== 'chart') box.dataset.sel = '';
  if (tab !== 'analytics' && tab !== 'leaderboard') box.dataset.static = '';
}
let busy = false;
async function refresh() {
  if (busy || !started) return; busy = true;
  try {
    const extra = [sel, ticket && ticket.symbol].filter(Boolean).join(',');
    D = await api('/api/dashboard?extra=' + encodeURIComponent(extra));
    renderHeader(); renderStats(); renderWL(); await renderTabs(); if (ticket) updateTicketLive();
  } catch (e) { console.error(e); }
  busy = false;
}
function setTab(t) { tab = t; const b = $('#tbl'); b.dataset.sel = ''; b.dataset.static = ''; return renderTabs(); }

/* ---------- order ticket ---------- */
function openModal(html) { $('#modal').innerHTML = html; $('#back').classList.add('on'); }
function closeModal() { ticket = null; $('#back').classList.remove('on'); }
function openTicket(symbol, side, product) {
  const q = D.quotes[symbol];
  ticket = {symbol, side, product: product || localStorage.product || 'CNC', type: 'MARKET', qty: 1, price: q ? q.price : '', trigger: ''};
  buildTicket(); $('#back').classList.add('on');
}
function buildTicket() {
  const t = ticket;
  $('#modal').innerHTML = `
  <div class="mh ${t.side}"><div><div class="t">${t.side} · ${disp(t.symbol)} <span style="font-weight:400;font-size:12px">${exc(t.symbol)}</span></div><small id="tq"></small></div><button class="close" data-a="closem">×</button></div>
  <div class="mb">
   <div class="seg" id="sidesw"><button data-v="BUY" class="${t.side === 'BUY' ? 'on' : ''}">Buy</button><button data-v="SELL" class="${t.side === 'SELL' ? 'on' : ''}">Sell</button></div>
   <div><label>Product</label><div class="seg" id="prodsw"><button data-v="MIS" class="${t.product === 'MIS' ? 'on' : ''}">Intraday (MIS · 5x)</button><button data-v="CNC" class="${t.product === 'CNC' ? 'on' : ''}">Delivery (CNC)</button></div></div>
   <div><label>Order type</label><div class="seg" id="typesw">${['MARKET', 'LIMIT', 'SL', 'SL-M'].map(x => `<button data-v="${x}" class="${t.type === x ? 'on' : ''}">${x === 'MARKET' ? 'Market' : x === 'LIMIT' ? 'Limit' : x}</button>`).join('')}</div></div>
   <div class="g2"><div><label>Quantity</label><input id="tqty" type="number" min="1" step="1" value="${t.qty}"></div>
   <div id="pwrap"><label>Price (₹)</label><input id="tprice" type="number" step="0.05" value="${t.price}"></div></div>
   <div id="trwrap"><label>Trigger price (₹)</label><input id="ttrig" type="number" step="0.05" value="${t.trigger}"></div>
   <div class="est"><div><span class="mut">Order value</span><span id="e1" class="num"></span></div><div><span class="mut">Margin / cash required</span><span id="e2" class="num"></span></div><div><span class="mut">Est. charges</span><span id="e3" class="num"></span></div><div><span class="mut">Available</span><span id="e4" class="num"></span></div></div>
   <div class="err" id="terr"></div>
   <button class="go ${t.side}" id="tgo">${t.side === 'BUY' ? 'Buy' : 'Sell'} ${disp(t.symbol)}</button>
   <div class="mut" style="font-size:11.5px;margin-top:-6px" id="tnote"></div>
  </div>`;
  const ty = t.type; $('#pwrap').style.visibility = (ty === 'LIMIT' || ty === 'SL') ? 'visible' : 'hidden'; $('#trwrap').style.display = (ty === 'SL' || ty === 'SL-M') ? 'block' : 'none';
  $('#tnote').textContent = t.product === 'MIS' ? 'Intraday positions are auto squared-off at 15:15 IST. Shorting is allowed.' : 'Delivery: no shorting; you can only sell shares you hold. Includes STT, DP charges on sell.';
  const seg = (id, k, fn) => document.querySelectorAll(`#${id} button`).forEach(b => b.onclick = () => { ticket[k] = b.dataset.v; if (fn) fn(); buildTicket(); });
  seg('sidesw', 'side'); seg('prodsw', 'product', () => localStorage.product = ticket.product); seg('typesw', 'type');
  const rd = () => { ticket.qty = Math.floor(+$('#tqty').value) || 0; ticket.price = $('#tprice').value; ticket.trigger = $('#ttrig').value; estimate(); };
  ['#tqty', '#tprice', '#ttrig'].forEach(s => $(s).oninput = rd); $('#tgo').onclick = submit; updateTicketLive(); estimate();
}
function updateTicketLive() { const q = D && ticket && D.quotes[ticket.symbol]; if (q && $('#tq')) $('#tq').textContent = `LTP ₹${num(q.price)} · ${sg(q.chg)} (${sg(q.chg_pct)}%) · H ${num(q.high)} L ${num(q.low)}`; }
let et;
function estimate() {
  clearTimeout(et); et = setTimeout(async () => {
    const t = ticket; if (!t) return; const q = D.quotes[t.symbol], p = (t.type === 'LIMIT' || t.type === 'SL') ? +t.price : (t.type === 'SL-M' ? +t.trigger : q && q.price);
    if (!p || t.qty <= 0) return;
    try {
      const e = await api(`/api/estimate?symbol=${encodeURIComponent(t.symbol)}&side=${t.side}&qty=${t.qty}&price=${p}&product=${t.product}`);
      $('#e1').textContent = inr(e.value); $('#e2').textContent = inr(e.required); $('#e3').textContent = inr(e.charges); $('#e4').textContent = inr(e.available);
      $('#terr').textContent = e.required > e.available ? 'Insufficient funds for this order.' : '';
    } catch (x) {}
  }, 150);
}
async function submit() {
  const t = ticket; $('#tgo').disabled = true;
  try {
    const r = await post('/api/order', {symbol: t.symbol, side: t.side, qty: t.qty, product: t.product, type: t.type,
      limit_price: (t.type === 'LIMIT' || t.type === 'SL') ? +t.price : null, trigger_price: (t.type === 'SL' || t.type === 'SL-M') ? +t.trigger : null});
    if (r.status === 'REJECTED') { $('#terr').textContent = r.reason; $('#tgo').disabled = false; return; }
    toast(r.status === 'FILLED' ? `${t.side} ${t.qty} ${t.symbol.replace(/\.(NS|BO)$/, '')} executed` : `Order placed (${r.reason || 'open'})`, r.status === 'FILLED' ? 'good' : '');
    closeModal(); tab = r.status === 'FILLED' ? (t.product === 'MIS' ? 'positions' : 'holdings') : 'orders'; refresh();
  } catch (e) { $('#terr').textContent = e.message; $('#tgo').disabled = false; }
}

/* ---------- profile & settings ---------- */
async function openProfile() {
  me = await api('/api/profile');
  openModal(`<div class="mh BUY" style="background:var(--text);color:var(--bg)"><div><div class="t">Profile &amp; settings</div><small>${esc(me.email || '')}</small></div><button class="close" data-a="closem" style="color:var(--bg)">×</button></div><div class="mb">
    <div><label>Display name (shown on the leaderboard)</label><div style="display:flex;gap:8px"><input id="pname" value="${esc(me.display_name)}" maxlength="24"><button id="psave">Save</button></div></div>
    <label class="check"><input type="checkbox" id="plb" ${me.on_leaderboard ? 'checked' : ''}> <span>Show me on the public leaderboard</span></label>
    <div class="err" id="perr"></div>
    <div class="sect"><h4>Reset account</h4><div class="mut" style="font-size:12.5px;margin-bottom:8px">Clears all positions, orders, trades and the equity curve, and starts again with the capital below.</div>
      <div style="display:flex;gap:8px"><input id="cap" type="number" value="${me.start_cash}" step="10000" min="10000" max="100000000"><button id="preset">Reset</button></div></div>
    <div class="sect"><h4 class="danger">Delete account</h4><div class="mut" style="font-size:12.5px;margin-bottom:8px">Permanently deletes your login and all your trading data. Type DELETE to confirm.</div>
      <div style="display:flex;gap:8px"><input id="pdel" placeholder="DELETE"><button id="pdelbtn" class="danger">Delete</button></div></div></div>`);
  $('#psave').onclick = async () => { try { await send('PUT', '/api/profile', {display_name: $('#pname').value}); me.display_name = $('#pname').value.trim(); setUser(); toast('Saved', 'good'); $('#perr').textContent = ''; } catch (e) { $('#perr').textContent = e.message; } };
  $('#plb').onchange = async () => { try { await send('PUT', '/api/profile', {on_leaderboard: $('#plb').checked}); toast($('#plb').checked ? 'You are on the leaderboard' : 'Hidden from the leaderboard'); } catch (e) { $('#perr').textContent = e.message; } };
  $('#preset').onclick = async () => { if (!confirm('Reset your account? This cannot be undone.')) return; try { await post('/api/reset', {capital: +$('#cap').value || 1000000}); closeModal(); toast('Account reset', 'good'); refresh(); drawEquity(); } catch (e) { $('#perr').textContent = e.message; } };
  $('#pdelbtn').onclick = async () => { if ($('#pdel').value !== 'DELETE') { $('#perr').textContent = 'Type DELETE to confirm'; return; }
    try { await send('DELETE', '/api/account'); await logout(); authView('login', ['Your account and data were deleted.', 'good']); } catch (e) { $('#perr').textContent = e.message; } };
}

/* ---------- events ---------- */
async function exitPos(s, p) {
  const r = D.positions.find(x => x.symbol === s && x.product === p); if (!r) return;
  const o = await post('/api/order', {symbol: s, side: r.qty > 0 ? 'SELL' : 'BUY', qty: Math.abs(r.qty), product: p, type: 'MARKET'});
  toast(o.status === 'REJECTED' ? o.reason : `Exited ${s.replace(/\.(NS|BO)$/, '')}`, o.status === 'REJECTED' ? 'bad' : 'good'); refresh();
}
$('#back').onclick = e => { if (e.target.id === 'back') closeModal(); };
addEventListener('keydown', e => { if (e.key === 'Escape') { closeModal(); $('#results').hidden = true; $('#menu').hidden = true; } });
$('#umbtn').onclick = e => { e.stopPropagation(); $('#menu').hidden = !$('#menu').hidden; };
document.addEventListener('click', async e => {
  if (!e.target.closest('.um')) $('#menu').hidden = true;
  if (!e.target.closest('.searchbox')) $('#results').hidden = true;
  if (!started) return;
  const tb = e.target.closest('[data-tab]'); if (tb) return setTab(tb.dataset.tab);
  const row = e.target.closest('.row'), a = e.target.closest('[data-a]');
  if (row && !a) { sel = row.dataset.s; renderWL(); return setTab('chart'); }
  if (!a) return; const act = a.dataset.a, s = a.dataset.s || (row && row.dataset.s);
  try {
    if (act === 'buy') openTicket(s, 'BUY', a.dataset.p);
    else if (act === 'sell') openTicket(s, 'SELL', a.dataset.p);
    else if (act === 'chart') { sel = s; renderWL(); setTab('chart'); }
    else if (act === 'rm') { await send('DELETE', '/api/watchlist/' + encodeURIComponent(s)); refresh(); }
    else if (act === 'cancel') { await send('DELETE', '/api/order/' + a.dataset.id); toast('Order canceled'); refresh(); }
    else if (act === 'exit') exitPos(s, a.dataset.p);
    else if (act === 'exitall') { for (const p of D.positions) await exitPos(p.symbol, p.product); }
    else if (act === 'range') { range = a.dataset.r; document.querySelectorAll('[data-a=range]').forEach(b => b.classList.toggle('on', b.dataset.r === range)); drawStock(); }
    else if (act === 'closem') closeModal();
    else if (act === 'add') { await post('/api/watchlist/' + encodeURIComponent(a.dataset.s)); $('#q').value = ''; $('#results').hidden = true; refresh(); }
    else if (act === 'profile') { $('#menu').hidden = true; openProfile(); }
    else if (act === 'lbtab') { $('#menu').hidden = true; setTab('leaderboard'); }
    else if (act === 'logout') logout();
  } catch (x) { toast(x.message, 'bad'); }
});
let qt;
$('#q').oninput = () => { clearTimeout(qt); qt = setTimeout(async () => {
  const v = $('#q').value.trim(), box = $('#results'); if (!v) { box.hidden = true; return; }
  const rs = await api('/api/search?q=' + encodeURIComponent(v));
  const item = (s, n) => `<div class="r"><div><b>${esc(s)}</b><small>${esc(n)}</small></div><div><button class="xb" data-a="add" data-s="NSE:${esc(s)}">+ NSE</button><button class="xb" data-a="add" data-s="BSE:${esc(s)}">+ BSE</button></div></div>`;
  const typed = v.toUpperCase().replace(/[^A-Z0-9&-]/g, '');
  box.innerHTML = rs.map(r => item(r.symbol, r.name)).join('') + (typed && !rs.some(r => r.symbol === typed) ? item(typed, 'Add by ticker / BSE code') : '');
  box.hidden = false; }, 180); };
addEventListener('resize', () => { drawEquity(); if (tab === 'chart') drawStock(); });

/* ---------- boot ---------- */
if (sb) {
  sb.auth.onAuthStateChange((event, session) => {
    if (event === 'PASSWORD_RECOVERY') return showAuth('newpass');
    if (event === 'SIGNED_OUT') return started && showAuth('login');
  });
  const { data } = await sb.auth.getSession();
  if (location.hash.includes('type=recovery')) showAuth('newpass');
  else if (data.session) startApp(); else showAuth('login');
} else if (localStorage.devEmail) startApp(); else showAuth('login');
