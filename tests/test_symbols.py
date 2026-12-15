import symbols as S

def test_full_nse_list_loaded():
    assert len(S.STOCKS) > 2500
    assert {"RELIANCE", "TCS", "M&M", "BAJAJ-AUTO", "TMPV", "ETERNAL"} <= set(S.BY_SYM)
    sme = [s for s, (_, _, is_sme) in S.BY_SYM.items() if is_sme]
    assert len(sme) > 300 and all(s.endswith("-SM") for s in sme)              # Yahoo's ticker for NSE SME stocks

def test_ranking_and_name_search():
    assert S.local("reliance")[0]["symbol"] == "RELIANCE"
    tata = [r["symbol"] for r in S.local("tata")]
    assert tata[0] == "TCS" and "TMPV" in tata and "TATASTEEL" in tata     # popular names first
    assert "EICHERMOT" in [r["symbol"] for r in S.local("motors")]          # a word inside the name
    assert S.local("bajaj auto")[0]["symbol"] == "BAJAJ-AUTO"
    assert S.local("m&m")[0]["symbol"] == "M&M"
    assert S.local("   ") == []

def test_sme_is_nse_only():
    sme = next(s for s, (_, _, is_sme) in S.BY_SYM.items() if is_sme)
    r = S.local(sme[:-3])[0]                                                   # typed without the -SM
    assert r["symbol"] == sme and r["sme"] and r["nse"] and not r["bse"]
    assert S.local("reliance")[0]["bse"]

def test_yahoo_fallback_adds_bse_only(monkeypatch):
    calls = []
    def fake(q):
        calls.append(q)
        return [{"symbol": "SHARPINV", "name": "Sharp Investments", "nse": False, "bse": True, "sme": False},
                {"symbol": "RELIANCE", "name": "dup", "nse": True, "bse": True, "sme": False}]
    monkeypatch.setattr(S, "yahoo", fake)
    r = S.search("sharp investments")
    by = {x["symbol"]: x for x in r}
    assert by["SHARPINV"]["bse"] and not by["SHARPINV"]["nse"]                 # BSE-only company found
    assert by["RELIANCE"]["name"] == "Reliance Industries" and by["RELIANCE"]["nse"]   # official NSE name kept
    assert S.search("sharp investments", online=False) == S.local("sharp investments")
    n = len(calls); S.search("ab"); assert len(calls) == n                 # too short to ask Yahoo
