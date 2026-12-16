"""Rebuild the stock lists used by search.

    python scripts/update_symbols.py          # both lists
    python scripts/update_symbols.py nse      # only symbols_nse.csv
    python scripts/update_symbols.py us       # only symbols_us.csv

Sources (official, public, no login needed):
  NSE main board: https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv
  NSE SME (Emerge): https://nsearchives.nseindia.com/emerge/corporates/content/SME_EQUITY_L.csv
  US (Nasdaq Trader symbol directory, every stock and ETF listed on a US exchange):
    https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt
    https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt
Companies listed only on BSE are found at search time through Yahoo, see symbols.py.
"""
import csv, io, os, re, sys, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NSE_SOURCES = [
    "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv",
    "https://nsearchives.nseindia.com/emerge/corporates/content/SME_EQUITY_L.csv",
]
NSE_ETFS = "https://nsearchives.nseindia.com/content/equities/eq_etfseclist.csv"   # ETFs, index funds included
US_SOURCES = {
    "nasdaq": "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt",
    "other": "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt",
}
US_EXCHANGES = {"A": "NYSE American", "N": "NYSE", "P": "NYSE Arca", "Z": "Cboe", "V": "IEX", "M": "NYSE Chicago", "F": "TXSE"}

def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "papertrader-symbol-update/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8-sig")

def write(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n"); w.writerow(header); w.writerows(rows)
    print(f"Wrote {len(rows)} symbols to {path}")

# ---------- NSE ----------
def nse_rows(text):
    for r in csv.DictReader(io.StringIO(text)):
        r = {(k or "").strip().upper().replace(" ", "_"): (v or "").strip() for k, v in r.items()}
        if r.get("SYMBOL") and r.get("NAME_OF_COMPANY"):
            yield r["SYMBOL"].upper(), " ".join(r["NAME_OF_COMPANY"].split()), r.get("SERIES", "").upper()

def etf_rows(text):
    """NIFTYBEES -> 'Nifty 50 ETF'. NSE's 'Underlying Asset' is either the index ('Nifty 50') or the fund's full name."""
    for r in csv.DictReader(io.StringIO(text)):
        r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
        sym, und = r.get("symbol", "").upper(), " ".join(r.get("underlying asset", "").split())
        if not sym or not und: continue
        yield sym, und if re.search(r"\b(etf|bees|fund)\b", und, re.I) else f"{und} ETF"

def nse():
    out = {}
    for url in NSE_SOURCES:
        got = list(nse_rows(fetch(url)))
        if not got: sys.exit(f"No rows in {url}; NSE may have changed the file format.")
        for sym, name, series in got: out.setdefault(sym, (name, series))
    etfs = list(etf_rows(fetch(NSE_ETFS)))
    if len(etfs) < 100: sys.exit(f"Only {len(etfs)} ETFs in {NSE_ETFS}; NSE may have changed the file format.")
    for sym, name in etfs: out.setdefault(sym, (name, "ETF"))
    if len(out) < 1000: sys.exit(f"Only {len(out)} NSE symbols downloaded; not overwriting the list.")
    write(os.path.join(ROOT, "symbols_nse.csv"), ["symbol", "name", "series"], [[s, *out[s]] for s in sorted(out)])

# ---------- US ----------
SKIP_NAME = re.compile(r"\b(warrants?|rights?|units?|notes?|debentures?|preferred|pfd|due|senior|contingent value|certificates?|"
                       r"strats|mortgage bonds|asset-backed)\b", re.I)
SUFFIX = re.compile(r"\s+(class [A-Z]\s+)?(common stock|ordinary shares?|common shares?|capital stock|shares of beneficial interest|"
                    r"subordinate voting shares|american depositary shares?|american depository shares?|depositary shares?|ads|adr)\b.*$", re.I)

def us_name(raw, etf):
    """'Alphabet Inc. - Class A Common Stock' -> 'Alphabet Inc. (Class A)'; ADRs are marked (ADR)."""
    n = raw.split(" - ")[0].strip() if " - " in raw else raw.strip()
    if etf: return " ".join(n.split())
    cls = re.search(r"\bClass ([A-Z])\b", raw)
    adr = re.search(r"american deposit(a|o)ry|\bADS\b|\bADR\b", raw, re.I)
    n = SUFFIX.sub("", n).strip(" ,") or n
    n = re.sub(r"\s+(\(new\)|new)$", "", n, flags=re.I)
    if n.endswith(" (The)"): n = "The " + n[:-6]                                    # 'Coca-Cola Company (The)
    extra = [f"Class {cls.group(1)}"] if cls else []
    if adr: extra.append("ADR")
    return " ".join(n.split()) + (f" ({', '.join(extra)})" if extra else "")

def us_rows(text, kind):
    for r in csv.DictReader(io.StringIO(text), delimiter="|"):
        sym = (r.get("Symbol") or r.get("ACT Symbol") or "").strip().upper()
        if not sym or r.get("Test Issue", "N").strip() == "Y" or sym.startswith("FILE CREATION"): continue
        etf = (r.get("ETF") or "N").strip() == "Y"
        raw = " ".join((r.get("Security Name") or "").split())
        if "$" in sym or not re.match(r"^[A-Z0-9]+(\.[A-E])?$", sym): continue    # preferreds, units, warrants, rights
        if not etf and SKIP_NAME.search(raw): continue
        exch = "NASDAQ" if kind == "nasdaq" else US_EXCHANGES.get((r.get("Exchange") or "").strip(), "US")
        yield sym.replace(".", "-"), us_name(raw, etf), exch, "Y" if etf else "N"   # Yahoo writes BRK.B as BRK-B

def us():
    out = {}
    for kind, url in US_SOURCES.items():
        got = list(us_rows(fetch(url), kind))
        if not got: sys.exit(f"No rows in {url}; Nasdaq may have changed the file format.")
        for sym, *rest in got: out.setdefault(sym, rest)
    if len(out) < 5000: sys.exit(f"Only {len(out)} US symbols downloaded; not overwriting the list.")
    write(os.path.join(ROOT, "symbols_us.csv"), ["symbol", "name", "exchange", "etf"], [[s, *out[s]] for s in sorted(out)])

if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    if which in ("nse", "all"): nse()
    if which in ("us", "all"): us()
