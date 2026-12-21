"""Stock scanner for large Indian stocks, from daily prices.

It sorts stocks by what is true about them today: in an uptrend or a downtrend, near a 52-week high
or low, oversold or overbought, among the biggest gainers or losers of the last 6 months, trading on
unusual volume. It describes; it does not predict. We tested buy and sell scores built from these same
patterns on 8 years of prices for these stocks (December 2026): none reliably beat the average stock
over the next 2 to 4 weeks, so the scanner makes no buy or sell calls.

Educational only, not advice.
"""
import math, os, threading, time
import numpy as np
import pandas as pd

import symbols as S

_MORE = """DLF GODREJCP DABUR HAVELLS SIEMENS ABB AMBUJACEM SHREECEM TVSMOTOR BOSCHLTD CHOLAFIN ICICIGI LICI IOC
GAIL TATAPOWER ADANIGREEN ADANIPOWER JINDALSTEL SHRIRAMFIN TRENT LODHA NAUKRI INDIGO CANBK UNIONBANK RECLTD PFC
IRFC TORNTPHARM ZYDUSLIFE MOTHERSON VBL COLPAL MARICO LUPIN AUROPHARMA BAJAJHLDNG HDFCAMC SBICARD MAXHEALTH
POLYCAB CGPOWER SOLARINDS JSWENERGY HINDZINC MAZDOCK BSE DIXON PERSISTENT COFORGE TATAELXSI MUTHOOTFIN SAIL NMDC
GODREJPROP JIOFIN""".split()
ETF_WORDS = ("BEES", "ETF", "MON100", "MAFANG", "SETF")
def eligible(t):
    """A main-board NSE stock (not an SME listing or an ETF)."""
    return t in S.BY_SYM and not S.BY_SYM[t][2] and t not in S.ETFS and not any(w in t for w in ETF_WORDS)
UNIVERSE = [s for s in dict.fromkeys(S.POPULAR + _MORE) if eligible(s)]

MAX_EXTRA = 40                    # watchlist stocks outside UNIVERSE, at most
LEADERS = 0.10                    # top / bottom tenth by 6-month return

# key: (title, icon, what it means, what traders read into it). Order is the order of the chips.
SCANS = {
    "uptrend":    ("Uptrend", "📈", "Price above its 50- and 200-day averages, and the 50-day above the 200-day.",
                   "Trend followers look for longer-term strength here."),
    "downtrend":  ("Downtrend", "📉", "Price below its 50- and 200-day averages, and the 50-day below the 200-day.",
                   "Trend followers treat this as longer-term weakness."),
    "high52":     ("Near 52-week high", "🏔️", "Within 2% of its highest price of the last year.",
                   "Some see strength, others a level where sellers may wait."),
    "low52":      ("Near 52-week low", "🕳️", "Within 2% of its lowest price of the last year.",
                   "Some see weakness, others a possible bargain. Falling stocks can keep falling."),
    "leaders":    ("6-month leaders", "🚀", "The biggest gainers of these stocks over the last 6 months (top tenth).",
                   "Momentum investors favour recent winners; it works in some years and fails in others."),
    "laggards":   ("6-month laggards", "🐢", "The biggest losers of these stocks over the last 6 months (bottom tenth).",
                   "Contrarians look for turnarounds here; momentum investors avoid them."),
    "oversold":   ("Oversold (RSI < 30)", "🧊", "14-day RSI under 30: the price fell fast and far for its usual moves.",
                   "Often read as 'may bounce', but a fast fall can keep going."),
    "overbought": ("Overbought (RSI > 70)", "🔥", "14-day RSI over 70: the price rose fast and far for its usual moves.",
                   "Often read as 'may pull back', but strong stocks can stay overbought."),
    "golden":     ("Golden cross", "✨", "The 50-day average crossed above the 200-day in the last 10 trading days.",
                   "A widely watched sign of a trend turning up. It comes late, after the move."),
    "death":      ("Death cross", "☠️", "The 50-day average crossed below the 200-day in the last 10 trading days.",
                   "A widely watched sign of a trend turning down. It comes late, after the move."),
    "volume":     ("Volume spike", "📢", "Traded over 2× its usual 20-day volume in the latest session (so far, while the market is open).",
                   "Big volume shows news or strong interest; check why before reading anything into it."),
}


