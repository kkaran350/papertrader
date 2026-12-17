import time, importlib
from fastapi.testclient import TestClient
from test_api import tok

def client(monkeypatch, tmp_path, admins="boss@x.com"):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/a.db"); monkeypatch.setenv("ANYTIME", "1")
    monkeypatch.setenv("AUTH_MODE", "supabase"); monkeypatch.setenv("SUPABASE_JWT_SECRET", "test-secret-test-secret-test-secret!")
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co"); monkeypatch.setenv("ADMIN_EMAILS", admins)
    import auth, admin, app; importlib.reload(auth); importlib.reload(admin); importlib.reload(app)
    return TestClient(app.app), app

BOSS = tok("boss", user_metadata={"email_verified": True})
ALICE = tok("alice")

def test_only_admins_get_in(monkeypatch, tmp_path):
    c, _ = client(monkeypatch, tmp_path)
    assert c.get("/api/admin/overview", headers=ALICE).status_code == 403
    assert c.get("/api/admin/overview").status_code == 401
    assert c.get("/api/profile", headers=ALICE).json()["admin"] is False
    assert c.get("/api/profile", headers=BOSS).json()["admin"] is True
    # an unconfirmed email with the admin's address gets nothing
    assert c.get("/api/admin/overview", headers=tok("boss2", email="boss@x.com", user_metadata={"email_verified": False})).status_code == 403
    o = c.get("/api/admin/overview", headers=BOSS).json()
    assert o["users"]["total"] == 3 and o["server"]["admins"] == 1 and len(o["signups_30d"]) == 30

def test_view_and_manage_an_account(monkeypatch, tmp_path):
    c, app = client(monkeypatch, tmp_path)
    assert c.post("/api/order", json={"symbol": "NSE:TCS", "side": "BUY", "qty": 3}, headers=ALICE).json()["status"] == "FILLED"
    us = c.get("/api/admin/users", headers=BOSS).json()
    assert us["total"] == 2
    a = next(x for x in us["users"] if x["email"] == "alice@x.com")
    assert a["n_fills"] == 1 and a["n_pos"] == 1 and not a["suspended"]
    assert c.get("/api/admin/users?q=ALICE", headers=BOSS).json()["total"] == 1
    for s in ("created", "equity", "return", "trades", "email", "nonsense"):
        assert c.get(f"/api/admin/users?sort={s}", headers=BOSS).status_code == 200

    d = c.get("/api/admin/users/alice", headers=BOSS).json()
    assert d["profile"]["email"] == "alice@x.com" and len(d["holdings"]) == 1 and len(d["fills"]) == 1
    assert c.get("/api/admin/users/nobody", headers=BOSS).status_code == 400

    # extra cash keeps P&L the same
    before = c.get("/api/dashboard", headers=ALICE).json()["funds"]
    assert c.post("/api/admin/users/alice/cash", json={"amount": 50000, "note": "prize"}, headers=BOSS).json()["ok"]
    after = c.get("/api/dashboard", headers=ALICE).json()["funds"]
    assert round(after["available"] - before["available"], 2) == 50000 and after["start"] - before["start"] == 50000
    assert abs(after["total_pnl"] - before["total_pnl"]) < 20          # only the (mock) price drift
    assert c.post("/api/admin/users/alice/cash", json={"amount": -1e8, "note": ""}, headers=BOSS).status_code == 400

    # suspend: blocked, open orders canceled, off the leaderboard; lifted again
    c.post("/api/order", json={"symbol": "NSE:TCS", "side": "BUY", "qty": 1, "type": "LIMIT", "limit_price": 1}, headers=ALICE)
    assert c.post("/api/admin/users/alice/suspend", json={"on": True}, headers=BOSS).json()["ok"]
    r = c.get("/api/dashboard", headers=ALICE); assert r.status_code == 403 and "suspended" in r.json()["detail"]
    assert app.db.val("SELECT COUNT(*) AS n FROM orders WHERE user_id='alice' AND status='OPEN'") == 0
    assert c.post("/api/admin/users/boss/suspend", json={"on": True}, headers=BOSS).status_code == 400
    assert c.post("/api/admin/users/alice/suspend", json={"on": False}, headers=BOSS).json()["ok"]
    assert c.get("/api/dashboard", headers=ALICE).status_code == 200

    assert c.put("/api/admin/users/alice/profile", json={"display_name": "Renamed", "on_leaderboard": False}, headers=BOSS).json()["ok"]
    assert c.get("/api/profile", headers=ALICE).json()["display_name"] == "Renamed"
    assert c.post("/api/admin/users/alice/reset", json={"capital": 200000}, headers=BOSS).json()["ok"]
    assert c.get("/api/dashboard", headers=ALICE).json()["funds"]["available"] == 200000

    assert c.delete("/api/admin/users/boss", headers=BOSS).status_code == 400
    assert c.delete("/api/admin/users/alice", headers=BOSS).json()["ok"]
    assert c.get("/api/admin/users", headers=BOSS).json()["total"] == 1

    log = c.get("/api/admin/log", headers=BOSS).json()
    assert [x["action"] for x in log] == ["delete", "reset", "profile", "unsuspend", "suspend", "cash"]
    assert log[-1]["detail"] == {"amount": 50000.0, "note": "prize"} and log[0]["admin"] == "boss@x.com"
