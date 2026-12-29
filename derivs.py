"""Futures and options.

Indian index F&O (NIFTY, BANK NIFTY) is SIMULATED: there is no free live feed of NSE derivative prices,
so contracts are priced from the live index and India VIX with the standard Black-76 formula. Prices
move with the market, decay with time and react to volatility like real ones, but are theoretical,
not traded prices. Contract rules (lot sizes, expiry days, strike steps) follow NSE's as of 2026.

US options are REAL: chains and prices come from Yahoo (delayed, US market hours). When Yahoo's
option-chain API refuses us, the chain is built from quotes of the listed contracts (see listed_chain).

Symbols:
  Indian futures  NIFTY26DEC29FUT.FO            (underlying, YY MON DD expiry, FUT)
  Indian options  NIFTY26DEC2925800CE.FO        (... strike, CE call / PE put)
  US options      AAPL261218C00200000.OP        (the OCC contract symbol Yahoo uses, plus .OP)
"""
import calendar, math, re, threading, time
from datetime import date, datetime, timedelta, time as dtime
from zoneinfo import ZoneInfo
import holidays
import commodities

IST, NY = ZoneInfo("Asia/Kolkata"), ZoneInfo("America/New_York")
NSE_HOLIDAYS = holidays.financial_holidays("NSE")
VIX = "^INDIAVIX"
# lot size, strike step, Yahoo symbol of the index, volatility relative to India VIX, weekly options?
UNDERLYINGS = {
    "NIFTY": {"name": "NIFTY 50", "index": "^NSEI", "lot": 65, "step": 50, "vol": 1.0, "weekly": True},
    "BANKNIFTY": {"name": "BANK NIFTY", "index": "^NSEBANK", "lot": 30, "step": 100, "vol": 1.25, "weekly": False},
}
RATE, DIV_YIELD = 0.065, 0.012           # interest rate and index dividend yield, for futures and options
FUT_MARGIN, OPT_SHORT_MARGIN = 0.12, 0.10  # simplified SPAN + exposure margin, as a share of contract value
US_LOT = 100                             # one US option contract is 100 shares
MON = {m.upper(): i for i, m in enumerate(calendar.month_abbr) if m}

FO_RE = re.compile(r"^(NIFTY|BANKNIFTY)(\d{2})([A-Z]{3})(\d{2})(?:(FUT)|(\d+)(CE|PE))\.FO$")
OP_RE = re.compile(r"^([A-Z]{1,6})(\d{2})(\d{2})(\d{2})([CP])(\d{8})\.OP$")


def is_deriv(s): return s.endswith((".FO", ".OP", ".MC"))


def parse(sym):
    """Contract details, or None if this isn't a derivative symbol."""
    s = (sym or "").upper()
    if commodities.is_mc(s): return commodities.parse(s)
    m = FO_RE.match(s)
    if m:
        und, yy, mon, dd, fut, k, right = m.groups()
        if mon not in MON: return None
        try: exp = date(2000 + int(yy), MON[mon], int(dd))
        except ValueError: return None
        u = UNDERLYINGS[und]
        return {"market": "IN", "und": und, "index": u["index"], "expiry": exp, "kind": "FUT" if fut else "OPT",
                "strike": float(k) if k else None, "right": right, "lot": u["lot"],
                "expires_at": datetime.combine(exp, dtime(15, 30), IST).timestamp()}
    m = OP_RE.match(s)
    if m:
        und, yy, mm, dd, cp, k = m.groups()
        try: exp = date(2000 + int(yy), int(mm), int(dd))
        except ValueError: return None
        return {"market": "US", "und": und, "index": und + ".US", "expiry": exp, "kind": "OPT", "strike": int(k) / 1000,
                "right": "CE" if cp == "C" else "PE", "lot": US_LOT,
                "expires_at": datetime.combine(exp, dtime(16, 0), NY).timestamp()}
    return None


def fo_symbol(und, exp, strike=None, right=None):
    base = f"{und}{exp:%y}{exp.strftime('%b').upper()}{exp:%d}"
    return f"{base}FUT.FO" if strike is None else f"{base}{int(strike)}{right}.FO"


def label(sym):
    """'NIFTY 29 DEC 25800 CE', 'AAPL 18 DEC 26 $200 CALL'."""
    c = parse(sym)
    if not c: return sym
    if c["market"] == "MC": return commodities.label(sym)
    d = f"{c['expiry'].day} {c['expiry'].strftime('%b').upper()}"
    if c["market"] == "US":
        k = f"{c['strike']:g}"
        return f"{c['und']} {d} {c['expiry']:%y} ${k} {'CALL' if c['right'] == 'CE' else 'PUT'}"
    return f"{c['und']} {d} FUT" if c["kind"] == "FUT" else f"{c['und']} {d} {c['strike']:g} {c['right']}"


