"""Company financials from Screener.in, for Indian companies Yahoo has no figures for (mostly SME stocks).

Reads the public company page (https://www.screener.in/company/SYMBOL/) and turns its tables into the
same shape as Yahoo's statements, so fundamentals.build() works on either. Screener shows amounts in
₹ crore; they are converted to rupees here. SME companies report every six months, so their
"quarterly" table is half-yearly.

Kept light on Screener: at most one request every few seconds across the whole site, pages cached
for a day by fundamentals.raw_for, and no retries or workarounds if Screener refuses.
"""
import calendar, html, re, threading, time
from datetime import date

CR = 1e7
BASE = "https://www.screener.in/company/{}/"
HEADERS = {"User-Agent": "PaperTrader/1.0 (free educational paper-trading site)", "Accept": "text/html"}
GAP = 3.0                                   # seconds between requests to Screener, site-wide
_lock, _last = threading.Lock(), [0.0]


def page_symbol(ysym):
    """'APRAMEYA-SM.NS' -> 'APRAMEYA', 'TCS.BO' -> 'TCS'. None for anything that isn't an Indian stock."""
    m = re.fullmatch(r"([A-Z0-9&_-]+?)(?:-SM|-ST|-BE|-BZ)?\.(NS|BO)", ysym or "")
    return m.group(1) if m else None


def fetch(sym):
    import httpx
    with _lock:                             # one request at a time, spaced out
        wait = _last[0] + GAP - time.time()
        if wait > 0: time.sleep(wait)
        try:
            r = httpx.get(BASE.format(sym), headers=HEADERS, timeout=15, follow_redirects=True)
        finally:
            _last[0] = time.time()
    return r.text if r.status_code == 200 else None


def _text(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def _cell(s):
    s = s.replace(",", "").replace("%", "").strip()
    try: return float(s)
    except ValueError: return None


def _iso(label):
    """'Mar 2026' -> '2026-03-31'."""
    try: m, y = label.split(); mi = list(calendar.month_abbr).index(m); y = int(y)
    except (ValueError, IndexError): return None
    return date(y, mi, calendar.monthrange(y, mi)[1]).isoformat()


def _section(page, sid):
    """{'title', 'periods': [ISO], 'rows': {label: [numbers]}} for one table, without TTM columns."""
    m = re.search(r'<section id="%s".*?</section>' % sid, page, re.S)
    if not m: return None
    sec = m.group(0); t = re.search(r"<table.*?</table>", sec, re.S)
    if not t: return None
    title = re.search(r"<h2>(.*?)</h2>", sec, re.S)
    trs = [[_text(c) for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S)] for tr in re.findall(r"<tr.*?</tr>", t.group(0), re.S)]
    if not trs: return None
    keep = [(i, _iso(h)) for i, h in enumerate(trs[0]) if i and _iso(h)]
    rows = {}
    for tr in trs[1:]:
        if not tr: continue
        label = re.sub(r"\s*\+$", "", tr[0]).strip()
        rows[label] = [_cell(tr[i]) if i < len(tr) else None for i, _ in keep]
    return {"title": _text(title.group(1)) if title else "", "periods": [p for _, p in keep], "rows": rows}


def _get(st, *names):
    for n in names:
        for k, v in st["rows"].items():
            if k.lower().startswith(n.lower()): return v
    return [None] * len(st["periods"])


def _rs(v): return [x * CR if x is not None else None for x in v]
def _add(a, b): return [x + y if x is not None and y is not None else None for x, y in zip(a, b)]
def _subl(a, b): return [x - y if x is not None and y is not None else None for x, y in zip(a, b)]


def _pl(st):
    if not st: return {"periods": [], "rows": {}}
    sales, op = _get(st, "Sales", "Revenue"), _get(st, "Operating Profit", "Financing Profit")
    intr, pbt, net = _get(st, "Interest"), _get(st, "Profit before tax"), _get(st, "Net Profit")
    taxp = _get(st, "Tax %")
    rows = {"Operating Revenue": _rs(sales), "Normalized EBITDA": _rs(op), "Interest Expense": _rs(intr),
            "Reconciled Depreciation": _rs(_get(st, "Depreciation")), "Pretax Income": _rs(pbt),
            "Tax Provision": _rs([p * t / 100 if p is not None and t is not None else None for p, t in zip(pbt, taxp)]),
            "EBIT": _rs(_add(pbt, intr)), "Net Income Common Stockholders": _rs(net)}
    payout = _get(st, "Dividend Payout")
    if any(payout): rows["Cash Dividends Paid"] = _rs([-n * p / 100 if n is not None and p is not None and n > 0 else None for n, p in zip(net, payout)])
    return {"periods": st["periods"], "rows": rows}


def parse(page):
    """Statements in fundamentals' format, or None if the page has no figures."""
    q, a, b, c = (_section(page, s) for s in ("quarters", "profit-loss", "balance-sheet", "cash-flow"))
    annual = _pl(a)
    divs = annual["rows"].pop("Cash Dividends Paid", None)
    face = re.search(r"Face Value\s*</span>.*?<span class=\"number\">([\d.,]+)</span>", page, re.S)
    face = _cell(face.group(1)) if face else None
    bal = {"periods": [], "rows": {}}
    if b:
        cap, res = _get(b, "Equity Capital"), _get(b, "Reserves")
        eq = _add(cap, res); total = _get(b, "Total Liabilities")
        bal = {"periods": b["periods"], "rows": {
            "Stockholders Equity": _rs(eq), "Total Debt": _rs(_get(b, "Borrowings")),
            "Total Liabilities Net Minority Interest": _rs(_subl(total, eq)), "Total Assets": _rs(_get(b, "Total Assets")),
            "Net PPE": _rs(_get(b, "Fixed Assets")), "Investments And Advances": _rs(_get(b, "Investments"))}}
        if face: bal["rows"]["Ordinary Shares Number"] = [x * CR / face if x is not None else None for x in cap]
    cf = {"periods": [], "rows": {}}
    if c:
        ocf, fcf = _get(c, "Cash from Operating"), _get(c, "Free Cash Flow")
        cf = {"periods": c["periods"], "rows": {
            "Operating Cash Flow": _rs(ocf), "Investing Cash Flow": _rs(_get(c, "Cash from Investing")),
            "Financing Cash Flow": _rs(_get(c, "Cash from Financing")), "Free Cash Flow": _rs(fcf),
            "Capital Expenditure": _rs(_subl(fcf, ocf))}}
        if divs:                            # line the dividend estimate up with the cash-flow years
            d = dict(zip(annual["periods"], divs)); cf["rows"]["Cash Dividends Paid"] = [d.get(p) for p in c["periods"]]
    raw = {"annual": annual, "quarterly": _pl(q), "balance": bal, "cashflow": cf, "source": "Screener.in",
           "half_yearly": bool(q and "half" in q["title"].lower())}
    if not any(raw[k]["periods"] for k in ("annual", "quarterly", "balance", "cashflow")): return None
    return raw


def raw(ysym):
    sym = page_symbol(ysym)
    if not sym: return None
    page = fetch(sym)
    return parse(page) if page else None
