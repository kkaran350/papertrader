"""Market data providers. Swap by changing get_provider()."""
import os, time, random, threading
from concurrent.futures import ThreadPoolExecutor

INDICES = {"^NSEI": "NIFTY 50", "^BSESN": "SENSEX", "^NSEBANK": "BANK NIFTY"}
RANGES = {"1D": ("1d", "5m"), "5D": ("5d", "15m"), "1M": ("1mo", "1d"), "6M": ("6mo", "1d"), "1Y": ("1y", "1d")}

def to_yahoo(sym: str) -> str:
    """'NSE:RELIANCE' -> 'RELIANCE.NS'; 'BSE:TCS' -> 'TCS.BO'; bare symbol defaults to NSE."""
    s = sym.strip().upper()
    if s.startswith("^") or s.endswith((".NS", ".BO")):
        return s
    if ":" in s:
        ex, t = s.split(":", 1)
        return f"{t}.{'BO' if ex == 'BSE' else 'NS'}"
    return f"{s}.NS"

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

class YahooProvider(Provider):
    """Free, unofficial, typically delayed. Fine for learning."""
    def __init__(self, ttl=5):
        self.ttl, self.cache, self.hcache, self.lock = ttl, {}, {}, threading.Lock()
    def quote(self, sym):
        import yfinance as yf
        y = to_yahoo(sym)
        with self.lock:
            c = self.cache.get(y)
            if c and time.time() - c["ts"] < self.ttl: return c
        try:
            fi = yf.Ticker(y).fast_info
            g = lambda k, d=None: (float(fi[k]) if fi[k] is not None else d)
            price = g("last_price"); prev = g("previous_close", price)
            q = {"symbol": y, "price": price, "prev_close": prev, "open": g("open", price),
                 "high": g("day_high", price), "low": g("day_low", price), "ts": time.time()}
            if not price or price != price: raise ValueError("no price")
        except Exception:
            if c and time.time() - c["ts"] < 3600: return c   # serve stale on transient failure
            raise
        with self.lock: self.cache[y] = q
        return q
    def history(self, sym, rng="1D"):
        import yfinance as yf
        y = to_yahoo(sym); key = (y, rng)
        with self.lock:
            c = self.hcache.get(key)
            if c and time.time() - c[0] < 60: return c[1]
        p, i = RANGES.get(rng, RANGES["1D"])
        df = yf.Ticker(y).history(period=p, interval=i)
        out = [{"t": int(ix.timestamp()), "o": float(r.Open), "h": float(r.High), "l": float(r.Low),
                "c": float(r.Close), "v": int(r.Volume)} for ix, r in df.iterrows()]
        with self.lock: self.hcache[key] = (time.time(), out)
        return out

class MockProvider(Provider):
    """Random-walk prices for offline testing (MOCK=1)."""
    def __init__(self):
        self.s, self.lock = {}, threading.Lock()
    def quote(self, sym):
        y = to_yahoo(sym)
        with self.lock:
            if y not in self.s:
                base = 20000 if y.startswith("^") else 100 + (sum(map(ord, y)) * 7 % 3000)
                self.s[y] = {"p": base, "prev": base * random.uniform(0.98, 1.02)}
                self.s[y].update(open=base, high=base, low=base)
            d = self.s[y]; d["p"] = max(1, d["p"] * (1 + random.uniform(-0.0015, 0.0015)))
            d["high"], d["low"] = max(d["high"], d["p"]), min(d["low"], d["p"])
            return {"symbol": y, "price": round(d["p"], 2), "prev_close": round(d["prev"], 2),
                    "open": round(d["open"], 2), "high": round(d["high"], 2), "low": round(d["low"], 2), "ts": time.time()}
    def history(self, sym, rng="1D"):
        n = {"1D": 75, "5D": 130, "1M": 22, "6M": 125, "1Y": 250}[rng]; step = {"1D": 300, "5D": 900}.get(rng, 86400)
        px = self.quote(sym)["price"]; pts = []; now = int(time.time())
        for k in range(n):
            o = px * random.uniform(0.99, 1.01); c = o * random.uniform(0.995, 1.005)
            pts.append({"t": now - (n - k) * step, "o": o, "h": max(o, c) * 1.002, "l": min(o, c) * 0.998, "c": c, "v": random.randint(10000, 1000000)})
        pts[-1]["c"] = px
        return pts

def get_provider():
    return MockProvider() if os.getenv("MOCK") == "1" else YahooProvider()