# ---------- Indian expiries: weekly on Tuesday (NIFTY), monthly on the month's last Tuesday ----------
def _ny_today(): return datetime.now(NY).date()


def _trading_day_back(d):
    while d.weekday() >= 5 or d in NSE_HOLIDAYS: d -= timedelta(1)
    return d


def _monthly(y, m):
    last = date(y, m, calendar.monthrange(y, m)[1])
    return _trading_day_back(last - timedelta((last.weekday() - 1) % 7))     # last Tuesday


def expiries(und, now=None):
    """Live expiries, nearest first: futures use the 3 monthly ones; options add 4 weeklies for NIFTY."""
    now = now or time.time(); today = datetime.fromtimestamp(now, IST).date()
    alive = lambda d: datetime.combine(d, dtime(15, 30), IST).timestamp() > now
    months, y, m = [], today.year, today.month
    while len(months) < 3:
        d = _monthly(y, m)
        if alive(d): months.append(d)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    weeks = []
    if UNDERLYINGS[und]["weekly"]:
        d = today + timedelta((1 - today.weekday()) % 7)
        while len(weeks) < 4:
            e = _trading_day_back(d)
            if alive(e) and e not in weeks: weeks.append(e)
            d += timedelta(7)
    return {"futures": months, "options": sorted(set(weeks) | set(months))}


# ---------- pricing ----------
def _ncdf(x): return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def black76(F, K, T, vol, right, r=RATE):
    """Option price on a forward F (Black-76), plus delta."""
    if T <= 0 or vol <= 0:
        return (max(F - K, 0) if right == "CE" else max(K - F, 0)), (1.0 if F > K else 0.0) if right == "CE" else (-1.0 if F < K else 0.0)
    sd = vol * math.sqrt(T); d1 = (math.log(F / K) + sd * sd / 2) / sd; d2 = d1 - sd; df = math.exp(-r * T)
    if right == "CE": return df * (F * _ncdf(d1) - K * _ncdf(d2)), df * _ncdf(d1)
    return df * (K * _ncdf(-d2) - F * _ncdf(-d1)), -df * _ncdf(-d1)


def smile(atm, F, K, T):
    """A mild volatility smile: out-of-the-money puts dearer, like the real NIFTY market."""
    m = max(-4.0, min(4.0, math.log(K / F) / (atm * math.sqrt(max(T, 1 / 365)))))
    return atm * max(0.7, 1 + 0.035 * m * m - 0.06 * m)


def theo(c, spot, vix, now):
    """Theoretical price, implied volatility and delta of an Indian contract."""
    T = max(0.0, (c["expires_at"] - now) / (365 * 86400))
    F = spot * math.exp((RATE - DIV_YIELD) * T)
    if c["kind"] == "FUT": return F, None, 1.0
    atm = vix / 100 * UNDERLYINGS[c["und"]]["vol"]
    vol = smile(atm, F, c["strike"], T); px, delta = black76(F, c["strike"], T, vol, c["right"])
    return px, vol, delta


def _tick(x): return max(0.05, round(round(x / 0.05) * 0.05, 2))


def fo_quote(sym, q, now=None):
    """Quote for an Indian contract from the index and VIX quotes in q, or None."""
    c = parse(sym); now = now or time.time()
    if not c or c["market"] != "IN": return None
    s, v = q.get(c["index"]), q.get(VIX)
    if not s: return None
    vix, vprev = (v["price"], v["prev_close"]) if v else (14.0, 14.0)
    px, iv, delta = theo(c, s["price"], vix, now)
    prev = theo(c, s["prev_close"], vprev, now - 86400)[0]
    if c["kind"] == "FUT": px, prev = round(px / 0.05) * 0.05, round(prev / 0.05) * 0.05
    px, prev = round(_tick(px), 2), round(_tick(prev), 2)
    return {"symbol": sym, "price": px, "prev_close": prev, "high": px, "low": px, "ts": s.get("ts", now), "mt": s.get("mt"),
            "spot": s["price"], "iv": round(iv * 100, 1) if iv else None, "delta": round(delta, 2), "theo": True}


def fo_history(sym, und_hist, vix, now=None):
    """Chart points for an Indian contract, priced from the index's own chart at today's volatility."""
    c = parse(sym)
    out = []
    for p in und_hist:
        o, a, b, cl = (round(_tick(theo(c, p[k], vix, p["t"])[0]), 2) for k in ("o", "h", "l", "c"))
        out.append({"t": p["t"], "o": o, "h": max(o, a, b, cl), "l": min(o, a, b, cl), "c": cl, "v": 0})
    return out


