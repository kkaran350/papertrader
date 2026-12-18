"""Buy and sell signals for large Indian stocks, from daily prices.

Each stock gets a score from simple, well-known technical rules (trend, moving-average crosses, RSI,
MACD, 52-week range, 1-month momentum, volume). Positive means the rules lean "buy", negative "sell".
The same scores are worked out for every day of the last two years, so we can also report how stocks
did in the 10 trading days after a signal: a quick check of whether the rules have been working.

Educational only. These are mechanical rules, not advice.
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

BUY, SELL = 3, -3                 # a score at or beyond these is a signal
HORIZON = 10                      # trading days used to check how signals did
MAX_EXTRA = 40                    # watchlist stocks outside UNIVERSE, at most


RULES = {"trend": "Trend (50 & 200-day averages)", "cross": "Golden / death cross", "ma50": "50-day average crossover",
         "rsi": "RSI oversold / overbought", "macd": "MACD turn", "range": "52-week high / low",
         "mom": "1-month momentum", "vol": "Volume spike"}


def _rsi(c, n=14):
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def _recent(event, n):
    """True on days where event happened within the last n days (today included)."""
    return event.astype(int).rolling(n, min_periods=1).max().astype(bool)


def score_frame(df):
    """Per-day scores and reasons for one stock. df: daily Open/High/Low/Close/Volume, oldest first.
    Returns (scores Series, list of (name, Series of points)) for days with enough history."""
    c, v = df["Close"].astype(float), df["Volume"].astype(float)
    s50, s200 = c.rolling(50).mean(), c.rolling(200).mean()
    rsi = _rsi(c)
    macd = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    hist = macd - macd.ewm(span=9, adjust=False).mean()
    hi52, lo52 = df["High"].astype(float).rolling(250, min_periods=200).max(), df["Low"].astype(float).rolling(250, min_periods=200).min()
    m1 = c / c.shift(21) - 1
    vr = v / v.rolling(20).mean().shift(1)
    day = c / c.shift(1) - 1
    above50, gold = c > s50, s50 > s200
    z = pd.Series(0, index=c.index)
    rules = [
        ("trend", z.mask((c > s50) & gold, 2).mask((c < s50) & ~gold, -2)),
        ("cross", z.mask(_recent(gold & ~gold.shift(1, fill_value=True), 10), 2)
                   .mask(_recent(~gold & gold.shift(1, fill_value=False), 10), -2)),
        ("ma50", z.mask(_recent(above50 & ~above50.shift(1, fill_value=True), 3), 1)
                  .mask(_recent(~above50 & above50.shift(1, fill_value=False), 3), -1)),
        ("rsi", z.mask(rsi < 30, 2).mask(rsi > 70, -2)),
        ("macd", z.mask(_recent((hist > 0) & (hist.shift(1) <= 0), 3), 1)
                  .mask(_recent((hist < 0) & (hist.shift(1) >= 0), 3), -1)),
        ("range", z.mask(c >= hi52 * 0.98, 1).mask(c <= lo52 * 1.02, -1)),
        ("mom", z.mask(m1 > 0.08, 1).mask(m1 < -0.08, -1)),
        ("vol", z.mask((vr > 2) & (day > 0), 1).mask((vr > 2) & (day < 0), -1)),
    ]
    total = sum(r for _, r in rules)
    ok = s200.notna() & rsi.notna()
    extra = {"rsi": rsi, "s50": s50, "s200": s200, "m1": m1, "vr": vr, "hi52": hi52, "lo52": lo52}
    return total.where(ok), rules, extra


def _why(name, pts, x):
    """Plain-English reason for a rule's points on the latest day."""
    f = lambda v, d=0: f"{v:,.{d}f}"
    up = pts > 0
    return {
        "trend": "Uptrend: above its 50- and 200-day averages" if up else "Downtrend: below its 50- and 200-day averages",
        "cross": "Golden cross: 50-day average rose above the 200-day" if up else "Death cross: 50-day average fell below the 200-day",
        "ma50": "Just crossed above its 50-day average" if up else "Just fell below its 50-day average",
        "rsi": f"RSI {f(x['rsi'])}: oversold, may bounce" if up else f"RSI {f(x['rsi'])}: overbought, may pull back",
        "macd": "MACD turned up" if up else "MACD turned down",
        "range": "Near its 52-week high" if up else "Near its 52-week low",
        "mom": f"Up {f(x['m1'] * 100, 1)}% in a month" if up else f"Down {f(-x['m1'] * 100, 1)}% in a month",
        "vol": f"Rose on {f(x['vr'], 1)}× normal volume" if up else f"Fell on {f(x['vr'], 1)}× normal volume",
    }[name]


