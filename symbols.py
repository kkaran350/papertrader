"""Stock search.

Every company listed on NSE (main board and SME) comes from NSE's official lists, saved in
symbols_nse.csv. Every stock and ETF listed in the US comes from Nasdaq's symbol directory, saved in
symbols_us.csv. Rebuild both with `python scripts/update_symbols.py`. Companies listed only on
BSE, and listings newer than those files, are found through Yahoo's search when the local lists have
few matches. Any valid ticker can still be typed by hand.
"""
import csv, os, re, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))

# Shown first when several stocks match equally well, e.g. "tata" lists TCS before TATAINVEST.
POPULAR = """RELIANCE TCS HDFCBANK INFY ICICIBANK SBIN ITC BHARTIARTL LT KOTAKBANK AXISBANK HINDUNILVR
BAJFINANCE BAJAJFINSV MARUTI SUNPHARMA TITAN ASIANPAINT NTPC POWERGRID ONGC COALINDIA TMPV TMCV TATASTEEL
JSWSTEEL HCLTECH WIPRO TECHM ULTRACEMCO NESTLEIND M&M ADANIENT ADANIPORTS BAJAJ-AUTO EICHERMOT HEROMOTOCO
DRREDDY CIPLA DIVISLAB BRITANNIA GRASIM HINDALCO INDUSINDBK APOLLOHOSP SBILIFE HDFCLIFE BPCL TATACONSUM
ETERNAL PAYTM IRCTC YESBANK IDEA SUZLON HAL BEL VEDL PNB BANKBARODA DMART PIDILITIND
NIFTYBEES GOLDBEES BANKBEES JUNIORBEES SILVERBEES MON100 MAFANG ITBEES CPSEETF SETFNIF50 LIQUIDBEES""".split()
RANK = {s: i for i, s in enumerate(POPULAR)}
POPULAR_US = """AAPL MSFT NVDA GOOGL AMZN META TSLA BRK-B AVGO JPM V MA NFLX AMD INTC ORCL CRM ADBE KO PEP WMT COST
DIS NKE MCD BA JNJ PFE UNH XOM CVX BAC WFC GS MS UBER ABNB PLTR SHOP PYPL QCOM TXN IBM CSCO MU ASML TSM BABA
SPY QQQ VOO VTI IVV DIA INFY WIT HDB IBN RDY MMYT""".split()
US_RANK = {s: i for i, s in enumerate(POPULAR_US)}
ALIASES = {"GOOGL": "Google", "GOOG": "Google", "META": "Facebook Instagram WhatsApp", "TSM": "TSMC", "BRK-B": "Class B",
           "BRK-A": "Class A", "SPY": "S&P 500 index", "VOO": "S&P 500 index", "IVV": "S&P 500 index", "QQQ": "Nasdaq 100 index",
           "DIA": "Dow Jones index", "XOM": "Exxon"}     # extra words people search for
SME_SERIES = {"SM", "ST", "SZ"}          # NSE Emerge: traded on NSE only, and Yahoo lists them as "<SYMBOL>-SM"
TICKER = re.compile(r"^[A-Z0-9&\-]{1,20}$")

def _norm(s):                            # "Mahindra & Mahindra Ltd." -> "MAHINDRA & MAHINDRA LTD"
    return " ".join(re.sub(r"[^A-Z0-9&]+", " ", s.upper()).split())

def _clean(name):                        # drop the trailing "Limited" / "Ltd" every name has
    return re.sub(r"[\s,.]+(limited|ltd)\.?$", "", name.strip(), flags=re.I) or name.strip()

def _load():
    path = os.path.join(HERE, "symbols_nse.csv")
    out = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            sym = r["symbol"].strip().upper()
            if not TICKER.match(sym): continue
            name = _clean(r["name"]); series = r["series"].strip().upper(); sme = series in SME_SERIES
            tsym = sym + "-SM" if sme and not sym.endswith("-SM") else sym     # the ticker we trade it under
            if series == "ETF": ETFS.add(tsym)
            # ETFs can be found as "index fund" too
            out.append((tsym, name, sme, _norm(name + (" ETF INDEX FUND" if series == "ETF" else "")), sym))
    return out

ETFS = set()                             # NSE ETFs and index funds (series ETF in symbols_nse.csv)
STOCKS = _load()
BY_SYM = {sym: (sym, name, sme) for sym, name, sme, _, _ in STOCKS}

