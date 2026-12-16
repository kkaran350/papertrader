"""US stocks: one rupee account, dollar prices converted at the live rate, US hours and holidays."""
import os
from datetime import datetime
import pytest
from data import Provider, to_yahoo, FX
from db import DB
from engine import Engine, IST, NY, market_open, next_open
from costs import us_charges, US_FX_FEE
import symbols as S

class Fixed(Provider):
    """Prices we set by hand, so the arithmetic can be checked exactly."""
    def __init__(self, px): self.px = px
    def quote(self, sym):
        y = to_yahoo(sym); p = self.px[y]
        return {"symbol": y, "price": p, "prev_close": self.px.get(y + "_prev", p), "high": p, "low": p, "ts": 0}

URLS = ["sqlite:///:memory:"] + ([os.environ["TEST_PG_URL"]] if os.getenv("TEST_PG_URL") else [])

def fresh_db(url):
    db = DB(url)
    if db.pg:
        with db.tx() as t:
            for tb in ("profiles", "positions", "orders", "fills", "watchlist", "snapshots"): t.x(f"DELETE FROM {tb}")
    return db

@pytest.fixture(params=URLS)
def eng(request):
    p = Fixed({"AAPL.US": 200.0, FX: 90.0, "RELIANCE.NS": 1300.0})
    e = Engine(p, fresh_db(request.param), enforce_hours=False)
    e.ensure_profile("u"); return e

def test_symbols():
    assert to_yahoo("US:AAPL") == "AAPL.US" and to_yahoo("AAPL.US") == "AAPL.US" and to_yahoo("AAPL") == "AAPL.NS"
    assert to_yahoo("US:BRK-B") == "BRK-B.US" and to_yahoo("USDINR=X") == "USDINR=X"

def test_buy_and_sell_in_rupees(eng):
    r = eng.place("u", "US:AAPL", "BUY", 10)
    assert r["status"] == "FILLED", r
    d = eng.dashboard("u"); h = d["holdings"][0]
    buy_px = 200 * (1 + 0.0005)                                   # market order slippage
    fee = us_charges("BUY", round(buy_px, 2) * 10, 10, 90.0)
    assert h["symbol"] == "AAPL.US" and h["avg"] == round(buy_px, 2)          # average price stays in dollars
    assert d["funds"]["available"] == pytest.approx(1_000_000 - round(buy_px, 2) * 10 * 90 - fee, abs=0.01)
    assert h["value"] == pytest.approx(200 * 10 * 90, abs=0.01)                 # holdings valued in rupees
    eng.p.px[FX] = 95.0                                                         # the rupee weakens: US holdings gain in rupees
    h = eng.dashboard("u")["holdings"][0]
    assert h["value"] == pytest.approx(200 * 10 * 95, abs=0.01) and h["pnl"] > 0 and h["fx"] == 95.0
    eng.place("u", "US:AAPL", "SELL", 10)
    f = eng.dashboard("u")["fills"][0]
    sell_px = round(200 * (1 - 0.0005), 2)
    expect = (sell_px * 95 - round(buy_px, 2) * 90) * 10 - us_charges("SELL", sell_px * 10, 10, 95.0)
    assert f["realized"] == pytest.approx(expect, abs=0.05) and f["fx"] == 95.0

def test_us_rules(eng):
    assert eng.place("u", "US:AAPL", "BUY", 1, "MIS")["status"] == "REJECTED"           # no intraday
    r = eng.place("u", "US:AAPL", "SELL", 1)
    assert r["status"] == "REJECTED" and "Short selling isn't available" in r["reason"]  # no shorting
    r = eng.place("u", "US:AAPL", "BUY", 1, "CNC", "LIMIT", 150.123)
    assert r["status"] == "OPEN"
    assert eng.dashboard("u")["orders"][0]["limit_price"] == 150.12                     # cents, not 5-paise ticks

def test_estimate_shows_rupees(eng):
    e = eng.estimate("u", "US:AAPL", "BUY", 10, 200.0, "CNC")
    assert e["value"] == 200 * 10 * 90 and e["value_usd"] == 2000 and e["fx"] == 90
    assert e["charges"] == pytest.approx(2000 * US_FX_FEE * 90, abs=0.01)
    assert e["required"] == pytest.approx(e["value"] + e["charges"], abs=0.01)

