"""Stock search.

Every company listed on NSE (main board and SME) comes from NSE's official lists, saved in
symbols_nse.csv (rebuild it with `python scripts/update_symbols.py`). Companies listed only on
BSE, and listings newer than that file, are found through Yahoo's search when the local list has
few matches. Any valid ticker can still be typed by hand.
"""
import csv, os, re, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))

# Shown first when several stocks match equally well, e.g. "tata" lists TCS before TATAINVEST.
POPULAR = """RELIANCE TCS HDFCBANK INFY ICICIBANK SBIN ITC BHARTIARTL LT KOTAKBANK AXISBANK HINDUNILVR
BAJFINANCE BAJAJFINSV MARUTI SUNPHARMA TITAN ASIANPAINT NTPC POWERGRID ONGC COALINDIA TMPV TMCV TATASTEEL
JSWSTEEL HCLTECH WIPRO TECHM ULTRACEMCO NESTLEIND M&M ADANIENT ADANIPORTS BAJAJ-AUTO EICHERMOT HEROMOTOCO
DRREDDY CIPLA DIVISLAB BRITANNIA GRASIM HINDALCO INDUSINDBK APOLLOHOSP SBILIFE HDFCLIFE BPCL TATACONSUM
ETERNAL PAYTM IRCTC YESBANK IDEA SUZLON HAL BEL VEDL PNB BANKBARODA DMART PIDILITIND""".split()
RANK = {s: i for i, s in enumerate(POPULAR)}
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
            name = _clean(r["name"]); sme = r["series"].strip().upper() in SME_SERIES
            tsym = sym + "-SM" if sme and not sym.endswith("-SM") else sym     # the ticker we trade it under
            out.append((tsym, name, sme, _norm(name), sym))
    return out

STOCKS = _load()
BY_SYM = {sym: (sym, name, sme) for sym, name, sme, _, _ in STOCKS}

def _entry(sym, name, sme):
    # Main-board NSE companies are nearly always on BSE too, under the same ticker on Yahoo.
    return {"symbol": sym, "name": name, "nse": True, "bse": not sme, "sme": sme}

def local(q, limit=10):
    Q = q.strip().upper(); qs = re.sub(r"\s+", "", Q); qn = _norm(Q)
    if not qs: return []
    hits = []
    for sym, name, sme, nn, base in STOCKS:
        if qs in (sym, base): score = 0
        elif sym.startswith(qs) or (qn and nn.startswith(qn)): score = 1
        elif qn and (" " + qn) in (" " + nn): score = 2      # a word in the name starts with the query
        elif qs in sym or (qn and qn in nn): score = 3
        else: continue
        hits.append((score, RANK.get(sym, 999), sme, len(sym), sym, name))
    hits.sort()
    return [_entry(sym, name, sme) for _, _, sme, _, sym, name in hits[:limit]]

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
        have = {r["symbol"]: r for r in res}
        for r in yahoo(q):
            if r["symbol"] in have: continue
            if r["symbol"] in BY_SYM:            # on NSE's list too: keep its official name
                r = {**_entry(*BY_SYM[r["symbol"]]), "bse": r["bse"] or not BY_SYM[r["symbol"]][2]}
            res.append(r); have[r["symbol"]] = r
    return res[:limit]
