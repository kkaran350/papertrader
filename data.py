"""Market data providers. Swap by changing get_provider()."""
import math
import os, time, random, threading
from concurrent.futures import ThreadPoolExecutor

FX = "USDINR=X"            # rupees per US dollar
INDICES = {"^NSEI": "NIFTY 50", "^BSESN": "SENSEX", "^NSEBANK": "BANK NIFTY",
           "^GSPC": "S&P 500", "^IXIC": "NASDAQ", "^DJI": "DOW", FX: "USD/INR"}
US_INDICES = ("^GSPC", "^IXIC", "^DJI")
RANGES = {"1D": ("1d", "5m"), "5D": ("5d", "15m"), "1M": ("1mo", "1d"), "6M": ("6mo", "1d"), "1Y": ("1y", "1d")}
# Candle timeframes for the pro chart: bar size -> how far back (Yahoo keeps 1m bars 7 days, 5m/15m 60 days, 1h 2 years)
TIMEFRAMES = {"1m": ("5d", "1m"), "5m": ("1mo", "5m"), "15m": ("60d", "15m"), "1h": ("1y", "1h"), "1D": ("5y", "1d"), "1W": ("10y", "1wk")}
TF_SECONDS = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "1D": 86400, "1W": 604800}
RANGES.update({"tf:" + k: v for k, v in TIMEFRAMES.items()})

def to_yahoo(sym: str) -> str:
    """Our name for a stock: 'NSE:RELIANCE' -> 'RELIANCE.NS', 'BSE:TCS' -> 'TCS.BO', 'US:AAPL' -> 'AAPL.US'.
    A bare symbol means NSE. Indices (^NSEI) and exchange rates (USDINR=X) pass through unchanged.
    Yahoo itself has no suffix for US stocks; yahoo_symbol() drops ours."""
    s = sym.strip().upper()
    if s.startswith("^") or s.endswith(("=X", "=F", ".NS", ".BO", ".US", ".FO", ".OP", ".MC")):
        return s
    if ":" in s:
        ex, t = s.split(":", 1)
        return f"{t}.{ {'BSE': 'BO', 'US': 'US'}.get(ex, 'NS') }"
    return f"{s}.NS"

def yahoo_symbol(s: str) -> str: return s[:-3] if s.endswith((".US", ".OP")) else s
def is_us(s: str) -> bool: return s.endswith((".US", ".OP"))       # US stocks and US options are priced in dollars

class Provider:
    def quotes(self, syms) -> dict:
        out = {}
        def one(s):
            try: return to_yahoo(s), self.quote(s)
            except Exception: return to_yahoo(s), None
        with ThreadPoolExecutor(8) as ex:
            for s, q in ex.map(one, list(syms)):
                if q: out[s] = q
        return out
    def refresh(self, syms): return self.quotes(syms)     # prices fetched now, whatever their age

