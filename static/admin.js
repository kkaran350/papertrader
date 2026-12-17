/* Admin console. Loaded only when an admin opens it; the server checks admin rights on every request.
   Uses data-x attributes (not data-a) so the trading screen's click handler never acts on these buttons. */
let C, root, timer;
const S = {view: 'overview', q: '', sort: 'last_seen', page: 0, uid: null, utab: 'holdings'};
const $ = s => root.querySelector(s);

export function open(el, ctx) {
  C = ctx; root = el;
  root.innerHTML = `<div class="adm">
    <div class="admhead card"><div><div class="eyebrow">🛡 Admin console</div><h2>Mission control</h2><small class="mut">Signed in as ${C.esc(C.me?.email || '')}</small></div>
      <div class="seg" id="admtabs">${[['overview', 'Overview'], ['users', 'Users'], ['log', 'Audit log']].map(([k, l]) => `<button data-x="view" data-v="${k}">${l}</button>`).join('')}</div>
      <button data-x="back" class="admback">← Back to trading</button></div>
    <div id="admbody"></div></div>`;
  root.onclick = onClick; render();
  clearInterval(timer); timer = setInterval(() => { if (S.view === 'overview' && !document.hidden) render(true); }, 30000);
}
export function stop() { clearInterval(timer); }

const ago = t => { if (!t) return '—'; const s = Date.now() / 1000 - t;
  return s < 60 ? 'just now' : s < 3600 ? Math.floor(s / 60) + ' min ago' : s < 86400 ? Math.floor(s / 3600) + ' h ago' : s < 86400 * 30 ? Math.floor(s / 86400) + ' d ago' : C.tfd(t); };
const chips = u => [u.admin && '<span class="chip acc">Admin</span>', u.suspended && '<span class="chip dn">Suspended</span>',
  !u.on_leaderboard && '<span class="chip">Hidden</span>'].filter(Boolean).join(' ');
const initials = u => (u.display_name || u.email || '?').replace(/[^A-Za-z0-9]/g, '').slice(0, 2).toUpperCase();

async function render(quiet) {
  root.querySelectorAll('#admtabs button').forEach(b => b.classList.toggle('on', b.dataset.v === S.view));
  const body = $('#admbody'); if (!quiet) body.innerHTML = C.skeleton(8);
  try {
    if (S.view === 'overview') body.innerHTML = overview(await C.api('/api/admin/overview', {quiet}));
    else if (S.view === 'users') { body.innerHTML = usersShell(); await loadUsers(); }
    else body.innerHTML = logView(await C.api('/api/admin/log'));
  } catch (e) { body.innerHTML = C.empty('⚠️', 'Could not load this', C.esc(e.message)); }
}

