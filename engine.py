"""Multi-user paper trading engine. Every method that touches account data takes a user_id."""
import json, time, threading
from datetime import datetime, timedelta, time as dtime
from zoneinfo import ZoneInfo
import holidays
from costs import charges, us_charges, US_FX_FEE, fo_charges, us_option_charges, commodity_charges
from data import to_yahoo, is_us, INDICES, FX
import commodities, derivs
from derivs import is_deriv

IST = ZoneInfo("Asia/Kolkata")
SLIPPAGE = 0.0005          # 5 bps against you on market / SL-M orders
MIS_LEVERAGE = 5           # intraday margin: 20% of order value
START_CASH = 1_000_000.0
SQUAREOFF = dtime(15, 15)
DEFAULT_WATCHLIST = ["RELIANCE", "TCS", "HDFCBANK", "INFY", "ICICIBANK", "SBIN", "ITC", "BHARTIARTL"]
INTRADAY_SNAP_EVERY = 300  # seconds between intraday equity snapshots
INTRADAY_KEEP_DAYS = 7

# ---------- market hours ----------
# India: NSE/BSE 9:15 AM-3:30 PM IST. US: NYSE/Nasdaq 9:30 AM-4:00 PM New York time, which is
# 8:00 PM-2:30 AM IST in the northern winter and 7:00 PM-1:30 AM IST from mid-March to early November
# (zoneinfo handles the clock change). Exchange holidays come from the `holidays` package.
NY = ZoneInfo("America/New_York")
SESSIONS = {"IN": (IST, dtime(9, 15), dtime(15, 30)), "US": (NY, dtime(9, 30), dtime(16, 0)),
            "MC": (IST, dtime(9), dtime(23, 30))}       # commodities: exact hours in commodities.session
HOLIDAYS = {"IN": holidays.financial_holidays("NSE"), "US": holidays.financial_holidays("NYSE")}
MARKETS = ("IN", "US", "MC")
MARKET_NAMES = {"IN": "Indian", "US": "US", "MC": "commodity"}

def mkt(sym): return "US" if is_us(sym) else "MC" if commodities.is_mc(sym) else "IN"

def qfmt(q):
    """A quote as pages see it (dashboard and the live stream). t: the exchange's time of the last trade."""
    p, pc = q["price"], q["prev_close"]
    return {"price": round(p, 2), "prev": round(pc, 2), "open": round(q.get("open") or p, 2), "w52_high": q.get("w52_high"), "w52_low": q.get("w52_low"),
            "high": round(q.get("high") or p, 2), "low": round(q.get("low") or p, 2),
            "chg": round(p - pc, 2), "src": q.get("src"), "delayed": bool(q.get("delayed")),
            "chg_pct": round((p / pc - 1) * 100, 2) if pc else 0, "t": q.get("mt")}

def would_fill(o, px):
    """Could this open order fill at px? A cheap check before taking the account lock (_evaluate decides)."""
    buy, typ = o["side"] == "BUY", o["type"]
    if typ == "MARKET": return True
    if typ in ("SL", "SL-M"): return px >= o["trigger_price"] if buy else px <= o["trigger_price"]
    return px <= o["limit_price"] if buy else px >= o["limit_price"]

def _us_early_close(d):
    """NYSE closes at 1 PM on the day after Thanksgiving, Christmas Eve and 3 July (when they are trading days)."""
    h = HOLIDAYS["US"]
    return (d.month == 11 and d.weekday() == 4 and (d - timedelta(1)) in h) or (d.month, d.day) in ((12, 24), (7, 3))

def session(m, d):
    """(open, close) of market m's trading session on its local date d, or None if it doesn't trade that day."""
    if m == "MC": return commodities.session(d)
    tz, o, c = SESSIONS[m]
    if d.weekday() >= 5 or d in HOLIDAYS[m]: return None
    if m == "US" and _us_early_close(d): c = dtime(13, 0)
    return datetime.combine(d, o, tz), datetime.combine(d, c, tz)