class YahooProvider(Provider):
    """Free, unofficial, typically delayed. Fine for learning.

    Prices for many stocks come from one Yahoo "spark" request (up to 20 symbols each) instead of
    several requests per stock. quotes() never makes a page wait for prices it already has: a price
    older than ttl is returned at once and refreshed in the background (stale-while-revalidate).
    """
    SPARK = "https://query1.finance.yahoo.com/v7/finance/spark?symbols={}&range=5d&interval=1d"
    MAX_STALE = 600                         # after this, wait for a fresh price instead of showing an old one

    def __init__(self, ttl=5):
        self.ttl, self.cache, self.hcache, self.lock = ttl, {}, {}, threading.Lock()
        self.refreshing, self.bg = set(), ThreadPoolExecutor(1, thread_name_prefix="prices")

    def _spark(self, ys):
        """Fetch prices for up to 20 Yahoo symbols in one request."""
        import json, urllib.parse, yfinance as yf
        url = self.SPARK.format(",".join(urllib.parse.quote(y, safe="") for y in ys)) + f"&_={int(time.time() * 1000)}"  # skip Yahoo's edge cache
        # _data.get, not cache_get: cache_get keeps the first reply for a URL forever, which froze prices
        res = (json.loads(yf.Ticker(ys[0])._data.get(url=url).text).get("spark") or {}).get("result") or []
        out, now = {}, time.time()
        for r in res:
            try:
                x = r["response"][0]; m = x["meta"]; price = float(m["regularMarketPrice"])
                closes = [c for c in ((x.get("indicators") or {}).get("quote") or [{}])[0].get("close") or [] if c]
                pct = m.get("regularMarketChangePercent")   # Yahoo's own day change: matches yesterday's close
                prev = price / (1 + pct / 100) if pct is not None and pct > -100 else (closes[-2] if len(closes) > 1 else price)
                g = lambda k: float(m[k]) if m.get(k) else None
                out[r["symbol"].upper()] = {"symbol": r["symbol"].upper(), "price": price, "prev_close": prev, "open": None,
                                            "high": g("regularMarketDayHigh") or price, "low": g("regularMarketDayLow") or price,
                                            "w52_high": g("fiftyTwoWeekHigh"), "w52_low": g("fiftyTwoWeekLow"), "ts": now,
                                            "mt": int(m["regularMarketTime"]) if m.get("regularMarketTime") else None}  # exchange's last-trade time
            except (KeyError, IndexError, TypeError, ValueError):
                continue
        return out

    def _fast(self, y):
        """Old per-stock way, used only if the batch request fails."""
        import yfinance as yf
        fi = yf.Ticker(y).fast_info
        g = lambda k, d=None: (float(fi[k]) if fi[k] is not None else d)
        price = g("last_price")
        if not price or price != price: raise ValueError("no price")
        return {"symbol": y, "price": price, "prev_close": g("previous_close", price), "open": g("open", price),
                "high": g("day_high", price), "low": g("day_low", price), "ts": time.time()}

    def _fetch(self, ys, fallback=True):
        """Fresh prices for these symbols (ours, e.g. AAPL.US), stored in the cache. Missing ones are left out.
        Yahoo's BSE prices are about 15 minutes late, so a BSE listing whose company is also on NSE is
        given the live NSE price (see _bse_live)."""
        ys = list(ys)
        twins = {s: nse_twin(s) for s in ys if s.endswith(".BO")}
        twins = {b: n for b, n in twins.items() if n}
        got = self._fetch_raw(ys + [n for n in twins.values() if n not in ys], fallback)
        for s in ys:
            if s.endswith(".BO") and s in got: got[s] = _bse_live(got[s], got.get(twins.get(s)))
        with self.lock: self.cache.update(got)
        return got

    def _fetch_raw(self, ys, fallback=True):
        got, failed = {}, 0
        for i in range(0, len(ys), 20):
            chunk = {yahoo_symbol(s): s for s in ys[i:i + 20]}
            try: res = self._spark(list(chunk))
            except Exception:
                res = {}; failed += 1
                if not fallback: continue       # the live loop backs off instead of firing one request per stock
                for y in chunk:
                    try: res[y] = self._fast(y)
                    except Exception: pass
            for y, q in res.items():
                if y in chunk: got[chunk[y]] = {**q, "symbol": chunk[y]}
        if ys and failed and not fallback and not got: raise RuntimeError("price source unavailable")
        return got

    def refresh(self, syms):
        """Fetch these prices now, whatever their age (the live loop, see live.py). Raises if Yahoo refused."""
        return self._fetch({to_yahoo(s) for s in syms}, fallback=False)

    def _refresh_later(self, ys):
        with self.lock:
            ys = [y for y in ys if y not in self.refreshing]
            self.refreshing.update(ys)
        if not ys: return
        def run():
            try: self._fetch(ys)
            finally:
                with self.lock: self.refreshing.difference_update(ys)
        self.bg.submit(run)

    def quotes(self, syms):
        ys, now, out, stale, missing = {to_yahoo(s) for s in syms}, time.time(), {}, [], []
        with self.lock:
            for y in ys:
                c = self.cache.get(y); age = now - c["ts"] if c else None
                if c and age < self.MAX_STALE: out[y] = c
                if not c or age >= self.ttl: (stale if c and age < self.MAX_STALE else missing).append(y)
        if missing: out.update(self._fetch(missing))
        if stale: self._refresh_later(stale)
        return out

    def quote(self, sym):
        """One price, fresh within ttl (used when placing orders)."""
        y = to_yahoo(sym)
        with self.lock:
            c = self.cache.get(y)
            if c and time.time() - c["ts"] < self.ttl: return c
        q = self._fetch([y]).get(y)
        if q: return q
        if c and time.time() - c["ts"] < 3600: return c   # serve stale on transient failure
        raise ValueError(f"No price for {y}")

    def history(self, sym, rng="1D"):
        import yfinance as yf
        y = to_yahoo(sym); key = (y, rng)
        with self.lock:
            c = self.hcache.get(key)
            if c and time.time() - c[0] < 60: return c[1]
        p, i = RANGES.get(rng, RANGES["1D"])
        out, err = [], None
        for attempt in range(2):                 # Yahoo sometimes fails or returns nothing: try twice
            try:
                df = yf.Ticker(yahoo_symbol(y)).history(period=p, interval=i)
                out = [pt for pt in (_bar(ix, r) for ix, r in df.iterrows()) if pt]
                if out: break
            except Exception as e: err = e
            time.sleep(0.4)
        if not out:                              # keep showing the last good chart instead of nothing
            if c: return c[1]
            if err: raise err
            return out
        with self.lock: self.hcache[key] = (time.time(), out)
        return out

