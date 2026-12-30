"""Commodity futures: contracts, rupee prices, hours, margin and P&L, expiry, leaderboard."""
import time
from datetime import date, datetime
import pytest
import commodities as C, derivs, engine as E
from data import WithDerivs, FX
from engine import Engine
from live import market_of
from tests.test_admin import ALICE, client
from tests.test_fno import Fixed
from tests.test_us import fresh_db, URLS

IST = E.IST
ts = lambda *a: datetime(*a, tzinfo=IST).timestamp()

@pytest.fixture(params=URLS)
def eng(request):
    base = Fixed({"GC=F": 3600.0, "SI=F": 42.0, "CL=F": 80.0, "NG=F": 2.75, "HG=F": 5.4, FX: 90.0, "RELIANCE.NS": 1000.0})
    e = Engine(WithDerivs(base), fresh_db(request.param), enforce_hours=False); e.ensure_profile("u"); e.base = base
    return e

def test_contracts():
    now = ts(2026, 12, 29, 12)
    assert C.contracts("GOLDM", now) == ["GOLDM27JAN05FUT.MC", "GOLDM27FEB05FUT.MC"]
    assert C.contracts("SILVERM", now)[0] == "SILVERM27FEB26FUT.MC"                    # 28 Feb 2027 is a Sunday
    assert C.contracts("GOLDM", ts(2027, 1, 5, 23, 56))[0] == "GOLDM27FEB05FUT.MC"      # rolls once the last session ends
    c = derivs.parse("CRUDEOILM27JAN19FUT.MC")
    assert c["lot"] == 10 and c["market"] == "MC" and derivs.label("CRUDEOILM27JAN19FUT.MC") == "CRUDE OIL MINI 19 JAN"
    for bad in ("GOLDM27JAN06FUT.MC", "SILVERM27JAN29FUT.MC", "GOLDM27XXX05FUT.MC", "GOLD27JAN05FUT.MC"): assert C.parse(bad) is None

def test_every_contract_of_the_next_years_round_trips():
    for und in C.COMMODITIES:
        for s in C.contracts(und, ts(2026, 1, 1), 40): assert C.parse(s), s

def test_hours():
    s = lambda *d: [t.strftime("%H:%M") for t in E.session("MC", date(*d))]
    assert s(2026, 12, 29) == ["09:00", "23:55"]                                        # US winter time
    assert s(2026, 7, 1) == ["09:00", "23:30"] and s(2027, 3, 12)[1] == "23:55" and s(2027, 3, 15)[1] == "23:30"
    assert s(2026, 11, 10) == ["17:00", "23:55"]                                        # stock holiday: evening only
    assert E.session("MC", date(2026, 12, 25)) is None and E.session("MC", date(2026, 12, 27)) is None
    assert E.market_open(datetime(2026, 12, 29, 21, tzinfo=IST), "MC") and not E.market_open(datetime(2026, 12, 29, 21, tzinfo=IST))
    assert market_of("GOLDM27JAN05FUT.MC") == "MC" == E.mkt("GOLDM27JAN05FUT.MC")

def test_prices(eng):
    g = eng.p.quote(C.contracts("GOLDM")[0])
    assert g["price"] == pytest.approx(3600 * 10 / 31.1034768 * 90 * 1.15, rel=0.003) and g["delayed"] and g["theo"]
    assert eng.p.quote(C.contracts("CRUDEOILM")[0])["price"] == pytest.approx(7200, rel=0.003)
    assert eng.p.quote(C.contracts("COPPER")[0])["price"] == pytest.approx(5.4 * 2.20462 * 90 * 1.055, rel=0.003)
    a, b = (eng.p.quote(s)["price"] for s in C.contracts("GOLDM")); assert b > a         # later month costs a little more
    del eng.base.px[FX]                                                                 # no dollar rate: no price, never a wrong one
    with pytest.raises(ValueError): eng.p.quote(C.contracts("GOLDM")[0])

def test_day_change_includes_the_rupee():
    s = C.contracts("GOLDM")[0]; q = lambda p, pc: {"price": p, "prev_close": pc}
    r = C.quote(s, {"GC=F": q(3600, 3600), FX: q(91, 90)})
    assert r["price"] / r["prev_close"] == pytest.approx(91 / 90, abs=1e-4)

def test_history_lines_up_with_price(eng):
    s = C.contracts("NATGASMINI")[0]
    h = C.history(s, [{"t": 1, "o": 2.7, "h": 2.8, "l": 2.6, "c": 2.75, "v": 5}], 90.0)
    assert h[0]["c"] == eng.p.quote(s)["price"] and h[0]["v"] == 5 and h[0]["l"] < h[0]["o"] < h[0]["h"]

