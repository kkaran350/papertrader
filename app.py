import os, re, time, json, asyncio, threading
from collections import defaultdict, deque
from datetime import datetime
from fastapi import FastAPI, HTTPException, Depends, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware
from pydantic import BaseModel, Field, field_validator
import httpx
import auth
from data import get_provider, to_yahoo
from db import DB
from engine import Engine, Rejected, IST, market_open, today_ist, qfmt
from live import PriceHub
from symbols import search as sym_search, name_of
import fundamentals as fund
from data import INDICES, TIMEFRAMES
import commodities, derivs
from admin import Admin, is_admin
import scanner as scan

HERE = os.path.dirname(os.path.abspath(__file__))
SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY", "")
SERVICE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
SYMBOL_RE = re.compile(r"^(NSE:|BSE:|US:)?[A-Z0-9&\-]{1,20}(\.NS|\.BO|\.US)?$", re.I)
NAME_RE = re.compile(r"^[A-Za-z0-9 _.\-]{3,24}$")

db = DB()
eng = Engine(get_provider(), db, enforce_hours=os.getenv("ANYTIME") != "1")
adm = Admin(eng)
scanner = scan.Scanner()
_warm = threading.Timer(20, lambda: scanner._ensure(scan.UNIVERSE, wait=False)); _warm.daemon = True; _warm.start()   # warm up in the background
app = FastAPI(title="NSE/BSE Paper Trader", docs_url=None, redoc_url=None)
if auth.MODE == "dev": print("WARNING: AUTH_MODE=dev - anyone can log in as anyone. Local use only.")

# ---------- live prices: one loop fetches what open pages show, about every 2 s (live.py) ----------
hub = PriceHub(eng.p, eng.is_open, qfmt, INDICES)
if os.getenv("LIVE", "1") != "0": hub.start()

# ---------- one background worker for all users ----------
def worker():
    last = defaultdict(float); daily_done = None
    while True:
        try:
            now = time.time()
            eng.match_open_orders()                     # every second, on prices the live loop keeps fresh
            hub.orders = {o["symbol"] for o in eng._oo[1]}
            if now - last["sq"] >= 5: eng.squareoff(); last["sq"] = now
            if now - last["expiry"] >= 60: eng.settle_expired(); last["expiry"] = now
            if now - last["value"] >= 60:
                kind = "I" if eng.any_open() and now - last["snap"] >= 300 else None
                if not market_open() and datetime.now(IST).hour >= 16 and daily_done != today_ist():
                    kind, daily_done = "D", today_ist()          # end-of-day snapshot
                eng.value_all(kind); last["value"] = now
                if kind == "I": last["snap"] = now
            if now - last["prune"] >= 3600: eng.prune(); last["prune"] = now
        except Exception as e: print("worker error:", e)
        time.sleep(1)
threading.Thread(target=worker, daemon=True).start()

# ---------- security: headers + rate limits ----------
CSP = ("default-src 'self'; script-src 'self' https://cdn.jsdelivr.net; style-src 'self' 'unsafe-inline'; "
       f"img-src 'self' data:; connect-src 'self' https://cdn.jsdelivr.net {SUPABASE_URL}; frame-ancestors 'none'; base-uri 'self'")
app.add_middleware(GZipMiddleware, minimum_size=800)     # a dashboard refresh shrinks ~8x
@app.middleware("http")
async def headers(request: Request, call_next):
    r = await call_next(request)
    r.headers.update({"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
                      "Referrer-Policy": "strict-origin-when-cross-origin"})
    if request.url.path.startswith("/api/"): r.headers["Cache-Control"] = "no-store"
    return r

_hits, _hl = defaultdict(deque), threading.Lock()
def limit(key, n, per=60):
    now = time.time()
    with _hl:
        d = _hits[key]
        while d and d[0] < now - per: d.popleft()
        if len(d) >= n: raise HTTPException(429, "Too many requests, slow down a little")
        d.append(now)

def user(request: Request):
    h = request.headers.get("authorization", "")
    try: u = auth.verify(h[7:] if h.lower().startswith("bearer ") else "")
    except auth.AuthError as e: raise HTTPException(401, str(e))
    limit(("all", u["id"]), 300)
    eng.ensure_profile(u["id"], u.get("email"))
    u["admin"] = is_admin(u)
    if not u["admin"] and adm.is_suspended(u["id"]):
        raise HTTPException(403, "This account has been suspended. Contact the site owner if you think this is a mistake.")
    return u

