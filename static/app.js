/* PaperTrader front end. Plain JS module, no build step. */
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const num = (n, d = 2, loc = 'en-IN') => (Math.abs(n) < 0.5 / 10 ** d ? 0 : Number(n)).toLocaleString(loc, {minimumFractionDigits: d, maximumFractionDigits: d});
const inr = (n, d = 2) => (n <= -0.5 / 10 ** d ? '-' : '') + '₹' + num(Math.abs(n), d);
const sgn = n => n > 0 ? 'up' : n < 0 ? 'dn' : '';
const sg = (n, d = 2) => (n >= 0.5 / 10 ** d ? '+' : '') + num(n, d);
const isIdx = s => /^\^|=X$/.test(s || '');
// futures & options: NIFTY26DEC2925800CE.FO (simulated Indian F&O), AAPL261218C00300000.OP (real US options)
const FO_RE = /^(NIFTY|BANKNIFTY)(\d{2})([A-Z]{3})(\d{2})(?:(FUT)|(\d+)(CE|PE))\.FO$/, OP_RE = /^([A-Z]{1,6})(\d{2})(\d{2})(\d{2})([CP])(\d{8})\.OP$/;
// commodities: GOLDM27JAN05FUT.MC (simulated, see commodities.py). [name, quantity in one lot, lot size in words, priced per, smallest price step]
const MC = {GOLDM: ['GOLD MINI', 10, '100 g', '10 g', 1], SILVERM: ['SILVER MINI', 5, '5 kg', 'kg', 1], CRUDEOILM: ['CRUDE OIL MINI', 10, '10 barrels', 'barrel', 1],
  NATGASMINI: ['NATURAL GAS MINI', 250, '250 mmBtu', 'mmBtu', 0.1], COPPER: ['COPPER', 2500, '2,500 kg', 'kg', 0.05]};
const MC_RE = /^([A-Z]+?)(\d{2})([A-Z]{3})(\d{2})FUT\.MC$/, isMC = s => /\.MC$/.test(s || ''), mcOf = s => MC[MC_RE.exec(s || '')?.[1]];
const isDer = s => /\.(FO|OP|MC)$/.test(s || ''), LOTS = {NIFTY: 65, BANKNIFTY: 30};   // lot sizes: keep in step with derivs.py
const MONS = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'];
function fnoLabel(s) {
  let m = FO_RE.exec(s); if (m) return m[5] ? `${m[1]} ${+m[4]} ${m[3]} FUT` : `${m[1]} ${+m[4]} ${m[3]} ${m[6]} ${m[7]}`;
  m = OP_RE.exec(s); if (m) return `${m[1]} ${+m[4]} ${MONS[+m[3] - 1]} ${m[2]} $${+m[6] / 1000} ${m[5] === 'C' ? 'CALL' : 'PUT'}`;
  m = MC_RE.exec(s); if (m && MC[m[1]]) return `${MC[m[1]][0]} ${+m[4]} ${m[3]}`;
  return s;
}
const lotOf = s => { const m = FO_RE.exec(s || ''); return m ? LOTS[m[1]] : isMC(s) ? mcOf(s)?.[1] || 1 : OP_RE.test(s || '') ? 100 : 1; };                       // an index or the dollar rate: chart only, no trading
const bare = s => isDer(s) ? fnoLabel(s) : s.replace(/\.(NS|BO|US)$/, ''), disp = s => isIdx(s) ? esc(D?.indices?.[s]?.name || s) : esc(bare(s)),
  exc = s => isIdx(s) ? 'INDEX' : isMC(s) ? 'SIM' : s.endsWith('.FO') ? 'NFO' : s.endsWith('.OP') ? 'US OPT' : s.endsWith('.BO') ? 'BSE' : s.endsWith('.US') ? 'US' : 'NSE';
/* US stocks are priced in dollars; everything in your account (cash, values, P&L) stays in rupees */
const isUS = s => !!s && /\.(US|OP)$/.test(s);
const qtyOf = (s, q) => isMC(s) ? `${q / lotOf(s)} lot${Math.abs(q / lotOf(s)) === 1 ? '' : 's'}` : q;       // commodities: lots, not priced units
const prodOf = r => r.product === 'MIS' ? 'Intraday' : r.product === 'NRML' ? 'Carry forward' : 'Delivery';
const usd = (n, d = 2) => (n <= -0.5 / 10 ** d ? '-' : '') + '$' + num(Math.abs(n), d, 'en-US');
const money = (s, n) => isUS(s) ? usd(n) : inr(n);              // a share price, with its currency
const pxs = (s, n, d = 2) => isUS(s) ? usd(n, d) : num(n, d);   // prices in lists: dollars marked, rupees plain
const isMobile = () => matchMedia('(max-width:900px)').matches;
function toast(m, k) { const t = document.createElement('div'); t.className = 'toast ' + (k || ''); t.textContent = m; $('#toasts').append(t); setTimeout(() => t.remove(), 4500); }

/* ---------- loading screen ---------- */
const TIPS = [
  'NSE and BSE trade from <b>9:15 AM to 3:30 PM IST</b>, Monday to Friday.',
  'Intraday (MIS) positions are squared off automatically at <b>3:15 PM</b>.',
  'Delivery trades pay <b>0.1% STT</b> on both the buy and the sell.',
  'A <b>stop-loss</b> order caps your loss before you need it.',
  '<b>NIFTY 50</b> tracks 50 of the largest companies listed on NSE.',
  '<b>SENSEX</b> tracks 30 large, established companies on BSE.',
  'Spreading money across sectors lowers the damage from one bad stock.',
  'Charges add up: lots of small trades can quietly eat your profits.',
  '<b>Limit</b> orders let you choose your price. <b>Market</b> orders fill right away.',
  'Intraday gives 5x margin, which multiplies losses as well as gains.',
  'US stocks trade from <b>8:00 PM to 2:30 AM IST</b> (7:00 PM–1:30 AM from mid-March to early November).',
  'Commodities trade from <b>9:00 AM to late evening IST</b>, long after the stock market shuts.',
  'US stocks are bought with rupees at the live dollar rate, so the rupee\'s moves change your P&L too.',
];
let tipI = Math.floor(Math.random() * TIPS.length);
const showTip = () => { const t = $('#splash-tip'); t.style.opacity = 0; setTimeout(() => { t.innerHTML = '💡 ' + TIPS[tipI++ % TIPS.length]; t.style.opacity = 1; }, 250); };
showTip();
const tipTimer = setInterval(showTip, 4000);
const slowTimer = setTimeout(() => $('#splash-msg').textContent = 'Waking up the server… free servers nap when nobody is around. This can take up to a minute.', 7000);
function splash(msg) { $('#splash').classList.remove('done'); if (msg) $('#splash-msg').innerHTML = msg; }
function hideSplash() { clearInterval(tipTimer); clearTimeout(slowTimer); $('#splash').classList.add('done'); }

/* thin progress bar for any request slower than 350 ms */
let inflight = 0, progT;
function loading(on) {
  inflight += on ? 1 : -1;
  clearTimeout(progT);
  if (inflight > 0) progT = setTimeout(() => $('#progress').classList.add('on'), 350);
  else $('#progress').classList.remove('on');
}

/* app files are kept in the browser by a service worker, so the next visit opens instantly */
/* After a deploy the cached old page opens first while the new version downloads in the background. When the new
   version takes over, reload straight away if the page has only just opened, else offer a one-tap reload. */
if ('serviceWorker' in navigator) {
  const T0 = Date.now(), hadSW = !!navigator.serviceWorker.controller;
  navigator.serviceWorker.register('/sw.js').then(reg => {
    const check = () => reg.update().catch(() => {});
    setInterval(check, 30 * 60e3);
    document.addEventListener('visibilitychange', () => { if (!document.hidden) check(); });
  }).catch(() => {});
  navigator.serviceWorker.addEventListener('controllerchange', () => {
    if (!hadSW) return;                                   // first visit: nothing old to replace
    if (Date.now() - T0 < 20e3) return location.reload();
    const b = document.createElement('div'); b.className = 'toast upd'; b.textContent = '✨ A new version is ready. Tap to reload.';
    b.onclick = () => location.reload(); $('#toasts').append(b);
  });
}

/* ---------- auth ---------- */
let cfg;
try { cfg = await (await fetch('/api/config')).json(); }
catch (e) { splash('Could not reach the server. <a href="">Try again</a>'); throw e; }
let sb = null;
if (cfg.auth_mode === 'supabase') {
  if (!cfg.supabase_url || !cfg.supabase_anon_key) { splash('Server is missing SUPABASE_URL / SUPABASE_ANON_KEY. See README.'); throw new Error('config'); }
  try {
    const { createClient } = await import('https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2/+esm');
    sb = createClient(cfg.supabase_url, cfg.supabase_anon_key);
  } catch (e) { splash('Could not load the login service. Check your connection and <a href="">try again</a>.'); throw e; }
}
async function token() {
  if (sb) { const { data } = await sb.auth.getSession(); return data.session?.access_token; }
  return localStorage.devEmail ? 'dev:' + localStorage.devEmail : null;
}
async function api(u, o = {}) {
  const {quiet, ...opt} = o;            // quiet: background refresh, no progress bar
  if (!quiet) loading(true);
  try {
    const t = await token();
    const r = await fetch(u, {...opt, headers: {...(opt.headers || {}), ...(t ? {Authorization: 'Bearer ' + t} : {})}});
    let j = null; try { j = await r.json(); } catch (e) {}
    if (r.status === 401) { await logout(true); throw new Error('Please log in again'); }
    if (r.status === 403 && /suspended/i.test(j?.detail || '')) { await logout(); authView('login', [j.detail, 'bad']); throw new Error(j.detail); }
    if (!r.ok) throw new Error(j && (typeof j.detail === 'string' ? j.detail : j.detail?.[0]?.msg) || 'Request failed');
    return j;
  } finally { if (!quiet) loading(false); }
}
const send = (m, u, b) => api(u, {method: m, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b || {})});
const post = (u, b) => send('POST', u, b);

const GOOGLE = `<svg width="18" height="18" viewBox="0 0 48 48"><path fill="#EA4335" d="M24 9.5c3.5 0 6.6 1.2 9.1 3.6l6.8-6.8C35.8 2.4 30.3 0 24 0 14.6 0 6.6 5.4 2.7 13.3l7.9 6.2C12.4 13.6 17.7 9.5 24 9.5z"/><path fill="#4285F4" d="M46.1 24.5c0-1.6-.1-3.1-.4-4.5H24v9h12.4c-.5 2.9-2.2 5.3-4.6 6.9l7.4 5.7c4.3-4 6.9-9.9 6.9-17.1z"/><path fill="#FBBC05" d="M10.6 28.5c-.5-1.4-.8-2.9-.8-4.5s.3-3.1.8-4.5l-7.9-6.2C1 16.6 0 20.2 0 24s1 7.4 2.7 10.7l7.9-6.2z"/><path fill="#34A853" d="M24 48c6.5 0 11.9-2.1 15.9-5.8l-7.4-5.7c-2.1 1.4-4.8 2.3-8.5 2.3-6.3 0-11.6-4.1-13.5-9.8l-7.9 6.2C6.6 42.6 14.6 48 24 48z"/></svg>`;
function authView(view, note) {
  const v = $('#authview'), m = note ? `<div class="msg ${note[1] || ''}">${esc(note[0])}</div>` : '';
  const google = sb && cfg.google_login ? `<button class="oauth" data-auth="google">${GOOGLE}Continue with Google</button><div class="or">or with email</div>` : '';
  if (!sb) v.innerHTML = `<h1>Log in (dev mode)</h1><div class="sub">Local development login: no password needed.</div>${m}
    <form data-form="dev"><div class="devnote">AUTH_MODE=dev: anyone can log in as anyone. Never deploy like this.</div><input name="email" type="email" placeholder="you@example.com" required><button class="go">Continue</button></form>`;
  else if (view === 'signup') v.innerHTML = `<h1>Create your free account</h1><div class="sub">Start with ₹10,00,000 of virtual money.</div>${m}${google}
    <form data-form="signup"><input name="email" type="email" placeholder="Email" autocomplete="email" required><input name="password" type="password" placeholder="Password (min. 8 characters)" minlength="8" autocomplete="new-password" required>
    <label class="check"><input type="checkbox" name="agree" required> <span>I agree to the <a href="/terms" target="_blank">Terms</a> and <a href="/privacy" target="_blank">Privacy Policy</a>, and understand this is virtual money for practice only.</span></label>
    <button class="go">Create account</button></form><div class="links"><span class="mut">Already have an account?</span><button class="link" data-auth="login">Log in</button></div>`;
  else if (view === 'forgot') v.innerHTML = `<h1>Reset your password</h1><div class="sub">We'll email you a reset link.</div>${m}
    <form data-form="forgot"><input name="email" type="email" placeholder="Email" required><button class="go">Send reset link</button></form><div class="links"><button class="link" data-auth="login">← Back to log in</button></div>`;
  else if (view === 'newpass') v.innerHTML = `<h1>Choose a new password</h1><div class="sub">Pick something you haven't used elsewhere.</div>${m}
    <form data-form="newpass"><input name="password" type="password" placeholder="New password (min. 8 characters)" minlength="8" autocomplete="new-password" required><button class="go">Save password</button></form>`;
  else v.innerHTML = `<h1>Welcome back 👋</h1><div class="sub">Log in to your practice account.</div>${m}${google}
    <form data-form="login"><input name="email" type="email" placeholder="Email" autocomplete="email" required><input name="password" type="password" placeholder="Password" autocomplete="current-password" required><button class="go">Log in</button></form>
    <div class="links"><button class="link" data-auth="forgot">Forgot password?</button><button class="link" data-auth="signup">Create account →</button></div>`;
}
function showAuth(view = 'login', note) { stopApp(); hideSplash(); $('#app').hidden = true; $('#auth').hidden = false; authView(view, note); }

