"""Commodity futures in rupees, styled on MCX's mini contracts. SIMULATED and about 10 minutes delayed.

MCX has no free price feed and its website refuses automated access, so nothing here comes from MCX.
Prices are worked out from the matching US futures (COMEX / NYMEX, via Yahoo, about 10 minutes late):

    US price  x  unit conversion  x  rupees per dollar  x  (1 + import duty)  x  small rupee forward premium

They follow the same world prices as MCX but are not MCX's prices. Lot sizes, hours, expiry days and
charges follow MCX's usual pattern, simplified. To use a licensed MCX feed later, replace quote() and
history(); contracts, orders, margin and P&L don't depend on where prices come from.

Symbols: GOLDM27JAN05FUT.MC (commodity, YY MON DD expiry). Quantities are in priced units, so rupees =
price x quantity: Gold Mini is priced per 10 g and one lot is 100 g, so one lot is a quantity of 10.
"""
import calendar, math, re, time
from datetime import date, datetime, timedelta, time as dtime
from zoneinfo import ZoneInfo
import holidays

IST, NY = ZoneInfo("Asia/Kolkata"), ZoneInfo("America/New_York")
FX = "USDINR=X"
OZ, LB = 31.1034768, 0.45359237           # grams per troy ounce, kg per pound
CARRY = 0.02                              # rupee forward premium a year: later months cost slightly more
# duty: import duty in Indian prices (gold and silver 15% since 13 May 2026). margin: share of contract
# value blocked, simplified. days: how the expiry day is chosen (see _expiry).
COMMODITIES = {
    "GOLDM":      {"name": "Gold Mini", "icon": "🥇", "src": "GC=F", "k": 10 / OZ, "duty": 0.15, "lot": 10, "size": "100 g",
                   "unit": "10 g", "tick": 1, "margin": 0.10, "months": range(1, 13), "day": 5, "mock": 3600.0,
                   "drives": "US interest rates, the dollar, and demand for a safe place to keep money."},
    "SILVERM":    {"name": "Silver Mini", "icon": "🥈", "src": "SI=F", "k": 1000 / OZ, "duty": 0.15, "lot": 5, "size": "5 kg",
                   "unit": "kg", "tick": 1, "margin": 0.15, "months": (2, 4, 6, 8, 11), "day": 0, "mock": 42.0,
                   "drives": "Gold's direction plus factory demand (solar panels, electronics). It usually swings more than gold."},
    "CRUDEOILM":  {"name": "Crude Oil Mini", "icon": "🛢️", "src": "CL=F", "k": 1, "duty": 0, "lot": 10, "size": "10 barrels",
                   "unit": "barrel", "tick": 1, "margin": 0.25, "months": range(1, 13), "day": 19, "mock": 79.0,
                   "drives": "OPEC supply decisions, US oil stocks (published on Wednesday evenings IST), wars and growth."},
    "NATGASMINI": {"name": "Natural Gas Mini", "icon": "🔥", "src": "NG=F", "k": 1, "duty": 0, "lot": 250, "size": "250 mmBtu",
                   "unit": "mmBtu", "tick": 0.1, "margin": 0.25, "months": range(1, 13), "day": 26, "mock": 2.75,
                   "drives": "US weather and gas stocks (published on Thursday evenings IST). One of the wildest markets."},
    "COPPER":     {"name": "Copper", "icon": "🟠", "src": "HG=F", "k": 1 / LB, "duty": 0.055, "lot": 2500, "size": "2,500 kg",
                   "unit": "kg", "tick": 0.05, "margin": 0.10, "months": range(1, 13), "day": 0, "mock": 5.4,
                   "drives": "Building and factory activity, above all in China."},
}
SOURCES = {c["src"]: c for c in COMMODITIES.values()}
MONTHS = [m.upper() for m in calendar.month_abbr]
SYM_RE = re.compile(r"^(" + "|".join(COMMODITIES) + r")(\d{2})([A-Z]{3})(\d{2})FUT\.MC$")
NSE_HOLIDAYS = holidays.financial_holidays("NSE")
# On other exchange holidays MCX opens for the evening session only
CLOSED_ALL_DAY = ("Republic Day", "Good Friday", "Mahatma Gandhi Jayanti", "Christmas Day", "Independence Day")


def is_mc(s): return s.endswith(".MC")


# ---------- hours and expiry ----------
def session(d):
    """(open, close) on date d, or None. 9 AM to 11:30 PM IST, or 11:55 PM while the US is on winter time."""
    if d.weekday() >= 5: return None
    h = NSE_HOLIDAYS.get(d)
    if h and any(x in h for x in CLOSED_ALL_DAY): return None
    summer = datetime.combine(d, dtime(12), NY).dst()
    return (datetime.combine(d, dtime(17) if h else dtime(9), IST),
            datetime.combine(d, dtime(23, 30) if summer else dtime(23, 55), IST))


def _expiry(c, y, m):
    """The contract's last day: a fixed day of the month (0 = the last), moved back to a trading day."""
    d = date(y, m, c["day"] or calendar.monthrange(y, m)[1])
    while d.weekday() >= 5 or d in NSE_HOLIDAYS: d -= timedelta(1)
    return d