def analyse(sym, df):
    """Latest signal for one stock plus its past signals' forward returns (for the track record)."""
    df = df.dropna(subset=["Close"])
    if len(df) < 210: return None
    total, rules, extra = score_frame(df)
    if pd.isna(total.iloc[-1]): return None
    c = df["Close"].astype(float)
    last = {k: float(v.iloc[-1]) for k, v in extra.items() if pd.notna(v.iloc[-1])}
    reasons = [{"rule": n, "pts": int(r.iloc[-1]), "text": _why(n, int(r.iloc[-1]), last)}
               for n, r in rules if r.iloc[-1]]
    reasons.sort(key=lambda r: -abs(r["pts"]))
    fwd = (c.shift(-HORIZON) / c - 1)
    past = pd.DataFrame({"score": total, "fwd": fwd, **{n: r for n, r in rules}}).dropna()
    price, prev = float(c.iloc[-1]), float(c.iloc[-2])
    return {"symbol": sym + ".NS", "name": S.BY_SYM.get(sym, (sym, sym))[1], "score": int(total.iloc[-1]),
            "price": price, "chg_pct": (price / prev - 1) * 100, "rsi": round(last.get("rsi", 0), 1),
            "m1": round(last.get("m1", 0) * 100, 2), "reasons": reasons,
            "_past": past}


def track_record(results):
    """How stocks did over the next HORIZON trading days after buy / sell signals, against all stock-days."""
    rows = [r["_past"] for r in results if r and len(r["_past"])]
    if not rows: return None
    p = pd.concat(rows)
    def stat(sub):
        if not len(sub): return {"n": 0, "avg": None, "win": None}
        return {"n": int(len(sub)), "avg": round(float(sub.mean()) * 100, 2), "win": round(float((sub > 0).mean()) * 100, 1)}
    rules = [{"rule": n, "label": RULES[n], "up": stat(p.fwd[p[n] > 0]), "down": stat(p.fwd[p[n] < 0])} for n in RULES]
    return {"horizon": HORIZON, "buy": stat(p.fwd[p.score >= BUY]), "sell": stat(p.fwd[p.score <= SELL]),
            "all": stat(p.fwd), "days": int(p.index.nunique()), "rules": rules}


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


class Signals:
    """Keeps scores in memory and refreshes them in the background, so a request never waits on Yahoo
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
                    try: got[s] = analyse(s, data[s])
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

    def get(self, watch=(), limit=12):
        """Best buys and sells across UNIVERSE plus the given watchlist (Indian stocks only)."""
        extra = []
        for w in watch:
            t = w[:-3] if w.endswith((".NS", ".BO")) else None
            if t and t not in UNIVERSE and eligible(t) and t not in extra: extra.append(t)
        syms = UNIVERSE + extra[:MAX_EXTRA]
        self._ensure(syms, wait=True)
        with self.lock:
            rs = [self.res.get(s) for s in syms]; ats = [self.at.get(s) for s in syms if s in self.at]
        rs = [r for r in rs if r]
        if not rs and self.err: raise RuntimeError("Could not load price history: " + self.err)
        clean = lambda r: {k: v for k, v in r.items() if not k.startswith("_")}
        buys = sorted([r for r in rs if r["score"] >= BUY], key=lambda r: (-r["score"], -r["m1"]))
        sells = sorted([r for r in rs if r["score"] <= SELL], key=lambda r: (r["score"], r["m1"]))
        mine = {w[:-3] for w in watch if w.endswith((".NS", ".BO"))}
        return {"buy": [clean(r) for r in buys[:limit]], "sell": [clean(r) for r in sells[:limit]],
                "watch": sorted([clean(r) for r in rs if r["symbol"][:-3] in mine], key=lambda r: -r["score"]),
                "counts": {"scanned": len(rs), "buy": len(buys), "sell": len(sells)},
                "track": track_record(rs), "as_of": min(ats) if ats else None,
                "thresholds": {"buy": BUY, "sell": SELL}}
