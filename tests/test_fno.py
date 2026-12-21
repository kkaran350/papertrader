"""Futures and options: simulated Indian index F&O and real US options."""
import time
import pytest
import derivs, engine as E
from data import Provider, WithDerivs, to_yahoo, FX
from engine import Engine
from tests.test_us import fresh_db, URLS

class Fixed(Provider):
    def __init__(self, px): self.px = px
    def quote(self, sym):
        y = to_yahoo(sym)
        if y not in self.px: raise ValueError("no price")
        p = self.px[y]; return {"symbol": y, "price": p, "prev_close": p, "high": p, "low": p, "ts": 0}

@pytest.fixture(params=URLS)
def eng(request):
    base = Fixed({"^NSEI": 25750.0, "^NSEBANK": 63000.0, "^INDIAVIX": 14.0, FX: 90.0, "AAPL301220C00300000.OP": 5.0, "AAPL.US": 310.0})
    e = Engine(WithDerivs(base), fresh_db(request.param), enforce_hours=False); e.ensure_profile("u"); e.base = base
    return e

def contracts():
    ex = derivs.expiries("NIFTY")
    return ex["options"][0], ex["futures"][0]

def test_symbols_and_prices(eng):
    w, m = contracts()
    ce = derivs.fo_symbol("NIFTY", w, 25750, "CE")
    assert derivs.parse(ce)["lot"] == 65 and derivs.label(ce).endswith("25750 CE")
    q = eng.p.quote(ce); assert q["theo"] and 1 < q["price"] < 1000
    fut = eng.p.quote(derivs.fo_symbol("NIFTY", m)); assert fut["price"] > 25750      # futures trade above the index
    assert eng.p.quote(derivs.fo_symbol("NIFTY", w, 27000, "CE"))["price"] < q["price"]  # far out of the money is cheaper

def test_buy_option_pays_premium(eng):
    w, _ = contracts(); ce = derivs.fo_symbol("NIFTY", w, 25750, "CE")
    assert eng.place("u", ce, "BUY", 10)["reason"].startswith("Quantity must be in whole lots of 65")
    r = eng.place("u", ce, "BUY", 65); assert r["status"] == "FILLED", r
    d = eng.dashboard("u"); p = d["positions"][0]
    assert p["product"] == "NRML" and p["qty"] == 65 and p["label"].startswith("NIFTY")
    assert p["margin"] == pytest.approx(p["avg"] * 65, abs=0.01)                      # premium paid in full
    assert d["funds"]["available"] < 1_000_000 - p["margin"]                            # plus charges
    eng.base.px["^NSEI"] = 26000.0                                                     # index up: the call gains
    assert eng.dashboard("u")["positions"][0]["pnl"] > 0
    r = eng.place("u", ce, "SELL", 65); assert r["status"] == "FILLED"
    f = eng.dashboard("u")["funds"]; assert not eng.dashboard("u")["positions"] and f["realized"] > 0

def test_write_option_and_short_futures(eng):
    w, m = contracts(); pe = derivs.fo_symbol("NIFTY", w, 25500, "PE"); fut = derivs.fo_symbol("NIFTY", m)
    assert eng.place("u", pe, "SELL", 65)["status"] == "FILLED"                        # option writing is allowed
    assert eng.place("u", fut, "SELL", 65)["status"] == "FILLED"                       # so is shorting futures
    pos = {p["symbol"]: p for p in eng.dashboard("u")["positions"]}
    assert pos[pe]["qty"] == -65 and pos[pe]["margin"] == pytest.approx((pos[pe]["avg"] + 0.10 * 25500) * 65, abs=0.05)
    assert pos[fut]["margin"] == pytest.approx(0.12 * pos[fut]["avg"] * 65, abs=0.05)
    eng.base.px["^NSEI"] = 25500.0                                                     # index falls 250 points
    pos = {p["symbol"]: p for p in eng.dashboard("u")["positions"]}
    assert pos[fut]["pnl"] > 0 and pos[pe]["pnl"] < 0