def _rsi(c, n=14):
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def describe(sym, df):
    """Where one stock stands today: key numbers and the scans it matches (all but leaders/laggards,
    which depend on the other stocks). df: daily Open/High/Low/Close/Volume, oldest first."""
    df = df.dropna(subset=["Close"])
    if len(df) < 210: return None
    c, v = df["Close"].astype(float), df["Volume"].astype(float)
    s50, s200 = c.rolling(50).mean(), c.rolling(200).mean()
    rsi = _rsi(c).iloc[-1]
    hi52, lo52 = float(df["High"].astype(float).iloc[-250:].max()), float(df["Low"].astype(float).iloc[-250:].min())
    gold = (s50 > s200)
    crossed_up = bool((gold & ~gold.shift(1, fill_value=True)).iloc[-10:].any())
    crossed_dn = bool((~gold & gold.shift(1, fill_value=False)).iloc[-10:].any())
    avgv = v.iloc[-21:-1].mean()
    price, prev = float(c.iloc[-1]), float(c.iloc[-2])
    ret = lambda n: (price / float(c.iloc[-1 - n]) - 1) * 100 if len(c) > n else None
    a50, a200 = float(s50.iloc[-1]), float(s200.iloc[-1])
    x = {"symbol": sym + ".NS", "name": S.BY_SYM.get(sym, (sym, sym))[1], "price": round(price, 2), "chg_pct": (price / prev - 1) * 100,
         "rsi": round(float(rsi), 1) if pd.notna(rsi) else None, "m1": ret(21), "m6": ret(126), "m12": ret(250),
         "vs200": (price / a200 - 1) * 100, "from_hi": (price / hi52 - 1) * 100, "from_lo": (price / lo52 - 1) * 100,
         "vr": float(v.iloc[-1] / avgv) if avgv else None}
    for k in ("m1", "m6", "m12", "vs200", "from_hi", "from_lo", "vr", "chg_pct"):
        if x[k] is not None: x[k] = round(x[k], 2)
    t = []
    if price > a50 > a200: t.append("uptrend")
    if price < a50 < a200: t.append("downtrend")
    if price >= hi52 * 0.98: t.append("high52")
    if price <= lo52 * 1.02: t.append("low52")
    if x["rsi"] is not None and x["rsi"] < 30: t.append("oversold")
    if x["rsi"] is not None and x["rsi"] > 70: t.append("overbought")
    if crossed_up: t.append("golden")
    if crossed_dn: t.append("death")
    if x["vr"] and x["vr"] > 2: t.append("volume")
    x["tags"] = t
    return x


def rank_momentum(rows):
    """Tag the top and bottom tenth by 6-month return among the scanned stocks."""
    have = sorted((r for r in rows if r.get("m6") is not None), key=lambda r: -r["m6"])
    n = max(1, round(len(have) * LEADERS)) if len(have) >= 10 else 0
    for i, r in enumerate(have):
        r["tags"] = [t for t in r["tags"] if t not in ("leaders", "laggards")]
        if i < n: r["tags"].append("leaders")
        elif i >= len(have) - n: r["tags"].append("laggards")


# how each scan sorts its stocks: strongest example first
SORT = {"uptrend": lambda r: -r["vs200"], "downtrend": lambda r: r["vs200"], "high52": lambda r: r["from_hi"],
        "low52": lambda r: r["from_lo"], "leaders": lambda r: -r["m6"], "laggards": lambda r: r["m6"],
        "oversold": lambda r: r["rsi"], "overbought": lambda r: -r["rsi"], "golden": lambda r: -r["vs200"],
        "death": lambda r: r["vs200"], "volume": lambda r: -(r["vr"] or 0)}


# ---- data -------------------------------------------------------------------------------------------

