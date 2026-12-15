"""Multi-user paper trading engine. Every method that touches account data takes a user_id."""
import time, threading
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo
from costs import charges
from data import to_yahoo, INDICES

IST = ZoneInfo("Asia/Kolkata")
SLIPPAGE = 0.0005          # 5 bps against you on market / SL-M orders
MIS_LEVERAGE = 5           # intraday margin: 20% of order value
START_CASH = 1_000_000.0
SQUAREOFF = dtime(15, 15)
DEFAULT_WATCHLIST = ["RELIANCE", "TCS", "HDFCBANK", "INFY", "ICICIBANK", "SBIN", "ITC", "BHARTIARTL"]
INTRADAY_SNAP_EVERY = 300  # seconds between intraday equity snapshots
INTRADAY_KEEP_DAYS = 7

def market_open(now=None):
    now = now or datetime.now(IST)
    return now.weekday() < 5 and dtime(9, 15) <= now.time() <= dtime(15, 30)

def tick(x): return round(round(x / 0.05) * 0.05, 2)
def exch(sym): return "BO" if sym.endswith(".BO") else "NS"
def today_ist(): return datetime.now(IST).date().isoformat()

class Rejected(Exception): pass

class Engine:
    def __init__(self, provider, db, enforce_hours=True):
        self.p, self.db, self.enforce_hours = provider, db, enforce_hours
        self._seen, self._snap, self._lb = {}, {}, (0, None)
        self._mem = threading.Lock()

    def is_open(self): return market_open() or not self.enforce_hours

    # ---------- profiles ----------
    def ensure_profile(self, uid, email=None):
        now = time.time()
        if now - self._seen.get(uid, 0) < 60: return
        # existing account (the usual case): one statement, one round trip to the database
        if self.db.q("UPDATE profiles SET last_seen=?, email=COALESCE(?, email) WHERE user_id=? RETURNING user_id", (now, email, uid)):
            self._seen[uid] = now; return
        with self.db.tx() as t:
            if not t.one("SELECT 1 AS x FROM profiles WHERE user_id=?", (uid,)):
                t.x("INSERT INTO profiles(user_id,email,display_name,cash,start_cash,last_equity,created_at,last_seen) "
                    "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(user_id) DO NOTHING",
                    (uid, email, f"Trader-{uid.replace('-', '')[:5].upper()}", START_CASH, START_CASH, START_CASH, now, now))
                for i, s in enumerate(DEFAULT_WATCHLIST):
                    t.x("INSERT INTO watchlist VALUES(?,?,?) ON CONFLICT DO NOTHING", (uid, to_yahoo(s), i))
                t.x("INSERT INTO snapshots VALUES(?,?,?,'D')", (uid, now, START_CASH))
            else:
                t.x("UPDATE profiles SET last_seen=?, email=COALESCE(?, email) WHERE user_id=?", (now, email, uid))
        self._seen[uid] = now

    def profile(self, uid):
        p = self.db.one("SELECT display_name, on_leaderboard, start_cash, created_at FROM profiles WHERE user_id=?", (uid,))
        return {"display_name": p["display_name"], "on_leaderboard": bool(p["on_leaderboard"]),
                "start_cash": p["start_cash"], "created_at": p["created_at"]}

    def update_profile(self, uid, display_name=None, on_leaderboard=None):
        with self.db.tx() as t:
            if display_name is not None:
                if t.one("SELECT 1 AS x FROM profiles WHERE lower(display_name)=lower(?) AND user_id<>?", (display_name, uid)):
                    raise Rejected("That display name is taken")
                t.x("UPDATE profiles SET display_name=? WHERE user_id=?", (display_name, uid))
            if on_leaderboard is not None:
                t.x("UPDATE profiles SET on_leaderboard=? WHERE user_id=?", (1 if on_leaderboard else 0, uid))
        self._lb = (0, None)

    def _lock(self, t, uid):
        """Lock the user's account row for the rest of the transaction (Postgres); SQLite is already serialised."""
        row = t.one("SELECT cash, start_cash FROM profiles WHERE user_id=?" + (" FOR UPDATE" if self.db.pg else ""), (uid,))
        if not row: raise Rejected("Account not found")
        return row

    # ---------- placing ----------
    def place(self, uid, symbol, side, qty, product="CNC", otype="MARKET", limit_price=None, trigger_price=None, tag=""):
        symbol, side, product, otype = to_yahoo(symbol), side.upper(), product.upper(), otype.upper()
        def reject(reason):
            with self.db.tx() as t:
                oid = t.one("INSERT INTO orders(user_id,ts,symbol,side,qty,product,type,limit_price,trigger_price,status,reason,tag) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id",
                            (uid, time.time(), symbol, side, qty, product, otype, limit_price, trigger_price, "REJECTED", reason, tag))["id"]
            return {"id": oid, "status": "REJECTED", "reason": reason}
        if symbol.startswith("^"): return reject("Indices cannot be traded")
        if side not in ("BUY", "SELL"): return reject("Side must be BUY or SELL")
        if product not in ("CNC", "MIS"): return reject("Product must be CNC (delivery) or MIS (intraday)")
        if otype not in ("MARKET", "LIMIT", "SL", "SL-M"): return reject("Unknown order type")
        if not isinstance(qty, int) or qty <= 0: return reject("Quantity must be a positive whole number")
        if otype in ("LIMIT", "SL") and not (limit_price and limit_price > 0): return reject("Price is required")
        if otype in ("SL", "SL-M") and not (trigger_price and trigger_price > 0): return reject("Trigger price is required")
        if limit_price: limit_price = tick(limit_price)
        if trigger_price: trigger_price = tick(trigger_price)
        try: px = self.p.quote(symbol)["price"]           # network call stays outside the transaction
        except Exception: return reject("Unknown symbol or no price available")
        if otype in ("SL", "SL-M"):
            if side == "BUY" and trigger_price <= px: return reject(f"Trigger price must be above LTP (₹{px:.2f}) for a BUY stop-loss")
            if side == "SELL" and trigger_price >= px: return reject(f"Trigger price must be below LTP (₹{px:.2f}) for a SELL stop-loss")
        if otype == "SL" and side == "BUY" and limit_price < trigger_price: return reject("Limit price must be ≥ trigger for BUY SL")
        if otype == "SL" and side == "SELL" and limit_price > trigger_price: return reject("Limit price must be ≤ trigger for SELL SL")
        with self.db.tx() as t:
            acct = self._lock(t, uid)
            pos = t.one("SELECT qty FROM positions WHERE user_id=? AND symbol=? AND product=?", (uid, symbol, product))
            pq = pos["qty"] if pos else 0
            err = None
            if product == "CNC" and side == "SELL" and pq < qty:
                err = f"Insufficient holdings: you hold {pq} of {symbol}. Short selling is only allowed in Intraday (MIS)."
            else:
                need = self._required(symbol, side, qty, product, limit_price or trigger_price or px, pq)
                if need > acct["cash"] + 1e-6:
                    err = f"Insufficient funds: need ₹{need:,.2f}, available ₹{acct['cash']:,.2f}"
            status = "REJECTED" if err else "OPEN"
            reason = err or ("" if self.is_open() else "After-market order: queued until the market opens")
            oid = t.one("INSERT INTO orders(user_id,ts,symbol,side,qty,product,type,limit_price,trigger_price,status,reason,tag) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id",
                        (uid, time.time(), symbol, side, qty, product, otype, limit_price, trigger_price, status, reason, tag))["id"]
            if not err and self.is_open(): self._process_one(t, oid, px)
            r = t.one("SELECT status, reason FROM orders WHERE id=?", (oid,))
        return {"id": oid, "status": r["status"], "reason": r["reason"]}

    def _required(self, symbol, side, qty, product, price, pq):
        """Cash needed (incl. estimated charges) for the part of the order that opens new exposure."""
        if product == "CNC":
            return price * qty + charges(side, price * qty, False, exch(symbol)) if side == "BUY" else 0.0
        closing = min(abs(pq), qty) if pq * (1 if side == "BUY" else -1) < 0 else 0
        opening = qty - closing
        return price * opening / MIS_LEVERAGE + charges(side, price * qty, True, exch(symbol)) if opening else 0.0

    def estimate(self, uid, symbol, side, qty, price, product):
        symbol, side, product = to_yahoo(symbol), side.upper(), product.upper()
        pos = self.db.one("SELECT qty FROM positions WHERE user_id=? AND symbol=? AND product=?", (uid, symbol, product))
        cash = self.db.val("SELECT cash FROM profiles WHERE user_id=?", (uid,))
        v = price * qty
        return {"value": round(v, 2), "charges": charges(side, v, product == "MIS", exch(symbol)),
                "required": round(self._required(symbol, side, qty, product, price, pos["qty"] if pos else 0), 2),
                "available": round(cash, 2)}

    # ---------- matching ----------
    def _evaluate(self, t, o, px):
        buy, typ = o["side"] == "BUY", o["type"]
        slip = px * (1 + SLIPPAGE) if buy else px * (1 - SLIPPAGE)
        if typ == "MARKET": return slip
        if typ in ("SL", "SL-M"):
            trig = o["trigger_price"]
            if not (px >= trig if buy else px <= trig): return None
            if typ == "SL-M": return slip
            t.x("UPDATE orders SET type='LIMIT', reason='Stop-loss triggered' WHERE id=?", (o["id"],))
        lp = o["limit_price"]
        if (buy and px <= lp) or (not buy and px >= lp): return px
        return None

    def _process_one(self, t, oid, px):
        o = t.one("SELECT * FROM orders WHERE id=? AND status='OPEN'", (oid,))
        if not o: return
        fp = self._evaluate(t, o, px)
        if fp is not None: self._execute(t, o, fp)

    def _execute(self, t, o, price):
        """Fill an order. Caller holds the user's account lock inside transaction t."""
        price = round(price, 2)
        uid, sym, prod, side, qty, oid = o["user_id"], o["symbol"], o["product"], o["side"], o["qty"], o["id"]
        def fail(reason): t.x("UPDATE orders SET status='REJECTED', reason=? WHERE id=?", (reason, oid))
        sgn = 1 if side == "BUY" else -1
        row = t.one("SELECT qty, avg, margin FROM positions WHERE user_id=? AND symbol=? AND product=?", (uid, sym, prod))
        pq, pa, pm = (row["qty"], row["avg"], row["margin"]) if row else (0, 0.0, 0.0)
        value = price * qty; fee = charges(side, value, prod == "MIS", exch(sym))
        cash = t.val("SELECT cash FROM profiles WHERE user_id=?", (uid,))
        gross, nm, is_close = 0.0, 0.0, 0
        if prod == "CNC":
            if side == "BUY":
                nq = pq + qty; na = (pa * pq + value) / nq; cash -= value + fee
            else:
                if pq < qty: return fail("Insufficient holdings")
                gross = (price - pa) * qty; nq, na = pq - qty, pa; cash += value - fee; is_close = 1
            if cash < -1e-6: return fail("Insufficient funds")
        else:
            cq = min(abs(pq), qty) if pq * sgn < 0 else 0
            oq = qty - cq; nm = pm; na = pa
            if cq:
                gross = (price - pa) * cq * (1 if pq > 0 else -1); rel = pm * cq / abs(pq)
                nm -= rel; cash += rel + gross; is_close = 1
            if oq:
                need = price * oq / MIS_LEVERAGE; cash -= need; nm += need
                na = (pa * abs(pq) + price * oq) / (abs(pq) + oq) if pq * sgn > 0 else price
            nq = pq + sgn * qty; cash -= fee
            if cash < -1e-6: return fail("Insufficient margin")
        if nq == 0:
            t.x("DELETE FROM positions WHERE user_id=? AND symbol=? AND product=?", (uid, sym, prod))
        else:
            t.x("INSERT INTO positions VALUES(?,?,?,?,?,?) ON CONFLICT(user_id, symbol, product) "
                "DO UPDATE SET qty=excluded.qty, avg=excluded.avg, margin=excluded.margin", (uid, sym, prod, nq, na, nm))
        t.x("UPDATE profiles SET cash=? WHERE user_id=?", (cash, uid))
        t.x("INSERT INTO fills(order_id,user_id,ts,symbol,product,side,qty,price,charges,realized,is_close) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (oid, uid, time.time(), sym, prod, side, qty, price, fee, gross - fee, is_close))
        t.x("UPDATE orders SET status='FILLED', filled_price=? WHERE id=?", (price, oid))

    def cancel(self, uid, oid):
        with self.db.tx() as t:
            t.x("UPDATE orders SET status='CANCELED', reason='Canceled by user' WHERE id=? AND user_id=? AND status='OPEN'", (oid, uid))

    # ---------- shared background work (one loop for all users) ----------
    def match_open_orders(self):
        if not self.is_open(): return 0
        opens = self.db.q("SELECT id, user_id, symbol FROM orders WHERE status='OPEN' ORDER BY id LIMIT 5000")
        if not opens: return 0
        quotes = self.p.quotes({o["symbol"] for o in opens})   # one fetch per symbol, shared by every user
        n = 0
        for o in opens:
            q = quotes.get(o["symbol"])
            if not q: continue
            try:
                with self.db.tx() as t:
                    self._lock(t, o["user_id"]); self._process_one(t, o["id"], q["price"]); n += 1
            except Exception as e: print("match error", o["id"], e)
        return n

    def squareoff(self):
        """Close every intraday position at 15:15 IST (or if any survived past the close)."""
        if not self.enforce_hours: return
        now = datetime.now(IST)
        if market_open(now) and now.time() < SQUAREOFF: return
        with self.db.tx() as t:
            if market_open(now):   # don't cancel after-market MIS orders queued for tomorrow
                t.x("UPDATE orders SET status='CANCELED', reason='Auto square-off' WHERE status='OPEN' AND product='MIS'")
        mis = self.db.q("SELECT * FROM positions WHERE product='MIS'")
        if not mis: return
        quotes = self.p.quotes({m["symbol"] for m in mis})
        for m in mis:
            q = quotes.get(m["symbol"])
            if not q: continue
            with self.db.tx() as t:
                self._lock(t, m["user_id"])
                cur = t.one("SELECT qty FROM positions WHERE user_id=? AND symbol=? AND product='MIS'", (m["user_id"], m["symbol"]))
                if not cur: continue
                oid = t.one("INSERT INTO orders(user_id,ts,symbol,side,qty,product,type,status,reason,tag) "
                            "VALUES(?,?,?,?,?,'MIS','MARKET','OPEN','','auto square-off') RETURNING id",
                            (m["user_id"], time.time(), m["symbol"], "SELL" if cur["qty"] > 0 else "BUY", abs(cur["qty"])))["id"]
                self._execute(t, t.one("SELECT * FROM orders WHERE id=?", (oid,)), q["price"])

    def value_all(self, kind=None):
        """Mark every account to market (for the leaderboard) and optionally record equity snapshots."""
        pos = self.db.q("SELECT user_id, symbol, product, qty, avg, margin FROM positions")
        quotes = self.p.quotes({p["symbol"] for p in pos}) if pos else {}
        eq = {r["user_id"]: (r["cash"], r["last_equity"]) for r in self.db.q("SELECT user_id, cash, last_equity FROM profiles")}
        val = {u: c for u, (c, _) in eq.items()}
        for p in pos:
            ltp = quotes[p["symbol"]]["price"] if p["symbol"] in quotes else p["avg"]
            val[p["user_id"]] = val.get(p["user_id"], 0) + (ltp * p["qty"] if p["product"] == "CNC" else p["margin"] + (ltp - p["avg"]) * p["qty"])
        holders = {p["user_id"] for p in pos}
        now = time.time()
        with self.db.tx() as t:
            for u, v in val.items():
                v = round(v, 2)
                if eq.get(u, (0, None))[1] != v: t.x("UPDATE profiles SET last_equity=? WHERE user_id=?", (v, u))
                if kind == "I" and u in holders: t.x("INSERT INTO snapshots VALUES(?,?,?,'I')", (u, now, v))
                if kind == "D" and (u in holders or eq.get(u, (0, None))[1] != v): t.x("INSERT INTO snapshots VALUES(?,?,?,'D')", (u, now, v))
        self._lb = (0, None)

    def prune(self):
        with self.db.tx() as t:
            t.x("DELETE FROM snapshots WHERE kind='I' AND ts<?", (time.time() - INTRADAY_KEEP_DAYS * 86400,))

    # ---------- watchlist ----------
    def wl_add(self, uid, symbol):
        y = to_yahoo(symbol)
        if y.startswith("^"): return False
        if self.db.val("SELECT COUNT(*) AS n FROM watchlist WHERE user_id=?", (uid,)) >= 50: raise Rejected("Watchlist is limited to 50 stocks")
        try: self.p.quote(y)
        except Exception: return False
        with self.db.tx() as t:
            n = t.val("SELECT COALESCE(MAX(pos),-1)+1 AS n FROM watchlist WHERE user_id=?", (uid,))
            t.x("INSERT INTO watchlist VALUES(?,?,?) ON CONFLICT DO NOTHING", (uid, y, n))
        return True
    def wl_remove(self, uid, symbol):
        with self.db.tx() as t: t.x("DELETE FROM watchlist WHERE user_id=? AND symbol=?", (uid, to_yahoo(symbol)))

    # ---------- reporting ----------
    def dashboard(self, uid, extra=(), hist=None):
        """Everything the main screen needs. All reads go to the database in one round trip.
        Order and trade history are left out (None) when `hist` shows the browser already has them."""
        today0 = datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        pos, wl, oo, agg, acct, ofp, orders, fills = self.db.batch([
            ("SELECT * FROM positions WHERE user_id=?", (uid,)),
            ("SELECT symbol FROM watchlist WHERE user_id=? ORDER BY pos", (uid,)),
            ("SELECT DISTINCT symbol FROM orders WHERE user_id=? AND status='OPEN'", (uid,)),
            ("SELECT COALESCE(SUM(realized),0) AS r, COALESCE(SUM(charges),0) AS c, "
             "COALESCE(SUM(CASE WHEN ts>=? THEN realized ELSE 0 END),0) AS rt, COUNT(*) AS n, COALESCE(MAX(id),0) AS mx "
             "FROM fills WHERE user_id=?", (today0, uid)),
            ("SELECT cash, start_cash, display_name FROM profiles WHERE user_id=?", (uid,)),
            ("SELECT COUNT(*) AS n, COALESCE(MAX(id),0) AS mx, COALESCE(SUM(CASE WHEN status='OPEN' THEN 1 ELSE 0 END),0) AS op, "
             "COALESCE(SUM(CASE WHEN status='OPEN' AND type='LIMIT' THEN 1 ELSE 0 END),0) AS ol FROM orders WHERE user_id=?", (uid,)),
            ("SELECT * FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 100", (uid,)),
            ("SELECT * FROM fills WHERE user_id=? ORDER BY id DESC LIMIT 100", (uid,)),
        ])
        f, acct, ofp = agg[0], acct[0], ofp[0]
        token = f"{ofp['n']}.{ofp['mx']}.{ofp['op']}.{ofp['ol']}.{f['n']}.{f['mx']}"
        wl = [r["symbol"] for r in wl]; oo = {r["symbol"] for r in oo}
        want = {p["symbol"] for p in pos} | set(wl) | oo | {to_yahoo(e) for e in extra} | set(INDICES)
        Q = self.p.quotes(want)
        qd = {s: {"price": round(q["price"], 2), "prev": round(q["prev_close"], 2), "open": round(q.get("open") or q["price"], 2), "w52_high": q.get("w52_high"), "w52_low": q.get("w52_low"),
                  "high": round(q.get("high") or q["price"], 2), "low": round(q.get("low") or q["price"], 2),
                  "chg": round(q["price"] - q["prev_close"], 2),
                  "chg_pct": round((q["price"] / q["prev_close"] - 1) * 100, 2) if q["prev_close"] else 0} for s, q in Q.items()}
        positions, holdings = [], []
        hold_val = hold_cost = mis_margin = mis_unreal = day_pnl = 0.0
        for p in pos:
            q = qd.get(p["symbol"]); ltp = q["price"] if q else p["avg"]; prev = q["prev"] if q else p["avg"]
            cost = p["avg"] * abs(p["qty"]); unreal = (ltp - p["avg"]) * p["qty"]
            row = {"symbol": p["symbol"], "product": p["product"], "qty": p["qty"], "avg": round(p["avg"], 2), "ltp": ltp,
                   "value": round(ltp * p["qty"], 2), "cost": round(cost, 2), "pnl": round(unreal, 2),
                   "pnl_pct": round(unreal / cost * 100, 2) if cost else 0, "day_chg_pct": q["chg_pct"] if q else 0}
            if p["product"] == "CNC":
                row["day_pnl"] = round((ltp - prev) * p["qty"], 2); holdings.append(row)
                hold_val += ltp * p["qty"]; hold_cost += cost
            else:
                row["day_pnl"] = row["pnl"]; row["margin"] = round(p["margin"], 2); positions.append(row)
                mis_margin += p["margin"]; mis_unreal += unreal
            day_pnl += row["day_pnl"]
        rt = f["rt"]
        cash, start = acct["cash"], acct["start_cash"]
        equity = round(cash + hold_val + mis_margin + mis_unreal, 2)
        now = time.time()
        if pos and self.is_open() and now - self._snap.get(uid, 0) > INTRADAY_SNAP_EVERY:
            with self.db.tx() as t: t.x("INSERT INTO snapshots VALUES(?,?,?,'I')", (uid, now, equity))
            self._snap[uid] = now
        for r in orders + fills: r.pop("user_id", None)
        if hist == token: orders = fills = None          # unchanged since the browser's last copy
        return {"market_open": self.is_open(), "now": now, "quotes": qd, "watchlist": wl, "display_name": acct["display_name"],
                "indices": {k: {"name": v, **qd[k]} for k, v in INDICES.items() if k in qd},
                "funds": {"equity": equity, "available": round(cash, 2), "margin_used": round(mis_margin, 2),
                          "holdings_value": round(hold_val, 2), "invested": round(hold_cost, 2), "start": start,
                          "unrealized": round(hold_val - hold_cost + mis_unreal, 2), "realized": round(f["r"], 2),
                          "charges": round(f["c"], 2), "day_pnl": round(day_pnl + rt, 2),
                          "total_pnl": round(equity - start, 2), "total_pnl_pct": round((equity / start - 1) * 100, 2)},
                "positions": positions, "holdings": holdings, "orders": orders, "fills": fills, "h": token}

    def equity_curve(self, uid):
        rows = self.db.q("SELECT ts, equity FROM snapshots WHERE user_id=? AND (kind='D' OR ts>=?) ORDER BY ts",
                         (uid, time.time() - INTRADAY_KEEP_DAYS * 86400))
        return [[r["ts"], r["equity"]] for r in rows][-2000:]

    def analytics(self, uid):
        cl = [r["realized"] + r["charges"] for r in self.db.q("SELECT realized, charges FROM fills WHERE user_id=? AND is_close=1", (uid,))]
        nfills = self.db.val("SELECT COUNT(*) AS n FROM fills WHERE user_id=?", (uid,))
        fees = self.db.val("SELECT COALESCE(SUM(charges),0) AS c FROM fills WHERE user_id=?", (uid,))
        wins, losses = [x for x in cl if x > 0], [x for x in cl if x <= 0]
        peak = mdd = 0
        for _, e in self.equity_curve(uid):
            peak = max(peak, e); mdd = max(mdd, (peak - e) / peak * 100 if peak else 0)
        gl = abs(sum(losses))
        return {"trades": nfills, "closed": len(cl), "win_rate": round(len(wins) / len(cl) * 100, 1) if cl else 0,
                "avg_win": round(sum(wins) / len(wins), 2) if wins else 0, "avg_loss": round(sum(losses) / len(losses), 2) if losses else 0,
                "profit_factor": round(sum(wins) / gl, 2) if gl else (None if not wins else 999),
                "best": round(max(cl), 2) if cl else 0, "worst": round(min(cl), 2) if cl else 0,
                "charges": round(fees, 2), "max_drawdown_pct": round(mdd, 2)}

    def leaderboard(self, uid, limit=50):
        """Ranked by return %. Only accounts that opted in and have made at least one trade. Cached for 60 s."""
        with self._mem:
            ts, rows = self._lb
            if rows is None or time.time() - ts > 60:
                rows = self.db.q("SELECT p.user_id, p.display_name, p.last_equity, p.start_cash, f.n FROM profiles p "
                                 "JOIN (SELECT user_id, COUNT(*) AS n FROM fills GROUP BY user_id) f ON f.user_id=p.user_id "
                                 "WHERE p.on_leaderboard=1 AND p.last_equity IS NOT NULL")
                for r in rows: r["ret"] = (r["last_equity"] / r["start_cash"] - 1) * 100
                rows.sort(key=lambda r: -r["ret"]); self._lb = (time.time(), rows)
        out = lambda i, r: {"rank": i + 1, "name": r["display_name"], "return_pct": round(r["ret"], 2),
                            "equity": round(r["last_equity"], 2), "trades": r["n"], "me": r["user_id"] == uid}
        top = [out(i, r) for i, r in enumerate(rows[:limit])]
        me = next((out(i, r) for i, r in enumerate(rows) if r["user_id"] == uid), None)
        return {"top": top, "me": me, "total": len(rows)}

    # ---------- account management ----------
    def reset(self, uid, capital=START_CASH):
        with self.db.tx() as t:
            self._lock(t, uid)
            for tb in ("positions", "orders", "fills", "snapshots"): t.x(f"DELETE FROM {tb} WHERE user_id=?", (uid,))
            t.x("UPDATE profiles SET cash=?, start_cash=?, last_equity=? WHERE user_id=?", (capital, capital, capital, uid))
            t.x("INSERT INTO snapshots VALUES(?,?,?,'D')", (uid, time.time(), capital))
        self._lb = (0, None)

    def delete_user(self, uid):
        with self.db.tx() as t:
            for tb in ("positions", "orders", "fills", "snapshots", "watchlist", "profiles"):
                t.x(f"DELETE FROM {tb} WHERE user_id=?", (uid,))
        self._seen.pop(uid, None); self._lb = (0, None)