$('#auth').addEventListener('click', async e => {
  const b = e.target.closest('[data-auth]'); if (!b) return; e.preventDefault();
  if (b.dataset.auth === 'google') { const { error } = await sb.auth.signInWithOAuth({provider: 'google', options: {redirectTo: location.origin}}); if (error) authView('login', [error.message, 'bad']); }
  else authView(b.dataset.auth);
});
$('#auth').addEventListener('submit', async e => {
  e.preventDefault(); const f = e.target, kind = f.dataset.form, d = Object.fromEntries(new FormData(f)), btn = f.querySelector('button.go');
  btn.disabled = true; const label = btn.textContent; btn.textContent = 'Please wait…';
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
  } catch (err) { authView(kind, [err.message || 'Something went wrong', 'bad']); }
  finally { btn.disabled = false; btn.textContent = label; }
});
async function logout(expired) {
  delete localStorage.snap;
  if (sb) await sb.auth.signOut().catch(() => {}); else delete localStorage.devEmail;
  showAuth('login', expired ? ['Your session ended. Please log in again.'] : null);
}

/* ---------- state ---------- */
let D = null, tab = 'positions', sel = null, range = '1D', prevPx = {}, eqData = [], timers = [], started = false, ticket = null, me = null;
const theme = localStorage.theme || 'dark';     // the neon look is designed dark-first; light is one tap away
document.documentElement.dataset.theme = theme;
const toggleTheme = () => { const t = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'; document.documentElement.dataset.theme = t; localStorage.theme = t; drawAll(); };
$('#theme').onclick = toggleTheme;

/* Your last-seen dashboard is kept in this browser (cleared on log out), so the app can show it
   instantly while the server wakes up. It is dimmed until live prices arrive. */
let snapUser = null, snapAt = 0;
async function who() {
  if (sb) { const { data } = await sb.auth.getSession(); return data.session?.user?.id || null; }
  return localStorage.devEmail || null;
}
function saveSnap(now) {
  if (!started || !snapUser || !D || (!now && Date.now() - snapAt < 20000)) return;
  try { localStorage.snap = JSON.stringify({u: snapUser, t: Date.now(), me, d: D}); snapAt = Date.now(); } catch (e) {}
}
function readSnap() {
  try { const s = JSON.parse(localStorage.snap || 'null'); return s && s.u === snapUser && Date.now() - s.t < 7 * 864e5 ? s : null; }
  catch (e) { return null; }
}
addEventListener('pagehide', () => saveSnap(true));

function showApp() {
  $('#auth').hidden = true; $('#app').hidden = false; window.scrollTo(0, 0); hideSplash();
  setUser(); sel = sel || D?.watchlist[0] || null;
}
async function startApp() {
  if (started) return; started = true;
  snapUser = await who();
  const snap = readSnap();
  if (snap) { me = snap.me; D = snap.d; hist = D.h || ''; document.body.classList.add('stale'); showApp(); paint(); }
  else splash('Loading your portfolio…');
  try { [me] = await Promise.all([api('/api/profile'), refresh(true)]); }
  catch (e) {
    if (!$('#auth').hidden) { started = false; return; }                 // logged out (session expired)
    if (!snap) { started = false; splash(`Couldn't load your account (${esc(e.message)}). <a href="">Try again</a>`); return; }
    toast("Can't reach the server right now. Showing your last saved view; retrying…", 'bad');
  }
  if (snap) setUser(); else showApp();
  drawEquity(); poll(); liveSync();
  timers.push(setInterval(drawEquity, 60000), setInterval(liveSync, 1000), setInterval(paintAsof, 1000),
    setInterval(() => $('#clock').textContent = new Date().toLocaleTimeString('en-IN', {hour12: false, timeZone: 'Asia/Kolkata'}) + ' IST', 1000));
}
function stopApp() {
  timers.forEach(clearInterval); timers = []; clearTimeout(pollT); liveStop(); live.key = ''; started = false; D = null; hist = '';
  document.body.classList.remove('stale'); closeModal();
}
/* live updates: every 5 s while the market is open, every minute when it is closed, paused in a background tab */
let pollT = null;
function poll() {
  clearTimeout(pollT); if (!started) return;
  pollT = setTimeout(async () => { if (!document.hidden) await refresh(false, true); poll(); }, D && !D.market_open ? 60000 : 5000);
}
document.addEventListener('visibilitychange', () => {
  if (document.hidden) { saveSnap(true); liveStop(); }
  else if (started) { refresh(false, true); poll(); liveSync(); }
});

/* Live prices: the server pushes each price as it changes (it checks about every 2 s while the market
   is open), so the watchlist, ticker, chart and order ticket move without waiting for the 5 s refresh.
   That refresh still runs, for positions, P&L and orders. If the stream can't connect, the 5 s refresh
   carries on alone. */
const live = {key: '', ctl: null, retry: 0, skew: 0, every: 2, on: false};
function liveSyms() {
  const pos = [...(D.positions || []), ...(D.holdings || [])].map(p => p.symbol);
  return [...new Set([...D.watchlist, ...pos, sel, ticket && ticket.symbol, ...(tab === 'commodities' ? comm.flatMap(c => c.contracts.map(x => x.symbol)) : [])].filter(s => s && !(s in D.indices)))].sort().slice(0, 79);
}
function liveSync() {          // (re)connect when the stocks on screen change; nothing while the tab is hidden
  if (!started || !D || document.hidden) return liveStop();
  const key = liveSyms().join(',');
  if (live.ctl && live.key === key) return;
  if (!live.ctl && live.key === key && live.wait) return;   // a reconnect is already scheduled
  liveStop(); live.key = key; liveRun();
}
function liveStop() { if (live.ctl) live.ctl.abort(); live.ctl = null; live.on = false; clearTimeout(live.wait); live.wait = null; }
async function liveRun() {
  const ctl = live.ctl = new AbortController();
  try {
    const t = await token();
    const r = await fetch('/api/stream?s=' + encodeURIComponent(live.key), {headers: t ? {Authorization: 'Bearer ' + t} : {}, signal: ctl.signal, cache: 'no-store'});
    if (!r.ok || !r.body) throw new Error('stream ' + r.status);
    const rd = r.body.pipeThrough(new TextDecoderStream()).getReader(); let buf = '';
    for (;;) {
      const {value, done} = await rd.read(); if (done) break;
      buf += value; let i;
      while ((i = buf.indexOf('\n\n')) >= 0) {
        const data = buf.slice(0, i).split('\n').filter(l => l.startsWith('data: ')).map(l => l.slice(6)).join(''); buf = buf.slice(i + 2);
        if (data && live.ctl === ctl) { live.retry = 0; liveMsg(JSON.parse(data)); }
      }
    }
  } catch (e) { if (ctl.signal.aborted) return; }
  if (live.ctl !== ctl) return;                 // replaced by a newer connection
  live.ctl = null; live.on = false;              // ended (the server closes it every 20 min) or failed: try again, slower each failure
  live.wait = setTimeout(() => { live.wait = null; liveSync(); }, Math.min(30000, 1000 * 2 ** live.retry++));
}
function liveMsg(m) {
  if (!D) return;
  live.skew = Date.now() / 1000 - m.now; live.every = m.every; live.on = true;
  const ks = Object.keys(m.q); if (!ks.length) return paintAsof();
  for (const s of ks) {
    const q = m.q[s];
    if (D.indices[s]) D.indices[s] = {...D.indices[s], ...q};
    else D.quotes[s] = {...(D.quotes[s] || {}), ...q};
  }
  renderHeader(); renderWL(); renderTape(); chartPrice(); paintComm(); if (ticket) updateTicketLive();
}
/* "as of 12:31:05 · 2 s ago": when the exchange last traded at the price shown (not when we fetched it) */
function asofText(t) {
  if (!t) return '';
  const ago = Math.max(0, Date.now() / 1000 - live.skew - t), d = new Date(t * 1000);
  const tm = d.toLocaleTimeString('en-IN', {hour12: false, timeZone: 'Asia/Kolkata'});
  const when = ago < 12 * 3600 ? tm : d.toLocaleDateString('en-IN', {day: 'numeric', month: 'short', timeZone: 'Asia/Kolkata'}) + ', ' + tm.slice(0, 5);
  const rel = ago < 90 ? Math.round(ago) + ' s ago' : ago < 3600 ? Math.round(ago / 60) + ' min ago' : '';
  return `as of ${when} IST${rel ? ' · ' + rel : ''}${live.on && live.every > 2.5 ? ' · updates slowed, price source busy' : ''}`;
}
const asof = t => t ? `<small class="asof" data-t="${+t}">${asofText(t)}</small>` : '';
function paintAsof() { document.querySelectorAll('.asof[data-t]').forEach(el => { const x = asofText(+el.dataset.t); if (el.textContent !== x) el.textContent = x; }); }
function setUser() {
  const n = me?.display_name || 'Account';
  $('#uname').textContent = n; $('#av').textContent = n.replace(/[^A-Za-z0-9]/g, '').slice(0, 2).toUpperCase() || '?';
  $('#uemail').textContent = me?.email || '';
  $('#adminbtn').hidden = $('#adminmenu').hidden = !me?.admin;
}

/* ---------- charts ---------- */
function lineChart(cv, pts, {fmt = inr, timefmt, empty = 'Your portfolio curve appears here as you trade.'} = {}) {
  // Logical height lives in data-h. Setting cv.height also rewrites the height attribute, so reading
  // the attribute back on the next redraw would multiply it by devicePixelRatio every time.
  if (!cv.dataset.h) cv.dataset.h = cv.getAttribute('height');
  const dpr = devicePixelRatio || 1, W = cv.clientWidth, H = +cv.dataset.h; if (!W) return;
  cv.style.height = H + 'px';
  cv.width = W * dpr; cv.height = H * dpr;
  const c = cv.getContext('2d'); c.scale(dpr, dpr); c.clearRect(0, 0, W, H);
  const css = getComputedStyle(document.documentElement), muted = css.getPropertyValue('--muted'), line = css.getPropertyValue('--line');
  if (pts.length < 2) { c.fillStyle = muted; c.font = '13px system-ui'; c.textAlign = 'center'; c.fillText(empty, W / 2, H / 2); cv._pts = null; return; }
  const ys = pts.map(p => p[1]); let lo = Math.min(...ys), hi = Math.max(...ys); if (hi === lo) { hi += 1; lo -= 1; } const pad = (hi - lo) * .12; lo -= pad; hi += pad;
  // Size the right gutter to the widest axis label so large values like 10,00,014 are never clipped.
  c.font = '11px system-ui'; const lv = [0, 1, 2, 3].map(k => lo + (hi - lo) * k / 3), lt = lv.map(v => num(v, (hi - lo) < 20 || v < 1000 ? 2 : 0));
  const L = 8, R = Math.ceil(Math.max(...lt.map(t => c.measureText(t).width))) + 12, T = 10, B = 22, x = i => L + (W - L - R) * i / (pts.length - 1), y = v => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
  const col = css.getPropertyValue(ys[ys.length - 1] >= ys[0] ? '--up' : '--dn').trim();
  c.strokeStyle = line; c.fillStyle = muted; c.textAlign = 'left'; c.lineWidth = 1; c.setLineDash([2, 4]);
  lv.forEach((v, k) => { const yy = y(v); c.beginPath(); c.moveTo(L, yy); c.lineTo(W - R, yy); c.stroke(); c.fillText(lt[k], W - R + 6, yy + 4); }); c.setLineDash([]);
  const g = c.createLinearGradient(0, T, 0, H - B); g.addColorStop(0, col + '44'); g.addColorStop(1, col + '00');
  c.beginPath(); pts.forEach((p, i) => i ? c.lineTo(x(i), y(p[1])) : c.moveTo(x(i), y(p[1]))); c.strokeStyle = col; c.lineWidth = 2; c.lineJoin = 'round';
  c.shadowColor = col; c.shadowBlur = 12; c.stroke(); c.shadowBlur = 0;
  c.lineTo(x(pts.length - 1), H - B); c.lineTo(x(0), H - B); c.fillStyle = g; c.fill();
  c.fillStyle = muted; c.textAlign = 'left'; c.fillText(timefmt(pts[0][0]), L, H - 6); c.textAlign = 'right'; c.fillText(timefmt(pts[pts.length - 1][0]), W - R, H - 6);
  Object.assign(cv, {_pts: pts, _geo: {x, y, L, R, W, H, T, B}, _img: c.getImageData(0, 0, cv.width, cv.height), _fmt: fmt, _tf: timefmt, _col: col});
}
function hover(cv) {
  const show = clientX => {
    if (!cv._pts) return; const r = cv.getBoundingClientRect(), mx = clientX - r.left, {x, y, L, W, R, H, T, B} = cv._geo, n = cv._pts.length;
    let i = Math.round((mx - L) / (W - L - R) * (n - 1)); i = Math.max(0, Math.min(n - 1, i));
    const c = cv.getContext('2d'), dpr = devicePixelRatio || 1, css = getComputedStyle(document.documentElement); c.setTransform(1, 0, 0, 1, 0, 0); c.putImageData(cv._img, 0, 0); c.scale(dpr, dpr);
    const p = cv._pts[i], px = x(i), py = y(p[1]); c.strokeStyle = cv._col; c.setLineDash([3, 3]); c.beginPath(); c.moveTo(px, T); c.lineTo(px, H - B); c.stroke(); c.setLineDash([]);
    c.beginPath(); c.arc(px, py, 4.5, 0, 7); c.fillStyle = cv._col; c.fill(); c.lineWidth = 2; c.strokeStyle = css.getPropertyValue('--panel'); c.stroke();
    const t = cv._fmt(p[1]) + '  ·  ' + cv._tf(p[0]); c.font = '12px system-ui'; const w = c.measureText(t).width + 16, bx = Math.min(Math.max(px - w / 2, 4), W - R - w);
    c.fillStyle = css.getPropertyValue('--text'); c.beginPath(); c.roundRect ? c.roundRect(bx, 2, w, 22, 6) : c.rect(bx, 2, w, 22); c.fill();
    c.fillStyle = css.getPropertyValue('--bg'); c.textAlign = 'left'; c.fillText(t, bx + 8, 17);
  };
  const clear = () => { if (cv._img) { const c = cv.getContext('2d'); c.setTransform(1, 0, 0, 1, 0, 0); c.putImageData(cv._img, 0, 0); } };
  cv.onmousemove = e => show(e.clientX); cv.onmouseleave = clear;
  cv.ontouchstart = cv.ontouchmove = e => show(e.touches[0].clientX); cv.ontouchend = () => setTimeout(clear, 1500);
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
const US_IDX = ['^GSPC', '^IXIC', '^DJI'], FXSYM = 'USDINR=X';
function when(ts) {        // "today 8:00 PM", "tomorrow 9:15 AM", "Mon 9:15 AM" (IST)
  if (!ts) return 'soon';
  const f = (t, o) => new Date(t * 1000).toLocaleString('en-IN', {timeZone: 'Asia/Kolkata', ...o});
  const day = t => f(t, {year: 'numeric', month: 'numeric', day: 'numeric'}), now = Date.now() / 1000;
  const tm = f(ts, {hour: 'numeric', minute: '2-digit', hour12: true}).toUpperCase();
  return (day(ts) === day(now) ? 'today' : day(ts) === day(now + 86400) ? 'tomorrow' : f(ts, {weekday: 'short'})) + ' ' + tm;
}
function renderHeader() {
  const m = D.markets || {IN: {open: D.market_open}, US: {open: false}}, inO = m.IN.open, usO = m.US.open, mcO = !!m.MC?.open;
  if (document.body.classList.contains('stale')) { $('#mkt').className = 'pill'; $('#mkt span').textContent = 'Updating…'; }
  else {
    $('#mkt').className = 'pill ' + (inO || usO || mcO ? 'open' : '');
    $('#mkt span').textContent = inO && usO ? (isMobile() ? 'Open' : 'Markets open') : inO ? (isMobile() ? 'NSE open' : 'NSE/BSE open') : usO ? 'US open' : mcO ? (isMobile() ? 'MCX hours' : 'Commodities open') : (isMobile() ? 'Closed' : 'Markets closed');
  }
  // the market that's trading goes first; the dollar rate always last
  const rank = k => k === FXSYM ? 2 : US_IDX.includes(k) === (usO && !inO) ? 0 : 1;
  $('#idx').innerHTML = Object.entries(D.indices).sort((a, b) => rank(a[0]) - rank(b[0]))
    .map(([k, i]) => `<div class="num" data-a="idx" data-s="${esc(k)}" role="button" tabindex="0" title="Open ${esc(i.name)} chart"><b>${esc(i.name)}</b>${k === FXSYM ? '₹' + num(i.price) : num(i.price)} <span class="${sgn(i.chg)}">${sg(i.chg_pct)}%</span></div>`).join('');
  $('#banner').innerHTML = inO || usO ? '' : `<div class="banner">🕘 <b>${mcO ? 'Stock markets are closed; commodities are open.' : 'Markets are closed.'}</b> NSE/BSE opens ${when(m.IN.next)}, US opens ${when(m.US.next)}${m.MC && !mcO ? `, commodities open ${when(m.MC.next)}` : ''} (IST). Orders you place now wait for their market to open.</div>`;
}
const reduceMotion = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
const statPrev = {};
function tween(el, from, to, fmt, ms = 650) {
  if (reduceMotion() || from === undefined || from === to || !isFinite(from)) { el.textContent = fmt(to); return; }
  const t0 = performance.now(), run = now => { const k = Math.min(1, (now - t0) / ms), e = 1 - (1 - k) ** 3;
    el.textContent = fmt(from + (to - from) * e); if (k < 1 && el.isConnected) requestAnimationFrame(run); };
  requestAnimationFrame(run);
}
function renderStats() {
  const f = D.funds, cards = [
    ['💼 Portfolio value', f.equity, `${sg(f.total_pnl_pct)}% since start`, '', 'hero'],
    ['Total P&L', f.total_pnl, `<span class="mut">Realized ${inr(f.realized)}</span>`, sgn(f.total_pnl)],
    ["Today's P&L", f.day_pnl, '<span class="mut">incl. open positions</span>', sgn(f.day_pnl)],
    ['Available cash', f.available, '<span class="mut">ready to invest</span>'],
    ['Invested', f.invested, `<span class="mut">Now ${inr(f.holdings_value)}</span>`],
    ['Margin used', f.margin_used, '<span class="mut">intraday &amp; F&amp;O</span>'],
    ['Charges paid', f.charges, '<span class="mut">STT, taxes, fees</span>']];
  const box = $('#stats');
  if (box.children.length !== cards.length)
    box.innerHTML = cards.map(([l, , , , ex]) => `<div class="card stat ${ex || ''}"><div class="l">${l}</div><div class="v num"></div><div class="s"></div></div>`).join('');
  cards.forEach(([l, v, sub, cl], i) => {
    const card = box.children[i], el = card.querySelector('.v');
    el.className = 'v num ' + (cl || ''); card.querySelector('.s').innerHTML = sub || '&nbsp;';
    tween(el, statPrev[i] ?? (document.body.classList.contains('stale') ? undefined : 0), v, inr); statPrev[i] = v;
  });
  document.body.dataset.mood = f.day_pnl > 0 ? 'up' : f.day_pnl < 0 ? 'dn' : '';
}
function renderWL() {
  const wl = D.watchlist, box = $('#wl'); $('#wlcount').textContent = `(${wl.length})`;
  const key = wl.join();
  if (box.dataset.key !== key) {
    box.dataset.key = key;
    box.innerHTML = wl.map(s => `<div class="row" data-s="${esc(s)}"><div><span class="sym">${disp(s)}</span><span class="exch">${exc(s)}</span></div><div class="px num"><span class="p"></span><small class="c"></small></div>
      <div class="act"><button class="b" data-a="buy">B</button><button class="s" data-a="sell">S</button><button class="x" data-a="chart" title="Chart & financials">⌁</button><button class="x" data-a="rm" title="Remove">✕</button></div></div>`).join('') ||
      empty('👀', 'Your watchlist is empty', 'Search above to add stocks.');
  }
  box.querySelectorAll('.row').forEach(r => {
    const s = r.dataset.s, q = D.quotes[s]; r.classList.toggle('sel', s === sel); if (!q) return;
    r.querySelector('.p').textContent = pxs(s, q.price);
    const ex = r.querySelector('.exch'), lbl = exc(s) + (!q.delayed ? '' : isMC(s) ? ' · 10m' : ' · 15m');
    if (ex.textContent !== lbl) ex.textContent = lbl;
    ex.title = isMC(s) ? 'Simulated: worked out from US prices, about 10 minutes late' : q.src === 'NSE' ? 'Live price from NSE (BSE prices are 15 min late)' : q.delayed ? 'BSE price, about 15 minutes late' : '';
    const cc = r.querySelector('.c'); cc.textContent = `${sg(q.chg)} (${sg(q.chg_pct)}%)`; cc.className = 'c ' + sgn(q.chg);
    if (prevPx[s] && prevPx[s] !== q.price) { r.classList.remove('flash-up', 'flash-dn'); void r.offsetWidth; r.classList.add(q.price > prevPx[s] ? 'flash-up' : 'flash-dn'); }
    prevPx[s] = q.price;
  });
}
const empty = (ill, t, s) => `<div class="empty"><div class="ill">${ill}</div><b>${t}</b>${s}</div>`;
const skeleton = (n = 6) => `<div class="skel">${'<i></i>'.repeat(n)}</div>`;
const td = (label, html, cls = '') => `<td data-label="${label}" class="${cls}">${html}</td>`;
function posTable(rows, kind) {
  if (!rows.length) return kind === 'MIS' ? empty('⚡', 'No open positions', 'Intraday (MIS) trades are squared off at 3:15 PM IST. Futures, options and commodities stay open until you exit or they expire.') : empty('🌱', 'No holdings yet', 'Buy shares with “Delivery (CNC)” and they will show up here.');
  let tp = 0, tv = 0, tc = 0, td_ = 0;
  const R = rows.some(r => isUS(r.symbol)) ? ' (₹)' : '';     // with US stocks in the list, say which columns are rupees
  const body = rows.map(r => { tp += r.pnl; tv += r.value; tc += r.cost; td_ += r.day_pnl;
    return `<tr>${td('', `<span><b>${disp(r.symbol)}</b> <span class="exch">${exc(r.symbol)}</span> ${kind === 'MIS' ? `<span class="st">${r.product === 'NRML' ? (isMC(r.symbol) ? 'FUTURE' : r.theo ? 'F&O · SIM' : 'OPTION') + ' · ' : ''}${r.qty < 0 ? 'SHORT' : 'LONG'}</span>` : ''}</span><b class="num only-m ${sgn(r.pnl)}">${sg(r.pnl)}</b>`, 'l head')}
      ${td('Qty', qtyOf(r.symbol, r.qty), 'num')}${td('Avg. price', pxs(r.symbol, r.avg), 'num')}${td('LTP', pxs(r.symbol, r.ltp), 'num')}${td((kind === 'MIS' ? 'Exposure' : 'Current value') + R, num(Math.abs(r.value)), 'num')}
      ${td('P&L' + R, sg(r.pnl), 'num hide-m ' + sgn(r.pnl))}${td('Return', sg(r.pnl_pct) + '%', 'num ' + sgn(r.pnl))}${td("Day's P&L" + R, sg(r.day_pnl), 'num ' + sgn(r.day_pnl))}
      ${td('', `<button class="mini b" data-a="buy" data-s="${esc(r.symbol)}" data-p="${r.product}">Buy</button> <button class="mini s" data-a="${kind === 'MIS' ? 'exit' : 'sell'}" data-s="${esc(r.symbol)}" data-p="${r.product}">${kind === 'MIS' ? 'Exit' : 'Sell'}</button>`, 'actions')}</tr>`; }).join('');
  return `<table class="pos"><thead><tr><th>Instrument</th><th>Qty</th><th>Avg</th><th>LTP</th><th>${kind === 'MIS' ? 'Exposure' : 'Cur. value'}${R}</th><th>P&L${R}</th><th>Return</th><th>Day P&L${R}</th><th></th></tr></thead><tbody>${body}</tbody>
  <tfoot><tr>${td('', '<b>Total</b>', 'l head')}${td('', '')}${td('', '')}${td('', '')}${td(kind === 'MIS' ? 'Exposure' : 'Current value', num(tv), 'num')}${td('P&L', sg(tp), 'num ' + sgn(tp))}${td('Return', tc ? sg(tp / tc * 100) + '%' : '', 'num ' + sgn(tp))}${td("Day's P&L", sg(td_), 'num ' + sgn(td_))}${td('', kind === 'MIS' ? '<button class="mini" data-a="exitall">Exit all</button>' : '', 'actions')}</tr></tfoot></table>`;
}
const pt = t => new Date(t * 1000).toLocaleTimeString('en-IN', {hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false, timeZone: 'Asia/Kolkata'});
function orderTable() {
  const o = D.orders; if (!o.length) return empty('🧾', 'No orders yet', 'Orders you place will be listed here.');
  return `<table><thead><tr><th>Time</th><th class="l">Side</th><th class="l">Instrument</th><th>Product</th><th>Type</th><th>Qty</th><th>Price / Trigger</th><th>Status</th><th></th></tr></thead><tbody>${o.map(r => `<tr>
    ${td('', `<span><span class="tag ${r.side}">${r.side}</span> <b>${disp(r.symbol)}</b> <span class="exch">${exc(r.symbol)}</span></span><span class="st ${r.status}">${r.status}</span>`, 'l head only-m')}
    ${td('Time', pt(r.ts), 'l mut num hide-m')}${td('Side', `<span class="tag ${r.side}">${r.side}</span>`, 'l hide-m')}${td('Instrument', `<b>${disp(r.symbol)}</b> <span class="mut">${exc(r.symbol)}</span>`, 'l hide-m')}
    ${td('Product', prodOf(r))}${td('Type', esc(r.type))}${td('Qty', qtyOf(r.symbol, r.qty), 'num')}
    ${td('Price', r.filled_price ? pxs(r.symbol, r.filled_price) : [r.limit_price && pxs(r.symbol, r.limit_price), r.trigger_price && 'trg ' + pxs(r.symbol, r.trigger_price)].filter(Boolean).join(' · ') || 'Market', 'num')}
    ${td('Status', `<span class="st ${r.status} hide-m">${r.status}</span>${r.reason && r.status !== 'FILLED' ? `<div class="reason">${esc(r.reason)}</div>` : ''}`, r.reason && r.status !== 'FILLED' ? '' : 'hide-m')}
    ${td('Placed', pt(r.ts), 'num only-m')}
    ${td('', r.status === 'OPEN' ? `<button class="mini" data-a="cancel" data-id="${r.id}">Cancel</button>` : '', r.status === 'OPEN' ? 'actions' : 'actions hide-m')}</tr>`).join('')}</tbody></table>`;
}
function tradeTable() {
  const f = D.fills; if (!f.length) return empty('📒', 'No trades yet', 'Executed trades appear here with charges and P&L.');
  return `<table><thead><tr><th>Time</th><th class="l">Side</th><th class="l">Instrument</th><th>Product</th><th>Qty</th><th>Price</th><th>Charges</th><th>Net realized P&L</th></tr></thead><tbody>${f.map(r => `<tr>
    ${td('', `<span><span class="tag ${r.side}">${r.side}</span> <b>${disp(r.symbol)}</b></span><span class="mut num">${tf(r.ts)}</span>`, 'l head only-m')}
    ${td('Time', tf(r.ts), 'l mut num hide-m')}${td('Side', `<span class="tag ${r.side}">${r.side}</span>`, 'l hide-m')}${td('Instrument', `<b>${disp(r.symbol)}</b>`, 'l hide-m')}
    ${td('Product', prodOf(r))}${td('Qty', qtyOf(r.symbol, r.qty), 'num')}${td('Price', pxs(r.symbol, r.price) + (isUS(r.symbol) && r.fx ? `<div class="mut fxr">@ ₹${num(r.fx)}/$</div>` : ''), 'num')}${td('Charges', num(r.charges), 'num')}
    ${td('Realized P&L', r.is_close ? sg(r.realized) : '— (opening)', 'num ' + (r.is_close ? sgn(r.realized) : 'mut'))}</tr>`).join('')}</tbody></table>`;
}
async function analyticsView() {
  const a = await api('/api/analytics'), k = (l, v, c) => `<div><div class="l">${l}</div><div class="v num ${c || ''}">${v}</div></div>`;
  return `<div class="kpis">${k('Win rate', a.closed ? a.win_rate + '%' : '—')}${k('Closed trades', a.closed)}${k('Orders filled', a.trades)}${k('Avg. win', inr(a.avg_win), 'up')}${k('Avg. loss', inr(a.avg_loss), 'dn')}${k('Profit factor', a.profit_factor === null ? '—' : a.profit_factor)}${k('Best trade', inr(a.best), sgn(a.best))}${k('Worst trade', inr(a.worst), sgn(a.worst))}${k('Max drawdown', a.max_drawdown_pct + '%', 'dn')}${k('Total charges', inr(a.charges))}</div>`;
}
/* ---------- stock scanner: large Indian stocks grouped by what is true about them today ----------
   It describes; it doesn't predict, so there are no buy or sell calls (see scanner.py for why). */
const pc = (v, d = 2) => v === null || v === undefined ? '—' : `${v > 0 ? '+' : ''}${num(v, d)}%`;
const TONE = {uptrend: 'up', high52: 'up', leaders: 'up', golden: 'up', downtrend: 'dn', low52: 'dn', laggards: 'dn', death: 'dn'};
const MOVE = r => [pc(r.m6, 1), '6-month change', sgn(r.m6)];
const METRIC = {   // the number that matters most for each scan: value, label, colour
  uptrend: r => [pc(r.vs200, 1), 'vs 200-day average', sgn(r.vs200)], downtrend: r => METRIC.uptrend(r),
  golden: r => METRIC.uptrend(r), death: r => METRIC.uptrend(r),
  high52: r => [pc(r.from_hi, 1), 'from 52-week high', ''], low52: r => [pc(r.from_lo, 1), 'above 52-week low', ''],
  leaders: MOVE, laggards: MOVE, watch: MOVE,
  oversold: r => [num(r.rsi, 0), 'RSI (14-day)', ''], overbought: r => METRIC.oversold(r),
  volume: r => [num(r.vr, 1) + '×', 'volume vs usual', '']};
let scanData = null, scanKey = localStorage.scan || '', scanMore = false;
function scanCard(r, key, more) {
  const [v, l, c] = METRIC[key](r), S = scanData.scans, lv = (D && D.quotes[r.symbol]) || r;   // live price if the page has it
  const chips = r.tags.map(t => { const x = S.find(z => z.key === t); return x ? `<button class="schip ${TONE[t] || ''} ${t === key ? 'on' : ''}" data-a="scan" data-v="${t}" title="${esc(x.what)}">${x.icon} ${esc(x.title)}</button>` : ''; }).join('');
  const st = (k, val, cl = '') => `<span>${k} <b class="num ${cl}">${val}</b></span>`;
  return `<div class="sig scard ${TONE[key] ? 't-' + TONE[key] : ''}${more ? ' more' : ''}">
    <div class="sigtop"><button class="sigsym" data-a="chart" data-s="${esc(r.symbol)}"><b>${disp(r.symbol)}</b><small>${esc(r.name)}</small></button>
      <div class="sigpx"><span class="num">${inr(lv.price)}</span><small class="num ${sgn(lv.chg_pct)}">${pc(lv.chg_pct)} today</small></div></div>
    <div class="smetric"><b class="num ${c}">${v}</b><small>${l}</small></div>
    <div class="schips">${chips || '<span class="muted tiny">No scan matches today</span>'}</div>
    <div class="sstats">${st('RSI', r.rsi === null ? '—' : num(r.rsi, 0))}${st('1M', pc(r.m1, 1), sgn(r.m1))}${st('6M', pc(r.m6, 1), sgn(r.m6))}${st('1Y', pc(r.m12, 1), sgn(r.m12))}</div>
    <div class="sigbtn"><button class="mini" data-a="chart" data-s="${esc(r.symbol)}">Chart</button><button class="mini b" data-a="buy" data-s="${esc(r.symbol)}" data-p="CNC">Buy</button><button class="mini s" data-a="sell" data-s="${esc(r.symbol)}" data-p="CNC">Sell</button></div>
  </div>`;
}
function scanHtml() {
  const d = scanData, SHOW = 12;
  const groups = [...(d.watch.length ? [{key: 'watch', title: 'Your watchlist', icon: '⭐', symbols: d.watch,
    what: 'NSE stocks on your watchlist and every scan each one matches today.', read: 'Tap a tag to see the other stocks in that scan.'}] : []), ...d.scans];
  const g = groups.find(x => x.key === scanKey) || groups[0];   // your watchlist first, if you have one
  const when = d.as_of ? new Date(d.as_of * 1000).toLocaleTimeString('en-IN', {hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Kolkata'}) + ' IST' : '';
  const chips = groups.map(x => `<button class="scanchip ${x.key === g.key ? 'on' : ''} ${TONE[x.key] || ''}" data-a="scan" data-v="${x.key}"><span>${x.icon}</span>${esc(x.title)}<b>${x.symbols.length}</b></button>`).join('');
  const rows = g.symbols.map(s => d.stocks[s]).filter(Boolean);
  const cards = rows.map((r, i) => scanCard(r, g.key, !scanMore && i >= SHOW)).join('');
  const how = d.scans.map(x => `<li><b>${x.icon} ${esc(x.title)}:</b> ${esc(x.what)}</li>`).join('');
  return `<div class="sighead"><div><b>🔎 Stock scanner</b> <span class="muted">· ${d.scanned} large NSE stocks${d.watch.length ? ' + your watchlist' : ''}, daily prices${when ? ' · updated ' + when : ''}</span></div><span class="edu">Describes, doesn't predict · not advice</span></div>
    <div class="scanchips">${chips}</div>
    <div class="scanabout"><b>${g.icon} ${esc(g.title)}</b> <span class="muted">· ${rows.length} stock${rows.length === 1 ? '' : 's'}</span><p>${esc(g.what)} <span class="muted">${esc(g.read)}</span></p></div>
    <div class="scangrid">${cards || `<div class="sigempty">${empty('🔍', 'No stock matches this scan today', 'Try another scan above.')}</div>`}</div>
    ${!scanMore && rows.length > SHOW ? `<div class="sigmorebox"><button class="sigmore" data-a="scanmore">Show all ${rows.length}</button></div>` : ''}
    <details class="sighow"><summary>Do these patterns predict prices?</summary><p>Not reliably. We tested buy and sell scores built from these patterns on 8 years of daily prices for these stocks (December 2026). Against the average stock over the next 2 to 4 weeks, none won consistently: trend and momentum helped in 2020 to 2024 and then flipped in 2025 and 2026, and "oversold, may bounce" mostly did the opposite. That is why the scanner shows what is true now and leaves the decision to you.</p></details>
    <details class="sighow"><summary>How each scan works</summary><ul>${how}</ul><p>From daily closing prices (Yahoo), refreshed at most every 15 minutes. Leaders and laggards are the top and bottom tenth of these stocks by 6-month change.</p></details>`;
}
async function scannerView() { scanData = await api('/api/scanner'); return scanHtml(); }
function setScan(k) {
  scanKey = k; scanMore = false; try { localStorage.scan = k; } catch (e) {}
  if (scanData && tab === 'scanner') { const box = $('#tbl'); box.innerHTML = scanHtml(); $('.scanchip.on')?.scrollIntoView({block: 'nearest', inline: 'nearest'}); $('.scanabout')?.scrollIntoView({block: 'nearest', behavior: 'smooth'}); }
}
async function leaderboardView() {
  const lb = await api('/api/leaderboard'), medal = r => r <= 3 ? `<span class="medal">${['🥇', '🥈', '🥉'][r - 1]}</span>` : '#' + r;
  const row = r => `<tr class="${r.me ? 'me' : ''}">${td('', `<span>${medal(r.rank)} <b>${esc(r.name)}</b>${r.me ? ' <span class="mut">(you)</span>' : ''}</span><b class="num ${sgn(r.return_pct)}">${sg(r.return_pct)}%</b>`, 'l head only-m')}
    ${td('Rank', medal(r.rank), 'l num hide-m')}${td('Trader', `<b>${esc(r.name)}</b>${r.me ? ' <span class="mut">(you)</span>' : ''}`, 'l hide-m')}${td('Return', sg(r.return_pct) + '%', 'num hide-m ' + sgn(r.return_pct))}${td('Portfolio value', inr(r.equity, 0), 'num')}${td('Trades', r.trades, 'num')}</tr>`;
  const mine = lb.me && !lb.top.some(r => r.me) ? row(lb.me) : '';
  const note = `<div class="mut" style="padding:12px 16px;font-size:12.5px">Ranked by return since each trader's last reset, updated every minute. Commodity trades don't count, because their prices run late. ${lb.me ? '' : '<b>Make your first trade to appear here.</b> '}You can hide yourself in <button class="link" data-a="profile">Profile &amp; settings</button>.</div>`;
  if (!lb.top.length) return empty('🏆', 'No one on the leaderboard yet', 'Make a trade to be the first.') + note;
  return `<table><thead><tr><th class="l">Rank</th><th class="l">Trader</th><th>Return</th><th>Portfolio value</th><th>Trades</th></tr></thead><tbody>${lb.top.map(row).join('')}${mine}</tbody></table>${note}`;
}
const chartView = () => `<div id="stk">${stockView()}</div><section class="fund" id="fund"></section>`;
function stockView() {
  return `<div style="padding:14px 16px"><div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px"><div><b style="font-size:18px" id="cs"></b> <span class="exch" id="cx"></span><div class="mut" id="cn" style="font-size:12.5px"></div><div class="num" style="font-size:24px;font-weight:720;letter-spacing:-.4px" id="cp"></div></div>
  <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">${isIdx(sel) ? '' : `<button class="mini b" data-a="buy" data-s="${esc(sel)}">Buy</button><button class="mini s" data-a="sell" data-s="${esc(sel)}">Sell</button>`}</div></div>
  <div class="prochart" id="cwrap"><div class="pctools" id="pctools">${pcTools()}</div><div class="pcleg"></div><div class="pcrow"><div class="pcdraw" role="toolbar" aria-label="Drawing tools"></div><div class="pcbox"></div></div></div></div>`;
}
function chartPrice() { const q = D.quotes[sel]; if (pchart && pchart.el.isConnected && pchart.o.symbol === sel && q) pchart.live(q.price); if ($('#cp')) $('#cp').innerHTML = q ? `${isIdx(sel) ? (sel === FXSYM ? '₹' : '') + num(q.price) : money(sel, q.price)} <span class="${sgn(q.chg)}" style="font-size:14px">${sg(q.chg)} (${sg(q.chg_pct)}%)</span>${q.src === 'NSE' ? ' <small class="mut" style="font-size:11.5px;font-weight:500">live NSE price</small>' : q.delayed ? ` <small class="mut" style="font-size:11.5px;font-weight:500">${isMC(sel) ? `per ${mcOf(sel)?.[3]} · simulated, about 10 min late` : 'delayed 15 min'}</small>` : ''}${asof(q.t)}` : ''; }
/* ---------- pro chart (static/prochart.js, loaded on first use) ---------- */
let PC = null, pchart = null;
const pcPref = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } };
function pcTools() {
  const tfv = pcPref('pt-tf', '5m'), ty = pcPref('pt-ctype', 'candles'), on = new Set(pcPref('pt-ind', ['vol', 'sma50']));
  const IND = PC ? PC.INDICATORS : [];
  return `<div class="ranges">${['1m', '5m', '15m', '1h', '1D', '1W'].map(t => `<button data-a="tf" data-v="${t}" class="${t === tfv ? 'on' : ''}">${t}</button>`).join('')}</div>
    <div class="ranges"><button data-a="ctype" data-v="candles" class="${ty === 'candles' ? 'on' : ''}" title="Candlesticks">🕯 Candles</button><button data-a="ctype" data-v="line" class="${ty === 'line' ? 'on' : ''}" title="Line">⌇ Line</button></div>
    <div class="pcind"><button class="ghost" data-a="indmenu">ƒx Indicators${on.size ? ` <span class="c">${on.size}</span>` : ''}</button>
      <div class="pcmenu" id="pcmenu" hidden>${IND.map(([k, l, c]) => `<label><input type="checkbox" data-a="ind" data-v="${k}" ${on.has(k) ? 'checked' : ''}><i style="background:${c || 'var(--muted)'}"></i>${l}</label>`).join('')}</div></div>
    <button class="ghost pcfs" data-a="pcfull" title="Full screen">⛶</button>`;
}
async function drawStock() {
  if (!sel || !$('#cs')) return; $('#cs').innerHTML = disp(sel); $('#cx').textContent = exc(sel); $('#cn').textContent = fundCache[sel]?.d?.name || ''; chartPrice();
  const wrap = $('#cwrap'); if (!wrap) return;
  if (!PC) { PC = await import('/static/prochart.js'); if ($('#pctools')) $('#pctools').innerHTML = pcTools(); }
  if (pchart && pchart.el === wrap && pchart.o.symbol === sel) { pchart.draw(true); return; }   // same chart, e.g. theme switched
  if (pchart) pchart.destroy();
  const pos = D && [...D.positions, ...D.holdings].find(r => r.symbol === sel), s = sel, loc = isUS(s) ? 'en-US' : 'en-IN';
  pchart = new PC.ProChart(wrap, {api, symbol: s, onError: m => toast(m, 'bad'), fmt: v => num(v, 2, loc), avg: pos && pos.avg});
  pchart.load();
}
/* ---------- financials, under the stock chart ---------- */
let fview = 'overview';
const fundCache = {}, FVIEWS = [['overview', 'Overview'], ['quarterly', 'Quarterly'], ['pl', 'Profit & Loss'], ['bs', 'Balance sheet'], ['cf', 'Cash flow']];
// Indian companies' figures are in ₹ crore (K = thousand crore, L = lakh crore); US ones in $ million (B = billion, T = trillion)
const compact = (v, u) => { const a = Math.abs(v), s = v < 0 ? '-' : '';
  if (u?.cur === 'USD') return s + (a >= 1e6 ? num(a / 1e6, 2) + 'T' : a >= 1e3 ? num(a / 1e3, 1) + 'B' : num(a, a >= 100 ? 0 : 1) + 'M');
  return s + (a >= 1e5 ? num(a / 1e5, 2) + 'L' : a >= 1e3 ? num(a / 1e3, 1) + 'K' : num(a, a >= 100 ? 0 : 1)); };
function fval(v, f, d = 0, u) {
  if (v === null || v === undefined) return '—';
  const us = u?.cur === 'USD', n = (x, dd) => num(x, dd, us ? 'en-US' : 'en-IN');
  return f === 'pct' ? num(v, 1) + '%' : f === 'x' ? num(v, Math.abs(v) < 10 ? 2 : 1) + '×' : f === 'inr' ? (us ? '$' : '₹') + n(v, 2)
    : f === 'mcap' ? (us ? '$' + compact(v, u) : '₹' + compact(v) + ' Cr') : n(v, d);
}
async function loadFund(s) {
  if (isMC(s)) { if ($('#fund')) $('#fund').innerHTML = `<p class="fnonote">${COMM_NOTE}</p>`; if ($('#cn')) $('#cn').textContent = 'Commodity future'; return; }
  if (isIdx(s)) { if ($('#fund')) $('#fund').innerHTML = ''; if ($('#cn')) $('#cn').textContent = s === FXSYM ? 'Rupees per US dollar' : 'Market index'; return; }
  const c = fundCache[s];
  if (c && Date.now() - c.t < (c.err ? 60e3 : 15 * 60e3)) return paintFund(s);
  if ($('#fund')) $('#fund').innerHTML = fundShell(`<div class="fskel">${skeleton(4)}${skeleton(4)}</div>`);
  try { fundCache[s] = {t: Date.now(), d: await api('/api/fundamentals?symbol=' + encodeURIComponent(s))}; }
  catch (e) { fundCache[s] = {t: Date.now(), err: e.message}; }
  if (sel === s) { paintFund(s); if ($('#cn')) $('#cn').textContent = fundCache[s].d?.name || ''; }
}
function paintFund(s) {
  const box = $('#fund'), c = fundCache[s]; if (!box || !c) return;
  if (c.err) return box.innerHTML = fundShell(empty('📊', 'Financials not available', esc(c.err)), null, true);
  const f = c.d, body = (f.note ? `<p class="fconv">💱 ${esc(f.note)}</p>` : '') + (fview === 'overview' ? fundOverview(f) : fundTable(f.tables[fview], f.unit));
  box.innerHTML = fundShell(body, f);
  box.querySelectorAll('.ftable').forEach(t => t.scrollLeft = t.scrollWidth);   // newest figures first on narrow screens
  const seg = box.querySelector('.seg'), on = seg?.querySelector('.on');
  if (on && on.offsetLeft + on.offsetWidth > seg.clientWidth) seg.scrollLeft = on.offsetLeft - 8;
}
function fundShell(body, f, bare) {
  const sub = f ? `Figures in ${esc(f.unit?.label || '₹ crore')}${f.as_of ? ' · latest year ' + f.as_of : ''}${f.latest_quarter ? ' · ' + (f.latest_label || 'latest quarter') + ' ' + f.latest_quarter : ''}` : 'Loading company figures…';
  return `<div class="fh"><div><h3>Financials</h3><small class="mut">${bare ? '' : sub}</small></div>
    ${bare ? '' : `<div class="seg" role="tablist">${FVIEWS.map(([k, l]) => `<button data-a="fview" data-v="${k}" class="${fview === k ? 'on' : ''}">${k === 'quarterly' && f?.half_yearly ? 'Half-yearly' : l}</button>`).join('')}</div>`}</div>
    <div class="fbody">${body}</div>
    ${bare ? '' : `<p class="fnote">Source: ${f?.source === 'Screener.in' ? '<a href="https://www.screener.in/" target="_blank" rel="noopener">Screener.in</a>' : 'Yahoo Finance'}. Figures can be incomplete or late, and the checks are automatic. Not investment advice.</p>`}`;
}
function fundOverview(f) {
  const grade = {good: 'Good', ok: 'Average', weak: 'Weak', na: 'Not rated'};
  const ratios = f.ratios.map(r => `<div class="ratio"><div class="l">${esc(r.label)}</div><div class="v num">${fval(r.value, r.fmt, 0, f.unit)}</div><div class="h">${esc(r.hint || '')}</div></div>`).join('');
  const score = f.score.map(x => `<div class="sc g-${x.grade}"><div class="sa"><span><i></i>${esc(x.area)}</span><b>${grade[x.grade]}</b></div><div class="sn">${esc(x.note)}</div></div>`).join('');
  const bars = (title, vals) => {
    const mx = Math.max(1e-9, ...vals.map(v => Math.abs(v || 0)));
    return `<div class="fbar"><div class="ft">${title}<span class="mut"> · ${f.unit?.cur === 'USD' ? '$' : '₹ Cr'}, yearly</span></div><div class="bw">${vals.map((v, i) => `<div class="b">
      <span class="bv num ${v < 0 ? 'dn' : ''}">${v === null ? '—' : compact(v, f.unit)}</span><i class="${v < 0 ? 'neg' : ''}" style="height:${v === null ? 0 : Math.max(3, Math.abs(v) / mx * 100)}%"></i><em>${esc(f.charts.labels[i])}</em></div>`).join('')}</div></div>`;
  };
  const charts = f.charts.labels.length > 1 ? `<div class="fcharts">${bars(f.kind === 'financial' ? 'Revenue' : 'Sales', f.charts.sales)}${bars('Net profit', f.charts.profit)}</div>` : '';
  const list = (a, none) => a.length ? a.map(x => `<li>${esc(x)}</li>`).join('') : `<li class="none">${none}</li>`;
  return `<h4 class="fsub">Key numbers</h4><div class="ratios">${ratios}</div>
    <h4 class="fsub">Quick health check</h4><div class="score">${score}</div>
    ${charts}
    <div class="pc"><div class="pros"><h4>Strengths</h4><ul>${list(f.pros, 'Nothing stands out')}</ul></div><div class="cons"><h4>Watch out for</h4><ul>${list(f.cons, 'Nothing stands out')}</ul></div></div>`;
}
function fundTable(t, u) {
  if (!t || !t.periods.length) return empty('📄', 'Not available', 'No figures for this statement.');
  const d = t.rows.some(r => r.fmt === 'cr' && r.values.some(v => v !== null && Math.abs(v) >= 100)) ? 0 : 2;
  const rows = t.rows.map(r => `<tr class="${r.fmt === 'pct' ? 'pct' : ''}${r.strong ? ' strong' : ''}"><td>${esc(r.label)}</td>${r.values.map(v => `<td class="num${r.strong && v < 0 ? ' dn' : ''}">${fval(v, r.fmt, d, u)}</td>`).join('')}</tr>`).join('');
  return `<div class="ftable"><table><thead><tr><th></th>${t.periods.map(p => `<th>${esc(p)}</th>`).join('')}</tr></thead><tbody>${rows}</tbody></table></div>${t.note ? `<p class="fnote">${esc(t.note)}</p>` : ''}`;
}
let inkAt = {};
async function renderTabs() {
  const T = [['positions', 'Positions', D.positions.length], ['holdings', 'Holdings', D.holdings.length], ['orders', 'Orders', D.orders.filter(o => o.status === 'OPEN').length], ['trades', 'Trades', D.fills.length], ['chart', 'Chart & financials'], ['fno', 'F&O'], ['commodities', '🥇 Commodities'], ['scanner', '🔎 Scanner'], ['analytics', 'Analytics'], ['leaderboard', '🏆 Leaderboard']];
  const bar = $('#tabs'), sl = bar.scrollLeft;
  bar.innerHTML = T.map(([k, l, c]) => `<button class="tab ${tab === k ? 'on' : ''}" data-tab="${k}">${l}${c ? `<span class="c">${c}</span>` : ''}</button>`).join('');
  bar.scrollLeft = sl;
  const on = bar.querySelector('.tab.on');   // scroll the strip sideways only, never the page
  if (on) { const ink = document.createElement('span'); ink.className = 'ink'; ink.style.left = (inkAt.l ?? on.offsetLeft) + 'px'; ink.style.width = (inkAt.w ?? on.offsetWidth) + 'px';
    bar.append(ink); requestAnimationFrame(() => { ink.style.left = on.offsetLeft + 'px'; ink.style.width = on.offsetWidth + 'px'; }); inkAt = {l: on.offsetLeft, w: on.offsetWidth}; }
  if (on && (on.offsetLeft < bar.scrollLeft || on.offsetLeft + on.offsetWidth > bar.scrollLeft + bar.clientWidth)) bar.scrollLeft = on.offsetLeft - 12;
  const box = $('#tbl');
  if (tab === 'positions') box.innerHTML = posTable(D.positions, 'MIS');
  else if (tab === 'holdings') box.innerHTML = posTable(D.holdings, 'CNC');
  else if (tab === 'orders') box.innerHTML = orderTable();
  else if (tab === 'trades') box.innerHTML = tradeTable();
  else if (tab === 'analytics' || tab === 'leaderboard' || tab === 'scanner') {
    if (box.dataset.static !== tab || Date.now() - (+box.dataset.at || 0) > (tab === 'scanner' ? 120000 : 30000)) {
      if (box.dataset.static !== tab) box.innerHTML = skeleton();
      box.dataset.static = tab; box.dataset.at = Date.now();
      try { const html = await (tab === 'analytics' ? analyticsView() : tab === 'scanner' ? scannerView() : leaderboardView()); if (tab === box.dataset.static) box.innerHTML = html; }
      catch (e) { box.innerHTML = empty('⚠️', 'Could not load this', esc(e.message)); }
    }
  }
  else if (tab === 'commodities') {
    const first = box.dataset.static !== tab;
    if (first || Date.now() - (+box.dataset.at || 0) > 30000) {
      if (first) box.innerHTML = skeleton(6);
      box.dataset.static = tab; box.dataset.at = Date.now();
      try { comm = (await api('/api/commodities')).commodities; if (tab === 'commodities') { box.innerHTML = commView(); liveSync(); } }
      catch (e) { if (tab === 'commodities' && first) { box.dataset.static = ''; box.innerHTML = empty('⚠️', 'Could not load commodities', esc(e.message)); } }
    }
    paintComm();
  }
  else if (tab === 'fno') {
    if (box.dataset.static !== 'fno' || fno.dirty || Date.now() - (+box.dataset.at || 0) > 10000) {
      const first = box.dataset.static !== 'fno' || fno.dirty; fno.dirty = false;
      if (first) box.innerHTML = skeleton(6);
      box.dataset.static = 'fno'; box.dataset.at = Date.now();
      const keep = $('#chainwrap')?.scrollTop;
      try { const html = await fnoView(); if (tab === 'fno') { box.innerHTML = html; wireFno(first ? null : keep); } }
      catch (e) { if (tab === 'fno') { box.innerHTML = fnoControls() + empty('⚠️', 'Could not load the option chain', esc(e.message)); wireFno(); } }
    }
  }
  else if (tab === 'chart') { if (!$('#cwrap') || box.dataset.sel !== sel) { box.innerHTML = chartView(); box.dataset.sel = sel; drawStock(); loadFund(sel); } else chartPrice(); }
  if (tab !== 'chart') box.dataset.sel = '';
  if (!['analytics', 'leaderboard', 'fno', 'commodities', 'scanner'].includes(tab)) box.dataset.static = '';
  document.querySelectorAll('.bnav button').forEach(b => b.classList.toggle('on', b.dataset.nav === document.body.dataset.mview));
}
function renderTape() {
  const box = $('#taperun'); if (!box || isMobile()) return;
  const syms = [...Object.keys(D.indices), ...D.watchlist.filter(s => D.quotes[s])], key = syms.join();
  if (box.dataset.key !== key) {
    box.dataset.key = key;
    const one = syms.map(s => `<span class="t" data-a="${isIdx(s) ? 'idx' : 'chart'}" data-s="${esc(s)}"><b>${disp(s)}</b><span class="tp"></span><span class="tc"></span></span>`).join('');
    box.innerHTML = `<div>${one}</div><div aria-hidden="true">${one}</div>`; box.style.animationDuration = Math.max(40, syms.length * 4) + 's';
  }
  box.querySelectorAll('.t').forEach(el => {
    const s = el.dataset.s, q = D.indices[s] || D.quotes[s]; if (!q) return;
    el.querySelector('.tp').textContent = isIdx(s) ? (s === FXSYM ? '₹' : '') + num(q.price) : pxs(s, q.price);
    const c = el.querySelector('.tc'); c.textContent = `${q.chg >= 0 ? '▲' : '▼'} ${num(Math.abs(q.chg_pct))}%`; c.className = 'tc ' + sgn(q.chg);
  });
}
function paint() { renderHeader(); renderStats(); renderWL(); renderTape(); return renderTabs(); }
let busy = false, again = false, hist = '';
async function refresh(first, quiet) {
  if (!started && !first) return;
  if (busy) { again = true; return; }            // one is on its way: run once more after it (e.g. right after an order)
  busy = true;
  try {
    const extra = [sel, ticket && ticket.symbol].filter(Boolean).join(',');
    // `h` tells the server which order/trade history we already have; it leaves it out if nothing changed
    const d = await api('/api/dashboard?extra=' + encodeURIComponent(extra) + (D && hist ? '&h=' + encodeURIComponent(hist) : ''), {quiet});
    if (!started && !first) return;              // logged out meanwhile
    if (d.orders == null) { d.orders = D?.orders || []; d.fills = D?.fills || []; }
    D = d; hist = d.h || ''; document.body.classList.remove('stale');
    await paint(); if (ticket) updateTicketLive();
    saveSnap();
  } catch (e) { if (first) throw e; console.error(e); }
  finally { busy = false; if (again) { again = false; refresh(); } }
}
const viewOf = t => ({orders: 'orders', leaderboard: 'leaderboard', fno: 'fno'}[t] || 'portfolio');
async function setTab(t, anchor) {
  closeAdmin(); if ($('#cwrap.full')) pcFull(true);
  const bar = $('#tabs'), before = bar.getBoundingClientRect().top;
  const keep = () => { if (!anchor) return; const d = bar.getBoundingClientRect().top - before; if (Math.abs(d) > 1) window.scrollBy(0, d); };
  tab = t; document.body.dataset.mview = viewOf(t); const b = $('#tbl'); b.dataset.sel = ''; b.dataset.static = '';
  const done = renderTabs(); keep(); await done; keep();
}
function setMView(v) {   // phone bottom navigation
  closeAdmin();
  window.scrollTo(0, 0);
  if (v === 'watch') { document.body.dataset.mview = 'watch'; if (D) renderTabs(); }
  else if (v === 'portfolio') setTab(['positions', 'holdings', 'trades', 'analytics', 'chart', 'commodities', 'scanner'].includes(tab) ? tab : (D?.positions.length ? 'positions' : 'holdings'));
  else setTab(v);
}

/* ---------- modals: order ticket, stock sheet, profile ---------- */
function openModal(html) { $('#modal').className = 'modal'; $('#modal').innerHTML = html; $('#back').classList.add('on'); }
function closeModal() { ticket = null; $('#back').classList.remove('on'); }
function openSheet(s) {  // phone: tapping a watchlist stock opens this
  const q = D.quotes[s];
  openModal(`<div class="mh NEU"><div><div class="t">${disp(s)} <span style="font-weight:400;font-size:12px">${exc(s)}</span></div></div><button class="close" data-a="closem">×</button></div><div class="mb">
    ${q ? `<div class="sheetq"><div class="big num">${money(s, q.price)}</div><div class="num ${sgn(q.chg)}" style="font-weight:650">${sg(q.chg)} (${sg(q.chg_pct)}%)</div></div>
    <div class="sheetgrid num"><div><span class="mut">Prev. close</span><b>${pxs(s, q.prev)}</b></div><div><span class="mut">Day high</span><b>${pxs(s, q.high)}</b></div><div><span class="mut">Day low</span><b>${pxs(s, q.low)}</b></div><div><span class="mut">52W range</span><b>${q.w52_low ? pxs(s, q.w52_low, 0) + '–' + num(q.w52_high, 0, isUS(s) ? 'en-US' : 'en-IN') : '—'}</b></div></div>` : '<div class="mut">Price unavailable right now.</div>'}
    <div class="btnrow"><button class="go BUY" data-a="buy" data-s="${esc(s)}">Buy</button><button class="go SELL" data-a="sell" data-s="${esc(s)}">Sell</button></div>
    <div class="btnrow"><button data-a="chart" data-s="${esc(s)}">📈 ${isDer(s) ? 'Chart' : 'Chart & financials'}</button><button data-a="rm" data-s="${esc(s)}" class="danger">Remove</button></div></div>`);
}
function openTicket(symbol, side, product, px) {
  const q = D.quotes[symbol];
  const der = isDer(symbol);
  if (!q && px) D.quotes[symbol] = {price: px, prev: px, chg: 0, chg_pct: 0, high: px, low: px};
  ticket = {symbol, side, product: der ? 'NRML' : isUS(symbol) ? 'CNC' : product || localStorage.product || 'CNC', type: 'MARKET', qty: der ? lotOf(symbol) : 1, price: q ? q.price : px || '', trigger: ''};
  $('#modal').className = 'modal'; buildTicket(); $('#back').classList.add('on');
}
function buildTicket() {
  const t = ticket, us = isUS(t.symbol), cs = us ? '$' : '₹', mc = mcOf(t.symbol), step = us ? '0.01' : mc ? mc[4] : '0.05', der = isDer(t.symbol), lot = lotOf(t.symbol);
  $('#modal').innerHTML = `
  <div class="mh ${t.side}"><div><div class="t">${t.side} · ${disp(t.symbol)} <span style="font-weight:400;font-size:12px">${exc(t.symbol)}</span></div><small id="tq">&nbsp;</small></div><button class="close" data-a="closem">×</button></div>
  <div class="mb">
   <div class="seg" id="sidesw"><button data-v="BUY" class="${t.side === 'BUY' ? 'on' : ''}">Buy</button><button data-v="SELL" class="${t.side === 'SELL' ? 'on' : ''}">Sell</button></div>
   <div><label>Product</label><div class="seg" id="prodsw">${der ? '<button data-v="NRML" class="on">Carry forward (NRML)</button>' : `${us ? '' : `<button data-v="MIS" class="${t.product === 'MIS' ? 'on' : ''}">Intraday · 5x</button>`}<button data-v="CNC" class="${t.product === 'CNC' ? 'on' : ''}">Delivery</button>`}</div></div>
   <div><label>Order type</label><div class="seg" id="typesw">${['MARKET', 'LIMIT', 'SL', 'SL-M'].map(x => `<button data-v="${x}" class="${t.type === x ? 'on' : ''}">${x === 'MARKET' ? 'Market' : x === 'LIMIT' ? 'Limit' : x}</button>`).join('')}</div></div>
   <div class="g2"><div><label>${der ? `Lots <span class="mut">(1 lot = ${mc ? mc[2] : lot + (us ? ' shares' : '')})</span>` : 'Quantity'}</label><input id="tqty" type="number" inputmode="numeric" min="1" step="1" value="${der ? t.qty / lot : t.qty}"></div>
   <div id="pwrap"><label>Price (${cs}${mc ? ' per ' + mc[3] : ''})</label><input id="tprice" type="number" inputmode="decimal" step="${step}" value="${t.price}"></div></div>
   <div id="trwrap"><label>Trigger price (${cs})</label><input id="ttrig" type="number" inputmode="decimal" step="${step}" value="${t.trigger}"></div>
   <div class="est"><div><span class="mut">Order value</span><span id="e1" class="num">…</span></div><div><span class="mut">Margin / cash required</span><span id="e2" class="num">…</span></div><div><span class="mut">Est. charges</span><span id="e3" class="num">…</span></div><div><span class="mut">Available</span><span id="e4" class="num">…</span></div></div>
   <div class="err" id="terr"></div>
   <button class="go ${t.side}" id="tgo">${t.side === 'BUY' ? 'Buy' : 'Sell'} ${disp(t.symbol)}</button>
   <div class="mut" style="font-size:11.5px;margin-top:-6px" id="tnote"></div>
  </div>`;
  const ty = t.type; $('#pwrap').style.display = (ty === 'LIMIT' || ty === 'SL') ? 'block' : 'none'; $('#trwrap').style.display = (ty === 'SL' || ty === 'SL-M') ? 'block' : 'none';
  $('#tnote').textContent = mc ? `Simulated commodity future: the price is worked out from US prices and runs about 10 minutes late, so it's close to MCX's but not the same. Only a margin is blocked, but you gain or lose on the full value of the lot. Open until you exit or it expires on ${bare(t.symbol).split(' ').slice(-2).join(' ')}. Doesn't count on the leaderboard.`
    : der ? (us ? 'Real US option, priced by the market (delayed; US hours). 1 contract = 100 shares. You can buy and later sell or hold to expiry; writing (selling) US options isn\'t available. $0.65 per contract plus the currency conversion fee.'
    : 'Simulated F&O: prices are worked out from the live index and India VIX (theoretical, not exchange prices). Positions stay open until you exit or they expire, when they are settled automatically. Buying an option costs the premium; futures and selling options block margin.')
    : us ? 'US stock: delivery only, no short selling. You pay in rupees at the live dollar rate, plus a currency conversion fee; small US fees apply on sells.'
    : t.product === 'MIS' ? 'Intraday positions are squared off automatically at 3:15 PM IST. Shorting is allowed.' : 'Delivery: no shorting; you can only sell shares you hold. Includes STT and DP charges on sell.';
  const seg = (id, k, fn) => document.querySelectorAll(`#${id} button`).forEach(b => b.onclick = () => { ticket[k] = b.dataset.v; if (fn) fn(); buildTicket(); });
  seg('sidesw', 'side'); seg('prodsw', 'product', () => { if (!us) localStorage.product = ticket.product; }); seg('typesw', 'type');
  const rd = () => { ticket.qty = (Math.floor(+$('#tqty').value) || 0) * (der ? lot : 1); ticket.price = $('#tprice').value; ticket.trigger = $('#ttrig').value; estimate(); };
  ['#tqty', '#tprice', '#ttrig'].forEach(s => $(s).oninput = rd); $('#tgo').onclick = submit; updateTicketLive(); estimate();
}
function updateTicketLive() { const s = ticket && ticket.symbol, q = D && s && D.quotes[s]; if (q && $('#tq')) $('#tq').innerHTML = esc(`LTP ${money(s, q.price)} · ${sg(q.chg)} (${sg(q.chg_pct)}%) · H ${pxs(s, q.high)} L ${pxs(s, q.low)}`) + asof(q.t); }
let et;
function estimate() {
  clearTimeout(et); et = setTimeout(async () => {
    const t = ticket; if (!t) return; const q = D.quotes[t.symbol], p = (t.type === 'LIMIT' || t.type === 'SL') ? +t.price : (t.type === 'SL-M' ? +t.trigger : (q && q.price) || +t.price);
    if (!p || t.qty <= 0) return;
    try {
      const e = await api(`/api/estimate?symbol=${encodeURIComponent(t.symbol)}&side=${t.side}&qty=${t.qty}&price=${p}&product=${t.product}`);
      if (!$('#e1')) return;
      $('#e1').textContent = e.value_usd != null ? `${usd(e.value_usd)} ≈ ${inr(e.value)}` : inr(e.value); $('#e2').textContent = inr(e.required); $('#e3').textContent = inr(e.charges); $('#e4').textContent = inr(e.available);
      if (e.fx && $('#tnote') && !isDer(t.symbol)) $('#tnote').textContent = `US stock: delivery only, no short selling. You pay in rupees at the live rate of ₹${num(e.fx)} per $, plus a ${e.fx_fee_pct}% currency conversion fee; small US fees apply on sells.`;
      $('#terr').textContent = e.required > e.available ? 'Insufficient funds for this order.' : '';
    } catch (x) {}
  }, 150);
}
async function submit() {
  const t = ticket, btn = $('#tgo'); btn.disabled = true; btn.textContent = 'Placing order…';
  try {
    const r = await post('/api/order', {symbol: t.symbol, side: t.side, qty: t.qty, product: t.product, type: t.type,
      limit_price: (t.type === 'LIMIT' || t.type === 'SL') ? +t.price : null, trigger_price: (t.type === 'SL' || t.type === 'SL-M') ? +t.trigger : null});
    if (r.status === 'REJECTED') { $('#terr').textContent = r.reason; btn.disabled = false; btn.textContent = `${t.side === 'BUY' ? 'Buy' : 'Sell'} ${bare(t.symbol)}`; return; }
    const what = isDer(t.symbol) ? `${t.qty / lotOf(t.symbol)} lot${t.qty / lotOf(t.symbol) > 1 ? 's' : ''} of ${bare(t.symbol)}` : `${t.qty} ${bare(t.symbol)}`;
    toast(r.status === 'FILLED' ? `✅ ${t.side} ${what} executed` : `Order placed (${r.reason || 'open'})`, r.status === 'FILLED' ? 'good' : '');
    closeModal(); setTab(r.status === 'FILLED' ? (t.product === 'CNC' ? 'holdings' : 'positions') : 'orders'); refresh();
  } catch (e) { $('#terr').textContent = e.message; btn.disabled = false; btn.textContent = `${t.side === 'BUY' ? 'Buy' : 'Sell'} ${bare(t.symbol)}`; }
}
async function openProfile() {
  openModal(`<div class="mh NEU"><div class="t">Profile &amp; settings</div><button class="close" data-a="closem">×</button></div>${skeleton(5)}`);
  me = await api('/api/profile');
  openModal(`<div class="mh NEU"><div><div class="t">Profile &amp; settings</div><small>${esc(me.email || '')}</small></div><button class="close" data-a="closem">×</button></div><div class="mb">
    <div><label>Display name (shown on the leaderboard)</label><div style="display:flex;gap:8px"><input id="pname" value="${esc(me.display_name)}" maxlength="24"><button id="psave">Save</button></div></div>
    <label class="check"><input type="checkbox" id="plb" ${me.on_leaderboard ? 'checked' : ''}> <span>Show me on the public leaderboard</span></label>
    <div class="err" id="perr"></div>
    <div class="sect"><h4>Reset account</h4><div class="mut" style="font-size:12.5px;margin-bottom:8px">Clears all positions, orders, trades and the equity curve, and starts again with the capital below.</div>
      <div style="display:flex;gap:8px"><input id="cap" type="number" inputmode="numeric" value="${me.start_cash}" step="10000" min="10000" max="100000000"><button id="preset">Reset</button></div></div>
    <div class="sect"><h4 class="danger">Delete account</h4><div class="mut" style="font-size:12.5px;margin-bottom:8px">Permanently deletes your login and all your trading data. Type DELETE to confirm.</div>
      <div style="display:flex;gap:8px"><input id="pdel" placeholder="DELETE" autocapitalize="characters"><button id="pdelbtn" class="danger">Delete</button></div></div>
    <button data-a="logout" class="only-m">↪ Log out</button></div>`);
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
  toast(o.status === 'REJECTED' ? o.reason : `Exited ${bare(s)}`, o.status === 'REJECTED' ? 'bad' : 'good'); refresh();
}
$('#back').onclick = e => { if (e.target.id === 'back') closeModal(); };
addEventListener('keydown', e => { if (e.key === 'Escape') { if ($('#cwrap.full')) pcFull(true); closeModal(); $('#results').hidden = true; $('#menu').hidden = true; } });
$('#umbtn').onclick = e => { e.stopPropagation(); $('#menu').hidden = !$('#menu').hidden; };
document.addEventListener('click', async e => {
  if (!e.target.closest('.um')) $('#menu').hidden = true;
  if (!e.target.closest('.searchbox')) $('#results').hidden = true;
  if (!e.target.closest('.pcind') && $('#pcmenu')) $('#pcmenu').hidden = true;
  if (!started) return;
  const nav = e.target.closest('[data-nav]'); if (nav) return setMView(nav.dataset.nav);
  const tb = e.target.closest('[data-tab]'); if (tb) return setTab(tb.dataset.tab, true);
  const row = e.target.closest('.row'), a = e.target.closest('[data-a]');
  if (row && !a) { if (isMobile()) return openSheet(row.dataset.s); sel = row.dataset.s; renderWL(); return setTab('chart'); }
  if (!a) return; const act = a.dataset.a, s = a.dataset.s || (row && row.dataset.s);
  try {
    if (act === 'scan') return setScan(a.dataset.v);
    if (act === 'scanmore') { scanMore = true; $('.scangrid').querySelectorAll('.more').forEach(x => x.classList.remove('more')); a.parentElement.remove(); return; }
    if (act === 'fnou') { fno.u = a.dataset.v; if (fno.u.startsWith('US:')) fno.us = fno.u.slice(3); fno.exp = ''; fno.dirty = true; return renderTabs(); }
    if (act === 'buy') openTicket(s, 'BUY', a.dataset.p, +a.dataset.px || 0);
    else if (act === 'sell') openTicket(s, 'SELL', a.dataset.p, +a.dataset.px || 0);
    else if (act === 'idx') { sel = s; renderWL(); await setTab('chart'); $('#tabs').scrollIntoView({behavior: 'smooth', block: 'start'}); }
    else if (act === 'chart') { closeModal(); sel = s; renderWL(); await setTab('chart'); if (isMobile()) $('#tabs').scrollIntoView({behavior: 'smooth'}); }
    else if (act === 'rm') { closeModal(); await send('DELETE', '/api/watchlist/' + encodeURIComponent(s)); refresh(); }
    else if (act === 'cancel') { await send('DELETE', '/api/order/' + a.dataset.id); toast('Order canceled'); refresh(); }
    else if (act === 'exit') exitPos(s, a.dataset.p);
    else if (act === 'exitall') { for (const p of D.positions) await exitPos(p.symbol, p.product); }
    else if (act === 'tf' || act === 'ctype') { document.querySelectorAll(`[data-a=${act}]`).forEach(b => b.classList.toggle('on', b === a)); if (pchart) pchart.set(act === 'tf' ? 'tf' : 'type', a.dataset.v); }
    else if (act === 'indmenu') { $('#pcmenu').hidden = !$('#pcmenu').hidden; }
    else if (act === 'ind') { if (pchart) pchart.set('ind', a.dataset.v); const n = pchart ? pchart.on.size : 0; a.closest('.pcind').querySelector('[data-a=indmenu]').innerHTML = `ƒx Indicators${n ? ` <span class="c">${n}</span>` : ''}`; }
    else if (act === 'pcfull') { pcFull(); }
    else if (act === 'fview') { fview = a.dataset.v; paintFund(sel); }
    else if (act === 'closem') closeModal();
    else if (act === 'add') { await post('/api/watchlist/' + encodeURIComponent(a.dataset.s)); $('#q').value = ''; $('#results').hidden = true; toast('Added to watchlist', 'good'); refresh(); }
    else if (act === 'profile') { $('#menu').hidden = true; openProfile(); }
    else if (act === 'lbtab') { $('#menu').hidden = true; setMView('leaderboard'); }
    else if (act === 'logout') { closeModal(); logout(); }
    else if (act === 'theme') { $('#menu').hidden = true; toggleTheme(); }
    else if (act === 'admin') openAdmin();
  } catch (x) { toast(x.message, 'bad'); }
});
let qt;
$('#q').oninput = () => { clearTimeout(qt); qt = setTimeout(async () => {
  const v = $('#q').value.trim(), box = $('#results'); if (!v) { box.hidden = true; return; }
  const rs = await api('/api/search?q=' + encodeURIComponent(v));
  if (v !== $('#q').value.trim()) return;   // a newer search is on its way
  const btn = (ex, s) => `<button class="xb" data-a="add" data-s="${ex}:${esc(s)}">+ ${ex}</button>`;
  const tag = r => r.sme ? '<span class="sme">SME</span>' : r.etf && !r.us ? '<span class="sme">ETF</span>' : r.us && r.exchange ? `<span class="sme us">${r.etf ? 'ETF' : esc(r.exchange)}</span>` : '';
  const item = r => `<div class="r"><div><b>${esc(r.label || r.symbol)}</b>${tag(r)}<small>${esc(r.name)}</small></div><div class="xbs">${r.nse ? btn('NSE', r.symbol) : ''}${r.bse ? btn('BSE', r.symbol) : ''}${r.us ? btn('US', r.symbol) : ''}${r.mc ? `<button class="xb" data-a="add" data-s="${esc(r.symbol)}">+ Watch</button>` : ''}</div></div>`;
  const typed = /^[A-Za-z0-9&-]{1,20}$/.test(v) ? v.toUpperCase() : '';   // offer "add by ticker" only for ticker-like input
  box.innerHTML = rs.map(item).join('') + (typed && !rs.some(r => r.symbol === typed) ? item({symbol: typed, name: rs.length ? 'Add by exact ticker' : 'No match in the stock list. Add by exact ticker', nse: true, bse: true, us: true}) : '');
  box.hidden = false; }, 180); };
let rz, lastW = innerWidth;
addEventListener('resize', () => { clearTimeout(rz); rz = setTimeout(() => {
  if (innerWidth === lastW) return; lastW = innerWidth;
  drawEquity(); }, 200); });                       // the pro chart resizes itself
let pcSpot = null;
function pcFull(off) {   // full screen: lift the chart out of its card (the card's blur would trap position:fixed)
  const w = $('#cwrap'); if (!w) return; const on = off ? false : !w.classList.contains('full');
  if (on) { pcSpot = document.createComment('chart'); w.before(pcSpot); document.body.append(w); }
  else if (pcSpot) { pcSpot.replaceWith(w); pcSpot = null; }
  w.classList.toggle('full', on); document.body.classList.toggle('pcfull', on); if (pchart) pchart.draw(true);
}

/* ---------- boot ---------- */
if (sb) {
  sb.auth.onAuthStateChange((event) => {
    if (event === 'PASSWORD_RECOVERY') return showAuth('newpass');
    if (event === 'SIGNED_OUT') return started && showAuth('login');
  });
  const { data } = await sb.auth.getSession();
  if (location.hash.includes('type=recovery')) showAuth('newpass');
  else if (data.session) startApp(); else showAuth('login');
} else if (localStorage.devEmail) startApp(); else showAuth('login');

/* ---------- commodities ---------- */
let comm = [];
const COMM_NOTE = `🧪 <b>Simulated, about 10 minutes late.</b> There's no free live feed of MCX prices, so these are worked out from US futures prices, the dollar rate and import duty. They follow the same world prices as MCX but won't match it exactly. Commodity profits and losses don't count on the leaderboard.`;
function commView() {
  const open = D.markets?.MC?.open, d = e => new Date(e + 'T00:00:00').toLocaleDateString('en-IN', {day: 'numeric', month: 'short'});
  const row = (c, x) => `<div class="cmrow" data-cm="${esc(x.symbol)}"><div class="cmx"><small class="mut">Expires ${d(x.expiry)}</small><b class="num cmp"></b><small class="num cmc"></small></div>
      <div class="cmb"><button class="mini b" data-a="buy" data-s="${esc(x.symbol)}" data-p="NRML" data-px="${x.price}">Buy</button><button class="mini s" data-a="sell" data-s="${esc(x.symbol)}" data-p="NRML" data-px="${x.price}">Sell</button><button class="mini" data-a="chart" data-s="${esc(x.symbol)}">Chart</button><button class="mini" data-a="add" data-s="${esc(x.symbol)}" title="Add to watchlist">+ Watch</button></div></div>`;
  return `<p class="fnonote">${COMM_NOTE}</p>
    <div class="cmhours"><b>${open ? 'Open now' : 'Closed now'}</b> <span class="mut">Monday to Friday, 9:00 AM to 11:30 PM IST (11:55 PM from November to mid-March)${open ? '' : '. Orders wait for the market to open'}.</span></div>
    <div class="cmgrid">${comm.filter(c => c.contracts.length).map(c => { const x = c.contracts[0]; return `<section class="cmcard">
      <h4><span>${c.icon}</span>${esc(c.name)}<small class="mut">price per ${esc(c.unit)}</small></h4>${c.contracts.map(x => row(c, x)).join('')}
      <details><summary>How this works</summary><p>One lot is <b>${esc(c.size)}</b>, worth about <b>${inr(x.value, 0)}</b>. You put up about <b>${inr(x.margin, 0)}</b> (${c.margin_pct}%) as margin.</p>
      <p>If the price moves <b>1%</b>, one lot gains or loses <b>${inr(x.move1, 0)}</b>, which is ${num(100 / c.margin_pct, 0)}% of your margin. Buy if you think it will rise, sell first if you think it will fall.</p>
      <p>What moves it: ${esc(c.drives)}</p></details></section>`; }).join('')}</div>`;
}
function paintComm() {
  if (tab !== 'commodities') return;
  for (const c of comm) for (const x of c.contracts) {
    const el = document.querySelector(`[data-cm="${x.symbol}"]`), q = D.quotes[x.symbol] || x; if (!el) continue;
    el.querySelector('.cmp').textContent = inr(q.price); const cc = el.querySelector('.cmc');
    cc.innerHTML = `${sg(q.chg)} (${sg(q.chg_pct)}%)${asof(q.t)}`; cc.className = 'num cmc ' + sgn(q.chg);
  }
}

/* ---------- F&O: option chains ---------- */
const fno = {u: 'NIFTY', exp: '', us: 'AAPL', dirty: false, data: null};
// The US stocks and funds with the most actively traded options
const US_PICKS = [['SPY', 'S&P 500 ETF'], ['QQQ', 'Nasdaq 100 ETF'], ['NVDA', 'NVIDIA'], ['TSLA', 'Tesla'], ['AAPL', 'Apple'],
  ['AMZN', 'Amazon'], ['MSFT', 'Microsoft'], ['META', 'Meta'], ['GOOGL', 'Alphabet'], ['AMD', 'AMD'], ['PLTR', 'Palantir'], ['IWM', 'Russell 2000 ETF']];
function fnoControls(d) {
  const usMode = !['NIFTY', 'BANKNIFTY'].includes(fno.u);
  return `<div class="fnobar"><div class="seg">${[['NIFTY', 'NIFTY'], ['BANKNIFTY', 'BANK NIFTY'], ['US', 'US options']].map(([k, l]) =>
      `<button data-a="fnou" data-v="${k === 'US' ? 'US:' + esc(fno.us) : k}" class="${(k === 'US' ? usMode : fno.u === k) ? 'on' : ''}">${l}</button>`).join('')}</div>
    ${usMode ? `<form id="fnous" class="fnous"><input id="fnosym" value="${esc(fno.us)}" maxlength="6" autocapitalize="characters" placeholder="AAPL"><button>Load</button></form>` : ''}
    ${d ? `<select id="fnoexp" aria-label="Expiry">${d.expiries.map(e => `<option value="${e}" ${e === d.expiry ? 'selected' : ''}>${fnoDate(e)}</option>`).join('')}</select>` : ''}</div>
    ${usMode ? `<div class="picks"><span class="mut">Popular:</span>${US_PICKS.map(([t, n]) =>
      `<button data-a="fnou" data-v="US:${t}" title="${n}" class="${fno.us === t ? 'on' : ''}">${t}</button>`).join('')}</div>` : ''}`;
}
const fnoDate = e => { const d = new Date(e + 'T00:00:00'); return d.toLocaleDateString('en-IN', {day: 'numeric', month: 'short', year: '2-digit', weekday: 'short'}); };
async function fnoView() {
  const d = fno.data = await api(`/api/chain?u=${encodeURIComponent(fno.u)}&exp=${encodeURIComponent(fno.exp)}`);
  fno.exp = d.expiry;
  const us = d.currency === 'USD', p = v => v == null ? '—' : us ? usd(v) : num(v), cs = us ? '$' : '';
  const side = (c, itm, right) => c ? `<td class="cp ${itm ? 'itm' : ''}"><div class="cpx"><b class="num">${p(c.price)}</b>${c.chg ? `<small class="num ${sgn(c.chg)}">${sg(c.chg)}</small>` : ''}</div>
      <div class="cbs"><button class="mini b" data-a="buy" data-s="${esc(c.symbol)}" data-p="NRML" data-px="${c.price}">B</button><button class="mini s" data-a="sell" data-s="${esc(c.symbol)}" data-p="NRML" data-px="${c.price}">S</button></div></td>`
    : `<td class="cp ${itm ? 'itm' : ''}"><span class="mut">—</span></td>`;
  const rows = d.rows.map(r => `<tr class="${r.strike === d.atm ? 'atm' : ''}">${side(r.CE, d.spot > r.strike)}<td class="k num">${cs}${num(r.strike, us && r.strike % 1 ? 1 : 0)}${r.CE?.iv || r.PE?.iv ? `<small>IV ${r.CE?.iv ?? r.PE?.iv}%</small>` : ''}</td>${side(r.PE, d.spot < r.strike)}</tr>`).join('');
  const futs = (d.futures || []).map(f => `<div class="fut"><div><b>${esc(f.label)}</b><span class="num">${num(f.price)} <small class="${sgn(f.chg)}">${sg(f.chg)}</small></span></div>
      <div><button class="mini b" data-a="buy" data-s="${esc(f.symbol)}" data-p="NRML" data-px="${f.price}">Buy</button><button class="mini s" data-a="sell" data-s="${esc(f.symbol)}" data-p="NRML" data-px="${f.price}">Sell</button></div></div>`).join('');
  const note = d.theoretical
    ? `🧪 <b>Simulated prices.</b> There's no free live feed of NSE F&O prices, so these are worked out from the live ${esc(d.name)} and India VIX (${num(d.vix)}) with the Black-76 formula. They move, decay and react to volatility like real ones, but aren't exchange prices.`
    : `🇺🇸 <b>Real US option prices</b> from Yahoo (delayed). ${d.source === 'last' ? 'Prices are each contract\'s last trade, so quiet strikes can lag.' : 'Price is the bid/ask midpoint, or the last trade outside market hours.'} 1 contract = 100 shares; buying only.`;
  return `${fnoControls(d)}
    <div class="fnohead"><div><span class="mut">${esc(d.name)}</span> <b class="num">${us ? usd(d.spot) : num(d.spot)}</b></div><div><span class="mut">Lot</span> <b class="num">${d.lot}</b></div><div><span class="mut">ATM strike</span> <b class="num">${cs}${num(d.atm, d.atm % 1 ? 2 : 0)}</b></div></div>
    <p class="fnonote">${note}</p>
    ${futs ? `<h4 class="fsub">Futures</h4><div class="futs">${futs}</div>` : ''}
    <h4 class="fsub">Options · expiry ${fnoDate(d.expiry)}</h4>
    <div class="chainwrap" id="chainwrap"><table class="chain"><thead><tr><th>Calls (CE)</th><th>Strike</th><th>Puts (PE)</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}
function wireFno(scrollTop) {
  const ex = $('#fnoexp'); if (ex) ex.onchange = () => { fno.exp = ex.value; fno.dirty = true; renderTabs(); };
  const f = $('#fnous'); if (f) f.onsubmit = e => { e.preventDefault(); const v = $('#fnosym').value.trim().toUpperCase(); if (!v) return; fno.us = v; fno.u = 'US:' + v; fno.exp = ''; fno.dirty = true; renderTabs(); };
  const w = $('#chainwrap'); if (!w) return;
  if (scrollTop != null) w.scrollTop = scrollTop;
  else { const a = w.querySelector('tr.atm'); if (a) w.scrollTop = a.offsetTop - w.clientHeight / 2 + a.offsetHeight / 2; }
}

/* ---------- cursor spotlight on cards; stat cards tilt toward the pointer ---------- */
document.addEventListener('pointermove', e => {
  const c = e.target.closest?.('.card'); if (!c || e.pointerType === 'touch') return;
  const r = c.getBoundingClientRect(); c.style.setProperty('--mx', e.clientX - r.left + 'px'); c.style.setProperty('--my', e.clientY - r.top + 'px');
  if (c.classList.contains('stat') && !reduceMotion()) {
    c.style.setProperty('--ry', (((e.clientX - r.left) / r.width - .5) * 9).toFixed(2) + 'deg');
    c.style.setProperty('--rx', ((.5 - (e.clientY - r.top) / r.height) * 9).toFixed(2) + 'deg');
  }
}, {passive: true});
document.addEventListener('pointerout', e => { const c = e.target.closest?.('.stat'); if (c && !c.contains(e.relatedTarget)) { c.style.setProperty('--rx', '0deg'); c.style.setProperty('--ry', '0deg'); } });

/* ---------- command palette: Ctrl+K or / ---------- */
const typing = el => el && (/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) || el.isContentEditable);
const yahooOf = r => r.mc ? r.symbol : r.symbol + (r.nse ? '.NS' : r.us ? '.US' : '.BO');
function commands() {
  const go = (t, ic, l) => ({ic, l, run: () => setTab(t), g: 'Go to'});
  return [go('positions', '⚡', 'Positions'), go('holdings', '🌱', 'Holdings'), go('orders', '🧾', 'Orders'), go('trades', '📒', 'Trades'),
    go('chart', '📈', 'Chart & financials'), go('fno', '📊', 'F&O option chains'), go('commodities', '🥇', 'Commodities: gold, silver, crude oil, natural gas, copper'), go('scanner', '🔎', 'Stock scanner: trends, 52-week highs, RSI, volume'), go('analytics', '🧮', 'Analytics'), go('leaderboard', '🏆', 'Leaderboard'),
    {ic: '🌓', l: 'Switch light / dark theme', g: 'Actions', run: toggleTheme}, {ic: '⚙️', l: 'Profile & settings', g: 'Actions', run: openProfile},
    ...(me?.admin ? [{ic: '🛡', l: 'Admin console', g: 'Actions', run: openAdmin}] : []), {ic: '↪', l: 'Log out', g: 'Actions', run: () => logout()}];
}
let pal = null;
function openPalette() {
  if (!started || pal) return; closeModal(); $('#menu').hidden = true;
  const el = document.createElement('div'); el.className = 'cmdk';
  el.innerHTML = `<div class="box" role="dialog" aria-label="Search and commands"><input id="cmdq" placeholder="Search stocks, or type a command…" autocomplete="off" spellcheck="false">
    <div class="list" id="cmdl"></div><div class="foot"><span><kbd>↑</kbd><kbd>↓</kbd> move</span><span><kbd>Enter</kbd> open</span><span><kbd>B</kbd>/<kbd>S</kbd> buy/sell the selected stock</span><span><kbd>Esc</kbd> close</span></div></div>`;
  document.body.append(el); pal = {el, items: [], i: 0, stocks: [], q: ''};
  el.onclick = e => { if (e.target === el) closePalette(); const it = e.target.closest('.it'); if (it) runItem(+it.dataset.i, e.target.closest('[data-k]')?.dataset.k); };
  const inp = $('#cmdq'); inp.focus(); let t;
  inp.oninput = () => { pal.q = inp.value.trim(); paintPalette(); clearTimeout(t);
    if (pal.q.length >= 1) t = setTimeout(async () => { const q = pal.q; try { const rs = await api('/api/search?q=' + encodeURIComponent(q), {quiet: true}); if (pal && pal.q === q) { pal.stocks = rs.slice(0, 8); paintPalette(); } } catch (e) {} }, 160);
    else pal.stocks = []; };
  inp.onkeydown = e => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); pal.i = (pal.i + (e.key === 'ArrowDown' ? 1 : -1) + pal.items.length) % Math.max(1, pal.items.length); paintPalette(); }
    else if (e.key === 'Enter') { e.preventDefault(); runItem(pal.i); }
    else if (e.key === 'Escape') closePalette();
  };
  paintPalette();
}
function closePalette() { if (pal) { pal.el.remove(); pal = null; } }
function paintPalette() {
  const q = pal.q.toLowerCase(), cmds = commands().filter(c => !q || c.l.toLowerCase().includes(q));
  const stocks = pal.stocks.map(r => ({ic: r.mc ? '🪙' : r.us ? '🇺🇸' : '🇮🇳', l: r.label || r.symbol, sub: r.name, g: 'Stocks', stock: r}));
  pal.items = [...stocks, ...cmds]; pal.i = Math.min(pal.i, Math.max(0, pal.items.length - 1));
  let g = '';
  $('#cmdl').innerHTML = pal.items.map((it, i) => (it.g !== g ? `<div class="grp">${g = it.g}</div>` : '') +
    `<div class="it ${i === pal.i ? 'on' : ''}" data-i="${i}"><span class="ic">${it.ic}</span><div><b>${esc(it.l)}</b>${it.sub ? `<small>${esc(it.sub)}</small>` : ''}</div>
    ${it.stock ? `<span class="k"><button class="mini b" data-k="buy">Buy</button><button class="mini s" data-k="sell">Sell</button><button class="mini" data-k="add">+ Watch</button></span>` : ''}</div>`).join('')
    || `<div class="grp">Nothing matches “${esc(pal.q)}”</div>`;
  $('#cmdl .it.on')?.scrollIntoView({block: 'nearest'});
}
async function runItem(i, k) {
  const it = pal?.items[i]; if (!it) return; closePalette();
  try {
    if (!it.stock) return await it.run();
    const s = yahooOf(it.stock);
    if (k === 'add') { await post('/api/watchlist/' + encodeURIComponent(s)); toast('Added to watchlist', 'good'); return refresh(); }
    if (k === 'buy' || k === 'sell') { const q = D.quotes[s] || await api('/api/quote?symbol=' + encodeURIComponent(s)); return openTicket(s, k.toUpperCase(), null, q.price); }
    sel = s; renderWL(); await setTab('chart'); $('#tabs').scrollIntoView({behavior: 'smooth', block: 'start'});
  } catch (e) { toast(e.message, 'bad'); }
}
$('#kbtn').onclick = openPalette;
addEventListener('keydown', e => {
  if (!started || pal) return;
  if ((e.key === 'k' || e.key === 'K') && (e.ctrlKey || e.metaKey)) { e.preventDefault(); return openPalette(); }
  if (typing(e.target) || e.ctrlKey || e.metaKey || e.altKey || $('#back').classList.contains('on')) return;
  if (e.key === '/') { e.preventDefault(); openPalette(); }
  else if ((e.key === 'b' || e.key === 's') && sel && !isIdx(sel) && D?.quotes[sel] && !document.body.dataset.page) openTicket(sel, e.key === 'b' ? 'BUY' : 'SELL');
});

/* ---------- admin console (only for ADMIN_EMAILS; the server checks every request) ---------- */
let adminMod = null;
async function openAdmin() {
  $('#menu').hidden = true; closeModal();
  try { adminMod = adminMod || await import('/static/admin.js'); }
  catch (e) { return toast("Couldn't open the admin console: " + e.message, 'bad'); }
  document.body.dataset.page = 'admin'; $('#trade').hidden = true; $('#adminv').hidden = false; window.scrollTo(0, 0);
  adminMod.open($('#adminv'), {api, send, post, esc, num, inr, sg, sgn, toast, openModal, closeModal, lineChart, hover, tf, tfd, empty, skeleton, td,
    disp, exc, pxs, me, close: closeAdmin});
}
function closeAdmin() {
  if (document.body.dataset.page !== 'admin') return;
  document.body.dataset.page = ''; $('#adminv').hidden = true; $('#trade').hidden = false; adminMod?.stop?.(); drawEquity();
}
