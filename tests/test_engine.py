import os, threading, pytest
from data import MockProvider
from db import DB
from engine import Engine

URLS = ["sqlite:///:memory:"] + ([os.environ["TEST_PG_URL"]] if os.getenv("TEST_PG_URL") else [])

@pytest.fixture(params=URLS)
def eng(request):
    db = DB(request.param)
    if db.pg:
        with db.tx() as t:
            for tb in ("profiles", "positions", "orders", "fills", "watchlist", "snapshots"): t.x(f"DELETE FROM {tb}")
    e = Engine(MockProvider(), db, enforce_hours=False)
    for u in ("alice", "bob"): e.ensure_profile(u, f"{u}@x.com")
    return e

def invariant(e, uid):
    f = e.dashboard(uid)["funds"]
    assert abs(f["total_pnl"] - (f["unrealized"] + f["realized"])) < 0.02, f

def test_users_are_isolated(eng):
    assert eng.place("alice", "RELIANCE", "BUY", 10)["status"] == "FILLED"
    a, b = eng.dashboard("alice"), eng.dashboard("bob")
    assert len(a["holdings"]) == 1 and b["holdings"] == [] and b["orders"] == []
    assert b["funds"]["equity"] == 1_000_000
    oid = eng.place("alice", "SBIN", "BUY", 1, "CNC", "LIMIT", 1.0)["id"]
    eng.cancel("bob", oid)                                   # bob can't cancel alice's order
    assert eng.dashboard("alice")["orders"][0]["status"] == "OPEN"
    assert eng.place("bob", "RELIANCE", "SELL", 5)["status"] == "REJECTED"   # bob holds nothing

def test_accounting_mis_and_cnc(eng):
    eng.place("alice", "INFY", "SELL", 20, "MIS"); eng.place("alice", "INFY", "BUY", 30, "MIS")
    eng.place("alice", "TCS", "BUY", 5); eng.place("alice", "TCS", "SELL", 2)
    invariant(eng, "alice")
    eng.place("alice", "INFY", "SELL", 10, "MIS")
    assert eng.dashboard("alice")["positions"] == []
    invariant(eng, "alice")

def test_no_overspend_under_concurrency(eng):
    eng.reset("alice", 100_000)
    px = eng.p.quote("RELIANCE")["price"]; qty = int(60_000 // px)  # each order ~60% of cash: only one can fill
    res = []
    ts = [threading.Thread(target=lambda: res.append(eng.place("alice", "RELIANCE", "BUY", qty)["status"])) for _ in range(6)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert res.count("FILLED") == 1, res
    assert eng.dashboard("alice")["funds"]["available"] >= 0

def test_leaderboard_and_privacy(eng):
    eng.place("alice", "TCS", "BUY", 3); eng.place("bob", "ITC", "BUY", 3)
    eng.value_all()
    lb = eng.leaderboard("alice")
    assert lb["total"] == 2 and lb["me"]["name"].startswith("Trader-")
    assert all("user_id" not in r and "email" not in r for r in lb["top"])
    eng.update_profile("bob", on_leaderboard=False)
    assert eng.leaderboard("alice")["total"] == 1

def test_display_name_unique(eng):
    eng.update_profile("alice", display_name="Ace")
    with pytest.raises(Exception): eng.update_profile("bob", display_name="ace")

def test_delete_user(eng):
    eng.place("alice", "TCS", "BUY", 3); eng.delete_user("alice")
    for tb in ("profiles", "positions", "orders", "fills", "watchlist", "snapshots"):
        assert eng.db.val(f"SELECT COUNT(*) AS n FROM {tb} WHERE user_id=?", ("alice",)) == 0
    assert eng.db.val("SELECT COUNT(*) AS n FROM profiles WHERE user_id=?", ("bob",)) == 1

def test_open_orders_matched_by_shared_worker(eng):
    px = eng.p.quote("SBIN")["price"]
    for u in ("alice", "bob"): eng.place(u, "SBIN", "BUY", 1, "CNC", "LIMIT", round(px * 1.05, 2))  # marketable: fills now
    eng.place("alice", "SBIN", "BUY", 1, "CNC", "LIMIT", round(px * 0.5, 2))                         # rests
    eng.match_open_orders()
    assert [o["status"] for o in eng.dashboard("alice")["orders"]] == ["OPEN", "FILLED"]

def test_history_sent_only_when_changed(eng):
    eng.place("alice", "RELIANCE", "BUY", 3)
    d = eng.dashboard("alice"); h = d["h"]
    assert len(d["orders"]) == 1 and len(d["fills"]) == 1
    again = eng.dashboard("alice", hist=h)
    assert again["orders"] is None and again["fills"] is None and again["h"] == h
    assert again["funds"] == d["funds"] or again["funds"]["realized"] == d["funds"]["realized"]
    oid = eng.place("alice", "SBIN", "BUY", 1, "CNC", "LIMIT", 1.0)["id"]    # new order: history changes
    d2 = eng.dashboard("alice", hist=h)
    assert d2["h"] != h and d2["orders"][0]["status"] == "OPEN"
    eng.cancel("alice", oid)                                                  # same count, new status
    d3 = eng.dashboard("alice", hist=d2["h"])
    assert d3["h"] != d2["h"] and d3["orders"][0]["status"] == "CANCELED"