def _load_us():
    path = os.path.join(HERE, "symbols_us.csv")
    if not os.path.exists(path): return []
    with open(path, newline="", encoding="utf-8") as f:
        rows = [(r["symbol"].strip().upper(), r["name"].strip(), r["exchange"], r["etf"] == "Y") for r in csv.DictReader(f)]
    return [(sym, name, exch, etf, _norm(ALIASES.get(sym, "") + " " + name)) for sym, name, exch, etf in rows if TICKER.match(sym)]

US_STOCKS = _load_us()
US_BY_SYM = {sym: (sym, name, exch, etf) for sym, name, exch, etf, _ in US_STOCKS}

def _us_entry(sym, name, exch, etf):
    return {"symbol": sym, "name": name, "nse": False, "bse": False, "sme": False, "us": True, "exchange": exch, "etf": etf}

def name_of(symbol):
    """Company name for one of our symbols ('RELIANCE.NS', 'AAPL.US'), or None."""
    s = symbol.upper()
    if s.endswith(".US"): return (US_BY_SYM.get(s[:-3]) or (None, None))[1]
    b = s.split(":")[-1].removesuffix(".NS").removesuffix(".BO")
    return (BY_SYM.get(b) or BY_SYM.get(b + "-SM") or (None, None))[1]

def _entry(sym, name, sme):
    # Main-board NSE companies are nearly always on BSE too, under the same ticker on Yahoo.
    etf = sym in ETFS                    # ETFs: their BSE tickers usually differ, so offer NSE only
    return {"symbol": sym, "name": name, "nse": True, "bse": not sme and not etf, "sme": sme, "etf": etf}

def _score(qs, qn, sym, nn, base=None):
    if qs in (sym, base): return 0
    if sym.startswith(qs) or (qn and nn.startswith(qn)): return 1
    if qn and (" " + qn) in (" " + nn): return 2               # a word in the name starts with the query
    if qs in sym or (qn and qn in nn): return 3
    return None

def local(q, limit=10):
    """Indian and US matches together, best first. On a tie the Indian listing comes first."""
    Q = q.strip().upper(); qs = re.sub(r"\s+", "", Q); qn = _norm(Q)
    if not qs: return []
    hits = []
    for sym, name, sme, nn, base in STOCKS:
        score = _score(qs, qn, sym, nn, base)
        if score is not None: hits.append((score, RANK.get(sym, 999), 0, sme or sym in ETFS, len(sym), sym, lambda a=(sym, name, sme): _entry(*a)))
    for sym, name, exch, etf, nn in US_STOCKS:
        score = _score(qs, qn, sym, nn)
        if score is not None: hits.append((score, US_RANK.get(sym, 999), 1, etf, len(sym), sym, lambda a=(sym, name, exch, etf): _us_entry(*a)))
    hits.sort(key=lambda h: h[:6])
    return [h[6]() for h in hits[:limit]]

# ---------- Yahoo fallback: BSE-only companies and brand-new listings ----------
_cache, _lock = {}, threading.Lock()
YAHOO_TTL = 1800

def yahoo(q):
    key = q.strip().lower()
    with _lock:
        c = _cache.get(key)
        if c and time.time() - c[0] < YAHOO_TTL: return c[1]
    out = {}
    try:
        import yfinance as yf
        found = yf.Search(q, max_results=10, news_count=0, lists_count=0, include_cb=False, recommended=0,
                          enable_fuzzy_query=False, timeout=4, raise_errors=False).quotes or []
    except Exception:
        return []                        # search still works from the local list; don't cache the failure
    for x in found:
        m = re.match(r"^([A-Z0-9&\-]{1,20})\.(NS|BO)$", str(x.get("symbol", "")).upper())
        if not m or x.get("quoteType") != "EQUITY": continue
        sym, ex = m.groups()
        e = out.setdefault(sym, {"symbol": sym, "name": _clean(x.get("longname") or x.get("shortname") or sym),
                                 "nse": False, "bse": False, "sme": sym.endswith("-SM")})
        e["nse" if ex == "NS" else "bse"] = True
    res = list(out.values())
    with _lock:
        if len(_cache) > 2000: _cache.clear()
        _cache[key] = (time.time(), res)
    return res

def search(q, limit=10, online=True):
    res = local(q, limit)
    if online and len(res) < limit and len(q.strip()) >= 3:
        have = {r["symbol"]: r for r in res if not r.get("us")}
        for r in yahoo(q):
            if r["symbol"] in have: continue
            if r["symbol"] in BY_SYM:            # on NSE's list too: keep its official name
                r = {**_entry(*BY_SYM[r["symbol"]]), "bse": r["bse"] or not BY_SYM[r["symbol"]][2]}
            res.append(r); have[r["symbol"]] = r
    return res[:limit]