/* ---------- overview ---------- */
function overview(o) {
  const u = o.users, k = (l, v, s, cl = '') => `<div class="card stat"><div class="l">${l}</div><div class="v num ${cl}">${v}</div><div class="s mut">${s || '&nbsp;'}</div></div>`;
  const pnl = u.equity - u.start, mx = Math.max(1, ...o.signups_30d), tmx = Math.max(1, ...o.top_symbols.map(t => t.n));
  return `<div class="kgrid">
      ${k('Accounts', u.total, `${u.new_7d} new this week · ${u.new_1d} today`)}${k('Active today', u.active_1d, `${u.active_7d} this week`)}
      ${k('Orders today', o.orders.today, `${o.orders.open} open · ${o.orders.rejected_today} rejected`)}${k('Trades today', o.fills.today, `${o.fills.n} all time`)}
      ${k('Money in all accounts', C.inr(u.equity, 0), `combined P&L ${C.sg(pnl, 0)}`, C.sgn(pnl))}${k('Charges collected', C.inr(o.fills.charges, 0), 'simulated, all time')}
      ${k('Suspended', u.suspended, u.suspended ? 'see Users' : 'none', u.suspended ? 'dn' : '')}${k('Server up for', dur(o.server.uptime_s), o.server.commit ? 'version ' + C.esc(o.server.commit) : 'local build')}
    </div>
    <div class="admgrid">
      <div class="card panel"><h3>Sign-ups · last 30 days</h3><div class="bars">${o.signups_30d.map((n, i) => `<i style="height:${Math.max(3, n / mx * 100)}%" title="${n} on ${dayLabel(29 - i)}"><b>${n || ''}</b></i>`).join('')}</div>
        <div class="barx mut"><span>${dayLabel(29)}</span><span>today</span></div></div>
      <div class="card panel"><h3>Most traded · 7 days</h3><div class="toplist">${o.top_symbols.length ? o.top_symbols.map(t => `<div><span><b>${C.disp(t.symbol)}</b> <span class="exch">${C.exc(t.symbol)}</span></span><i style="width:${t.n / tmx * 100}%"></i><span class="num">${t.n}</span></div>`).join('') : '<p class="mut">No trades in the last week.</p>'}</div></div>
      <div class="card panel"><h3>System</h3><div class="sys">
        <div><span class="mut">Indian market</span><b class="${o.server.markets.IN ? 'up' : 'mut'}">${o.server.markets.IN ? '● Open' : '○ Closed'}</b></div>
        <div><span class="mut">US market</span><b class="${o.server.markets.US ? 'up' : 'mut'}">${o.server.markets.US ? '● Open' : '○ Closed'}</b></div>
        <div><span class="mut">Admins</span><b>${o.server.admins}</b></div><div><span class="mut">Open orders waiting</span><b>${o.orders.open}</b></div>
        <div><span class="mut">Refreshed</span><b>${new Date().toLocaleTimeString('en-IN', {hour12: false, timeZone: 'Asia/Kolkata'}) + ' IST'}</b></div></div></div>
    </div>`;
}
const dur = s => s < 3600 ? Math.floor(s / 60) + ' min' : s < 86400 ? Math.floor(s / 3600) + ' h ' + Math.floor(s % 3600 / 60) + ' min' : Math.floor(s / 86400) + ' d ' + Math.floor(s % 86400 / 3600) + ' h';
const dayLabel = back => new Date(Date.now() - back * 864e5).toLocaleDateString('en-IN', {day: 'numeric', month: 'short'});

/* ---------- users ---------- */
const usersShell = () => `<div class="card panel"><div class="admbar">
    <input id="admq" placeholder="Search email, display name or user id" value="${C.esc(S.q)}" autocomplete="off">
    <select id="admsort" aria-label="Sort">${[['last_seen', 'Recently active'], ['created', 'Newest'], ['equity', 'Biggest portfolio'], ['return', 'Best return'], ['trades', 'Most trades'], ['email', 'Email A–Z']]
      .map(([k, l]) => `<option value="${k}" ${S.sort === k ? 'selected' : ''}>${l}</option>`).join('')}</select><span class="mut" id="admcount"></span></div>
    <div class="tbl" id="admusers">${C.skeleton(6)}</div><div class="admpage" id="admpage"></div></div>`;