def chain(und, exp, q, now=None, width=15):
    """Option chain for an Indian index: futures price and strikes around the money."""
    u = UNDERLYINGS[und]; now = now or time.time()
    s = q.get(u["index"])
    if not s: return None
    T = max(0.0, (datetime.combine(exp, dtime(15, 30), IST).timestamp() - now) / (365 * 86400))
    F = s["price"] * math.exp((RATE - DIV_YIELD) * T); step = u["step"]
    atm = round(F / step) * step
    rows = []
    for k in range(int(atm - width * step), int(atm + width * step) + 1, step):
        row = {"strike": k}
        for right in ("CE", "PE"):
            sym = fo_symbol(und, exp, k, right); fq = fo_quote(sym, q, now)
            row[right] = {"symbol": sym, "price": fq["price"], "chg": round(fq["price"] - fq["prev_close"], 2),
                          "iv": fq["iv"], "delta": fq["delta"]}
        rows.append(row)
    return {"underlying": und, "name": u["name"], "spot": s["price"], "atm": atm, "lot": u["lot"], "expiry": exp.isoformat(),
            "rows": rows, "theoretical": True, "currency": "INR"}


# ---------- margin (rupees) ----------
def margin(sym, side_sgn, price, units, rate=1.0):
    """Money blocked to open `units` of a contract: the premium for bought options, a simplified
    SPAN-like margin for futures and sold options (sold options also keep the premium blocked)."""
    c = parse(sym)
    if c["kind"] == "FUT": return c.get("margin", FUT_MARGIN) * price * units
    if side_sgn > 0: return price * units * rate
    return (price + OPT_SHORT_MARGIN * c["strike"]) * units * rate


def settlement(c, und_price):
    """What a contract is worth at expiry."""
    if c["kind"] == "FUT": return und_price
    return max(0.0, und_price - c["strike"]) if c["right"] == "CE" else max(0.0, c["strike"] - und_price)


# ---------- US option chains (real, from Yahoo) ----------
_us_cache, _us_lock = {}, threading.Lock()


def us_expiries(und):
    import yfinance as yf
    key = (und, None)
    with _us_lock:
        c = _us_cache.get(key)
        if c and time.time() - c[0] < 1800: return c[1]
    out = list(yf.Ticker(und).options or [])
    with _us_lock: _us_cache[key] = (time.time(), out)
    return out


def us_chain(und, exp, spot=None, width=15):
    import yfinance as yf
    key = (und, exp)
    with _us_lock:
        c = _us_cache.get(key)
        if c and time.time() - c[0] < 60: return c[1]
    oc = yf.Ticker(und).option_chain(exp)
    def side(df):
        out = {}
        for r in df.itertuples():
            bid, ask, last = (_f(r.bid), _f(r.ask), _f(r.lastPrice))
            px = round((bid + ask) / 2, 2) if bid and ask else last
            if px is None: continue
            out[float(r.strike)] = {"symbol": r.contractSymbol + ".OP", "price": px, "chg": _f(r.change) or 0.0,
                                    "iv": round(_f(r.impliedVolatility) * 100, 1) if _f(r.impliedVolatility) and r.impliedVolatility > 0.01 else None,
                                    "bid": bid, "ask": ask, "oi": int(r.openInterest) if _f(r.openInterest) else 0}
        return out
    calls, puts = side(oc.calls), side(oc.puts)
    strikes = sorted(set(calls) | set(puts))
    if spot and strikes:
        i = min(range(len(strikes)), key=lambda j: abs(strikes[j] - spot))
        strikes = strikes[max(0, i - width): i + width + 1]
    atm = min(strikes, key=lambda k: abs(k - spot)) if spot and strikes else None
    res = {"underlying": und, "name": und, "spot": spot, "atm": atm, "lot": US_LOT, "expiry": exp, "theoretical": False,
           "currency": "USD", "rows": [{"strike": k, "CE": calls.get(k), "PE": puts.get(k)} for k in strikes]}
    with _us_lock: _us_cache[key] = (time.time(), res)
    return res


# ---------- US option chains without Yahoo's options API ----------
# Yahoo's option-chain API needs a session token ("crumb") that Yahoo often refuses to cloud servers. Its
# ordinary price API answers OCC contract symbols without one, so the chain can be built from the listed
# contracts themselves: guess the standard expiry Fridays and strikes, quote them in batches, and keep the
# ones that exist. These are real last-traded prices (no bid/ask or implied volatility).
NYSE_HOLIDAYS = holidays.financial_holidays("NYSE")
_yf_down_until = 0.0


