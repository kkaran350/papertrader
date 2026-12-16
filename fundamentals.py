"""Company financials and simple checks, shown under a stock's chart.

Figures come from Yahoo Finance through yfinance (unofficial, can be incomplete or late). Indian
companies Yahoo has nothing for (mostly SME stocks) are read from Screener.in instead (screener.py). Indian
companies are shown in rupees crore, US-listed ones in dollars million. Yahoo has about 5 years of yearly statements and 5 quarters of results;
SME companies usually have none. Statements are cached for 12 hours. Ratios that use the share
price (market cap, P/E, P/B, dividend yield) are worked out on every request from the live price.

build() is a pure function of the statements and the price, so it is easy to test.
"""
import math, os, random, threading, time, zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import date

CR = 1e7                                  # rupees in a crore
UNITS = {"INR": {"div": CR, "sym": "₹", "label": "₹ crore"}, "USD": {"div": 1e6, "sym": "$", "label": "$ million"}}
TTL, FAIL_TTL, MAX_CACHE = 12 * 3600, 600, 500
SCREENER_TTL = 24 * 3600                  # Screener pages are kept a full day

class NoData(Exception):
    pass

# ---------- statements: {"periods": [ISO dates, oldest first], "rows": {name: [values]}} ----------
def _num(x):
    try: x = float(x)
    except (TypeError, ValueError): return None
    return None if math.isnan(x) or math.isinf(x) else x

def _frame(df):
    if df is None or getattr(df, "empty", True): return {"periods": [], "rows": {}}
    df = df[~df.index.duplicated()]
    cols = sorted(df.columns)
    return {"periods": [c.date().isoformat() for c in cols],
            "rows": {str(k): [_num(v) for v in df.loc[k, cols].tolist()] for k in df.index}}

NOT_MONEY = ("Shares", "Share Issued", "Rate")     # share counts and tax rates are not converted

def _currency(ysym):
    """The currency the company reports in. A few Indian companies (Infosys, for one) give Yahoo US dollars.
    yfinance drops this field, so read it from the same Yahoo endpoint through yfinance's own connection."""
    import json, yfinance as yf
    url = (f"https://query2.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/{ysym}?symbol={ysym}"
           f"&type=annualNetIncome,quarterlyNetIncome&period1=1483142400&period2={int(time.time())}")
    try:
        res = json.loads(yf.Ticker(ysym)._data.cache_get(url=url).text)["timeseries"]["result"]
        codes = {x.get("currencyCode") for d in res for k, v in d.items() if k not in ("meta", "timestamp") for x in (v or []) if x}
        return codes.pop() if len(codes) == 1 else None
    except Exception:
        return None

def yahoo_raw(ysym, target="INR"):
    import yfinance as yf
    def get(attr):
        if attr == "currency": return _currency(ysym)
        try: return _frame(getattr(yf.Ticker(ysym), attr))
        except Exception: return {"periods": [], "rows": {}}
    with ThreadPoolExecutor(5) as ex:
        a, q, b, c, cur = ex.map(get, ["income_stmt", "quarterly_income_stmt", "balance_sheet", "cashflow", "currency"])
    raw = {"annual": a, "quarterly": q, "balance": b, "cashflow": c}
    if cur and cur != target:                 # e.g. Infosys reports in dollars, TSMC in Taiwan dollars
        rate = yf.Ticker(f"{cur}{target}=X").fast_info["last_price"]
        if not rate or rate != rate: raise RuntimeError(f"no {cur}/{target} rate")
        for st in raw.values():
            for k, v in st["rows"].items():
                if not any(w in k for w in NOT_MONEY): st["rows"][k] = [x * rate if x is not None else None for x in v]
        raw["converted"] = {"from": cur, "rate": round(rate, 2 if rate >= 1 else 4)}
    return raw

