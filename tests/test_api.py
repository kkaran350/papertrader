import os, time, importlib, jwt, pytest
from fastapi.testclient import TestClient

def make_client(monkeypatch, tmp_path, mode):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/t.db"); monkeypatch.setenv("ANYTIME", "1")
    monkeypatch.setenv("AUTH_MODE", mode); monkeypatch.setenv("SUPABASE_JWT_SECRET", "test-secret-test-secret-test-secret!")
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    import auth, app; importlib.reload(auth); importlib.reload(app)
    return TestClient(app.app)

def tok(sub, secret="test-secret-test-secret-test-secret!", **kw):
    claims = {"sub": sub, "email": f"{sub}@x.com", "aud": "authenticated", "role": "authenticated", "exp": int(time.time()) + 600, **kw}
    return {"Authorization": "Bearer " + jwt.encode(claims, secret, algorithm="HS256")}

def test_supabase_jwt(monkeypatch, tmp_path):
    c = make_client(monkeypatch, tmp_path, "supabase")
    assert c.get("/api/dashboard").status_code == 401
    assert c.get("/api/dashboard", headers=tok("u1", secret="wrong-secret-wrong-secret-wrong!!")).status_code == 401
    assert c.get("/api/dashboard", headers=tok("u1", exp=int(time.time()) - 5)).status_code == 401
    assert c.get("/api/dashboard", headers=tok("u1", role="anon")).status_code == 401
    assert c.get("/api/dashboard", headers={"Authorization": "Bearer dev:a@b.com"}).status_code == 401  # dev tokens refused
    r = c.post("/api/order", json={"symbol": "NSE:RELIANCE", "side": "BUY", "qty": 2}, headers=tok("u1"))
    assert r.json()["status"] == "FILLED"
    assert c.get("/api/dashboard", headers=tok("u2")).json()["holdings"] == []
    assert len(c.get("/api/dashboard", headers=tok("u1")).json()["holdings"]) == 1

def test_validation_and_limits(monkeypatch, tmp_path):
    c = make_client(monkeypatch, tmp_path, "dev"); h = {"Authorization": "Bearer dev:a@b.com"}
    assert c.get("/api/quote?symbol=<script>", headers=h).status_code == 400
    assert c.post("/api/order", json={"symbol": "TCS", "side": "BUY", "qty": -1}, headers=h).status_code == 422
    assert c.put("/api/profile", json={"display_name": "<b>x</b>"}, headers=h).status_code == 422
    assert c.put("/api/profile", json={"display_name": "Karan T"}, headers=h).status_code == 200
    codes = [c.post("/api/order", json={"symbol": "TCS", "side": "BUY", "qty": 1}, headers=h).status_code for _ in range(35)]
    assert codes.count(429) == 5
    r = c.get("/"); assert "Content-Security-Policy" in r.headers and r.status_code == 200
    assert c.get("/terms").status_code == 200 and c.get("/privacy").status_code == 200
    assert c.delete("/api/account", headers=h).json()["ok"]