async function loadUsers() {
  const r = await C.api(`/api/admin/users?q=${encodeURIComponent(S.q)}&sort=${S.sort}&page=${S.page}`, {quiet: true});
  if (S.view !== 'users' || !$('#admusers')) return;
  $('#admcount').textContent = `${r.total} account${r.total === 1 ? '' : 's'}`;
  const td = C.td;
  $('#admusers').innerHTML = r.users.length ? `<table class="admt"><thead><tr><th class="l">Trader</th><th>Portfolio</th><th>Return</th><th>Trades</th><th>Open</th><th>Joined</th><th>Last active</th></tr></thead><tbody>${r.users.map(u => `
    <tr data-x="user" data-id="${C.esc(u.user_id)}" class="${u.suspended ? 'susp' : ''}">${td('', `<span class="who"><span class="avatar">${C.esc(initials(u))}</span><span><b>${C.esc(u.display_name || '—')}</b> ${chips(u)}<small class="mut">${C.esc(u.email || u.user_id)}</small></span></span>`, 'l head')}
      ${td('Portfolio', C.inr(u.last_equity ?? u.cash, 0), 'num')}${td('Return', C.sg(u.return_pct) + '%', 'num ' + C.sgn(u.return_pct))}${td('Trades', u.n_fills, 'num')}${td('Open positions', u.n_pos, 'num')}
      ${td('Joined', u.created_at ? C.tfd(u.created_at) : '—', 'num mut')}${td('Last active', ago(u.last_seen), 'mut')}</tr>`).join('')}</tbody></table>`
    : C.empty('🔍', 'No accounts match', 'Try another search.');
  const pages = Math.ceil(r.total / 50);
  $('#admpage').innerHTML = pages > 1 ? `<button data-x="page" data-v="-1" ${S.page ? '' : 'disabled'}>← Prev</button><span class="mut">Page ${S.page + 1} of ${pages}</span><button data-x="page" data-v="1" ${S.page + 1 < pages ? '' : 'disabled'}>Next →</button>` : '';
  let t; $('#admq').oninput = e => { clearTimeout(t); t = setTimeout(() => { S.q = e.target.value.trim(); S.page = 0; loadUsers(); }, 250); };
  $('#admsort').onchange = e => { S.sort = e.target.value; S.page = 0; loadUsers(); };
}

