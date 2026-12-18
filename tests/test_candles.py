import derivs
from test_admin import client, ALICE

def test_candles_every_timeframe_with_my_trades(monkeypatch, tmp_path):
    c, app = client(monkeypatch, tmp_path)
    assert c.get("/api/candles?symbol=TCS&tf=1D").status_code == 401
    assert c.get("/api/candles?symbol=TCS&tf=2h", headers=ALICE).status_code == 400
    assert c.post("/api/order", json={"symbol": "NSE:TCS", "side": "BUY", "qty": 2}, headers=ALICE).json()["status"] == "FILLED"
    for tf, step in (("1m", 60), ("5m", 300), ("15m", 900), ("1h", 3600), ("1D", 86400), ("1W", 604800)):
        r = c.get(f"/api/candles?symbol=TCS&tf={tf}", headers=ALICE).json()
        b = r["bars"]
        assert r["symbol"] == "TCS.NS" and r["tz"] == "Asia/Kolkata" and len(b) > 100
        assert all(b[i + 1]["t"] - b[i]["t"] == step for i in range(len(b) - 1))
        assert all(x["l"] <= min(x["o"], x["c"]) and x["h"] >= max(x["o"], x["c"]) for x in b)
        assert [f["side"] for f in r["fills"]] == ["BUY"] and r["fills"][0]["qty"] == 2
    assert c.get("/api/candles?symbol=US:AAPL&tf=5m", headers=ALICE).json()["tz"] == "America/New_York"
    assert c.get("/api/candles?symbol=INFY&tf=1D", headers=ALICE).json()["fills"] == []

def test_fno_candles_have_real_ranges(monkeypatch, tmp_path):
    c, app = client(monkeypatch, tmp_path)
    exp = derivs.expiries("NIFTY")["futures"][0]
    for sym in (derivs.fo_symbol("NIFTY", exp), derivs.fo_symbol("NIFTY", exp, 20000, "CE")):
        b = c.get(f"/api/candles?symbol={sym}&tf=15m", headers=ALICE).json()["bars"]
        assert len(b) > 100 and any(x["h"] > x["l"] for x in b)
        assert all(x["l"] <= min(x["o"], x["c"]) <= max(x["o"], x["c"]) <= x["h"] for x in b)