def test_long_and_short(eng):
    s = C.contracts("GOLDM")[0]
    assert "whole lots of 10" in eng.place("u", s, "BUY", 5)["reason"]
    assert eng.place("u", s, "BUY", 10)["status"] == "FILLED"
    p = eng.dashboard("u")["positions"][0]
    assert p["product"] == "NRML" and p["theo"] and p["margin"] == pytest.approx(0.10 * p["avg"] * 10, abs=0.05)
    eng.base.px["GC=F"] = 3636.0                                                       # gold up 1%
    p = eng.dashboard("u")["positions"][0]; assert p["pnl"] == pytest.approx(p["avg"] * 10 * 0.0095, rel=0.02)
    assert eng.place("u", s, "SELL", 10)["status"] == "FILLED"
    c = C.contracts("CRUDEOILM")[0]; assert eng.place("u", c, "SELL", 10)["status"] == "FILLED"
    eng.base.px["CL=F"] = 78.0; assert eng.dashboard("u")["positions"][0]["pnl"] > 0       # sold first, price fell
    assert "Insufficient funds" in eng.place("u", s, "BUY", 100)["reason"]

def test_limit_order_and_far_contract(eng):
    s = C.contracts("GOLDM")[0]; px = eng.p.quote(s)["price"]
    r = eng.place("u", s, "BUY", 10, otype="LIMIT", limit_price=px - 500.4); assert r["status"] == "OPEN"
    assert eng.db.val("SELECT limit_price FROM orders WHERE id=?", (r["id"],)) == px - 500  # whole rupees
    eng.base.px["GC=F"] = 3560.0; assert eng.match_open_orders() == 1
    assert "isn't open for trading" in eng.place("u", C.contracts("GOLDM", n=6)[5], "BUY", 10)["reason"]

def test_after_hours_message(eng, monkeypatch):
    eng.enforce_hours = True; monkeypatch.setattr(E, "market_open", lambda now=None, m="IN": m == "IN")
    r = eng.place("u", C.contracts("GOLDM")[0], "BUY", 10)
    assert r["status"] == "OPEN" and "commodity market opens" in r["reason"]

def test_expiry_settles_and_watchlist_rolls(eng, monkeypatch):
    s, nxt = C.contracts("GOLDM"); assert eng.wl_add("u", s) and eng.place("u", s, "BUY", 10)["status"] == "FILLED"
    pos = eng.db.val("SELECT pos FROM watchlist WHERE user_id=? AND symbol=?", ("u", s))
    real, end = time.time, C.parse(s)["expires_at"] + 60
    monkeypatch.setattr(time, "time", lambda: end)
    eng.base.px["GC=F"] = 3700.0
    assert eng.settle_expired() == 1
    f = eng.db.one("SELECT * FROM fills WHERE is_close=1")
    assert f["price"] == pytest.approx(3700 * 10 / 31.1034768 * 90 * 1.15, rel=1e-4) and f["realized"] > 0       # rupees, not dollars
    wl = {r["symbol"]: r["pos"] for r in eng.db.q("SELECT symbol, pos FROM watchlist WHERE user_id=?", ("u",))}
    assert s not in wl and wl[nxt] == pos

def test_leaderboard_ignores_commodities(eng):
    s = C.contracts("GOLDM")[0]
    eng.place("u", s, "BUY", 10); eng.value_all(); assert eng.leaderboard("u")["total"] == 0    # commodity trades alone don't rank
    assert eng.place("u", "RELIANCE", "BUY", 10)["status"] == "FILLED"
    eng.value_all(); base = eng.leaderboard("u")["me"]["return_pct"]
    eng.base.px["GC=F"] = 3900.0; eng.value_all()                                          # big open profit in gold
    assert eng.dashboard("u")["funds"]["total_pnl"] > 50_000 and eng.leaderboard("u")["me"]["return_pct"] == base
    eng.place("u", s, "SELL", 10); eng.value_all()                                          # and once it is realized
    assert eng.leaderboard("u")["me"]["return_pct"] == base and eng.leaderboard("u")["me"]["trades"] == 1
    eng.base.px["RELIANCE.NS"] = 1100.0; eng.value_all(); assert eng.leaderboard("u")["me"]["return_pct"] > base  # stocks still count

def test_api(monkeypatch, tmp_path):
    c, _ = client(monkeypatch, tmp_path)
    b = c.get("/api/commodities", headers=ALICE).json()["commodities"]
    assert len(b) == 5 and all(len(x["contracts"]) == 2 for x in b)
    s = b[0]["contracts"][0]["symbol"]
    assert c.get("/api/search?q=gold", headers=ALICE).json()[0]["symbol"] == s
    assert c.post(f"/api/watchlist/{s}", headers=ALICE).status_code == 200
    r = c.get(f"/api/candles?symbol={s}&tf=5m", headers=ALICE).json(); assert r["bars"] and r["tz"] == "Asia/Kolkata"
    e = c.get(f"/api/estimate?symbol={s}&side=BUY&qty=10&price=125000&product=NRML", headers=ALICE).json()
    assert e["lot"] == 10 and 125_000 < e["required"] < 126_000
    o = c.post("/api/order", headers=ALICE, json={"symbol": s, "side": "SELL", "qty": 10, "product": "CNC"}).json(); assert o["id"]
    assert c.get("/api/fundamentals?symbol=" + s, headers=ALICE).status_code == 400