def test_market_hours_and_holidays():
    us = lambda *a: market_open(datetime(*a, tzinfo=NY), "US")
    assert us(2026, 12, 15, 9, 30) and us(2026, 12, 15, 16, 0) and not us(2026, 12, 15, 16, 1)
    assert not us(2026, 12, 25, 11, 0)                                   # Christmas
    assert us(2026, 11, 27, 12, 59) and not us(2026, 11, 27, 13, 1)      # early close after Thanksgiving
    # in IST: 8:00 PM in December, 7:00 PM in July (US daylight saving)
    assert market_open(datetime(2026, 12, 15, 20, 5, tzinfo=IST), "US") and not market_open(datetime(2026, 12, 15, 19, 30, tzinfo=IST), "US")
    assert market_open(datetime(2026, 7, 15, 19, 5, tzinfo=IST), "US")
    assert not market_open(datetime(2026, 11, 10, 11, 0, tzinfo=IST))   # Diwali Balipratipada: NSE closed
    assert market_open(datetime(2026, 11, 11, 11, 0, tzinfo=IST))
    nxt = datetime.fromtimestamp(next_open("US", datetime(2026, 12, 24, 14, 0, tzinfo=NY)), NY)   # Thursday, after the early close
    assert (nxt.month, nxt.day, nxt.hour, nxt.minute) == (12, 28, 9, 30)                         # skips Christmas and the weekend

@pytest.mark.parametrize("url", URLS)
def test_orders_wait_for_their_own_market(url):
    p = Fixed({"AAPL.US": 200.0, FX: 90.0, "RELIANCE.NS": 1300.0})
    e = Engine(p, fresh_db(url), enforce_hours=True); e.ensure_profile("u")
    e.is_open = lambda m="IN": m == "IN"                                   # Indian day: US closed
    assert e.place("u", "US:AAPL", "BUY", 1)["reason"].endswith("US market opens")
    assert e.place("u", "NSE:RELIANCE", "BUY", 1)["status"] == "FILLED"
    e.match_open_orders(); assert e.dashboard("u")["orders"][0]["status"] == "FILLED"
    assert e.dashboard("u")["orders"][1]["status"] == "OPEN"
    e.is_open = lambda m="IN": m == "US"                                   # US evening
    e.match_open_orders(); assert all(o["status"] == "FILLED" for o in e.dashboard("u")["orders"])

def test_search_has_us_stocks():
    r = S.search("apple", online=False)
    assert r[0]["symbol"] == "AAPL" and r[0]["us"] and r[0]["exchange"] == "NASDAQ"
    r = S.search("infy", online=False)
    assert [(x["symbol"], bool(x.get("us"))) for x in r[:2]] == [("INFY", False), ("INFY", True)]   # Indian listing first
    assert S.search("google", online=False)[0]["symbol"] == "GOOGL"
    assert S.name_of("AAPL.US") == "Apple Inc."


def test_history_skips_blank_yahoo_rows(monkeypatch):
    """Yahoo leaves blank (NaN) rows in daily data; they used to break the chart reply."""
    import json, math, pandas as pd, yfinance as yf, data
    nan = math.nan
    df = pd.DataFrame({"Open": [1.0, nan, 3.0], "High": [1.0, nan, 3.0], "Low": [1.0, nan, nan],
                       "Close": [1.0, nan, 3.0], "Volume": [10, nan, nan]},
                      index=pd.to_datetime(["2026-12-10", "2026-12-11", "2026-12-14"]))
    monkeypatch.setattr(yf, "Ticker", lambda s: type("T", (), {"history": lambda self, **k: df})())
    h = data.YahooProvider().history("NVDA.US", "6M")
    assert [p["c"] for p in h] == [1.0, 3.0] and h[1]["l"] == 3.0 and h[1]["v"] == 0
    json.dumps(h, allow_nan=False)


@pytest.mark.parametrize("url", URLS)
def test_days_pnl_for_shares_bought_today(url):
    """Shares bought today count from the buy price, not yesterday's close (it used to show a 'loss' from before the buy)."""
    p = Fixed({"RELIANCE.NS": 1000.0, "RELIANCE.NS_prev": 1100.0, "AAPL.US": 200.0, "AAPL.US_prev": 190.0, FX: 90.0})
    e = Engine(p, fresh_db(url), enforce_hours=False); e.ensure_profile("u")
    assert e.place("u", "RELIANCE", "BUY", 10)["status"] == "FILLED"
    assert e.place("u", "US:AAPL", "BUY", 5)["status"] == "FILLED"
    f = e.dashboard("u")["funds"]
    assert f["day_pnl"] == pytest.approx(f["total_pnl"], abs=0.02)        # everything was bought today
    p.px["RELIANCE.NS"] = 1010.0
    d = e.dashboard("u"); h = next(x for x in d["holdings"] if x["symbol"] == "RELIANCE.NS")
    assert h["day_pnl"] == pytest.approx(h["pnl"], abs=0.01) and h["day_pnl"] > 0
    assert d["funds"]["day_pnl"] == pytest.approx(d["funds"]["total_pnl"], abs=0.02)
