"""Site administration: an overview of the site, every account, and account actions.

Who is an admin: the emails listed in the ADMIN_EMAILS environment variable (comma-separated), as
proven by a verified login. Every admin action is written to the admin_log table.
"""
import json, os, time
from engine import Rejected

ADMIN_EMAILS = {e.strip().lower() for e in os.getenv("ADMIN_EMAILS", "").split(",") if e.strip()}
SORTS = {"last_seen": "p.last_seen DESC", "created": "p.created_at DESC", "equity": "p.last_equity DESC",
         "return": "(p.last_equity / p.start_cash) DESC", "trades": "n_fills DESC", "email": "p.email ASC"}


def is_admin(u):
    return bool(u.get("email")) and u["email"].lower() in ADMIN_EMAILS and u.get("email_verified") is not False


class Admin:
    def __init__(self, eng):
        self.eng, self.db = eng, eng.db
        self.started = time.time()
        self._susp, self._susp_t = set(), 0.0

    def is_suspended(self, uid):
        """Checked on every request, so kept in memory and re-read from the database every 30 s."""
        if time.time() - self._susp_t > 30:
            self._susp = {r["user_id"] for r in self.db.q("SELECT user_id FROM profiles WHERE suspended=1")}
            self._susp_t = time.time()
        return uid in self._susp

    def log(self, admin, action, target=None, **detail):
        self.db.q("INSERT INTO admin_log(ts, admin, action, target, detail) VALUES(?,?,?,?,?) RETURNING id",
                  (time.time(), admin, action, target, json.dumps(detail) if detail else None))

    def overview(self):
        now = time.time(); d1, d7 = now - 86400, now - 7 * 86400
        u, o, f, top = self.db.batch([
            ("SELECT COUNT(*) AS total, "
             "COALESCE(SUM(CASE WHEN created_at>=? THEN 1 ELSE 0 END),0) AS new_1d, "
             "COALESCE(SUM(CASE WHEN created_at>=? THEN 1 ELSE 0 END),0) AS new_7d, "
             "COALESCE(SUM(CASE WHEN last_seen>=? THEN 1 ELSE 0 END),0) AS active_1d, "
             "COALESCE(SUM(CASE WHEN last_seen>=? THEN 1 ELSE 0 END),0) AS active_7d, "
             "COALESCE(SUM(suspended),0) AS suspended, COALESCE(SUM(last_equity),0) AS equity, "
             "COALESCE(SUM(start_cash),0) AS start FROM profiles", (d1, d7, d1, d7)),
            ("SELECT COALESCE(SUM(CASE WHEN ts>=? THEN 1 ELSE 0 END),0) AS today, "
             "COALESCE(SUM(CASE WHEN status='OPEN' THEN 1 ELSE 0 END),0) AS open, "
             "COALESCE(SUM(CASE WHEN status='REJECTED' AND ts>=? THEN 1 ELSE 0 END),0) AS rejected_today FROM orders", (d1, d1)),
            ("SELECT COUNT(*) AS n, COALESCE(SUM(CASE WHEN ts>=? THEN 1 ELSE 0 END),0) AS today, "
             "COALESCE(SUM(charges),0) AS charges FROM fills", (d1,)),
            ("SELECT symbol, COUNT(*) AS n FROM fills WHERE ts>=? GROUP BY symbol ORDER BY n DESC LIMIT 8", (d7,)),
        ])
        u, o, f = u[0], o[0], f[0]
        days = self.db.q("SELECT created_at FROM profiles WHERE created_at>=?", (now - 30 * 86400,))
        signups = [0] * 30
        for r in days: signups[min(29, int((now - r["created_at"]) // 86400))] += 1
        return {"users": u, "orders": o, "fills": f, "top_symbols": top, "signups_30d": signups[::-1],
                "server": {"uptime_s": round(now - self.started), "commit": (os.getenv("RENDER_GIT_COMMIT") or "")[:7] or None,
                           "markets": {m: self.eng.is_open(m) for m in ("IN", "US")}, "admins": len(ADMIN_EMAILS)}}

    def users(self, q="", sort="last_seen", limit=50, offset=0):
        where, params = "", []
        if q:
            where = "WHERE lower(p.email) LIKE ? OR lower(p.display_name) LIKE ? OR p.user_id = ?"
            like = f"%{q.lower()}%"; params = [like, like, q]
        order = SORTS.get(sort, SORTS["last_seen"])
        rows, total = self.db.batch([
            ("SELECT p.user_id, p.email, p.display_name, p.cash, p.start_cash, p.last_equity, p.created_at, p.last_seen, "
             "p.suspended, p.on_leaderboard, COALESCE(f.n, 0) AS n_fills, COALESCE(x.n, 0) AS n_pos FROM profiles p "
             "LEFT JOIN (SELECT user_id, COUNT(*) AS n FROM fills GROUP BY user_id) f ON f.user_id=p.user_id "
             "LEFT JOIN (SELECT user_id, COUNT(*) AS n FROM positions GROUP BY user_id) x ON x.user_id=p.user_id "
             f"{where} ORDER BY {order} NULLS LAST LIMIT ? OFFSET ?", (*params, limit, offset)),
            (f"SELECT COUNT(*) AS n FROM profiles p {where}", tuple(params)),
        ])
        for r in rows:
            eq = r["last_equity"] if r["last_equity"] is not None else r["cash"]
            r["return_pct"] = round((eq / r["start_cash"] - 1) * 100, 2) if r["start_cash"] else 0
            r["suspended"], r["on_leaderboard"] = bool(r["suspended"]), bool(r["on_leaderboard"])
            r["admin"] = (r["email"] or "").lower() in ADMIN_EMAILS
        return {"users": rows, "total": total[0]["n"]}

    def _profile(self, uid):
        p = self.db.one("SELECT user_id, email, display_name, cash, start_cash, last_equity, created_at, last_seen, "
                        "suspended, on_leaderboard FROM profiles WHERE user_id=?", (uid,))
        if not p: raise Rejected("No such account")
        p["suspended"], p["on_leaderboard"] = bool(p["suspended"]), bool(p["on_leaderboard"])
        p["admin"] = (p["email"] or "").lower() in ADMIN_EMAILS
        return p

    def user(self, uid):
        """Everything about one account, read-only: the same dashboard the trader sees, plus their history."""
        p = self._profile(uid)
        d = self.eng.dashboard(uid)
        wl = d.pop("watchlist", [])
        return {"profile": p, "funds": d["funds"], "positions": d["positions"], "holdings": d["holdings"],
                "orders": (d["orders"] or [])[:100], "fills": (d["fills"] or [])[:100], "watchlist": wl,
                "analytics": self.eng.analytics(uid), "equity": self.eng.equity_curve(uid)[-400:]}

    def set_suspended(self, admin, uid, on):
        p = self._profile(uid)
        if p["admin"]: raise Rejected("Admin accounts can't be suspended")
        self.db.q("UPDATE profiles SET suspended=? WHERE user_id=? RETURNING user_id", (1 if on else 0, uid))
        if on:   # stop their pending orders from filling while they are suspended
            self.db.q("UPDATE orders SET status='CANCELED', reason='Account suspended' WHERE user_id=? AND status='OPEN' RETURNING id", (uid,))
        self.eng._lb = (0, None)
        (self._susp.add if on else self._susp.discard)(uid)
        self.log(admin, "suspend" if on else "unsuspend", uid, email=p["email"])

    def adjust_cash(self, admin, uid, amount, note=""):
        """Add (or take away) virtual cash. Starting capital moves by the same amount, so their P&L is unchanged."""
        with self.db.tx() as t:
            row = self.eng._lock(t, uid)
            if row["cash"] + amount < 0: raise Rejected("That would make their cash negative")
            if row["start_cash"] + amount <= 0: raise Rejected("Starting capital must stay above zero")
            t.x("UPDATE profiles SET cash=cash+?, start_cash=start_cash+?, last_equity=COALESCE(last_equity,0)+? WHERE user_id=?",
                (amount, amount, amount, uid))
        self.eng._lb = (0, None)
        self.log(admin, "cash", uid, amount=amount, note=note)

    def reset(self, admin, uid, capital):
        self._profile(uid); self.eng.reset(uid, capital)
        self.log(admin, "reset", uid, capital=capital)

    def update_profile(self, admin, uid, display_name=None, on_leaderboard=None):
        self._profile(uid); self.eng.update_profile(uid, display_name, on_leaderboard)
        self.log(admin, "profile", uid, display_name=display_name, on_leaderboard=on_leaderboard)

    def delete(self, admin, uid):
        p = self._profile(uid)
        if p["admin"]: raise Rejected("Admin accounts can't be deleted from here")
        self.eng.delete_user(uid)
        self.log(admin, "delete", uid, email=p["email"])
        return p

    def logs(self, limit=100):
        rows = self.db.q("SELECT id, ts, admin, action, target, detail FROM admin_log ORDER BY id DESC LIMIT ?", (limit,))
        for r in rows: r["detail"] = json.loads(r["detail"]) if r["detail"] else None
        return rows