/* ---------- one account ---------- */
async function openUser(uid) {
  S.uid = uid;
  C.openModal(`<div class="mh NEU"><div class="t">Account</div><button class="close" data-x="closem">×</button></div>${C.skeleton(8)}`);
  document.querySelector('#modal').classList.add('wide');
  let d; try { d = await C.api('/api/admin/users/' + encodeURIComponent(uid)); }
  catch (e) { return C.openModal(`<div class="mh NEU"><div class="t">Account</div><button class="close" data-x="closem">×</button></div><div class="mb">${C.empty('⚠️', 'Could not load this account', C.esc(e.message))}</div>`); }
  if (S.uid !== uid) return;
  const p = d.profile, f = d.funds, a = d.analytics, self = uid === C.me?.user_id;
  const k = (l, v, cl = '') => `<div><div class="l">${l}</div><div class="v num ${cl}">${v}</div></div>`;
  C.openModal(`<div class="mh NEU"><div class="uhead"><span class="avatar big">${C.esc(initials(p))}</span><div><div class="t">${C.esc(p.display_name)} ${chips(p)}</div>
      <small>${C.esc(p.email || '')} · joined ${p.created_at ? C.tfd(p.created_at) : '—'} · active ${ago(p.last_seen)}</small><small class="uid">${C.esc(p.user_id)}</small></div></div>
      <button class="close" data-x="closem">×</button></div>
    <div class="mb admu">
      <div class="kpis">${k('Portfolio', C.inr(f.equity))}${k('Cash', C.inr(f.available))}${k('Total P&L', `${C.inr(f.total_pnl)} <small>(${C.sg(f.total_pnl_pct)}%)</small>`, C.sgn(f.total_pnl))}
        ${k("Today's P&L", C.inr(f.day_pnl), C.sgn(f.day_pnl))}${k('Trades', a.trades)}${k('Win rate', a.closed ? a.win_rate + '%' : '—')}${k('Max drawdown', a.max_drawdown_pct + '%', 'dn')}${k('Charges', C.inr(f.charges))}</div>
      <canvas id="admeq" height="140"></canvas>
      <div class="seg" id="utabs">${[['holdings', `Holdings (${d.holdings.length})`], ['positions', `Positions (${d.positions.length})`], ['orders', `Orders (${d.orders.length})`], ['fills', `Trades (${d.fills.length})`], ['watchlist', `Watchlist (${d.watchlist.length})`]]
        .map(([key, l]) => `<button data-x="utab" data-v="${key}" class="${S.utab === key ? 'on' : ''}">${l}</button>`).join('')}</div>
      <div class="tbl utbl" id="utbl">${userTable(d, S.utab)}</div>
      <div class="admact">
        <div class="sect"><h4>💰 Add or remove virtual cash</h4><div class="mut tiny">Starting capital moves by the same amount, so their P&L doesn't change. Use a minus sign to remove.</div>
          <div class="frow"><input id="acash" type="number" step="1000" placeholder="e.g. 50000 or -20000"><input id="anote" placeholder="Reason (optional)" maxlength="200"><button data-x="cash">Apply</button></div></div>
        <div class="sect"><h4>✏️ Display name &amp; leaderboard</h4><div class="frow"><input id="aname" value="${C.esc(p.display_name)}" maxlength="24"><button data-x="rename">Save name</button></div>
          <label class="check"><input type="checkbox" id="alb" ${p.on_leaderboard ? 'checked' : ''}> <span>Show on the public leaderboard</span></label></div>
        <div class="sect"><h4>♻️ Reset account</h4><div class="mut tiny">Clears positions, orders, trades and the equity curve.</div>
          <div class="frow"><input id="acap" type="number" step="10000" min="10000" value="${Math.round(p.start_cash)}"><button data-x="reset">Reset</button></div></div>
        ${p.admin || self ? '<div class="sect mut tiny">Admin accounts can\'t be suspended or deleted here.</div>' : `
        <div class="sect"><h4>${p.suspended ? '✅ Lift suspension' : '⛔ Suspend account'}</h4><div class="mut tiny">${p.suspended ? 'They will be able to log in and trade again.' : 'Blocks the account from using the site and cancels its open orders. Their data is kept.'}</div>
          <button data-x="suspend" data-v="${p.suspended ? 0 : 1}" class="${p.suspended ? '' : 'danger'}">${p.suspended ? 'Lift suspension' : 'Suspend'}</button></div>
        <div class="sect"><h4 class="danger">🗑 Delete account</h4><div class="mut tiny">Permanently deletes their data and login. Type their email to confirm.</div>
          <div class="frow"><input id="adel" placeholder="${C.esc(p.email || 'email')}"><button data-x="delete" class="danger">Delete</button></div></div>`}
        <div class="err" id="aerr"></div></div></div>`);
  document.querySelector('#modal').classList.add('wide');
  S.d = d;
  const cv = document.querySelector('#admeq');
  C.lineChart(cv, d.equity, {timefmt: C.tf, empty: 'No portfolio history yet.'}); C.hover(cv);
  document.querySelector('#alb').onchange = e => act(() => C.send('PUT', `/api/admin/users/${enc()}/profile`, {on_leaderboard: e.target.checked}), e.target.checked ? 'Shown on the leaderboard' : 'Hidden from the leaderboard');
}
const enc = () => encodeURIComponent(S.uid);
function userTable(d, t) {
  const td = C.td, sym = s => `<b>${C.disp(s)}</b> <span class="exch">${C.exc(s)}</span>`, pt = ts => C.tf(ts);
  if (t === 'holdings' || t === 'positions') {
    const rows = d[t]; if (!rows.length) return C.empty(t === 'holdings' ? '🌱' : '⚡', `No ${t}`, '');
    return `<table><thead><tr><th class="l">Instrument</th><th>Qty</th><th>Avg</th><th>LTP</th><th>Value (₹)</th><th>P&L (₹)</th><th>Day P&L (₹)</th></tr></thead><tbody>${rows.map(r => `<tr>
      ${td('', sym(r.symbol) + (t === 'positions' ? ` <span class="st">${r.product}</span>` : ''), 'l head')}${td('Qty', r.qty, 'num')}${td('Avg', C.pxs(r.symbol, r.avg), 'num')}${td('LTP', C.pxs(r.symbol, r.ltp), 'num')}
      ${td('Value', C.num(Math.abs(r.value)), 'num')}${td('P&L', C.sg(r.pnl), 'num ' + C.sgn(r.pnl))}${td("Day's P&L", C.sg(r.day_pnl), 'num ' + C.sgn(r.day_pnl))}</tr>`).join('')}</tbody></table>`;
  }
  if (t === 'orders') {
    if (!d.orders.length) return C.empty('🧾', 'No orders', '');
    return `<table><thead><tr><th class="l">Time</th><th class="l">Order</th><th>Qty</th><th>Price</th><th>Status</th></tr></thead><tbody>${d.orders.map(o => `<tr>
      ${td('', `<span><span class="tag ${o.side}">${o.side}</span> ${sym(o.symbol)}</span><span class="st ${o.status}">${o.status}</span>`, 'l head only-m')}
      ${td('Time', pt(o.ts), 'l num mut hide-m')}${td('Order', `<span class="tag ${o.side}">${o.side}</span> ${sym(o.symbol)} <span class="mut">${C.esc(o.product)} · ${C.esc(o.type)}</span>`, 'l hide-m')}
      ${td('Qty', o.qty, 'num')}${td('Price', o.filled_price ? C.pxs(o.symbol, o.filled_price) : o.limit_price ? C.pxs(o.symbol, o.limit_price) : 'Market', 'num')}
      ${td('Status', `<span class="st ${o.status}">${o.status}</span>${o.reason && o.status !== 'FILLED' ? `<div class="reason">${C.esc(o.reason)}</div>` : ''}`, '')}</tr>`).join('')}</tbody></table>`;
  }
  if (t === 'fills') {
    if (!d.fills.length) return C.empty('📒', 'No trades', '');
    return `<table><thead><tr><th class="l">Time</th><th class="l">Trade</th><th>Qty</th><th>Price</th><th>Charges</th><th>Realized P&L</th></tr></thead><tbody>${d.fills.map(f => `<tr>
      ${td('', `<span><span class="tag ${f.side}">${f.side}</span> ${sym(f.symbol)}</span><span class="mut num">${pt(f.ts)}</span>`, 'l head only-m')}
      ${td('Time', pt(f.ts), 'l num mut hide-m')}${td('Trade', `<span class="tag ${f.side}">${f.side}</span> ${sym(f.symbol)}`, 'l hide-m')}${td('Qty', f.qty, 'num')}
      ${td('Price', C.pxs(f.symbol, f.price), 'num')}${td('Charges', C.num(f.charges), 'num')}${td('Realized P&L', f.is_close ? C.sg(f.realized) : '— (opening)', 'num ' + (f.is_close ? C.sgn(f.realized) : 'mut'))}</tr>`).join('')}</tbody></table>`;
  }
  return d.watchlist.length ? `<div class="wlchips">${d.watchlist.map(s => `<span class="chip">${C.disp(s)} <span class="mut">${C.exc(s)}</span></span>`).join('')}</div>` : C.empty('👀', 'Empty watchlist', '');
}
async function act(fn, ok) {
  const err = document.querySelector('#aerr');
  try { await fn(); C.toast(ok, 'good'); if (err) err.textContent = ''; await openUser(S.uid); if (S.view === 'users') loadUsers(); }
  catch (e) { if (err) err.textContent = e.message; else C.toast(e.message, 'bad'); }
}