def market_open(now=None, m="IN"):
    tz = SESSIONS[m][0]; now = (now or datetime.now(tz)).astimezone(tz)
    s = session(m, now.date())
    return bool(s) and s[0] <= now <= s[1]

def next_open(m, now=None):
    """When market m next opens (a later session than the current one), as a Unix timestamp."""
    tz = SESSIONS[m][0]; now = (now or datetime.now(tz)).astimezone(tz)
    for i in range(20):
        s = session(m, now.date() + timedelta(i))
        if s and s[0] > now: return s[0].timestamp()
    return None

def tick(x, us=False): return round(x, 2) if us else round(round(x / 0.05) * 0.05, 2)
def exch(sym): return "BO" if sym.endswith(".BO") else "NS"
def today_ist(): return datetime.now(IST).date().isoformat()

class Rejected(Exception): pass

class Engine:
    def __init__(self, provider, db, enforce_hours=True):
        self.p, self.db, self.enforce_hours = provider, db, enforce_hours
        self._seen, self._snap, self._lb = {}, {}, (0, None)
        self._mem = threading.Lock()
        self._oo = (0.0, [])            # open orders cache: (read at, rows), see open_orders()

    def is_open(self, m="IN"): return market_open(m=m) or not self.enforce_hours
    def any_open(self): return any(self.is_open(m) for m in MARKETS)

    def rate(self, sym):
        """Rupees per unit of the stock's currency: 1 for Indian stocks, the live dollar rate for US ones."""
        return self.p.quote(FX)["price"] if is_us(sym) else 1.0

    @staticmethod
    def fee(sym, side, value, qty, intraday, rate):
        """Charges in rupees for a trade worth `value` in the stock's own currency."""
        if commodities.is_mc(sym): return commodity_charges(side, value)
        if sym.endswith(".FO"): return fo_charges(side, value, (derivs.parse(sym) or {}).get("kind", "OPT"))
        if sym.endswith(".OP"): return us_option_charges(side, value, max(1, qty // derivs.US_LOT), rate)
        return us_charges(side, value, qty, rate) if is_us(sym) else charges(side, value, intraday, exch(sym))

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
    def place(self, *a, **k):
        try: return self._place(*a, **k)
        finally: self.orders_changed()      # the matcher sees a new limit or stop order within a second

    def _place(self, uid, symbol, side, qty, product="CNC", otype="MARKET", limit_price=None, trigger_price=None, tag=""):
        symbol, side, product, otype = to_yahoo(symbol), side.upper(), product.upper(), otype.upper()
        def reject(reason):
            with self.db.tx() as t:
                oid = t.one("INSERT INTO orders(user_id,ts,symbol,side,qty,product,type,limit_price,trigger_price,status,reason,tag) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id",
                            (uid, time.time(), symbol, side, qty, product, otype, limit_price, trigger_price, "REJECTED", reason, tag))["id"]
            return {"id": oid, "status": "REJECTED", "reason": reason}
        if symbol.startswith("^") or symbol.endswith("=X"): return reject("Indices cannot be traded")
        us, m = is_us(symbol), mkt(symbol); cur = "$" if us else "₹"
        if us and product == "MIS" and not is_deriv(symbol): return reject("US stocks can only be bought for delivery: intraday trading and short selling "
                                                   "aren't available to investors in India.")
        if side not in ("BUY", "SELL"): return reject("Side must be BUY or SELL")
        con = derivs.parse(symbol) if is_deriv(symbol) else None
        if is_deriv(symbol):
            if not con: return reject("Unknown contract")
            product = "NRML"                          # futures and options are carried forward until expiry
            if con["expires_at"] <= time.time(): return reject("This contract has expired")
            if con["market"] == "MC" and not commodities.tradable(symbol): return reject("This contract isn't open for trading yet. Pick one from the Commodities tab.")
            if isinstance(qty, int) and qty % con["lot"]: return reject(f"Quantity must be in whole lots of {con['lot']}")
        elif product not in ("CNC", "MIS"): return reject("Product must be CNC (delivery) or MIS (intraday)")
        if otype not in ("MARKET", "LIMIT", "SL", "SL-M"): return reject("Unknown order type")
        if not isinstance(qty, int) or qty <= 0: return reject("Quantity must be a positive whole number")
        if otype in ("LIMIT", "SL") and not (limit_price and limit_price > 0): return reject("Price is required")
        if otype in ("SL", "SL-M") and not (trigger_price and trigger_price > 0): return reject("Trigger price is required")
        snap = (lambda x: commodities.tick(symbol, x)) if m == "MC" else (lambda x: tick(x, us))
        if limit_price: limit_price = snap(limit_price)
        if trigger_price: trigger_price = snap(trigger_price)
        try: px = self.p.quote(symbol)["price"]           # network calls stay outside the transaction
        except Exception: return reject("Unknown symbol or no price available")
        try: rate = self.rate(symbol)
        except Exception: return reject("Couldn't get the dollar exchange rate. Try again in a minute.")
        if otype in ("SL", "SL-M"):
            if side == "BUY" and trigger_price <= px: return reject(f"Trigger price must be above LTP ({cur}{px:.2f}) for a BUY stop-loss")
            if side == "SELL" and trigger_price >= px: return reject(f"Trigger price must be below LTP ({cur}{px:.2f}) for a SELL stop-loss")
        if otype == "SL" and side == "BUY" and limit_price < trigger_price: return reject("Limit price must be ≥ trigger for BUY SL")
        if otype == "SL" and side == "SELL" and limit_price > trigger_price: return reject("Limit price must be ≤ trigger for SELL SL")
        with self.db.tx() as t:
            acct = self._lock(t, uid)
            pos = t.one("SELECT qty FROM positions WHERE user_id=? AND symbol=? AND product=?", (uid, symbol, product))
            pq = pos["qty"] if pos else 0
            err = None
            if con and con["market"] == "US" and side == "SELL" and pq < qty:
                err = "You can only sell US options you hold: writing (selling) options isn't available for US contracts."
            elif product == "CNC" and side == "SELL" and pq < qty:
                err = f"Insufficient holdings: you hold {pq} of {symbol.removesuffix('.US')}. " + (
                    "Short selling isn't available for US stocks." if us else "Short selling is only allowed in Intraday (MIS).")
            else:
                need = self._required(symbol, side, qty, product, limit_price or trigger_price or px, pq, rate)
                if need > acct["cash"] + 1e-6:
                    err = f"Insufficient funds: need ₹{need:,.2f}, available ₹{acct['cash']:,.2f}"
            status = "REJECTED" if err else "OPEN"
            reason = err or ("" if self.is_open(m) else
                             f"After-market order: queued until the {MARKET_NAMES[m]} market opens")
            oid = t.one("INSERT INTO orders(user_id,ts,symbol,side,qty,product,type,limit_price,trigger_price,status,reason,tag) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id",
                        (uid, time.time(), symbol, side, qty, product, otype, limit_price, trigger_price, status, reason, tag))["id"]
            if not err and self.is_open(m): self._process_one(t, oid, px, rate)
            r = t.one("SELECT status, reason FROM orders WHERE id=?", (oid,))
        return {"id": oid, "status": r["status"], "reason": r["reason"]}

    def _required(self, symbol, side, qty, product, price, pq, rate=1.0):
        """Rupees needed (incl. estimated charges) for the part of the order that opens new exposure."""
        if product == "CNC":
            return price * qty * rate + self.fee(symbol, side, price * qty, qty, False, rate) if side == "BUY" else 0.0
        sgn = 1 if side == "BUY" else -1
        closing = min(abs(pq), qty) if pq * sgn < 0 else 0
        opening = qty - closing
        if not opening: return 0.0
        fee = self.fee(symbol, side, price * qty, qty, product == "MIS", rate)
        if product == "NRML": return derivs.margin(symbol, sgn, price, opening, rate) + fee
        return price * opening / MIS_LEVERAGE + fee

    def estimate(self, uid, symbol, side, qty, price, product):
        symbol, side, product = to_yahoo(symbol), side.upper(), product.upper()
        pos = self.db.one("SELECT qty FROM positions WHERE user_id=? AND symbol=? AND product=?", (uid, symbol, product))
        cash = self.db.val("SELECT cash FROM profiles WHERE user_id=?", (uid,))
        rate = self.rate(symbol); v = price * qty
        out = {"value": round(v * rate, 2), "charges": self.fee(symbol, side, v, qty, product == "MIS", rate),
               "required": round(self._required(symbol, side, qty, product, price, pos["qty"] if pos else 0, rate), 2),
               "available": round(cash, 2)}
        if is_us(symbol): out.update(value_usd=round(v, 2), fx=round(rate, 4), fx_fee_pct=round(US_FX_FEE * 100, 2))
        if is_deriv(symbol): out["lot"] = (derivs.parse(symbol) or {}).get("lot")
        return out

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

    def _process_one(self, t, oid, px, rate=1.0):
        o = t.one("SELECT * FROM orders WHERE id=? AND status='OPEN'", (oid,))
        if not o: return
        fp = self._evaluate(t, o, px)
        if fp is not None: self._execute(t, o, fp, rate)

    def _execute(self, t, o, price, rate=1.0):
        """Fill an order. Caller holds the user's account lock inside transaction t.
        Prices are in the stock's own currency; cash, charges and P&L are in rupees (rate converts)."""
        price = round(price, 2)
        uid, sym, prod, side, qty, oid = o["user_id"], o["symbol"], o["product"], o["side"], o["qty"], o["id"]
        def fail(reason): t.x("UPDATE orders SET status='REJECTED', reason=? WHERE id=?", (reason, oid))
        sgn = 1 if side == "BUY" else -1
        row = t.one("SELECT qty, avg, margin, fx FROM positions WHERE user_id=? AND symbol=? AND product=?", (uid, sym, prod))
        pq, pa, pm, pf = (row["qty"], row["avg"], row["margin"], row["fx"] or 1.0) if row else (0, 0.0, 0.0, 1.0)
        value = price * qty; fee = self.fee(sym, side, value, qty, prod == "MIS", rate)
        cash = t.val("SELECT cash FROM profiles WHERE user_id=?", (uid,))
        gross, nm, is_close, nf = 0.0, 0.0, 0, pf
        if prod == "CNC":
            if side == "BUY":
                nq = pq + qty; na = (pa * pq + value) / nq; cash -= value * rate + fee
                nf = (pa * pq * pf + value * rate) / (na * nq)          # average rupees-per-dollar paid
            else:
                if pq < qty: return fail("Insufficient holdings")
                gross = (price * rate - pa * pf) * qty; nq, na = pq - qty, pa; cash += value * rate - fee; is_close = 1
            if cash < -1e-6: return fail("Insufficient funds")
        else:
            # MIS (intraday) and NRML (futures and options): money is blocked as margin, profit settles on close.
            # P&L is in rupees: US option prices are converted at the trade's rate (pf = rate at opening).
            cq = min(abs(pq), qty) if pq * sgn < 0 else 0
            oq = qty - cq; nm = pm; na = pa
            if cq:
                gross = (price * rate - pa * pf) * cq * (1 if pq > 0 else -1); rel = pm * cq / abs(pq)
                nm -= rel; cash += rel + gross; is_close = 1
            if oq:
                need = derivs.margin(sym, sgn, price, oq, rate) if prod == "NRML" else price * oq / MIS_LEVERAGE
                cash -= need; nm += need
                if pq * sgn > 0:
                    na = (pa * abs(pq) + price * oq) / (abs(pq) + oq); nf = (pa * abs(pq) * pf + price * oq * rate) / (na * (abs(pq) + oq))
                else: na, nf = price, rate
            nq = pq + sgn * qty; cash -= fee
            if cash < -1e-6: return fail("Insufficient margin")
        if nq == 0:
            t.x("DELETE FROM positions WHERE user_id=? AND symbol=? AND product=?", (uid, sym, prod))
        else:
            t.x("INSERT INTO positions(user_id,symbol,product,qty,avg,margin,fx) VALUES(?,?,?,?,?,?,?) ON CONFLICT(user_id, symbol, product) "
                "DO UPDATE SET qty=excluded.qty, avg=excluded.avg, margin=excluded.margin, fx=excluded.fx", (uid, sym, prod, nq, na, nm, nf))
        t.x("UPDATE profiles SET cash=? WHERE user_id=?", (cash, uid))
        t.x("INSERT INTO fills(order_id,user_id,ts,symbol,product,side,qty,price,charges,realized,is_close,fx) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (oid, uid, time.time(), sym, prod, side, qty, price, fee, gross - fee, is_close, rate))
        t.x("UPDATE orders SET status='FILLED', filled_price=? WHERE id=?", (price, oid))

    def cancel(self, uid, oid):
        with self.db.tx() as t:
            t.x("UPDATE orders SET status='CANCELED', reason='Canceled by user' WHERE id=? AND user_id=? AND status='OPEN'", (oid, uid))
        self.orders_changed()

    # ---------- shared background work (one loop for all users) ----------
    OO_REFRESH = 5            # seconds between reads of the open-order list (sooner after a change)

    def open_orders(self):
        """Open orders, read from the database at most every 5 s, or right after an order is placed,
        canceled or filled, so checking prices every second costs no extra queries."""
        if time.time() - self._oo[0] >= self.OO_REFRESH:
            rows = self.db.q("SELECT id, user_id, symbol, side, type, limit_price, trigger_price FROM orders "
                             "WHERE status='OPEN' ORDER BY id LIMIT 5000")
            self._oo = (time.time(), rows)
        return self._oo[1]

    def orders_changed(self): self._oo = (0.0, self._oo[1])

    def match_open_orders(self):
        live = {m for m in MARKETS if self.is_open(m)}
        if not live: return 0
        opens = [o for o in self.open_orders() if mkt(o["symbol"]) in live]
        if not opens: return 0
        syms = {o["symbol"] for o in opens}
        quotes = self.p.quotes(syms | ({FX} if any(is_us(s) for s in syms) else set()))   # one fetch per symbol, shared by every user
        usd = (quotes.get(FX) or {}).get("price")
        n = 0
        for o in opens:
            q = quotes.get(o["symbol"]); rate = usd if is_us(o["symbol"]) else 1.0
            if not q or not rate or not would_fill(o, q["price"]): continue
            try:
                with self.db.tx() as t:
                    self._lock(t, o["user_id"]); self._process_one(t, o["id"], q["price"], rate); n += 1
            except Exception as e: print("match error", o["id"], e)
        if n: self.orders_changed()
        return n

    def squareoff(self):
        """Close every intraday position at 15:15 IST (or if any survived past the close)."""
        if not self.enforce_hours: return
        now = datetime.now(IST)
        if market_open(now) and now.time() < SQUAREOFF: return
        with self.db.tx() as t:
            if market_open(now):   # don't cancel after-market MIS orders queued for tomorrow (MIS is India only)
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

    def settle_expired(self):
        """Close futures and options at expiry: options at what they're worth (intrinsic value), futures at the
        index price, commodities at their last price. Open orders on expired contracts are canceled."""
        now = time.time()
        self._roll_watchlists(now)
        pos = [p for p in self.db.q("SELECT * FROM positions WHERE product='NRML'") if (derivs.parse(p["symbol"]) or {}).get("expires_at", now + 1) <= now]
        olds = [o for o in self.db.q("SELECT id, symbol FROM orders WHERE status='OPEN' AND product='NRML'")
                if (derivs.parse(o["symbol"]) or {}).get("expires_at", now + 1) <= now]
        if olds:
            with self.db.tx() as t:
                for o in olds: t.x("UPDATE orders SET status='CANCELED', reason='Contract expired' WHERE id=? AND status='OPEN'", (o["id"],))
        if not pos: return 0
        cons = {p["symbol"]: derivs.parse(p["symbol"]) for p in pos}
        src = {s: s if c["market"] == "MC" else c["index"] for s, c in cons.items()}      # what each contract settles against
        q = self.p.quotes(set(src.values()) | ({FX} if any(c["market"] == "US" for c in cons.values()) else set()))
        n = 0
        for p in pos:
            c = cons[p["symbol"]]; und = q.get(src[p["symbol"]])
            rate = (q.get(FX) or {}).get("price") if c["market"] == "US" else 1.0
            if not und or not rate: continue
            price = derivs.settlement(c, und["price"])
            with self.db.tx() as t:
                self._lock(t, p["user_id"])
                cur = t.one("SELECT qty FROM positions WHERE user_id=? AND symbol=? AND product='NRML'", (p["user_id"], p["symbol"]))
                if not cur: continue
                oid = t.one("INSERT INTO orders(user_id,ts,symbol,side,qty,product,type,status,reason,tag) "
                            "VALUES(?,?,?,?,?,'NRML','MARKET','OPEN','Settled at expiry','expiry') RETURNING id",
                            (p["user_id"], now, p["symbol"], "SELL" if cur["qty"] > 0 else "BUY", abs(cur["qty"])))["id"]
                self._execute(t, t.one("SELECT * FROM orders WHERE id=?", (oid,)), price, rate); n += 1
        return n

    def _roll_watchlists(self, now):
        """A watched commodity contract that expired is replaced by the next month's."""
        for r in self.db.q("SELECT user_id, symbol, pos FROM watchlist WHERE symbol LIKE ?", ("%.MC",)):
            c = commodities.parse(r["symbol"])
            if c and c["expires_at"] > now: continue
            with self.db.tx() as t:
                if c: t.x("INSERT INTO watchlist VALUES(?,?,?) ON CONFLICT DO NOTHING", (r["user_id"], commodities.contracts(c["und"], now, 1)[0], r["pos"]))
                t.x("DELETE FROM watchlist WHERE user_id=? AND symbol=?", (r["user_id"], r["symbol"]))

    def value_all(self, kind=None):
        """Mark every account to market (for the leaderboard) and optionally record equity snapshots."""
        pos = self.db.q("SELECT user_id, symbol, product, qty, avg, margin, fx FROM positions")
        syms = {p["symbol"] for p in pos}
        quotes = self.p.quotes(syms | ({FX} if any(is_us(s) for s in syms) else set())) if pos else {}
        usd = (quotes.get(FX) or {}).get("price")
        eq = {r["user_id"]: (r["cash"], r["last_equity"], r["mc_pnl"]) for r in self.db.q("SELECT user_id, cash, last_equity, mc_pnl FROM profiles")}
        val = {u: c for u, (c, *_) in eq.items()}
        # Commodity profit and loss, kept apart: those prices are delayed, so the leaderboard leaves it out
        mc = {r["user_id"]: r["r"] for r in self.db.q("SELECT user_id, SUM(realized) AS r FROM fills WHERE symbol LIKE ? GROUP BY user_id", ("%.MC",))}
        for p in pos:
            ltp = quotes[p["symbol"]]["price"] if p["symbol"] in quotes else p["avg"]
            r = (usd or p["fx"]) if is_us(p["symbol"]) else 1.0
            val[p["user_id"]] = val.get(p["user_id"], 0) + (ltp * p["qty"] * r if p["product"] == "CNC" else
                                                            p["margin"] + (ltp * r - p["avg"] * (p["fx"] or 1)) * p["qty"])
            if commodities.is_mc(p["symbol"]): mc[p["user_id"]] = mc.get(p["user_id"], 0) + (ltp - p["avg"]) * p["qty"]
        holders = {p["user_id"] for p in pos}
        now = time.time()
        with self.db.tx() as t:
            for u, v in val.items():
                v, m = round(v, 2), round(mc.get(u, 0), 2)
                if eq.get(u, (0, None, 0))[2] != m: t.x("UPDATE profiles SET mc_pnl=? WHERE user_id=?", (m, u))
                if eq.get(u, (0, None))[1] != v: t.x("UPDATE profiles SET last_equity=? WHERE user_id=?", (v, u))
                if kind == "I" and u in holders: t.x("INSERT INTO snapshots VALUES(?,?,?,'I')", (u, now, v))
                if kind == "D" and (u in holders or eq.get(u, (0, None))[1] != v): t.x("INSERT INTO snapshots VALUES(?,?,?,'D')", (u, now, v))
        self._lb = (0, None)

    def prune(self):
        with self.db.tx() as t:
            t.x("DELETE FROM snapshots WHERE kind='I' AND ts<?", (time.time() - INTRADAY_KEEP_DAYS * 86400,))

    # ---------- chart drawings (lines, levels, notes), one list per stock ----------
    def drawings(self, uid, symbol):
        row = self.db.one("SELECT data FROM drawings WHERE user_id=? AND symbol=?", (uid, symbol))
        return json.loads(row["data"]) if row else []

    def save_drawings(self, uid, symbol, items):
        with self.db.tx() as t:
            if not items: t.x("DELETE FROM drawings WHERE user_id=? AND symbol=?", (uid, symbol)); return
            if not t.val("SELECT COUNT(*) AS n FROM drawings WHERE user_id=? AND symbol=?", (uid, symbol)) and \
                    t.val("SELECT COUNT(*) AS n FROM drawings WHERE user_id=?", (uid,)) >= 300:
                raise Rejected("You have drawings on 300 charts already. Clear some first.")
            t.x("INSERT INTO drawings VALUES(?,?,?,?) ON CONFLICT(user_id, symbol) DO UPDATE SET data=excluded.data, ts=excluded.ts",
                (uid, symbol, json.dumps(items, separators=(",", ":")), time.time()))

    # ---------- watchlist ----------
    def wl_add(self, uid, symbol):
        y = to_yahoo(symbol)
        if y.startswith("^") or y.endswith("=X") or (is_deriv(y) and not commodities.is_mc(y)): return False
        if commodities.is_mc(y) and not commodities.tradable(y): return False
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
        us0 = datetime.now(NY).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()   # the US trading day
        pos, wl, oo, agg, acct, ofp, orders, fills, buys = self.db.batch([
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
            # delivery shares bought today: their day's P&L counts from the buy price, not yesterday's close
            # (and futures/options opened today, whose day's P&L is simply their P&L)
            ("SELECT symbol, product, side, ts, qty, price, fx FROM fills WHERE user_id=? AND ts>=? AND "
             "((product='CNC' AND side='BUY') OR product='NRML')", (uid, min(today0, us0))),
        ])
        bought, fo_today = {}, {}
        for b in buys:
            if b["ts"] < (us0 if is_us(b["symbol"]) else today0): continue
            if b["product"] == "NRML":
                fo_today[b["symbol"]] = fo_today.get(b["symbol"], 0) + (b["qty"] if b["side"] == "BUY" else -b["qty"]); continue
            q, v = bought.get(b["symbol"], (0, 0.0))
            bought[b["symbol"]] = (q + b["qty"], v + b["qty"] * b["price"] * (b["fx"] or 1))
        f, acct, ofp = agg[0], acct[0], ofp[0]
        token = f"{ofp['n']}.{ofp['mx']}.{ofp['op']}.{ofp['ol']}.{f['n']}.{f['mx']}"
        wl = [r["symbol"] for r in wl]; oo = {r["symbol"] for r in oo}
        want = {p["symbol"] for p in pos} | set(wl) | oo | {to_yahoo(e) for e in extra} | set(INDICES)
        Q = self.p.quotes(want)
        qd = {s: qfmt(q) for s, q in Q.items()}
        positions, holdings = [], []
        hold_val = hold_cost = mis_margin = mis_unreal = day_pnl = 0.0
        fxq = Q.get(FX)
        for p in pos:
            q = qd.get(p["symbol"]); ltp = q["price"] if q else p["avg"]; prev = q["prev"] if q else p["avg"]
            # rupee values: US holdings are converted at today's rate (and yesterday's, for the day's change)
            r_now, r_prev = ((fxq["price"], fxq["prev_close"]) if fxq else (p["fx"], p["fx"])) if is_us(p["symbol"]) else (1.0, 1.0)
            cost = p["avg"] * abs(p["qty"]) * p["fx"]; value = ltp * p["qty"] * r_now
            unreal = value - p["avg"] * p["qty"] * p["fx"]
            row = {"symbol": p["symbol"], "product": p["product"], "qty": p["qty"], "avg": round(p["avg"], 2), "ltp": ltp,
                   "value": round(value, 2), "cost": round(cost, 2), "pnl": round(unreal, 2),
                   "pnl_pct": round(unreal / cost * 100, 2) if cost else 0, "day_chg_pct": q["chg_pct"] if q else 0}
            if is_us(p["symbol"]): row.update(fx=round(r_now, 4), avg_fx=round(p["fx"], 4))
            if is_deriv(p["symbol"]):
                c = derivs.parse(p["symbol"]) or {}
                row.update(label=derivs.label(p["symbol"]), lot=c.get("lot"), expiry=c.get("expiry").isoformat() if c.get("expiry") else None,
                           theo=p["symbol"].endswith((".FO", ".MC")))
            if p["product"] == "CNC":
                bq, bv = bought.get(p["symbol"], (0, 0.0))
                if bq > p["qty"]: bv, bq = bv * p["qty"] / bq, p["qty"]      # some of today's buys were sold again
                row["day_pnl"] = round((ltp * r_now - prev * r_prev) * (p["qty"] - bq) + ltp * r_now * bq - bv, 2)
                holdings.append(row)
                hold_val += value; hold_cost += cost
            else:
                t_net = fo_today.get(p["symbol"], 0)
                carried = p["product"] == "NRML" and not (t_net * p["qty"] > 0 and abs(t_net) >= abs(p["qty"]))
                row["day_pnl"] = round((ltp * r_now - prev * r_prev) * p["qty"], 2) if carried else row["pnl"]
                row["margin"] = round(p["margin"], 2); positions.append(row)
                mis_margin += p["margin"]; mis_unreal += unreal
            day_pnl += row["day_pnl"]
        rt = f["rt"]
        cash, start = acct["cash"], acct["start_cash"]
        equity = round(cash + hold_val + mis_margin + mis_unreal, 2)
        now = time.time()
        if pos and self.any_open() and now - self._snap.get(uid, 0) > INTRADAY_SNAP_EVERY:
            with self.db.tx() as t: t.x("INSERT INTO snapshots VALUES(?,?,?,'I')", (uid, now, equity))
            self._snap[uid] = now
        for r in orders + fills: r.pop("user_id", None)
        if hist == token: orders = fills = None          # unchanged since the browser's last copy
        markets = {m: {"open": self.is_open(m), "next": None if self.is_open(m) else next_open(m)} for m in MARKETS}
        return {"market_open": self.any_open(), "markets": markets, "now": now, "quotes": qd, "watchlist": wl, "display_name": acct["display_name"],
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
        """Ranked by return %, leaving out commodity profits and losses: those prices run about 10 minutes late,
        so anyone watching a live feed could win every time. Only accounts that opted in and have made at least
        one other trade. Cached for 60 s."""
        with self._mem:
            ts, rows = self._lb
            if rows is None or time.time() - ts > 60:
                rows = self.db.q("SELECT p.user_id, p.display_name, p.last_equity - p.mc_pnl AS last_equity, p.start_cash, f.n FROM profiles p "
                                 "JOIN (SELECT user_id, COUNT(*) AS n FROM fills WHERE symbol NOT LIKE ? GROUP BY user_id) f ON f.user_id=p.user_id "
                                 "WHERE p.on_leaderboard=1 AND p.suspended=0 AND p.last_equity IS NOT NULL", ("%.MC",))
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
            t.x("UPDATE profiles SET cash=?, start_cash=?, last_equity=?, mc_pnl=0 WHERE user_id=?", (capital, capital, capital, uid))
            t.x("INSERT INTO snapshots VALUES(?,?,?,'D')", (uid, time.time(), capital))
        self._lb = (0, None)

    def delete_user(self, uid):
        with self.db.tx() as t:
            for tb in ("positions", "orders", "fills", "snapshots", "watchlist", "drawings", "profiles"):
                t.x(f"DELETE FROM {tb} WHERE user_id=?", (uid,))
        self._seen.pop(uid, None); self._lb = (0, None)
