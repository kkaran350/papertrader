import numpy as np, pandas as pd
import signals as G

def frame(closes, vol=None):
    c = np.asarray(closes, float); idx = pd.bdate_range(end="2026-12-18", periods=len(c))
    return pd.DataFrame({"Open": c, "High": c * 1.005, "Low": c * 0.995, "Close": c,
                         "Volume": np.full(len(c), 1e6) if vol is None else vol}, index=idx)

def test_uptrend_scores_buy_and_downtrend_sell():
    noise = np.random.default_rng(1).normal(0, 0.012, 400)
    up = G.analyse("TCS", frame(100 * np.exp(np.cumsum(noise + 0.004))))
    dn = G.analyse("TCS", frame(100 * np.exp(np.cumsum(noise - 0.004))))
    assert up["score"] > 0 > dn["score"]
    pts = lambda r: {x["rule"]: x["pts"] for x in r["reasons"]}
    assert pts(up)["trend"] == 2 and pts(up)["range"] == 1 and pts(dn)["trend"] == -2 and pts(dn)["range"] == -1
    assert any("Downtrend" in r["text"] for r in dn["reasons"])

def test_sharp_drop_is_oversold_and_volume_spike_counts():
    c = list(100 + np.sin(np.arange(380)) * 0.3) + [100 * 0.97 ** k for k in range(1, 15)]
    v = np.full(len(c), 1e6); v[-1] = 5e6
    r = G.analyse("TCS", frame(c, v))
    rules = {x["rule"]: x for x in r["reasons"]}
    assert rules["rsi"]["pts"] == 2 and "oversold" in rules["rsi"]["text"]
    assert rules["vol"]["pts"] == -1 and "5.0×" in rules["vol"]["text"]

def test_no_lookahead():
    """A day's score must not change when later days are added."""
    df = G.mock_history(["RELIANCE"])["RELIANCE"]
    a, _, _ = G.score_frame(df.iloc[:420]); b, _, _ = G.score_frame(df)
    pd.testing.assert_series_equal(a.dropna(), b.iloc[:420].dropna())

def test_too_little_history_is_skipped():
    assert G.analyse("TCS", frame(np.linspace(100, 120, 150))) is None

def test_universe_has_no_etfs_or_sme():
    assert len(G.UNIVERSE) >= 100 and "RELIANCE" in G.UNIVERSE
    assert not any(s.endswith("BEES") or s in ("MON100", "SETFNIF50") for s in G.UNIVERSE)

def test_signals_lists_watchlist_and_track_record():
    asked = []
    def fetch(syms): asked.append(list(syms)); return G.mock_history(syms)
    s = G.Signals(fetch=fetch)
    r = s.get(["IREDA.NS", "TCS.NS", "AAPL.US", "NIFTYBEES.NS"])
    assert "IREDA" in asked[0] and "AAPL" not in asked[0] and "NIFTYBEES" not in asked[0]
    assert r["counts"]["scanned"] == len(G.UNIVERSE) + 1
    assert [x["score"] for x in r["buy"]] == sorted((x["score"] for x in r["buy"]), reverse=True)
    assert all(x["score"] >= G.BUY for x in r["buy"]) and all(x["score"] <= G.SELL for x in r["sell"])
    assert {x["symbol"] for x in r["watch"]} == {"IREDA.NS", "TCS.NS"}
    t = r["track"]; assert t["horizon"] == 10 and t["all"]["n"] > 1000 and len(t["rules"]) == 8
    assert not any(k.startswith("_") for x in r["buy"] + r["sell"] + r["watch"] for k in x)
    s.get([]); assert len(asked) == 1          # cached: no second download

def test_failed_download_reports_error():
    def boom(syms): raise OSError("Yahoo down")
    try: G.Signals(fetch=boom).get([]); assert False
    except RuntimeError as e: assert "Yahoo down" in str(e)

def test_api(monkeypatch, tmp_path):
    from test_admin import client, ALICE
    c, app = client(monkeypatch, tmp_path)
    app.signals.fetch = G.mock_history
    assert c.get("/api/signals").status_code == 401
    c.post("/api/watchlist", json={"symbol": "NSE:IREDA"}, headers=ALICE)
    r = c.get("/api/signals", headers=ALICE).json()
    assert {"buy", "sell", "watch", "track", "counts"} <= set(r)