def mock_raw(ysym):
    """Made-up but self-consistent statements for MOCK=1 (offline development and tests)."""
    r = random.Random(zlib.crc32(ysym.encode()))
    g, m = r.uniform(-.03, .22), r.uniform(.08, .3)
    s0 = r.uniform(2e3, 2e5) * CR
    years = [f"{y}-03-31" for y in range(2022, 2027)]
    sales = [s0 * (1 + g) ** i * r.uniform(.96, 1.04) for i in range(5)]
    def pl(sales):
        op = [s * m * r.uniform(.9, 1.1) for s in sales]; dep = [s * .03 for s in sales]; intr = [s * r.uniform(0, .04) for s in sales]
        pbt = [o - d - i for o, d, i in zip(op, dep, intr)]; tax = [p * .25 for p in pbt]
        return {"Operating Revenue": sales, "Normalized EBITDA": op, "EBIT": [o - d for o, d in zip(op, dep)],
                "Interest Expense": intr, "Reconciled Depreciation": dep, "Pretax Income": pbt, "Tax Provision": tax,
                "Net Income Common Stockholders": [p - t for p, t in zip(pbt, tax)]}
    quarters = ["2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
    qsales = [sales[-1] / 4 * (1 + g / 4) ** i * r.uniform(.95, 1.05) for i in range(5)]
    eq = [s0 * r.uniform(.4, .8) * 1.1 ** i for i in range(5)]; lev = r.uniform(0, 1.2)
    return {"annual": {"periods": years, "rows": pl(sales)},
            "quarterly": {"periods": quarters, "rows": pl(qsales)},
            "balance": {"periods": years, "rows": {"Stockholders Equity": eq, "Total Debt": [e * lev for e in eq],
                                                   "Total Liabilities Net Minority Interest": [e * (lev + .4) for e in eq],
                                                   "Total Assets": [e * (lev + 1.4) for e in eq], "Net PPE": [e * .6 for e in eq],
                                                   "Cash And Cash Equivalents": [e * .1 for e in eq],
                                                   "Ordinary Shares Number": [r.uniform(10, 500) * 1e7] * 5}},
            "cashflow": {"periods": years, "rows": {"Operating Cash Flow": [s * m * .8 for s in sales],
                                                    "Investing Cash Flow": [-s * .05 for s in sales], "Financing Cash Flow": [-s * .02 for s in sales],
                                                    "Capital Expenditure": [-s * .04 for s in sales], "Cash Dividends Paid": [-s * m * .2 for s in sales]}}}

# ---------- cache ----------
_cache, _locks, _lock = {}, {}, threading.Lock()

def _fresh(c):
    ttl = (SCREENER_TTL if c[1].get("source") == "Screener.in" else TTL) if c[1] else FAIL_TTL
    return time.time() - c[0] < ttl

def raw_for(ysym, target="INR"):
    with _lock:
        c = _cache.get(ysym); lk = _locks.setdefault(ysym, threading.Lock())
    if c and _fresh(c): return c[1]
    with lk:                              # one fetch per stock even if many people open it at once
        with _lock: c = _cache.get(ysym)
        if c and _fresh(c): return c[1]
        from data import yahoo_symbol, is_us
        raw = mock_raw(ysym) if os.getenv("MOCK") == "1" else yahoo_raw(yahoo_symbol(ysym), target)
        if not any(raw[k]["periods"] for k in ("annual", "quarterly", "balance", "cashflow")): raw = None
        if raw is None and not is_us(ysym) and os.getenv("MOCK") != "1":
            try:
                import screener; raw = screener.raw(ysym)
            except Exception: raw = None
        with _lock:
            if len(_cache) >= MAX_CACHE: _cache.pop(min(_cache, key=lambda k: _cache[k][0]))
            _cache[ysym] = (time.time(), raw)
        return raw

def get(symbol, price):
    from data import to_yahoo, is_us
    from symbols import name_of
    ysym = to_yahoo(symbol); cur = "USD" if is_us(ysym) else "INR"
    raw = raw_for(ysym, cur)
    if not raw: raise NoData()
    adr = is_us(ysym) and bool(raw.get("converted") or "ADR" in (name_of(ysym) or ""))
    out = build(raw, price, cur, adr)
    if not out["tables"]["pl"]["periods"] and not out["tables"]["quarterly"]["periods"]: raise NoData()
    return out

# ---------- helpers ----------
NI = ("Net Income Common Stockholders", "Net Income", "Net Income From Continuing Operation Net Minority Interest",
      "Diluted NI Availto Com Stockholders")
SALES = ("Operating Revenue", "Total Revenue")

def _row(st, *names):
    """Values for the first of these rows, with gaps filled from the others (Yahoo fills rows unevenly)."""
    out = [None] * len(st["periods"])
    for n in names:
        v = st["rows"].get(n)
        if v: out = [o if o is not None else x for o, x in zip(out, v)]
    return out

def _keep(st, *names, last=6):
    """Drop periods where none of the key rows has a value (Yahoo sometimes returns empty columns)."""
    idx = [i for i in range(len(st["periods"])) if any(_row(st, n)[i] is not None for n in names)][-last:]
    return {"periods": [st["periods"][i] for i in idx], "rows": {k: [v[i] for i in idx] for k, v in st["rows"].items()}}

def _div(a, b): return a / b if a is not None and b not in (None, 0) else None
def _sub(a, b): return a - b if a is not None and b is not None else None
def _pct(a, b): return _div(a, b) * 100 if _div(a, b) is not None else None
def _last(v): return v[-1] if v else None
def _d(iso): return date.fromisoformat(iso)
def _label(iso): return _d(iso).strftime("%b %Y")
def _short(iso): d = _d(iso); return f"FY{d.year % 100:02d}" if d.month == 3 else d.strftime("%b %y")
def _cr(v, div=CR): return None if v is None else round(v / div, 2)
def _r(v, n=1): return None if v is None else round(v, n)
def _rx(v): return None if v is None else round(v, 2 if abs(v) < 10 else 1)
def _fmt_cr(v, cur="INR"):
    if cur == "USD":
        a = abs(v)
        return "$" + (f"{a / 1e12:.2f} trillion" if a >= 1e12 else f"{a / 1e9:.2f} billion" if a >= 1e9 else f"{a / 1e6:,.0f} million")
    a = abs(v) / CR
    s = f"{a / 1e5:.2f} lakh crore" if a >= 1e5 else f"{a:,.0f} crore" if a >= 100 else f"{a:,.1f} crore"
    return "₹" + s

def _cagr(st, vals):
    pts = [(p, v) for p, v in zip(st["periods"], vals) if v is not None]
    if len(pts) < 2: return None, 0
    (p0, a), (p1, b) = pts[0], pts[-1]
    yrs = round((_d(p1) - _d(p0)).days / 365.25)
    if yrs < 1 or a <= 0 or b <= 0: return None, yrs
    return ((b / a) ** (1 / yrs) - 1) * 100, yrs

def _table(st, rows, div=CR):
    out = []
    for label, vals, fmt, *strong in rows:
        if all(v is None for v in vals): continue
        conv = [_cr(v, div) for v in vals] if fmt == "cr" else [_r(v, 2 if fmt == "inr" else 1) for v in vals]
        out.append({"label": label, "values": conv, "fmt": fmt, "strong": bool(strong and strong[0])})
    return {"periods": [_label(p) for p in st["periods"]], "rows": out}

# ---------- the main function ----------
def build(raw, price, cur="INR", adr=False):
    """price is in the stock's own currency, and so are the statements (see raw_for).
    adr: a US depositary receipt. One ADR can stand for several shares (TSMC: 5), so ratios built from
    the share price would be off by that factor; they are left out."""
    U = UNITS[cur]; DIV, SYM = U["div"], U["sym"]
    cr = lambda v: _cr(v, DIV)
    big = lambda v: _fmt_cr(v, cur)
    A = _keep(raw["annual"], *SALES, *NI)
    Q = _keep(raw["quarterly"], *SALES, *NI)
    B = _keep(raw["balance"], "Stockholders Equity", "Common Stock Equity", "Total Assets")
    C = _keep(raw["cashflow"], "Operating Cash Flow")

    sales, ni = _row(A, *SALES), _row(A, *NI)
    op = _row(A, "Normalized EBITDA", "EBITDA"); intr = _row(A, "Interest Expense")
    ii, nii = _row(A, "Interest Income"), _row(A, "Net Interest Income")
    fin = _last(op) is None and _last(ii) is not None and bool(_last(sales)) and _last(ii) > .4 * _last(sales)

    # balance sheet, looked up by date so it lines up with the matching year's profit
    eq, debt, assets = _row(B, "Stockholders Equity", "Common Stock Equity"), _row(B, "Total Debt"), _row(B, "Total Assets")
    sh = _row(B, "Ordinary Shares Number", "Share Issued")
    by = lambda vals: dict(zip(B["periods"], vals))
    EQ, DEBT, ASSETS, SH = by(eq), by(debt), by(assets), by(sh)
    shares = next((v for v in reversed(sh) if v), None)

    def pl_rows(st, with_eps):
        s, n = _row(st, *SALES), _row(st, *NI)
        o, i = _row(st, "Normalized EBITDA", "EBITDA"), _row(st, "Interest Expense")
        pbt, tax = _row(st, "Pretax Income"), _row(st, "Tax Provision")
        taxp = [_pct(t, p) if p and p > 0 else None for t, p in zip(tax, pbt)]
        eps = [_div(x, SH.get(p) or shares) for x, p in zip(n, st["periods"])] if with_eps else [None] * len(n)
        one_off = _row(st, "Total Unusual Items")
        one_off = one_off if any(v and abs(v) >= DIV for v in one_off) else [None] * len(n)
        if fin:
            return [("Revenue", s, "cr", True), ("Interest earned", _row(st, "Interest Income"), "cr"), ("Interest paid", i, "cr"),
                    ("Net interest income", _row(st, "Net Interest Income"), "cr", True), ("Profit before tax", pbt, "cr"),
                    ("Tax %", taxp, "pct"), ("Net profit", n, "cr", True), ("Net margin %", [_pct(x, y) for x, y in zip(n, s)], "pct"),
                    (f"EPS ({SYM})", eps, "inr"), ("One-off items", one_off, "cr")]
        return [("Sales", s, "cr", True), ("Expenses", [_sub(x, y) for x, y in zip(s, o)], "cr"), ("Operating profit", o, "cr", True),
                ("OPM %", [_pct(x, y) if y and y > 0 else None for x, y in zip(o, s)], "pct"), ("Interest", i, "cr"),
                ("Depreciation", _row(st, "Reconciled Depreciation", "Depreciation And Amortization In Income Statement"), "cr"),
                ("Profit before tax", pbt, "cr"), ("Tax %", taxp, "pct"), ("Net profit", n, "cr", True), (f"EPS ({SYM})", eps, "inr"),
                ("One-off items", one_off, "cr")]

    tl = _row(B, "Total Liabilities Net Minority Interest")
    bs_rows = [("Equity (net worth)", eq, "cr", True), ("Borrowings", debt, "cr"), ("Other liabilities", [_sub(x, y) for x, y in zip(tl, debt)], "cr"),
               ("Total assets", assets, "cr", True), ("Fixed assets", _row(B, "Net PPE"), "cr"), ("Investments", _row(B, "Investments And Advances"), "cr"),
               ("Cash & equivalents", _row(B, "Cash Cash Equivalents And Short Term Investments", "Cash And Cash Equivalents"), "cr"),
               (f"Book value per share ({SYM})", [_div(e, s) for e, s in zip(eq, sh)], "inr")]
    ocf, capex = _row(C, "Operating Cash Flow"), _row(C, "Capital Expenditure")
    fcf = _row(C, "Free Cash Flow")
    if all(v is None for v in fcf): fcf = [o + c if o is not None and c is not None else None for o, c in zip(ocf, capex)]
    divs = _row(C, "Cash Dividends Paid", "Common Stock Dividend Paid")
    cf_rows = [("Cash from operations", ocf, "cr", True), ("Cash from investing", _row(C, "Investing Cash Flow"), "cr"),
               ("Cash from financing", _row(C, "Financing Cash Flow"), "cr"), ("Capital expenditure", capex, "cr"),
               ("Free cash flow", fcf, "cr", True), ("Dividends paid", divs, "cr")]

    # ---- ratios ----
    ly = A["periods"][-1] if A["periods"] else None
    ni_y, sales_y = _last(ni), _last(sales)
    eq_y = EQ.get(ly) if ly in EQ else _last(eq)
    prev = A["periods"][-2] if len(A["periods"]) > 1 else None
    eq_avg = [e for e in (eq_y, EQ.get(prev)) if e is not None]
    eq_avg = sum(eq_avg) / len(eq_avg) if eq_avg and all(e > 0 for e in eq_avg) else None
    debt_y = DEBT.get(ly) if ly in DEBT else _last(debt)
    ttm, ttm_note = _ttm(Q), "last 4 quarters"
    if ttm is None: ttm, ttm_note = ni_y, "last year"
    mcap = price * shares if price and shares and not adr else None
    roe = _pct(ni_y, eq_avg) if eq_avg else None
    de = _div(debt_y, eq_y) if eq_y and eq_y > 0 else None
    ebit = _last(_row(A, "EBIT", "Operating Income"))
    roce = _pct(ebit, eq_y + (debt_y or 0)) if eq_y and eq_y > 0 and not fin else None
    roa = _pct(ni_y, ASSETS.get(ly) or _last(assets)) if fin else None
    div_y = abs(_last(divs)) if _last(divs) else None
    opm_y = _pct(_last(op), sales_y) if sales_y and sales_y > 0 else None
    ratios = [
        {"label": "Market cap", "value": cr(mcap), "fmt": "mcap", "hint": "Share price × shares"},
        {"label": "P/E", "value": _rx(_div(mcap, ttm)) if ttm and ttm > 0 else None, "fmt": "x",
         "hint": f"Price ÷ profit, {ttm_note}" if ttm and ttm > 0 else "No profit to compare"},
        {"label": "Price / book", "value": _rx(_div(mcap, eq_y)) if eq_y and eq_y > 0 else None, "fmt": "x", "hint": "Price ÷ net worth"},
        {"label": "Dividend yield", "value": _r(_pct(div_y, mcap), 2), "fmt": "pct", "hint": "Last year's dividends ÷ market cap"},
        {"label": "ROE", "value": _r(roe), "fmt": "pct", "hint": "Profit ÷ shareholders' money"},
    ]
    if adr:
        for r in ratios[:4]: r["hint"] = "Not shown for ADRs: one ADR can stand for several shares"
    if fin:
        ratios += [{"label": "ROA", "value": _r(roa, 2), "fmt": "pct", "hint": "Profit ÷ total assets"},
                   {"label": "Net margin", "value": _r(_pct(ni_y, sales_y)), "fmt": "pct", "hint": "Profit ÷ revenue"},
                   {"label": "Equity / assets", "value": _r(_pct(eq_y, ASSETS.get(ly) or _last(assets))), "fmt": "pct", "hint": "How much of the book is own money"}]
    else:
        ratios += [{"label": "ROCE", "value": _r(roce), "fmt": "pct", "hint": "Operating profit ÷ equity + debt"},
                   {"label": "Debt / equity", "value": _r(de, 2), "fmt": "x", "hint": "Borrowings ÷ net worth"},
                   {"label": "Operating margin", "value": _r(opm_y), "fmt": "pct", "hint": "Operating profit ÷ sales"}]

    # ---- growth ----
    s_cagr, s_yrs = _cagr(A, sales)
    p_cagr, p_yrs = _cagr(A, ni)
    src = raw.get("source", "Yahoo"); half = bool(raw.get("half_yearly")); qw = "half-year" if half else "quarter"
    q_sales, q_profit, q_prev_profit = _yoy(Q, *SALES), None, None
    qn = _row(Q, *NI); j = _year_ago(Q)
    if j is not None and qn[-1] is not None and qn[j] is not None:
        q_prev_profit = qn[j]; q_profit = _pct(qn[-1] - qn[j], abs(qn[j])) if qn[j] else None

    score, pros, cons = [], [], []
    word = "Revenue" if fin else "Sales"
    # growth
    if s_cagr is None:
        none = not any(v for v in sales)
        score.append({"area": "Growth", "grade": "weak" if none else "na", "note": f"No {word.lower()} recorded" if none else f"Not enough {word.lower()} history"})
    else:
        g = "good" if s_cagr >= 12 else "ok" if s_cagr >= 5 else "weak"
        score.append({"area": "Growth", "grade": g, "note": f"{word} {'grew' if s_cagr >= 0 else 'fell'} {abs(s_cagr):.0f}% a year over {s_yrs} years"})
        if s_cagr >= 12: pros.append(f"{word} grew {s_cagr:.0f}% a year over {s_yrs} years")
        elif s_cagr < 3: cons.append(f"{word} {'grew only' if s_cagr >= 0 else 'fell'} {abs(s_cagr):.0f}% a year over {s_yrs} years")
    if p_cagr is not None and p_cagr >= 15: pros.append(f"Profit grew {p_cagr:.0f}% a year over {p_yrs} years")
    elif p_cagr is not None and p_cagr < 0: cons.append(f"Profit fell {abs(p_cagr):.0f}% a year over {p_yrs} years")
    # profitability
    if eq_y is not None and eq_y <= 0:
        score.append({"area": "Profitability", "grade": "weak", "note": "Net worth is negative"})
    elif ni_y is not None and ni_y < 0:
        score.append({"area": "Profitability", "grade": "weak", "note": f"Loss of {big(ni_y)} last year"})
    elif roe is None: score.append({"area": "Profitability", "grade": "na", "note": "Not enough data"})
    else:
        g = "good" if roe >= 15 else "ok" if roe >= 10 else "weak"
        score.append({"area": "Profitability", "grade": g, "note": f"Return on equity {roe:.0f}%"})
        if roe >= 15: pros.append(f"Good return on equity: {roe:.0f}%")
        elif roe < 10: cons.append(f"Low return on equity: {roe:.0f}%")
    if ni_y is not None and ni_y < 0: cons.append(f"Made a loss of {big(ni_y)} last year")
    # balance sheet
    if eq_y is not None and eq_y <= 0:
        score.append({"area": "Balance sheet", "grade": "weak", "note": "Liabilities are bigger than assets"})
        cons.append("Negative net worth: the company owes more than it owns")
    elif fin:
        ea = _pct(eq_y, ASSETS.get(ly) or _last(assets))
        if ea is None: score.append({"area": "Balance sheet", "grade": "na", "note": "Not enough data"})
        else: score.append({"area": "Balance sheet", "grade": "good" if ea >= 12 else "ok" if ea >= 8 else "weak",
                            "note": f"Own money is {ea:.0f}% of assets"})
    elif de is None: score.append({"area": "Balance sheet", "grade": "na", "note": "Not enough data"})
    else:
        score.append({"area": "Balance sheet", "grade": "good" if de <= .3 else "ok" if de <= 1 else "weak",
                      "note": "Almost no debt" if de < .1 else f"Debt is {de:.1f}× net worth"})
        if de < .1: pros.append("Almost debt-free")
        elif de > 1: cons.append(f"High debt: {de:.1f}× net worth")
        cover = _div(ebit, _last(intr)) if _last(intr) and _last(intr) > 0 else None
        if cover is not None and cover < 2: cons.append(f"Operating profit covers interest only {max(cover, 0):.1f} times")
    # cash flow (lenders' operating cash flow swings with their loan book, so judge profit trend instead)
    if fin:
        up = sum(1 for a, b in zip(ni, ni[1:]) if a is not None and b is not None and b > a); n = sum(1 for a, b in zip(ni, ni[1:]) if a is not None and b is not None)
        if n: score.append({"area": "Profit trend", "grade": "good" if up == n else "ok" if up * 2 >= n else "weak", "note": f"Profit rose in {up} of {n} years"})
        else: score.append({"area": "Profit trend", "grade": "na", "note": "Not enough history"})
    else:
        pairs = [(o, n_) for o, n_ in zip(ocf, [dict(zip(A["periods"], ni)).get(p) for p in C["periods"]]) if o is not None]
        if not pairs: score.append({"area": "Cash flow", "grade": "na", "note": "Not enough data"})
        else:
            pos = sum(1 for o, _ in pairs if o > 0); prof = sum(n_ for _, n_ in pairs if n_ is not None)
            conv = _div(sum(o for o, _ in pairs), prof) if prof > 0 else None
            g = "good" if pos == len(pairs) and (conv is None or conv >= .8) else "ok" if pos * 2 >= len(pairs) else "weak"
            note = (f"Business brought in cash in all {pos} years" if g == "good" else
                    f"Brought in cash every year, but only {conv * 100:.0f}% of reported profit" if pos == len(pairs) else
                    f"Business brought in cash in {pos} of {len(pairs)} years")
            score.append({"area": "Cash flow", "grade": g, "note": note})
            if all(f is not None and f > 0 for f in fcf) and fcf: pros.append(f"Positive free cash flow in all {len(fcf)} years")
            if ocf and ocf[-1] is not None and ocf[-1] < 0: cons.append("Day-to-day business used more cash than it brought in last year")
    if not fin and len(A["periods"]) >= 3:
        o = [_pct(x, y) if y and y > 0 else None for x, y in zip(op, sales)]
        if o[0] is not None and o[-1] is not None and o[-1] < o[0] - 3: cons.append(f"Operating margin fell from {o[0]:.0f}% to {o[-1]:.0f}%")
    if div_y and ni_y and ni_y > 0 and div_y / ni_y >= .25: pros.append(f"Pays out {div_y / ni_y * 100:.0f}% of profit as dividends")
    if q_profit is not None and q_prev_profit and q_prev_profit > 0:
        if q_profit >= 15: pros.append(f"Latest {qw} profit up {q_profit:.0f}% on a year ago")
        elif q_profit <= -15: cons.append(f"Latest {qw} profit down {abs(q_profit):.0f}% on a year ago")
    if q_sales is not None and q_sales <= -10: cons.append(f"Latest {qw} {word.lower()} down {abs(q_sales):.0f}% on a year ago")
    one = _last(_row(A, "Total Unusual Items")); pbt_y = _last(_row(A, "Pretax Income"))
    if one and pbt_y and abs(one) > .2 * abs(pbt_y) and abs(one) >= DIV:
        cons.append(f"Last year's profit includes one-off {'gains' if one > 0 else 'losses'} of {big(abs(one))}")

    tables = {"quarterly": _table(Q, pl_rows(Q, False), DIV), "pl": _table(A, pl_rows(A, True), DIV), "bs": _table(B, bs_rows, DIV),
              "cf": _table(C, cf_rows, DIV)}
    for key, st, stale in (("quarterly", Q, 200), ("pl", A, 550)):
        p = st["periods"]; notes = []
        if p and (date.today() - _d(p[-1])).days > stale: notes.append(f"{src}'s latest figures for this company are from {_label(p[-1])}.")
        if key == "quarterly" and not half and any((_d(b) - _d(a)).days > 100 for a, b in zip(p, p[1:])): notes.append(f"Some quarters are missing from {src}'s data.")
        if notes: tables[key]["note"] = " ".join(notes)
    if half: tables["quarterly"]["title"] = "Half-yearly"
    conv = raw.get("converted")
    return {"source": src, "half_yearly": half, "kind": "financial" if fin else "company", "price": price, "unit": {"cur": cur, "sym": SYM, "label": U["label"]},
            "note": f"This company reports to Yahoo in {conv['from']}. Amounts are converted at today's rate of {SYM}{conv['rate']:,.{2 if conv['rate'] >= 1 else 4}f} per {conv['from']}." if conv else None,
            "as_of": _label(ly) if ly else None, "latest_quarter": _label(Q["periods"][-1]) if Q["periods"] else None, "latest_label": f"latest {qw}",
            "ratios": ratios, "score": score, "pros": pros[:5], "cons": cons[:5],
            "growth": {"sales_cagr": _r(s_cagr), "profit_cagr": _r(p_cagr), "years": s_yrs, "q_sales_yoy": _r(q_sales), "q_profit_yoy": _r(q_profit)},
            "charts": {"labels": [_short(p) for p in A["periods"]], "sales": [cr(v) for v in sales], "profit": [cr(v) for v in ni]},
            "tables": tables}

def _ttm(Q):
    """Profit over the last four quarters, if Yahoo has four back-to-back quarters."""
    n = _row(Q, *NI); p = Q["periods"]
    if len(p) < 4 or any(v is None for v in n[-4:]): return None
    gaps = [(_d(b) - _d(a)).days for a, b in zip(p[-4:], p[-3:])]
    return sum(n[-4:]) if all(80 <= g <= 100 for g in gaps) else None

def _year_ago(Q):
    if not Q["periods"]: return None
    last = _d(Q["periods"][-1])
    return next((i for i, p in enumerate(Q["periods"]) if 330 <= (last - _d(p)).days <= 400), None)

def _yoy(Q, *names):
    v = _row(Q, *names); j = _year_ago(Q)
    if j is None or v[-1] is None or not v[j] or v[j] <= 0: return None
    return (v[-1] / v[j] - 1) * 100