def admin_user(u=Depends(user)):
    if not u["admin"]: raise HTTPException(403, "Admins only")
    limit(("admin", u["id"]), 120)
    return u

def check_symbol(s):
    if (s or "").upper() in INDICES: return s.upper()           # NIFTY 50, SENSEX...: chart and quote only
    if derivs.parse(s or ""): return s.upper()                   # futures and options contracts
    if not SYMBOL_RE.match(s or ""): raise HTTPException(400, "Invalid symbol")
    return s.upper()

# ---------- models ----------
class Order(BaseModel):
    symbol: str; side: str; qty: int = Field(gt=0, le=1_000_000); product: str = "CNC"; type: str = "MARKET"
    limit_price: float | None = Field(None, gt=0, le=10_000_000); trigger_price: float | None = Field(None, gt=0, le=10_000_000)
class Reset(BaseModel):
    capital: float = Field(1_000_000, ge=10_000, le=100_000_000)
class Profile(BaseModel):
    display_name: str | None = None; on_leaderboard: bool | None = None
    @field_validator("display_name")
    @classmethod
    def ok_name(cls, v):
        if v is not None and not NAME_RE.match(v.strip()): raise ValueError("3-24 characters: letters, numbers, space, _ . -")
        return v.strip() if v else v

# ---------- public routes ----------
_dbping = {"t": 0, "ms": None}
@app.get("/api/health")
def health():
    """Also reports how long one trip to the database takes (checked at most once a minute).
    Above ~50 ms means the web server and the database are in different regions."""
    if time.time() - _dbping["t"] > 60:
        t0 = time.perf_counter()
        try: db.val("SELECT 1 AS x"); _dbping["ms"] = round((time.perf_counter() - t0) * 1000, 1)
        except Exception: _dbping["ms"] = None
        _dbping["t"] = time.time()
    return {"ok": True, "market_open": market_open(), "us_market_open": market_open(m="US"), "db_ms": _dbping["ms"]}
@app.get("/api/config")
def config(): return {"auth_mode": auth.MODE, "supabase_url": SUPABASE_URL, "supabase_anon_key": SUPABASE_ANON_KEY,
                      "google_login": os.getenv("GOOGLE_LOGIN") == "1"}   # show "Continue with Google" (needs Supabase set up)
app.mount("/static", StaticFiles(directory=os.path.join(HERE, "static")), name="static")
for page in ("terms", "privacy"):
    app.add_api_route(f"/{page}", (lambda p=page: FileResponse(os.path.join(HERE, "static", f"{p}.html"))), methods=["GET"])
@app.get("/")
def index(): return FileResponse(os.path.join(HERE, "static", "index.html"))
@app.get("/sw.js")        # must be served from the site root to look after the whole site
def service_worker(): return FileResponse(os.path.join(HERE, "static", "sw.js"), media_type="text/javascript", headers={"Cache-Control": "no-cache"})
@app.get("/manifest.webmanifest")
def manifest(): return FileResponse(os.path.join(HERE, "static", "manifest.webmanifest"), media_type="application/manifest+json")

# ---------- user routes ----------
@app.get("/api/dashboard")
def dashboard(extra: str = "", h: str = "", u=Depends(user)):
    return eng.dashboard(u["id"], [check_symbol(s) for s in extra.split(",") if s][:5], hist=h[:80] or None)
_streams, _sl = defaultdict(int), threading.Lock()
STREAM_MAX_AGE = 20 * 60          # the page reconnects with a fresh login token after this

@app.get("/api/stream")
async def stream(s: str = "", u=Depends(user)):
    """Server-sent events: the prices of these symbols (plus the indices) each time they change."""
    limit(("stream", u["id"]), 30)
    syms = {to_yahoo(check_symbol(x)) for x in s.split(",")[:80] if x} | set(INDICES)
    uid = u["id"]
    with _sl:
        if _streams[uid] >= 4: raise HTTPException(429, "Too many tabs streaming prices, close one")

    async def events():
        sid = hub.subscribe(syms)
        with _sl: _streams[uid] += 1
        try:
            hub.publish(await run_in_threadpool(eng.p.quotes, syms))     # what we have now, then changes
            ver, sent, t0, first = 0, 0.0, time.time(), True
            yield "retry: 3000\n\n"
            while time.time() - t0 < STREAM_MAX_AGE:
                qs, nv = hub.since(syms, ver)
                now = time.time()
                if qs or first:
                    yield "data: " + json.dumps({"q": qs, "now": now, "every": hub.interval}, separators=(",", ":")) + "\n\n"; sent, first = now, False
                elif now - sent >= 15:
                    yield ": ping\n\n"; sent = now                     # keeps proxies from closing a quiet stream
                ver = nv
                await asyncio.sleep(0.5)
        finally:
            hub.unsubscribe(sid)
            with _sl:
                _streams[uid] -= 1
                if _streams[uid] <= 0: _streams.pop(uid, None)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