def test_margin_check(eng):
    _, m = contracts(); fut = derivs.fo_symbol("NIFTY", m)
    r = eng.place("u", fut, "BUY", 65 * 6)                                             # ~₹12 lakh of margin
    assert r["status"] == "REJECTED" and "Insufficient funds" in r["reason"]

def test_us_option_long_only(eng):
    s = "AAPL301220C00300000.OP"
    assert "writing" in eng.place("u", s, "SELL", 100)["reason"]
    assert "lots of 100" in eng.place("u", s, "BUY", 50)["reason"]
    r = eng.place("u", s, "BUY", 100); assert r["status"] == "FILLED", r
    p = eng.dashboard("u")["positions"][0]
    assert p["value"] == pytest.approx(5.0 * 100 * 90, abs=0.01) and p["label"] == "AAPL 20 DEC 30 $300 CALL"
    assert eng.place("u", s, "SELL", 100)["status"] == "FILLED"

def test_settled_at_expiry(eng, monkeypatch):
    w, m = contracts(); ce = derivs.fo_symbol("NIFTY", w, 25500, "CE"); fut = derivs.fo_symbol("NIFTY", m)
    assert eng.place("u", ce, "BUY", 65)["status"] == "FILLED"
    assert eng.place("u", fut, "BUY", 65)["status"] == "FILLED"
    cash0 = eng.dashboard("u")["funds"]["available"]
    later = derivs.parse(fut)["expires_at"] + 60
    monkeypatch.setattr(E.time, "time", lambda: later)
    assert eng.settle_expired() == 2
    d = eng.dashboard("u"); assert not d["positions"]
    settle = {f["symbol"]: f["price"] for f in d["fills"] if f["side"] == "SELL"}
    assert settle[ce] == 250.0 and settle[fut] == 25750.0                              # intrinsic value / index level
    assert d["funds"]["available"] > cash0
    assert eng.place("u", ce, "BUY", 65)["reason"] == "This contract has expired"


def test_us_chain_from_listed_contracts(monkeypatch):
    """When Yahoo's option-chain API refuses us, the chain is built from quotes of the listed contracts."""
    from datetime import date
    import derivs
    derivs._us_cache.clear()
    listed = {}
    for exp in (date(2026, 12, 18), date(2027, 1, 15), date(2027, 6, 17)):   # 18 Jun 2027 is Juneteenth: Thursday
        for k in range(250, 410, 5):
            for r in "CP":
                listed[derivs.occ("AAPL", exp, r, k)] = {"price": 3.0, "prev_close": 2.5}
    asked = []
    def quotes(syms):
        asked.append(len(syms)); return {s: listed[s] for s in syms if s in listed}
    def broken(*a, **k): raise RuntimeError("401 Unauthorized")
    monkeypatch.setattr(derivs, "us_expiries", broken)
    monkeypatch.setattr(derivs, "_yf_down_until", 0.0)
    monkeypatch.setattr(derivs, "_ny_today", lambda: date(2026, 12, 16))
    exps, c = derivs.us_option_chain("AAPL", "", 327.68, quotes)
    assert exps == ["2026-12-18", "2027-01-15", "2027-06-17"]
    assert c["expiry"] == "2026-12-18" and c["source"] == "last" and c["lot"] == 100
    assert c["atm"] == 330 and all(r["strike"] % 5 == 0 for r in c["rows"])   # the 2.5 grid found too few, so 5
    row = next(r for r in c["rows"] if r["strike"] == 330)
    assert row["CE"]["symbol"] == "AAPL261218C00330000.OP" and row["CE"]["chg"] == 0.5
    assert derivs.parse(row["PE"]["symbol"])["strike"] == 330
    assert derivs._yf_down_until > 0                     # the broken API is skipped for a while
    n = len(asked); derivs.us_option_chain("AAPL", "2027-01-15", 327.68, quotes)
    assert len(asked) > n                                # new expiry fetched; listed expiries came from the cache
    derivs._us_cache.clear()