def _ends(d): return session(d)[1].timestamp() if session(d) else datetime.combine(d, dtime(23, 30), IST).timestamp()


def symbol(und, exp): return f"{und}{exp:%y}{MONTHS[exp.month]}{exp:%d}FUT.MC"


def contracts(und, now=None, n=2):
    """The next n live contracts' symbols, nearest first."""
    c = COMMODITIES[und]; now = now or time.time()
    d = datetime.fromtimestamp(now, IST).date(); y, m, out = d.year, d.month, []
    while len(out) < n:
        if m in c["months"]:
            e = _expiry(c, y, m)
            if _ends(e) > now: out.append(symbol(und, e))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def parse(sym):
    """Contract details in the shape derivs.parse gives, or None. Only real expiry days are accepted."""
    m = SYM_RE.match((sym or "").upper())
    if not m or m[3] not in MONTHS[1:]: return None
    c, y, mon = COMMODITIES[m[1]], 2000 + int(m[2]), MONTHS.index(m[3])
    if mon not in c["months"]: return None
    exp = _expiry(c, y, mon)
    if exp.day != int(m[4]): return None
    return {"market": "MC", "und": m[1], "index": c["src"], "expiry": exp, "kind": "FUT", "strike": None, "right": None,
            "lot": c["lot"], "margin": c["margin"], "tick": c["tick"], "expires_at": _ends(exp)}


def tradable(sym, now=None):
    """Listed right now: one of the nearest contracts, not a date years away."""
    c = parse(sym); return bool(c) and sym in contracts(c["und"], now)


def label(sym):
    c = parse(sym)
    return f"{COMMODITIES[c['und']]['name'].upper()} {c['expiry'].day} {MONTHS[c['expiry'].month]}" if c else sym


# ---------- prices ----------
def tick(sym, x):
    t = parse(sym)["tick"]; return round(max(t, round(x / t) * t), 2)


def factor(c, fx, now):
    """Rupees per priced unit for each dollar of the US price."""
    m = COMMODITIES[c["und"]]; T = max(0.0, (c["expires_at"] - now) / (365 * 86400))
    return m["k"] * (1 + m["duty"]) * fx * math.exp(CARRY * T)


def quote(sym, q, now=None):
    """Quote from the US future and dollar rate in q, or None if either is missing or the contract is over."""
    c = parse(sym); now = now or time.time()
    if not c: return None
    s, fx = q.get(c["index"]), q.get(FX)
    if not s or not fx: return None
    f, f0 = factor(c, fx["price"], now), factor(c, fx["prev_close"], now)
    t = lambda x, k=f: tick(sym, x * k) if x else None
    px = t(s["price"])
    return {"symbol": sym, "price": px, "prev_close": t(s["prev_close"], f0), "open": t(s.get("open")),
            "high": max(px, t(s.get("high")) or px), "low": min(px, t(s.get("low")) or px),
            "w52_high": t(s.get("w52_high")), "w52_low": t(s.get("w52_low")),
            "ts": min(s.get("ts", now), fx.get("ts", now)), "mt": s.get("mt"), "delayed": True, "theo": True}


def history(sym, bars, fx, now=None):
    """The US future's chart in rupees, at today's dollar rate. So past bars show the commodity's own
    moves, not the rupee's, and the last bar lines up with the price on screen."""
    f = factor(parse(sym), fx, now or time.time())
    return [{**b, **{k: tick(sym, b[k] * f) for k in "ohlc"}} for b in bars]


# ---------- the Commodities tab and search ----------
def board(quotes, now=None):
    """Every commodity with its live contracts, what one lot is worth and what a 1% move does to it."""
    out = []
    for und, c in COMMODITIES.items():
        rows = []
        for s in contracts(und, now):
            q = quotes.get(s)
            if not q: continue
            value = q["price"] * c["lot"]
            rows.append({"symbol": s, "expiry": parse(s)["expiry"].isoformat(), "price": q["price"],
                         "chg": round(q["price"] - q["prev_close"], 2), "chg_pct": round((q["price"] / q["prev_close"] - 1) * 100, 2),
                         "t": q.get("mt"), "value": round(value, 2), "margin": round(value * c["margin"], 2), "move1": round(value * 0.01, 2)})
        out.append({"key": und, **{k: c[k] for k in ("name", "icon", "size", "unit", "lot", "drives")},
                    "margin_pct": round(c["margin"] * 100), "duty_pct": round(c["duty"] * 100, 1), "contracts": rows})
    return out


def search(q):
    qs = " ".join(q.upper().split())
    if len(qs) < 2: return []
    hit = lambda und, c: und.startswith(qs) or any(w.startswith(qs) for w in (c["name"].upper(), *c["name"].upper().split()[:2])) \
        or "COMMODITIES".startswith(qs) and len(qs) >= 4 or qs == "MCX"
    return [{"symbol": contracts(u, n=1)[0], "name": f"{c['name']} futures · simulated, 10 min delayed", "label": label(contracts(u, n=1)[0]),
             "nse": False, "bse": False, "sme": False, "etf": False, "mc": True} for u, c in COMMODITIES.items() if hit(u, c)]