/* ---------- audit log ---------- */
const ACTIONS = {cash: '💰 Cash adjusted', reset: '♻️ Reset', profile: '✏️ Profile changed', suspend: '⛔ Suspended', unsuspend: '✅ Suspension lifted', delete: '🗑 Deleted'};
function logView(rows) {
  if (!rows.length) return `<div class="card panel">${C.empty('📜', 'No admin actions yet', 'Everything an admin changes is recorded here.')}</div>`;
  const det = r => { const x = r.detail || {};
    if (r.action === 'cash') return `${C.sg(x.amount, 0)} ₹${x.note ? ' · ' + C.esc(x.note) : ''}`;
    if (r.action === 'reset') return 'to ' + C.inr(x.capital, 0);
    if (r.action === 'profile') return [x.display_name && 'name → ' + C.esc(x.display_name), x.on_leaderboard != null && (x.on_leaderboard ? 'shown on' : 'hidden from') + ' leaderboard'].filter(Boolean).join(' · ');
    return C.esc(x.email || ''); };
  return `<div class="card panel"><div class="tbl"><table><thead><tr><th class="l">When</th><th class="l">Admin</th><th class="l">Action</th><th class="l">Account</th><th class="l">Details</th></tr></thead><tbody>${rows.map(r => `<tr>
    ${C.td('', `<span><b>${ACTIONS[r.action] || C.esc(r.action)}</b></span><span class="mut num">${C.tf(r.ts)}</span>`, 'l head only-m')}
    ${C.td('When', C.tf(r.ts), 'l num mut hide-m')}${C.td('Admin', C.esc(r.admin), 'l')}${C.td('Action', ACTIONS[r.action] || C.esc(r.action), 'l hide-m')}
    ${C.td('Account', r.target && r.action !== 'delete' ? `<button class="link" data-x="user" data-id="${C.esc(r.target)}">${C.esc(r.target.slice(0, 12))}…</button>` : C.esc((r.target || '').slice(0, 12)), 'l num')}${C.td('Details', det(r), 'l')}</tr>`).join('')}</tbody></table></div></div>`;
}