def _bar(ix, r):
    """One price bar, or None when Yahoo left blanks (it often does for the current day)."""
    o, h, l, c = (float(x) for x in (r.Open, r.High, r.Low, r.Close))
    if not math.isfinite(c): return None
    v = float(r.Volume); ok = lambda x: x if math.isfinite(x) else c
    return {"t": int(ix.timestamp()), "o": ok(o), "h": ok(h), "l": ok(l), "c": c, "v": int(v) if math.isfinite(v) else 0}

def nse_twin(sym):
    """'TCS.BO' -> 'TCS.NS' when the same ticker is a main-board NSE stock, else None."""
    if not sym.endswith(".BO"): return None
    from symbols import BY_SYM
    e = BY_SYM.get(sym[:-3])
    return sym[:-3] + ".NS" if e and not e[2] else None

def _bse_live(bse, nse, band=0.03):
    """The BSE quote, switched to the live NSE price when the two agree (same company, same ticker).
    If they differ by more than 3% the tickers may belong to different companies, so keep BSE's own."""
    if nse and bse.get("price") and abs(nse["price"] / bse["price"] - 1) <= band:
        return {**nse, "symbol": bse["symbol"], "src": "NSE"}
    return {**bse, "delayed": True}

class MockProvider(Provider):
    """Random-walk prices for offline testing (MOCK=1)."""
    def __init__(self):
        self.s, self.lock = {}, threading.Lock()
    def quote(self, sym):
        y = to_yahoo(sym)
        with self.lock:
            if y not in self.s:
                from commodities import SOURCES
                base = SOURCES[y]["mock"] if y in SOURCES else 88.0 if y == FX else 14.0 if y == "^INDIAVIX" else 20000 if y.startswith("^") else 100 + (sum(map(ord, y)) * 7 % 3000)
                self.s[y] = {"p": base, "prev": base * random.uniform(0.98, 1.02)}
                self.s[y].update(open=base, high=base, low=base)
            d = self.s[y]; d["p"] = max(1, d["p"] * (1 + random.uniform(-0.0015, 0.0015)))
            d["high"], d["low"] = max(d["high"], d["p"]), min(d["low"], d["p"])
            r = lambda x: round(x, 4 if y.endswith("=F") else 2)
            return {"symbol": y, "price": r(d["p"]), "prev_close": r(d["prev"]), "open": r(d["open"]), "high": r(d["high"]), "low": r(d["low"]), "ts": time.time(), "mt": int(time.time())}
    def history(self, sym, rng="1D"):
        if rng.startswith("tf:"):
            step = TF_SECONDS[rng[3:]]; n = 600 if step < 86400 else 500 if step == 86400 else 260
        else:
            n = {"1D": 75, "5D": 130, "1M": 22, "6M": 125, "1Y": 250}[rng]; step = {"1D": 300, "5D": 900}.get(rng, 86400)
        px = self.quote(sym)["price"]; pts = []; now = int(time.time()) // step * step
        rnd = random.Random(f"{sym}{rng}"); c = px                # walk backwards from today's price
        for k in range(n):
            o = c * (1 + rnd.gauss(0, 0.006)); h, l = max(o, c) * (1 + abs(rnd.gauss(0, .003))), min(o, c) * (1 - abs(rnd.gauss(0, .003)))
            pts.append({"t": now - k * step, "o": o, "h": h, "l": l, "c": c, "v": rnd.randint(10000, 1000000)}); c = o
        pts.reverse(); pts[-1]["c"] = px
        return pts

