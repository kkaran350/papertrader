"""BSE listings get the live NSE price when the company is on NSE too (Yahoo's BSE prices are 15 min late)."""
import data

def q(sym, price, prev=None):
    return {"symbol": sym, "price": price, "prev_close": prev or price, "high": price, "low": price, "ts": 0}

def test_twin():
    assert data.nse_twin("TCS.BO") == "TCS.NS" and data.nse_twin("TCS.NS") is None
    assert data.nse_twin("NOSUCHBSEONLY.BO") is None

def test_fetch_uses_nse_price(monkeypatch):
    p = data.YahooProvider()
    asked = []
    def raw(ys, fallback=True):
        asked.append(sorted(ys))
        return {"TCS.BO": q("TCS.BO", 2580.0), "TCS.NS": q("TCS.NS", 2590.5, 2600.0),
                "INFY.BO": q("INFY.BO", 1500.0), "INFY.NS": q("INFY.NS", 1100.0),        # too far apart: keep BSE's
                "NOSUCHBSEONLY.BO": q("NOSUCHBSEONLY.BO", 40.0)}
    monkeypatch.setattr(p, "_fetch_raw", raw)
    got = p.quotes(["TCS.BO", "INFY.BO", "NOSUCHBSEONLY.BO"])
    assert asked == [["INFY.BO", "INFY.NS", "NOSUCHBSEONLY.BO", "TCS.BO", "TCS.NS"]]   # one batch, twins included
    assert got["TCS.BO"]["price"] == 2590.5 and got["TCS.BO"]["prev_close"] == 2600.0 and got["TCS.BO"]["src"] == "NSE"
    assert got["TCS.BO"]["symbol"] == "TCS.BO"
    assert got["INFY.BO"]["price"] == 1500.0 and got["INFY.BO"]["delayed"]
    assert got["NOSUCHBSEONLY.BO"]["delayed"] and "src" not in got["NOSUCHBSEONLY.BO"]
