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

def test_drawings_saved_per_user_and_stock(monkeypatch, tmp_path):
    from test_admin import BOSS
    c, app = client(monkeypatch, tmp_path)
    items = [{"id": "a1", "type": "trend", "pts": [{"t": 1.7e9, "p": 100}, {"t": 1.71e9, "p": 120}], "color": "#ff0000"},
             {"id": "a2", "type": "hline", "pts": [{"t": 1.7e9, "p": 110.5}]},
             {"id": "a3", "type": "text", "pts": [{"t": 1.7e9, "p": 90}], "text": "breakout?"}]
    assert c.put("/api/drawings", json={"symbol": "TCS", "items": items}).status_code == 401
    r = c.put("/api/drawings", json={"symbol": "NSE:TCS", "items": items}, headers=ALICE)
    assert r.status_code == 200 and r.json()["count"] == 3
    got = c.get("/api/candles?symbol=TCS&tf=1D", headers=ALICE).json()["drawings"]
    assert [d["id"] for d in got] == ["a1", "a2", "a3"] and got[1]["color"] == "#38bdf8" and got[2]["text"] == "breakout?"
    assert c.get("/api/candles?symbol=INFY&tf=1D", headers=ALICE).json()["drawings"] == []      # per stock
    assert c.get("/api/candles?symbol=TCS&tf=1D", headers=BOSS).json()["drawings"] == []        # per user
    # replace, then clear
    c.put("/api/drawings", json={"symbol": "TCS", "items": items[:1]}, headers=ALICE)
    assert len(c.get("/api/candles?symbol=TCS&tf=5m", headers=ALICE).json()["drawings"]) == 1
    c.put("/api/drawings", json={"symbol": "TCS", "items": []}, headers=ALICE)
    assert c.get("/api/candles?symbol=TCS&tf=5m", headers=ALICE).json()["drawings"] == []
    # bad input is refused
    bad = [{**items[0], "type": "laser"}, {**items[0], "pts": items[0]["pts"][:1]}, {**items[1], "pts": items[0]["pts"]},
           {**items[0], "color": "red"}, {**items[2], "text": "x" * 81}, {**items[0], "id": "<script>"}]
    for b in bad: assert c.put("/api/drawings", json={"symbol": "TCS", "items": [b]}, headers=ALICE).status_code == 422, b
    assert c.put("/api/drawings", json={"symbol": "TCS", "items": [items[1]] * 151}, headers=ALICE).status_code == 422
    # deleting the account removes them
    c.put("/api/drawings", json={"symbol": "TCS", "items": items}, headers=ALICE)
    uid = app.eng.db.one("SELECT user_id FROM drawings")["user_id"]
    app.eng.delete_user(uid)
    assert app.eng.db.one("SELECT COUNT(*) AS n FROM drawings")["n"] == 0