def occ(und, exp, right, strike):
    return f"{und}{exp:%y%m%d}{right}{round(strike * 1000):08d}.OP"


def _trading_day_back(d):
    while d.weekday() >= 5 or d in NYSE_HOLIDAYS: d -= timedelta(days=1)
    return d


def _strike_steps(spot):
    if spot < 25: return [0.5, 1]
    if spot < 100: return [1, 2.5, 5]
    if spot < 500: return [2.5, 5, 10]
    if spot < 1500: return [5, 10, 25]
    return [10, 25, 50]


def listed_expiries(und, spot, quotes, today=None):
    """Expiry dates that have listed contracts: weekly Fridays for 9 weeks, then monthly (3rd Friday) for a year."""
    key = (und, "listed")
    with _us_lock:
        c = _us_cache.get(key)
        if c and time.time() - c[0] < 1800: return c[1]
    today = today or _ny_today()
    cand = set()
    d = today + timedelta(days=(4 - today.weekday()) % 7)
    for i in range(9): cand.add(d + timedelta(weeks=i))
    y, m = today.year, today.month
    for i in range(13):
        mm, yy = (m - 1 + i) % 12 + 1, y + (m - 1 + i) // 12
        first = date(yy, mm, 1); cand.add(first + timedelta(days=(4 - first.weekday()) % 7 + 14))
    cand = sorted({_trading_day_back(x) for x in cand if x >= today})
    probe = {}
    for e in cand:
        for st in _strike_steps(spot):
            k = round(spot / st) * st
            probe[occ(und, e, "C", k)] = e
    got = quotes(set(probe))
    out = sorted({probe[s].isoformat() for s in got if s in probe})
    with _us_lock: _us_cache[key] = (time.time(), out)
    return out


def listed_chain(und, exp, spot, quotes, width=15):
    """Chain for one expiry from quotes of the individual contracts."""
    key = (und, exp, "listed")
    with _us_lock:
        c = _us_cache.get(key)
        if c and time.time() - c[0] < 60: return c[1]
    e = date.fromisoformat(exp)
    rows = {}
    for st in _strike_steps(spot):          # finest grid first; widen if few strikes exist on it
        base = round(spot / st) * st
        ks = [round(base + i * st, 2) for i in range(-width, width + 1) if base + i * st > 0]
        want = {occ(und, e, r, k): (k, r) for k in ks for r in "CP"}
        q = quotes(set(want))
        for s, v in q.items():
            if s not in want: continue
            k, r = want[s]
            rows.setdefault(k, {})["CE" if r == "C" else "PE"] = {
                "symbol": s, "price": v["price"], "chg": round(v["price"] - (v.get("prev_close") or v["price"]), 2),
                "iv": None, "bid": None, "ask": None, "oi": 0}
        if len(rows) >= 8: break
    strikes = sorted(rows)
    if spot and strikes:
        i = min(range(len(strikes)), key=lambda j: abs(strikes[j] - spot))
        strikes = strikes[max(0, i - width): i + width + 1]
    atm = min(strikes, key=lambda k: abs(k - spot)) if strikes else None
    res = {"underlying": und, "name": und, "spot": spot, "atm": atm, "lot": US_LOT, "expiry": exp, "theoretical": False,
           "currency": "USD", "source": "last", "rows": [{"strike": k, "CE": rows[k].get("CE"), "PE": rows[k].get("PE")} for k in strikes]}
    with _us_lock: _us_cache[key] = (time.time(), res)
    return res


def us_option_chain(und, exp, spot, quotes):
    """Yahoo's option-chain API when it answers; otherwise the chain built from contract prices.
    Returns (expiries, chain)."""
    global _yf_down_until
    if time.time() >= _yf_down_until:
        try:
            exps = us_expiries(und)
            if exps:
                e = exp if exp in exps else exps[0]
                c = us_chain(und, e, spot)
                if c["rows"]: return exps, c
        except Exception:
            pass
        with _us_lock: _us_cache.pop((und, None), None)   # don't remember the failure for 30 minutes
        _yf_down_until = time.time() + 600                   # skip the token dance for a while
    exps = listed_expiries(und, spot, quotes)
    if not exps: return [], None
    e = exp if exp in exps else exps[0]
    return exps, listed_chain(und, e, spot, quotes)


def _f(x):
    try: x = float(x)
    except (TypeError, ValueError): return None
    return None if math.isnan(x) else x
