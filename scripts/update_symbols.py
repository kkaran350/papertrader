"""Rebuild symbols_nse.csv from NSE's official lists of every listed equity.

    python scripts/update_symbols.py

Sources (published by NSE, no login needed):
  main board: https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv
  SME (Emerge): https://nsearchives.nseindia.com/emerge/corporates/content/SME_EQUITY_L.csv
Companies listed only on BSE are found at search time through Yahoo, see symbols.py.
"""
import csv, io, os, sys, urllib.request

SOURCES = [
    "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv",
    "https://nsearchives.nseindia.com/emerge/corporates/content/SME_EQUITY_L.csv",
]
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "symbols_nse.csv")

def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "papertrader-symbol-update/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8-sig")

def rows(text):
    for r in csv.DictReader(io.StringIO(text)):
        r = {(k or "").strip().upper().replace(" ", "_"): (v or "").strip() for k, v in r.items()}
        if r.get("SYMBOL") and r.get("NAME_OF_COMPANY"):
            yield r["SYMBOL"].upper(), " ".join(r["NAME_OF_COMPANY"].split()), r.get("SERIES", "").upper()

def main():
    out = {}
    for url in SOURCES:
        got = list(rows(fetch(url)))
        if not got: sys.exit(f"No rows in {url}; NSE may have changed the file format.")
        for sym, name, series in got: out.setdefault(sym, (name, series))
    if len(out) < 1000: sys.exit(f"Only {len(out)} symbols downloaded; refusing to overwrite {OUT}.")
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n"); w.writerow(["symbol", "name", "series"])
        for sym in sorted(out): w.writerow([sym, *out[sym]])
    print(f"Wrote {len(out)} symbols to {OUT}")

if __name__ == "__main__":
    main()