def _expand_fo(ys):
    """Our symbols -> what must be fetched: F&O contracts are priced from their index and India VIX,
    commodities from the matching US future and the dollar rate."""
    import derivs
    fo = {s for s in ys if s.endswith(SIMULATED)}; need = set(ys) - fo
    cs = [derivs.parse(s) for s in fo]
    need |= {c["index"] for c in cs if c}
    if any(c and c["market"] == "IN" for c in cs): need.add(derivs.VIX)
    if any(c and c["market"] == "MC" for c in cs): need.add(FX)
    return fo, need

SIMULATED = (".FO", ".MC")

class WithDerivs:
    """Adds Indian F&O and commodities to a provider. Those contracts are simulated (see derivs.py and
    commodities.py): each is priced from its index and India VIX, or its US future and the dollar, fetched in the same batch as everything else. US options are ordinary Yahoo symbols."""
    def __init__(self, base): self.base = base
    def __getattr__(self, k): return getattr(self.base, k)

    def quotes(self, syms, _get=None):
        import commodities, derivs
        ys = {to_yahoo(s) for s in syms}; fo, need = _expand_fo(ys)
        q = dict((_get or self.base.quotes)(need)) if need else {}
        now = time.time()
        for s in fo:
            v = (commodities.quote if commodities.is_mc(s) else derivs.fo_quote)(s, q, now)
            if v: q[s] = v
        return {k: v for k, v in q.items() if k in ys}

    def refresh(self, syms):
        return self.quotes(syms, getattr(self.base, "refresh", self.base.quotes))

    def quote(self, sym):
        y = to_yahoo(sym)
        if not y.endswith(SIMULATED): return self.base.quote(y)
        q = self.quotes([y]).get(y)
        if not q: raise ValueError(f"No price for {y}")
        return q

    def history(self, sym, rng="1D"):
        import commodities, derivs
        y = to_yahoo(sym)
        if not y.endswith(SIMULATED): return self.base.history(y, rng)
        c = derivs.parse(y)
        if not c: raise ValueError("Unknown contract")
        if c["market"] == "MC": return commodities.history(y, self.base.history(c["index"], rng), self.quotes([FX])[FX]["price"])
        vix = (self.quotes([derivs.VIX]).get(derivs.VIX) or {}).get("price", 14.0)
        return derivs.fo_history(y, self.base.history(c["index"], rng), vix)

def get_provider():
    return WithDerivs(MockProvider() if os.getenv("MOCK") == "1" else YahooProvider())
