"""Live prices: the 2-second loop, its slow-down when Yahoo throttles, the stream, and the faster matcher."""
import json, time
import pytest
import data
from data import Provider, to_yahoo
from engine import Engine, qfmt
from live import PriceHub, market_of
from tests.test_us import fresh_db, URLS
from tests.test_admin import client, ALICE


def q(sym, price, prev=100.0):
    return {"symbol": sym, "price": price, "prev_close": prev, "high": price, "low": price, "ts": time.time(), "mt": 1700000000}


class Flaky(Provider):
    """Prices from a dict; refresh() fails while .down is set."""
    def __init__(self, px): self.px, self.down, self.calls = px, False, []
    def quote(self, sym):
        y = to_yahoo(sym); return q(y, self.px[y])
    def refresh(self, syms):
        self.calls.append(sorted(syms))
        if self.down: raise RuntimeError("429")
        return {s: q(s, self.px[s]) for s in syms if s in self.px}


def hub(px, open_=("IN", "US")):
    p = Flaky(px); return PriceHub(p, lambda m: m in open_, qfmt), p


def test_backs_off_when_throttled_then_recovers():
    h, p = hub({"TCS.NS": 100.0}); h.subscribe(["TCS.NS"])
    assert h.tick() == 2.0
    p.down = True
    assert [h.tick() for _ in range(4)] == [4.0, 8.0, 15.0, 15.0]       # slows down, never past 15 s
    assert h.status()["throttled"]
    p.down = False
    assert [h.tick() for _ in range(3)] == [7.5, 3.75, 2.0]             # speeds back up once Yahoo answers
    assert not h.status()["throttled"]


def test_mostly_missing_prices_count_as_throttling():
    h, p = hub({"A.NS": 1.0}); h.subscribe(["A.NS", "B.NS", "C.NS"])
    assert h.tick() == 4.0


def test_sends_only_what_changed():
    h, p = hub({"TCS.NS": 100.0, "INFY.NS": 50.0}); h.subscribe(["TCS.NS", "INFY.NS"])
    h.tick()
    got, v = h.since({"TCS.NS", "INFY.NS"}, 0)
    assert set(got) == {"TCS.NS", "INFY.NS"} and got["TCS.NS"]["t"] == 1700000000
    p.px["TCS.NS"] = 101.0; h.tick()
    got, v2 = h.since({"TCS.NS", "INFY.NS"}, v)
    assert list(got) == ["TCS.NS"] and got["TCS.NS"]["price"] == 101.0 and v2 == v + 1
    h.tick(); assert h.since({"TCS.NS"}, v2) == ({}, v2)                # nothing new, nothing sent


def test_only_open_markets_every_round():
    h, p = hub({"TCS.NS": 100.0, "AAPL.US": 200.0, "^GSPC": 5000.0}, open_=("IN",))
    h.subscribe(["TCS.NS", "AAPL.US", "^GSPC"])
    h.tick(); h.tick()
    assert p.calls[0] == ["AAPL.US", "TCS.NS", "^GSPC"] and p.calls[1] == ["TCS.NS"]   # US shut: once a minute
    assert market_of("^GSPC") == "US" and market_of("^NSEI") == "IN" and market_of(data.FX) is None


def test_nobody_watching_fetches_nothing():
    h, p = hub({"TCS.NS": 100.0}); sid = h.subscribe(["TCS.NS"]); h.unsubscribe(sid)
    h.tick(); assert p.calls == []


def test_yahoo_refusal_raises_instead_of_one_request_per_stock(monkeypatch):
    p = data.YahooProvider(); fast = []
    monkeypatch.setattr(p, "_spark", lambda ys: (_ for _ in ()).throw(RuntimeError("429")))
    monkeypatch.setattr(p, "_fast", lambda y: fast.append(y) or q(y, 1.0))
    with pytest.raises(RuntimeError): p.refresh(["TCS.NS", "INFY.NS"])
    assert fast == []
    assert set(p.quotes(["TCS.NS"])) == {"TCS.NS"} and fast == ["TCS.NS"]   # pages still get the old fallback


@pytest.fixture(params=URLS)
def eng(request):
    e = Engine(Flaky({"TCS.NS": 100.0}), fresh_db(request.param), enforce_hours=False); e.ensure_profile("u")
    return e


def test_matcher_reads_open_orders_at_most_every_5s(eng):
    r = eng.place("u", "TCS.NS", "BUY", 1, "CNC", "LIMIT", limit_price=95.0); assert r["status"] == "OPEN"
    reads = []; orig = eng.db.q
    eng.db.q = lambda sql, *a: (reads.append(sql) if "status='OPEN'" in sql else None) or orig(sql, *a)
    for _ in range(5): assert eng.match_open_orders() == 0            # price above the limit: nothing to do
    assert len(reads) == 1                                             # one read for five checks
    eng.p.px["TCS.NS"] = 94.0
    assert eng.match_open_orders() == 1                                # fills on the next check
    assert eng.db.q("SELECT status FROM orders WHERE id=?", (r["id"],))[0]["status"] == "FILLED"


def test_new_order_seen_at_once(eng):
    eng.match_open_orders()                                            # cache: no open orders
    r = eng.place("u", "TCS.NS", "SELL", 1, "MIS", "LIMIT", limit_price=101.0); assert r["status"] == "OPEN"
    eng.p.px["TCS.NS"] = 101.5
    assert eng.match_open_orders() == 1 and eng.db.q("SELECT status FROM orders WHERE id=?", (r["id"],))[0]["status"] == "FILLED"


def test_stream(monkeypatch, tmp_path):
    c, app = client(monkeypatch, tmp_path)
    monkeypatch.setattr(app, "STREAM_MAX_AGE", 1.2)
    assert c.get("/api/stream?s=TCS.NS").status_code == 401
    assert c.get("/api/stream?s=bad%20sym", headers=ALICE).status_code == 400
    with c.stream("GET", "/api/stream?s=TCS.NS,AAPL.US", headers=ALICE) as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        msgs = [json.loads(l[6:]) for l in r.iter_lines() if l.startswith("data: ")]
    first = msgs[0]["q"]
    assert {"TCS.NS", "AAPL.US", "^NSEI"} <= set(first) and first["TCS.NS"]["price"] > 0 and msgs[0]["now"]
    assert app._streams == {} and app.hub.subs == {}                   # cleaned up when the stream ends