@app.get("/api/quote")
def quote(symbol: str, u=Depends(user)):
    limit(("q", u["id"]), 60)
    try: return eng.p.quote(check_symbol(symbol))
    except HTTPException: raise
    except Exception: raise HTTPException(404, f"No price for {symbol}")
@app.get("/api/scanner")
def get_scanner(u=Depends(user)):
    """Large Indian stocks plus the user's watchlist, grouped by what is true about them today (educational)."""
    limit(("scan", u["id"]), 20)
    wl = [r["symbol"] for r in eng.db.q("SELECT symbol FROM watchlist WHERE user_id=?", (u["id"],)) if not commodities.is_mc(r["symbol"])]
    try: return scanner.get(wl)
    except Exception as e: raise HTTPException(503, str(e))
@app.get("/api/candles")
def candles(symbol: str, tf: str = "1D", u=Depends(user)):
    """OHLC bars for the pro chart, plus this user's own trades in the symbol (shown as arrows)."""
    limit(("q", u["id"]), 60)
    if tf not in TIMEFRAMES: raise HTTPException(400, "Bad timeframe")
    s = to_yahoo(check_symbol(symbol))
    try: bars = eng.p.history(s, "tf:" + tf)
    except HTTPException: raise
    except Exception: bars = []
    fills = eng.db.q("SELECT side, ts, qty, price FROM fills WHERE user_id=? AND symbol=? ORDER BY ts DESC LIMIT 300", (u["id"], s))
    return {"symbol": s, "tf": tf, "bars": bars, "fills": fills[::-1], "drawings": eng.drawings(u["id"], s),
            "tz": "America/New_York" if s.endswith((".US", ".OP")) else "Asia/Kolkata"}
class Point(BaseModel):
    t: float = Field(ge=0, le=4e9); p: float = Field(ge=-1e9, le=1e12)
class Drawing(BaseModel):
    id: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    type: str = Field(pattern=r"^(trend|ray|hline|rect|fib|text)$")
    pts: list[Point] = Field(min_length=1, max_length=2)
    color: str = Field(default="#38bdf8", pattern=r"^#[0-9a-fA-F]{6}$")
    text: str = Field(default="", max_length=80)
    @field_validator("pts")
    @classmethod
    def enough_points(cls, v, info):
        need = 1 if info.data.get("type") in ("hline", "text") else 2
        if len(v) != need: raise ValueError(f"{info.data.get('type')} needs {need} point(s)")
        return v
class Drawings(BaseModel):
    symbol: str; items: list[Drawing] = Field(max_length=150)
@app.put("/api/drawings")
def put_drawings(d: Drawings, u=Depends(user)):
    limit(("draw", u["id"]), 60)
    s = to_yahoo(check_symbol(d.symbol))
    try: eng.save_drawings(u["id"], s, [x.model_dump() for x in d.items])
    except Rejected as e: raise HTTPException(400, str(e))
    return {"ok": True, "count": len(d.items)}
@app.get("/api/history")
def history(symbol: str, range: str = "1D", u=Depends(user)):
    limit(("q", u["id"]), 60)
    if range not in ("1D", "5D", "1M", "6M", "1Y"): raise HTTPException(400, "Bad range")
    try: return eng.p.history(check_symbol(symbol), range)
    except HTTPException: raise
    except Exception: raise HTTPException(404, "No chart data")
@app.get("/api/fundamentals")
def fundamentals(symbol: str, u=Depends(user)):
    limit(("q", u["id"]), 60)
    s = check_symbol(symbol)
    if s in INDICES or derivs.is_deriv(s): raise HTTPException(400, "Indices and contracts have no company financials")
    try: price = eng.p.quote(s)["price"]
    except Exception: price = None
    try: out = fund.get(s, price)
    except fund.NoData: raise HTTPException(404, "Neither Yahoo nor Screener has financials for this company right now.")
    except Exception: raise HTTPException(503, "Couldn't load financials right now. Try again in a minute.")
    out["name"] = name_of(to_yahoo(s))
    return out
