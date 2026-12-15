import sqlite3, time, threading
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

def market_open(now=None):
    now = now or datetime.now(IST)
    return now.weekday() < 5 and dtime(9, 15) <= now.time() <= dtime(15, 30)

def tick(x): return round(round(x / 0.05) * 0.05, 2)
def exch(sym): return "BO" if sym.endswith(".BO") else "NS"

class Engine:
    def __init__(self, provider, db="paper_v2.db", enforce_hours=True):
        self.p, self.enforce_hours = provider, enforce_hours
        self.db = sqlite3.connect(db, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self._last_snap = (0, None)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS account(id INTEGER PRIMARY KEY CHECK(id=1), cash REAL, start_cash REAL);
        CREATE TABLE IF NOT EXISTS positions(symbol TEXT, product TEXT, qty INTEGER, avg REAL, margin REAL DEFAULT 0,
            PRIMARY KEY(symbol, product));
        CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, symbol TEXT, side TEXT,
            qty INTEGER, product TEXT, type TEXT, limit_price REAL, trigger_price REAL, status TEXT, reason TEXT,
            filled_price REAL, tag TEXT);
        CREATE TABLE IF NOT EXISTS fills(id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INT, ts REAL, symbol TEXT,
            product TEXT, side TEXT, qty INT, price REAL, charges REAL, realized REAL, is_close INT);
        CREATE TABLE IF NOT EXISTS watchlist(symbol TEXT PRIMARY KEY, pos INTEGER);
        CREATE TABLE IF NOT EXISTS snapshots(ts REAL, equity REAL);
        """)
        self.db.execute("INSERT OR IGNORE INTO account VALUES(1, ?, ?)", (START_CASH, START_CASH))
        if not self.db.execute("SELECT 1 FROM watchlist").fetchone():
            for i, s in enumerate(DEFAULT_WATCHLIST):
                self.db.execute("INSERT INTO watchlist VALUES(?,?)", (to_yahoo(s), i))
        if not self.db.execute("SELECT 1 FROM snapshots").fetchone():
            self.db.execute("INSERT INTO snapshots VALUES(?,?)", (time.time(), self.start_cash()))
        self.db.commit()

    # ---------- helpers ----------
    def cash(self): return self.db.execute("SELECT cash FROM account").fetchone()[0]
    def start_cash(self): return self.db.execute("SELECT start_cash FROM account").fetchone()[0]
    def _set_order(self, oid, status, reason=""):
        self.db.execute("UPDATE orders SET status=?, reason=? WHERE id=?", (status, reason, oid)); self.db.commit()

    # ---------- placing ----------
    def place(self, symbol, side, qty, product="CNC", otype="MARKET", limit_price=None, trigger_price=None, tag=""):
        symbol, side, product, otype = to_yahoo(symbol), side.upper(), product.upper(), otype.upper()
        def reject(reason):
            with self.lock:
                cur = self.db.execute("INSERT INTO orders(ts,symbol,side,qty,product,type,limit_price,trigger_price,status,reason,tag) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (time.time(), symbol, side, qty, product, otype, limit_price, trigger_price, "REJECTED", reason, tag))
                self.db.commit()
            return {"id": cur.lastrowid, "status": "REJECTED", "reason": reason}
        if symbol.startswith("^"): return reject("Indices cannot be traded")
        if side not in ("BUY", "SELL"): return reject("Side must be BUY or SELL")
        if product not in ("CNC", "MIS"): return reject("Product must be CNC (delivery) or MIS (intraday)")
        if otype not in ("MARKET", "LIMIT", "SL", "SL-M"): return reject("Unknown order type")
        if not isinstance(qty, int) or qty <= 0: return reject("Quantity must be a positive whole number")
        if otype in ("LIMIT", "SL") and not (limit_price and limit_price > 0): return reject("Price is required")
        if otype in ("SL", "SL-M") and not (trigger_price and trigger_price > 0): return reject("Trigger price is required")
        if limit_price: limit_price = tick(limit_price)
        if trigger_price: trigger_price = tick(trigger_price)
        try: q = self.p.quote(symbol); px = q["price"]
        except Exception: return reject("Unknown symbol or no price available")
        if otype in ("SL", "SL-M"):
            if side == "BUY" and trigger_price <= px: return reject(f"Trigger price must be above LTP (₹{px:.2f}) for a BUY stop-loss")
            if side == "SELL" and trigger_price >= px: return reject(f"Trigger price must be below LTP (₹{px:.2f}) for a SELL stop-loss")
        if otype == "SL" and side == "BUY" and limit_price < trigger_price: return reject("Limit price must be ≥ trigger for BUY SL")
        if otype == "SL" and side == "SELL" and limit_price > trigger_price: return reject("Limit price must be ≤ trigger for SELL SL")
        with self.lock:
            pos = self.db.execute("SELECT qty FROM positions WHERE symbol=? AND product=?", (symbol, product)).fetchone()
            pq = pos["qty"] if pos else 0
            if product == "CNC" and side == "SELL" and pq < qty:
                return reject(f"Insufficient holdings: you hold {pq} of {symbol}. Short selling is only allowed in Intraday (MIS).")
            ref = limit_price or trigger_price or px
            need = self._required(symbol, side, qty, product, ref, pq)
            if need > self.cash() + 1e-6:
                return reject(f"Insufficient funds: need ₹{need:,.2f}, available ₹{self.cash():,.2f}")
            cur = self.db.execute("INSERT INTO orders(ts,symbol,side,qty,product,type,limit_price,trigger_price,status,reason,tag) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (time.time(), symbol, side, qty, product, otype, limit_price, trigger_price, "OPEN", "", tag))
            self.db.commit(); oid = cur.lastrowid
            if self.enforce_hours and not market_open():
                self._set_order(oid, "OPEN", "After-market order: queued until the market opens")
            else:
                self._process_one(oid, px)
            r = self.db.execute("SELECT status, reason FROM orders WHERE id=?", (oid,)).fetchone()
            return {"id": oid, "status": r["status"], "reason": r["reason"]}

    def _required(self, symbol, side, qty, product, price, pq):
        """Cash needed (incl. estimated charges) for the part of the order that opens new exposure."""
        if product == "CNC":
            return price * qty + charges(side, price * qty, False, exch(symbol)) if side == "BUY" else 0.0
        closing = min(abs(pq), qty) if pq * (1 if side == "BUY" else -1) < 0 else 0
        opening = qty - closing
        return price * opening / MIS_LEVERAGE + charges(side, price * qty, True, exch(symbol)) if opening else 0.0

    def estimate(self, symbol, side, qty, price, product):
        symbol, side = to_yahoo(symbol), side.upper()
        v = price * qty
        with self.lock:
            pos = self.db.execute("SELECT qty FROM positions WHERE symbol=? AND product=?", (symbol, product)).fetchone()
            need = self._required(symbol, side, qty, product, price, pos["qty"] if pos else 0)
        return {"value": round(v, 2), "charges": charges(side, v, product == "MIS", exch(symbol)),
                "required": round(need, 2), "available": round(self.cash(), 2)}

    # ---------- matching ----------
    def _evaluate(self, o, px):
        buy, t = o["side"] == "BUY", o["type"]
        slip = px * (1 + SLIPPAGE) if buy else px * (1 - SLIPPAGE)
        if t == "MARKET": return slip
        if t in ("SL", "SL-M"):
            trig = o["trigger_price"]
            if not (px >= trig if buy else px <= trig): return None
            if t == "SL-M": return slip
            self.db.execute("UPDATE orders SET type='LIMIT', reason='Stop-loss triggered' WHERE id=?", (o["id"],))
        lp = o["limit_price"]
        if buy and px <= lp: return px
        if not buy and px >= lp: return px
        return None

    def _process_one(self, oid, px):
        o = self.db.execute("SELECT * FROM orders WHERE id=? AND status='OPEN'", (oid,)).fetchone()
        if not o: return
        fp = self._evaluate(o, px)
        if fp is not None: self._execute(o, fp)

    def _execute(self, o, price):
        price = round(price, 2); sym, prod, side, qty, oid = o["symbol"], o["product"], o["side"], o["qty"], o["id"]
        sgn = 1 if side == "BUY" else -1
        row = self.db.execute("SELECT qty, avg, margin FROM positions WHERE symbol=? AND product=?", (sym, prod)).fetchone()
        pq, pa, pm = (row["qty"], row["avg"], row["margin"]) if row else (0, 0.0, 0.0)
        value = price * qty; fee = charges(side, value, prod == "MIS", exch(sym)); cash = self.cash()
        gross, nm, is_close = 0.0, 0.0, 0
        if prod == "CNC":
            if side == "BUY":
                nq = pq + qty; na = (pa * pq + value) / nq; cash -= value + fee
            else:
                if pq < qty: return self._set_order(oid, "REJECTED", "Insufficient holdings")
                gross = (price - pa) * qty; nq, na = pq - qty, pa; cash += value - fee; is_close = 1
            if cash < -1e-6: return self._set_order(oid, "REJECTED", "Insufficient funds")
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
            if cash < -1e-6: return self._set_order(oid, "REJECTED", "Insufficient margin")
        if nq == 0: self.db.execute("DELETE FROM positions WHERE symbol=? AND product=?", (sym, prod))
        else: self.db.execute("INSERT OR REPLACE INTO positions VALUES(?,?,?,?,?)", (sym, prod, nq, na, nm))
        self.db.execute("UPDATE account SET cash=?", (cash,))
        self.db.execute("INSERT INTO fills(order_id,ts,symbol,product,side,qty,price,charges,realized,is_close) VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (oid, time.time(), sym, prod, side, qty, price, fee, gross - fee, is_close))
        self.db.execute("UPDATE orders SET status='FILLED', filled_price=? WHERE id=?", (price, oid)); self.db.commit()

    def process_open_orders(self):
        """Called every few seconds: match resting orders and run intraday square-off."""
        if self.enforce_hours and not market_open(): return self._squareoff_stale()
        with self.lock:
            opens = [dict(r) for r in self.db.execute("SELECT id, symbol FROM orders WHERE status='OPEN'")]
        quotes = self.p.quotes({o["symbol"] for o in opens}) if opens else {}
        with self.lock:
            for o in opens:
                q = quotes.get(o["symbol"])
                if q: self._process_one(o["id"], q["price"])
        if self.enforce_hours and datetime.now(IST).time() >= SQUAREOFF: self._squareoff_all()

    def _squareoff_all(self):
        with self.lock:
            for r in self.db.execute("SELECT id FROM orders WHERE status='OPEN' AND product='MIS'").fetchall():
                self._set_order(r["id"], "CANCELED", "Auto square-off")
            mis = [dict(r) for r in self.db.execute("SELECT * FROM positions WHERE product='MIS'")]
        quotes = self.p.quotes({m["symbol"] for m in mis}) if mis else {}
        for m in mis:
            q = quotes.get(m["symbol"])
            if not q: continue
            with self.lock:
                cur = self.db.execute("INSERT INTO orders(ts,symbol,side,qty,product,type,status,reason,tag) VALUES(?,?,?,?,'MIS','MARKET','OPEN','','auto square-off')",
                    (time.time(), m["symbol"], "SELL" if m["qty"] > 0 else "BUY", abs(m["qty"])))
                self.db.commit()
                o = self.db.execute("SELECT * FROM orders WHERE id=?", (cur.lastrowid,)).fetchone()
                self._execute(o, q["price"])

    def _squareoff_stale(self):
        """Intraday positions must not survive the close (e.g. app was off at 15:15)."""
        with self.lock:
            has = self.db.execute("SELECT 1 FROM positions WHERE product='MIS'").fetchone()
        if has: self._squareoff_all()

    def cancel(self, oid):
        with self.lock:
            self.db.execute("UPDATE orders SET status='CANCELED', reason='Canceled by user' WHERE id=? AND status='OPEN'", (oid,)); self.db.commit()

    # ---------- watchlist ----------
    def wl_add(self, symbol):
        y = to_yahoo(symbol)
        if y.startswith("^"): return False
        try: self.p.quote(y)
        except Exception: return False
        with self.lock:
            n = self.db.execute("SELECT COALESCE(MAX(pos),-1)+1 FROM watchlist").fetchone()[0]
            self.db.execute("INSERT OR IGNORE INTO watchlist VALUES(?,?)", (y, n)); self.db.commit()
        return True
    def wl_remove(self, symbol):
        with self.lock: self.db.execute("DELETE FROM watchlist WHERE symbol=?", (to_yahoo(symbol),)); self.db.commit()

    # ---------- reporting ----------
    def dashboard(self, extra=()):
        with self.lock:
            pos = [dict(r) for r in self.db.execute("SELECT * FROM positions")]
            wl = [r["symbol"] for r in self.db.execute("SELECT symbol FROM watchlist ORDER BY pos")]
            oo = {r["symbol"] for r in self.db.execute("SELECT symbol FROM orders WHERE status='OPEN'")}
        want = {p["symbol"] for p in pos} | set(wl) | oo | {to_yahoo(e) for e in extra} | set(INDICES)
        Q = self.p.quotes(want)
        qd = {s: {"price": round(q["price"], 2), "prev": round(q["prev_close"], 2), "open": round(q.get("open") or q["price"], 2),
                  "high": round(q.get("high") or q["price"], 2), "low": round(q.get("low") or q["price"], 2),
                  "chg": round(q["price"] - q["prev_close"], 2),
                  "chg_pct": round((q["price"] / q["prev_close"] - 1) * 100, 2) if q["prev_close"] else 0} for s, q in Q.items()}
        today0 = datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        with self.lock:
            positions, holdings = [], []
            hold_val = hold_cost = mis_margin = mis_unreal = day_pnl = 0.0
            for p in pos:
                q = qd.get(p["symbol"]); ltp = q["price"] if q else p["avg"]; prev = q["prev"] if q else p["avg"]
                cost = p["avg"] * abs(p["qty"]); unreal = (ltp - p["avg"]) * p["qty"]
                row = {"symbol": p["symbol"], "product": p["product"], "qty": p["qty"], "avg": round(p["avg"], 2), "ltp": ltp,
                       "value": round(ltp * p["qty"], 2), "cost": round(cost, 2), "pnl": round(unreal, 2),
                       "pnl_pct": round(unreal / cost * 100, 2) if cost else 0,
                       "day_chg_pct": q["chg_pct"] if q else 0}
                if p["product"] == "CNC":
                    row["day_pnl"] = round((ltp - prev) * p["qty"], 2); holdings.append(row)
                    hold_val += ltp * p["qty"]; hold_cost += cost
                else:
                    row["day_pnl"] = row["pnl"]; row["margin"] = round(p["margin"], 2); positions.append(row)
                    mis_margin += p["margin"]; mis_unreal += unreal
                day_pnl += row["day_pnl"]
            f = self.db.execute("SELECT COALESCE(SUM(realized),0) r, COALESCE(SUM(charges),0) c FROM fills").fetchone()
            rt = self.db.execute("SELECT COALESCE(SUM(realized),0) FROM fills WHERE ts>=?", (today0,)).fetchone()[0]
            cash, start = self.cash(), self.start_cash()
            equity = cash + hold_val + mis_margin + mis_unreal
            now = time.time()
            if now - self._last_snap[0] > 30 and (self._last_snap[1] != round(equity, 2) or now - self._last_snap[0] > 600):
                self.db.execute("INSERT INTO snapshots VALUES(?,?)", (now, round(equity, 2))); self.db.commit()
                self._last_snap = (now, round(equity, 2))
            orders = [dict(r) for r in self.db.execute("SELECT * FROM orders ORDER BY id DESC LIMIT 100")]
            fills = [dict(r) for r in self.db.execute("SELECT * FROM fills ORDER BY id DESC LIMIT 100")]
            return {"market_open": market_open() or not self.enforce_hours, "now": now, "quotes": qd,
                    "watchlist": wl, "indices": {k: {"name": v, **qd[k]} for k, v in INDICES.items() if k in qd},
                    "funds": {"equity": round(equity, 2), "available": round(cash, 2), "margin_used": round(mis_margin, 2),
                              "holdings_value": round(hold_val, 2), "invested": round(hold_cost, 2), "start": start,
                              "unrealized": round(hold_val - hold_cost + mis_unreal, 2), "realized": round(f["r"], 2),
                              "charges": round(f["c"], 2), "day_pnl": round(day_pnl + rt, 2),
                              "total_pnl": round(equity - start, 2), "total_pnl_pct": round((equity / start - 1) * 100, 2)},
                    "positions": positions, "holdings": holdings, "orders": orders, "fills": fills}

    def equity_curve(self):
        with self.lock:
            return [[r["ts"], r["equity"]] for r in self.db.execute("SELECT ts, equity FROM (SELECT * FROM snapshots ORDER BY ts DESC LIMIT 1500) ORDER BY ts")]

    def analytics(self):
        with self.lock:
            cl = [r["realized"] + r["charges"] for r in self.db.execute("SELECT realized, charges FROM fills WHERE is_close=1")]
            nfills = self.db.execute("SELECT COUNT(*) FROM fills").fetchone()[0]
            fees = self.db.execute("SELECT COALESCE(SUM(charges),0) FROM fills").fetchone()[0]
        wins, losses = [x for x in cl if x > 0], [x for x in cl if x <= 0]
        eq = [e for _, e in self.equity_curve()]; peak, mdd = 0, 0
        for e in eq:
            peak = max(peak, e); mdd = max(mdd, (peak - e) / peak * 100 if peak else 0)
        gl = abs(sum(losses))
        return {"trades": nfills, "closed": len(cl), "win_rate": round(len(wins) / len(cl) * 100, 1) if cl else 0,
                "avg_win": round(sum(wins) / len(wins), 2) if wins else 0, "avg_loss": round(sum(losses) / len(losses), 2) if losses else 0,
                "profit_factor": round(sum(wins) / gl, 2) if gl else (None if not wins else 999),
                "best": round(max(cl), 2) if cl else 0, "worst": round(min(cl), 2) if cl else 0,
                "charges": round(fees, 2), "max_drawdown_pct": round(mdd, 2)}

    def reset(self, capital=START_CASH):
        with self.lock:
            for t in ("positions", "orders", "fills", "snapshots"): self.db.execute(f"DELETE FROM {t}")
            self.db.execute("UPDATE account SET cash=?, start_cash=?", (capital, capital))
            self.db.execute("INSERT INTO snapshots VALUES(?,?)", (time.time(), capital)); self.db.commit()
            self._last_snap = (time.time(), capital)
