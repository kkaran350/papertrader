import json
import numpy as np, pandas as pd
import scanner as G

def frame(closes, vol=None):
    c = np.asarray(closes, float); idx = pd.bdate_range(end="2026-12-18", periods=len(c))
    return pd.DataFrame({"Open": c, "High": c * 1.005, "Low": c * 0.995, "Close": c,
                         "Volume": np.full(len(c), 1e6) if vol is None else vol}, index=idx)

def test_uptrend_and_downtrend():
    noise = np.random.default_rng(1).normal(0, 0.012, 400)
    up = G.describe("TCS", frame(100 * np.exp(np.cumsum(noise + 0.004))))
    dn = G.describe("TCS", frame(100 * np.exp(np.cumsum(noise - 0.004))))
    assert {"uptrend", "high52"} <= set(up["tags"]) and "downtrend" not in up["tags"]
    assert {"downtrend", "low52"} <= set(dn["tags"]) and up["vs200"] > 0 > dn["vs200"]
    assert up["m6"] > 0 > dn["m6"] and up["from_hi"] > -2.5 and dn["from_lo"] < 2.5

def test_sharp_drop_is_oversold_with_volume_spike():
    c = list(100 + np.sin(np.arange(380)) * 0.3) + [100 * 0.97 ** k for k in range(1, 15)]
    v = np.full(len(c), 1e6); v[-1] = 5e6
    r = G.describe("TCS", frame(c, v))
    assert "oversold" in r["tags"] and "volume" in r["tags"] and r["rsi"] < 30 and r["vr"] == 5.0
    assert "overbought" not in r["tags"]

def test_golden_cross_is_recent_only():
    c = list(np.linspace(150, 100, 300)) + list(np.linspace(100, 140, 60))
    tags = lambda n: G.describe("TCS", frame(c[:n]))["tags"]
    first = next(n for n in range(250, len(c)) if "golden" in tags(n))
    assert "golden" in tags(first + 9) and "golden" not in tags(first + 12)

def test_too_little_history_is_skipped():
    assert G.describe("TCS", frame(np.linspace(100, 120, 150))) is None

def test_leaders_and_laggards_are_top_and_bottom_tenth():
    rows = [{"symbol": f"S{i}.NS", "m6": float(i), "tags": []} for i in range(30)]
    G.rank_momentum(rows)
    lead = [r["symbol"] for r in rows if "leaders" in r["tags"]]; lag = [r["symbol"] for r in rows if "laggards" in r["tags"]]
    assert sorted(lead) == ["S27.NS", "S28.NS", "S29.NS"] and sorted(lag) == ["S0.NS", "S1.NS", "S2.NS"]

def test_universe_has_no_etfs_or_sme():
    assert len(G.UNIVERSE) >= 100 and "RELIANCE" in G.UNIVERSE
    assert not any(s.endswith("BEES") or s in ("MON100", "SETFNIF50") for s in G.UNIVERSE)

def test_scanner_groups_watchlist_and_no_buy_sell_calls():
    asked = []
    def fetch(syms): asked.append(list(syms)); return G.mock_history(syms)
    s = G.Scanner(fetch=fetch)
    r = s.get(["IREDA.NS", "TCS.NS", "AAPL.US", "NIFTYBEES.NS"])
    assert "IREDA" in asked[0] and "AAPL" not in asked[0] and "NIFTYBEES" not in asked[0]
    assert r["scanned"] == len(G.UNIVERSE) + 1 and set(r["watch"]) == {"IREDA.NS", "TCS.NS"}
    assert [x["key"] for x in r["scans"]] == list(G.SCANS)
    for x in r["scans"]:
        assert all(x["key"] in r["stocks"][sym]["tags"] for sym in x["symbols"])
    up = next(x for x in r["scans"] if x["key"] == "uptrend")["symbols"]
    assert [r["stocks"][s]["vs200"] for s in up] == sorted((r["stocks"][s]["vs200"] for s in up), reverse=True)
    blob = json.dumps(r)                                     # plain JSON, and no scores or calls
    assert "score" not in blob and "buy" not in blob.lower().replace("buying", "")
    s.get([]); assert len(asked) == 1                        # cached: no second download

def test_failed_download_reports_error():
    def boom(syms): raise OSError("Yahoo down")
    try: G.Scanner(fetch=boom).get([]); assert False
    except RuntimeError as e: assert "Yahoo down" in str(e)

def test_api(monkeypatch, tmp_path):
    from test_admin import client, ALICE
    c, app = client(monkeypatch, tmp_path)
    app.scanner.fetch = G.mock_history
    assert c.get("/api/scanner").status_code == 401
    assert c.get("/api/signals", headers=ALICE).status_code == 404
    assert c.post("/api/watchlist/IREDA.NS", headers=ALICE).status_code == 200
    r = c.get("/api/scanner", headers=ALICE).json()
    assert {"stocks", "scans", "watch", "scanned"} <= set(r) and "IREDA.NS" in r["watch"]