@app.get("/api/chain")
def option_chain(u: str, exp: str = "", user=Depends(user)):
    """Option chain. Indian indices (NIFTY, BANKNIFTY) are simulated; US stocks (US:AAPL) come from Yahoo."""
    limit(("q", user["id"]), 60)
    und = u.strip().upper()
    if und in derivs.UNDERLYINGS:
        ex = derivs.expiries(und); opts = ex["options"]
        e = next((d for d in opts if d.isoformat() == exp), opts[0])
        q = eng.p.quotes({derivs.UNDERLYINGS[und]["index"], derivs.VIX})
        c = derivs.chain(und, e, q)
        if not c: raise HTTPException(503, "Couldn't get the index price right now")
        futs = []
        for d in ex["futures"]:
            fs = derivs.fo_symbol(und, d); fq = eng.p.quote(fs)
            futs.append({"symbol": fs, "label": derivs.label(fs), "price": fq["price"], "chg": round(fq["price"] - fq["prev_close"], 2)})
        vix = q.get(derivs.VIX)
        return {**c, "expiries": [d.isoformat() for d in opts], "futures": futs, "vix": vix["price"] if vix else None}
    m = re.fullmatch(r"(?:US:)?([A-Z]{1,6})(?:\.US)?", und)
    if not m: raise HTTPException(400, "Choose NIFTY, BANKNIFTY or a US stock like US:AAPL")
    sym = m.group(1)
    try:
        spot = eng.p.quote(sym + ".US")["price"]
        exps, c = derivs.us_option_chain(sym, exp, spot, eng.p.quotes)
        if not c: raise HTTPException(404, f"No listed options for {sym}")
    except HTTPException: raise
    except Exception: raise HTTPException(503, "Couldn't load the option chain right now. Try again in a minute.")
    return {**c, "expiries": exps[:16], "futures": []}
@app.get("/api/commodities")
def commodity_board(u=Depends(user)):
    """Commodity futures in rupees: simulated from US prices and about 10 minutes late (see commodities.py)."""
    limit(("q", u["id"]), 60)
    b = commodities.board(eng.p.quotes([s for k in commodities.COMMODITIES for s in commodities.contracts(k)]))
    if not any(c["contracts"] for c in b): raise HTTPException(503, "Couldn't get commodity prices right now. Try again in a minute.")
    return {"commodities": b}
@app.get("/api/search")
def search(q: str, u=Depends(user)): return commodities.search(q[:30]) + sym_search(q[:30], online=os.getenv("MOCK") != "1")
@app.get("/api/estimate")
def estimate(symbol: str, side: str, qty: int, price: float, product: str, u=Depends(user)):
    if side.upper() not in ("BUY", "SELL") or product.upper() not in ("CNC", "MIS", "NRML") or not (0 < qty <= 1_000_000) or not (0 < price <= 1e7):
        raise HTTPException(400, "Bad estimate request")
    return eng.estimate(u["id"], check_symbol(symbol), side, qty, price, product)
@app.post("/api/order")
def order(o: Order, u=Depends(user)):
    limit(("order", u["id"]), 30)
    return eng.place(u["id"], check_symbol(o.symbol), o.side, o.qty, o.product, o.type, o.limit_price, o.trigger_price)
@app.delete("/api/order/{oid}")
def cancel(oid: int, u=Depends(user)): eng.cancel(u["id"], oid); return {"ok": True}
@app.post("/api/watchlist/{symbol}")
def wl_add(symbol: str, u=Depends(user)):
    limit(("q", u["id"]), 60)
    try: ok = eng.wl_add(u["id"], check_symbol(symbol))
    except Rejected as e: raise HTTPException(400, str(e))
    if not ok: raise HTTPException(404, f"No price available for {symbol.upper()}. It may not be listed on that exchange, "
                                        "or our free price feed (Yahoo) doesn't cover it yet.")
    return {"ok": True}
