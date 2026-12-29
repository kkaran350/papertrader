"""Live prices: one background loop fetches the prices people are looking at and pushes the changes to
every open page (see /api/stream in app.py).

Without this, each page asked for prices every 5 seconds and the server fetched a price only once
someone asked and the cached one was over 5 seconds old. Here one thread fetches every watched price
about every 2 seconds while its market is open, and each page gets only the prices that changed. If
Yahoo starts refusing or dropping prices the loop slows down (2 -> 4 -> 8 -> 15 s), then speeds up
again once it recovers. Nothing here touches the database.
"""
import itertools, threading, time
from concurrent.futures import ThreadPoolExecutor
from data import FX, US_INDICES, is_us, to_yahoo


def market_of(sym):
    """Which market's hours decide whether this price moves: 'IN', 'US', 'MC' (commodities),
    or None for the dollar rate."""
    if sym == FX: return None
    if sym.endswith(".MC"): return "MC"
    return "US" if is_us(sym) or sym in US_INDICES else "IN"


class PriceHub:
    FAST, MAX, CLOSED = 2.0, 15.0, 60.0     # seconds between fetches: normal, slowest when throttled, markets shut
    CHUNK, MAX_SYMBOLS = 20, 200            # 20 symbols per Yahoo request; at most 10 requests a round

    def __init__(self, provider, is_open, fmt, always=()):
        self.p, self.is_open, self.fmt = provider, is_open, fmt
        self.always = {to_yahoo(s) for s in always}       # indices and the dollar rate: every page shows them
        self.subs, self.ids = {}, itertools.count(1)       # stream id -> set of symbols that page shows
        self.orders = set()                                # symbols with open orders, so they fill on time
        self.quotes, self.version = {}, 0                  # symbol -> (version it last changed, quote)
        self.interval, self.fails, self.last_ok, self.last_closed = self.FAST, 0, 0.0, 0.0
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(4, thread_name_prefix="live")
        self.thread = None

    # ---------- who is watching what ----------
    def subscribe(self, syms):
        with self.lock:
            sid = next(self.ids); self.subs[sid] = {to_yahoo(s) for s in syms}
        return sid

    def unsubscribe(self, sid):
        with self.lock: self.subs.pop(sid, None)

    def watched(self):
        """Symbols to keep fresh, most-watched first, capped so one round stays within a few requests."""
        with self.lock:
            count = {}
            for ss in self.subs.values():
                for s in ss: count[s] = count.get(s, 0) + 1
        first = self.always | self.orders
        rest = sorted((s for s in count if s not in first), key=lambda s: -count[s])
        return list(first) + rest[:max(0, self.MAX_SYMBOLS - len(first))]

    # ---------- the loop ----------
    def start(self):
        if not self.thread:
            self.thread = threading.Thread(target=self.run, daemon=True, name="pricehub"); self.thread.start()

    def run(self):
        while True:
            try: wait = self.tick()
            except Exception as e: print("price loop error:", e); wait = self.MAX
            time.sleep(wait)

    def tick(self, now=None):
        """One round: fetch what's due, record what changed, return the seconds to wait before the next."""
        now = now or time.time()
        if not self.subs and not self.orders: return self.FAST     # nobody watching: fetch nothing
        live_mkts = {m for m in ("IN", "US", "MC") if self.is_open(m)}
        syms = self.watched()
        due = [s for s in syms if (market_of(s) in live_mkts) or (market_of(s) is None and live_mkts)]
        if now - self.last_closed >= self.CLOSED:                   # closed markets: once a minute is plenty
            due = syms; self.last_closed = now
        if due: self._fetch(due)
        return self.interval if live_mkts else self.FAST

    def _fetch(self, syms):
        chunks = [syms[i:i + self.CHUNK] for i in range(0, len(syms), self.CHUNK)]
        got, failed = {}, 0
        for f in [self.pool.submit(self.p.refresh, c) for c in chunks]:
            try: got.update(f.result(timeout=20))
            except Exception: failed += 1
        # Throttled: a request refused, or most prices missing. Slow down; recover step by step.
        if failed or len(got) < len(syms) * 0.5:
            self.fails += 1; self.interval = min(self.MAX, self.interval * 2)
        else:
            self.fails = 0; self.interval = max(self.FAST, self.interval / 2); self.last_ok = time.time()
        self.publish(got)

    def publish(self, got):
        with self.lock:
            changed = False
            for s, q in got.items():
                try: v = self.fmt(q)
                except Exception: continue
                old = self.quotes.get(s)
                if old and old[1] == v: continue
                if not changed: self.version += 1; changed = True
                self.quotes[s] = (self.version, v)

    # ---------- for the stream ----------
    def since(self, syms, version):
        """Quotes for these symbols that changed after `version`, and the current version."""
        with self.lock:
            return {s: q for s in syms if (e := self.quotes.get(s)) and e[0] > version for q in (e[1],)}, self.version

    def status(self):
        return {"interval": self.interval, "throttled": self.fails > 0, "last_ok": self.last_ok}