def yahoo_history(syms):
    """Two years of daily bars per symbol (ours, e.g. 'TCS'), in one Yahoo request per 60 symbols."""
    import warnings, yfinance as yf
    out = {}
    for i in range(0, len(syms), 60):
        chunk = syms[i:i + 60]; ys = [s + ".NS" for s in chunk]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            df = yf.download(ys, period="2y", interval="1d", group_by="ticker", auto_adjust=True,
                             progress=False, threads=True)
        for s, y in zip(chunk, ys):
            try:
                d = df[y] if isinstance(df.columns, pd.MultiIndex) else df
                d = d.dropna(subset=["Close"])
                if len(d): out[s] = d
            except KeyError: pass
    return out


def mock_history(syms):
    """Random walks with a drift per stock, for MOCK=1 and tests."""
    out, idx = {}, pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=500)
    for s in syms:
        rng = np.random.default_rng(sum(map(ord, s)))
        drift = rng.uniform(-0.0015, 0.0015)
        c = (100 + sum(map(ord, s)) % 900) * np.exp(np.cumsum(rng.normal(drift, 0.016, len(idx))))
        o = c * (1 + rng.normal(0, 0.004, len(idx)))
        out[s] = pd.DataFrame({"Open": o, "High": np.maximum(o, c) * 1.006, "Low": np.minimum(o, c) * 0.994,
                               "Close": c, "Volume": rng.integers(1e5, 3e6, len(idx)).astype(float)}, index=idx)
    return out


class Scanner:
    """Keeps results in memory and refreshes them in the background, so a request never waits on Yahoo
    except the very first time a stock is asked for."""
    def __init__(self, fetch=None, ttl=900):
        self.fetch = fetch or (mock_history if os.getenv("MOCK") == "1" else yahoo_history)
        self.ttl, self.res, self.at, self.lock, self.busy = ttl, {}, {}, threading.Lock(), set()
        self.err = None

    def _load(self, syms):
        try:
            data = self.fetch(syms); now = time.time()
            got = {}
            for s in syms:
                if s in data:
                    try: got[s] = describe(s, data[s])
                    except Exception: got[s] = None
                else: got[s] = None
            with self.lock:
                self.res.update(got); self.at.update({s: now for s in syms}); self.err = None
        except Exception as e:
            with self.lock: self.err = str(e)
        finally:
            with self.lock: self.busy.difference_update(syms)

    def _ensure(self, syms, wait):
        now = time.time()
        with self.lock:
            need = [s for s in syms if s not in self.busy and now - self.at.get(s, 0) > self.ttl]
            self.busy.update(need)
            missing = [s for s in syms if s not in self.res]
        if not need: return
        if wait and missing: self._load(need)
        else: threading.Thread(target=self._load, args=(need,), daemon=True).start()

    def get(self, watch=()):
        """Every scan's stocks across UNIVERSE plus the given watchlist (Indian stocks only)."""
        extra = []
        for w in watch:
            t = w[:-3] if w.endswith((".NS", ".BO")) else None
            if t and t not in UNIVERSE and eligible(t) and t not in extra: extra.append(t)
        syms = UNIVERSE + extra[:MAX_EXTRA]
        self._ensure(syms, wait=True)
        with self.lock:
            rs = [self.res.get(s) for s in syms]; ats = [self.at.get(s) for s in syms if s in self.at]
        rs = [dict(r, tags=list(r["tags"])) for r in rs if r]
        if not rs and self.err: raise RuntimeError("Could not load price history: " + self.err)
        rank_momentum(rs)
        mine = {w[:-3] for w in watch if w.endswith((".NS", ".BO"))}
        scans = [{"key": k, "title": t, "icon": i, "what": w, "read": rd,
                  "symbols": [r["symbol"] for r in sorted((r for r in rs if k in r["tags"]), key=SORT[k])]}
                 for k, (t, i, w, rd) in SCANS.items()]
        return {"stocks": {r["symbol"]: r for r in rs}, "scans": scans,
                "watch": [r["symbol"] for r in rs if r["symbol"][:-3] in mine],
                "scanned": len(rs), "as_of": min(ats) if ats else None}