@app.delete("/api/watchlist/{symbol}")
def wl_del(symbol: str, u=Depends(user)): eng.wl_remove(u["id"], check_symbol(symbol)); return {"ok": True}
@app.get("/api/equity")
def equity(u=Depends(user)): return eng.equity_curve(u["id"])
@app.get("/api/analytics")
def analytics(u=Depends(user)): return eng.analytics(u["id"])
@app.get("/api/leaderboard")
def leaderboard(u=Depends(user)): return eng.leaderboard(u["id"])
@app.get("/api/profile")
def get_profile(u=Depends(user)): return {**eng.profile(u["id"]), "email": u.get("email"), "admin": u["admin"]}
@app.put("/api/profile")
def put_profile(p: Profile, u=Depends(user)):
    try: eng.update_profile(u["id"], p.display_name, p.on_leaderboard)
    except Rejected as e: raise HTTPException(400, str(e))
    return {"ok": True}
@app.post("/api/reset")
def reset(r: Reset, u=Depends(user)):
    limit(("reset", u["id"]), 5, 3600); eng.reset(u["id"], r.capital); return {"ok": True}
@app.delete("/api/account")
def delete_account(u=Depends(user)):
    """Deletes all trading data, then the login itself (needs SUPABASE_SERVICE_ROLE_KEY on the server)."""
    eng.delete_user(u["id"])
    login_deleted = False
    if auth.MODE != "dev" and SERVICE_KEY and SUPABASE_URL:
        r = httpx.delete(f"{SUPABASE_URL}/auth/v1/admin/users/{u['id']}",
                         headers={"apikey": SERVICE_KEY, "Authorization": f"Bearer {SERVICE_KEY}"}, timeout=10)
        login_deleted = r.status_code in (200, 204)
    return {"ok": True, "login_deleted": login_deleted}

# ---------- admin (ADMIN_EMAILS) ----------
class AdminCash(BaseModel):
    amount: float = Field(ge=-100_000_000, le=100_000_000); note: str = Field("", max_length=200)
class AdminFlag(BaseModel):
    on: bool
def _adm(fn, *a):
    try: return fn(*a)
    except Rejected as e: raise HTTPException(400, str(e))
@app.get("/api/admin/overview")
def adm_overview(u=Depends(admin_user)): return adm.overview()
@app.get("/api/admin/users")
def adm_users(q: str = "", sort: str = "last_seen", page: int = 0, u=Depends(admin_user)):
    return adm.users(q.strip()[:80], sort, 50, max(0, min(page, 10_000)) * 50)
@app.get("/api/admin/users/{uid}")
def adm_user(uid: str, u=Depends(admin_user)): return _adm(adm.user, uid)
@app.post("/api/admin/users/{uid}/suspend")
def adm_suspend(uid: str, f: AdminFlag, u=Depends(admin_user)):
    if uid == u["id"]: raise HTTPException(400, "You can't suspend yourself")
    _adm(adm.set_suspended, u["email"], uid, f.on); return {"ok": True}
@app.post("/api/admin/users/{uid}/cash")
def adm_cash(uid: str, c: AdminCash, u=Depends(admin_user)):
    if not c.amount: raise HTTPException(400, "Enter an amount")
    _adm(adm.adjust_cash, u["email"], uid, c.amount, c.note.strip()); return {"ok": True}
@app.post("/api/admin/users/{uid}/reset")
def adm_reset(uid: str, r: Reset, u=Depends(admin_user)): _adm(adm.reset, u["email"], uid, r.capital); return {"ok": True}
@app.put("/api/admin/users/{uid}/profile")
def adm_profile(uid: str, p: Profile, u=Depends(admin_user)):
    _adm(adm.update_profile, u["email"], uid, p.display_name, p.on_leaderboard); return {"ok": True}
@app.delete("/api/admin/users/{uid}")
def adm_delete(uid: str, u=Depends(admin_user)):
    if uid == u["id"]: raise HTTPException(400, "Delete your own account from Profile instead")
    _adm(adm.delete, u["email"], uid)
    login_deleted = False
    if auth.MODE != "dev" and SERVICE_KEY and SUPABASE_URL:
        r = httpx.delete(f"{SUPABASE_URL}/auth/v1/admin/users/{uid}",
                         headers={"apikey": SERVICE_KEY, "Authorization": f"Bearer {SERVICE_KEY}"}, timeout=10)
        login_deleted = r.status_code in (200, 204)
    return {"ok": True, "login_deleted": login_deleted}
@app.get("/api/admin/log")
def adm_log(u=Depends(admin_user)): return adm.logs()

@app.exception_handler(Exception)
async def on_error(request: Request, exc: Exception):
    print("unhandled error:", repr(exc))
    return JSONResponse({"detail": "Something went wrong on the server"}, status_code=500)