/* ---------- clicks (the console and the account window) ---------- */
async function onClick(e) {
  const b = e.target.closest('[data-x]'); if (!b) return;
  const x = b.dataset.x;
  if (x === 'back') return C.close();
  if (x === 'view') { S.view = b.dataset.v; return render(); }
  if (x === 'page') { S.page += +b.dataset.v; return loadUsers(); }
  if (x === 'user') return openUser(b.dataset.id);
}
document.addEventListener('click', e => {
  const b = e.target.closest('#modal [data-x]'); if (!b || !S.uid) return;
  const x = b.dataset.x, v = id => document.querySelector(id).value;
  if (x === 'closem') { S.uid = null; return C.closeModal(); }
  if (x === 'utab') { S.utab = b.dataset.v; document.querySelectorAll('#utabs button').forEach(y => y.classList.toggle('on', y === b)); document.querySelector('#utbl').innerHTML = userTable(S.d, S.utab); return; }
  if (x === 'cash') { const amt = +v('#acash'); if (!amt) return document.querySelector('#aerr').textContent = 'Enter an amount';
    if (!confirm(`${amt > 0 ? 'Add' : 'Remove'} ${C.inr(Math.abs(amt))} ${amt > 0 ? 'to' : 'from'} this account?`)) return;
    return act(() => C.post(`/api/admin/users/${enc()}/cash`, {amount: amt, note: v('#anote')}), 'Cash updated'); }
  if (x === 'rename') return act(() => C.send('PUT', `/api/admin/users/${enc()}/profile`, {display_name: v('#aname')}), 'Name saved');
  if (x === 'reset') { if (!confirm('Reset this account? Their positions, orders and trades will be cleared.')) return;
    return act(() => C.post(`/api/admin/users/${enc()}/reset`, {capital: +v('#acap') || 1000000}), 'Account reset'); }
  if (x === 'suspend') { const on = b.dataset.v === '1'; if (on && !confirm('Suspend this account? Their open orders will be canceled.')) return;
    return act(() => C.post(`/api/admin/users/${enc()}/suspend`, {on}), on ? 'Account suspended' : 'Suspension lifted'); }
  if (x === 'delete') {
    const want = (S.d?.profile.email || '').toLowerCase();
    if (!want || v('#adel').trim().toLowerCase() !== want) return document.querySelector('#aerr').textContent = 'Type the account\'s email exactly to confirm';
    (async () => { try { const r = await C.send('DELETE', `/api/admin/users/${enc()}`); C.toast(r.login_deleted ? 'Account and login deleted' : 'Account data deleted', 'good'); S.uid = null; C.closeModal(); if (S.view === 'users') loadUsers(); }
      catch (e) { document.querySelector('#aerr').textContent = e.message; } })();
  }
});
