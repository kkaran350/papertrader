"""Tiny database layer that runs the same SQL on SQLite (local dev) and Postgres (production).

Write SQL with `?` placeholders; they are converted to `%s` for Postgres.
Use `with db.tx() as t:` for anything that changes data.
"""
import os, sqlite3, threading
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles(
    user_id TEXT PRIMARY KEY, email TEXT, display_name TEXT,
    cash DOUBLE PRECISION NOT NULL, start_cash DOUBLE PRECISION NOT NULL,
    on_leaderboard INTEGER NOT NULL DEFAULT 1, last_equity DOUBLE PRECISION,
    created_at DOUBLE PRECISION, last_seen DOUBLE PRECISION);
CREATE TABLE IF NOT EXISTS positions(
    user_id TEXT NOT NULL, symbol TEXT NOT NULL, product TEXT NOT NULL, qty INTEGER NOT NULL,
    avg DOUBLE PRECISION NOT NULL, margin DOUBLE PRECISION NOT NULL DEFAULT 0,
    fx DOUBLE PRECISION NOT NULL DEFAULT 1,
    PRIMARY KEY(user_id, symbol, product));
CREATE TABLE IF NOT EXISTS orders(
    id {ID}, user_id TEXT NOT NULL, ts DOUBLE PRECISION, symbol TEXT, side TEXT, qty INTEGER,
    product TEXT, type TEXT, limit_price DOUBLE PRECISION, trigger_price DOUBLE PRECISION,
    status TEXT, reason TEXT, filled_price DOUBLE PRECISION, tag TEXT);
CREATE INDEX IF NOT EXISTS orders_user ON orders(user_id, id);
CREATE INDEX IF NOT EXISTS orders_status ON orders(status);
CREATE TABLE IF NOT EXISTS fills(
    id {ID}, order_id BIGINT, user_id TEXT NOT NULL, ts DOUBLE PRECISION, symbol TEXT, product TEXT,
    side TEXT, qty INTEGER, price DOUBLE PRECISION, charges DOUBLE PRECISION,
    realized DOUBLE PRECISION, is_close INTEGER, fx DOUBLE PRECISION DEFAULT 1);
CREATE INDEX IF NOT EXISTS fills_user ON fills(user_id, id);
CREATE TABLE IF NOT EXISTS watchlist(
    user_id TEXT NOT NULL, symbol TEXT NOT NULL, pos INTEGER, PRIMARY KEY(user_id, symbol));
CREATE TABLE IF NOT EXISTS snapshots(
    user_id TEXT NOT NULL, ts DOUBLE PRECISION NOT NULL, equity DOUBLE PRECISION, kind TEXT);
CREATE INDEX IF NOT EXISTS snapshots_user ON snapshots(user_id, ts);
CREATE TABLE IF NOT EXISTS drawings(
    user_id TEXT NOT NULL, symbol TEXT NOT NULL, data TEXT NOT NULL, ts DOUBLE PRECISION, PRIMARY KEY(user_id, symbol));
CREATE TABLE IF NOT EXISTS admin_log(
    id {ID}, ts DOUBLE PRECISION, admin TEXT, action TEXT, target TEXT, detail TEXT);
"""

TABLES = ("profiles", "positions", "orders", "fills", "watchlist", "snapshots", "admin_log", "drawings")

# Columns added after the first release. Databases created earlier get them on startup.
# fx: rupees per unit of the stock's currency (1 for Indian stocks; the dollar rate for US stocks).
#   positions.fx is the average rate the holding was bought at; fills.fx the rate of that trade.
# suspended: set by an admin; the account can't use the site until it is lifted.
MIGRATIONS = [("positions", "fx", "DOUBLE PRECISION NOT NULL DEFAULT 1"), ("fills", "fx", "DOUBLE PRECISION DEFAULT 1"),
              ("profiles", "suspended", "INTEGER NOT NULL DEFAULT 0"),
              ("profiles", "mc_pnl", "DOUBLE PRECISION NOT NULL DEFAULT 0")]      # commodity P&L, left out of the leaderboard

class _Tx:
    def __init__(self, cur, pg): self.cur, self.pg = cur, pg
    def _sql(self, sql): return sql.replace("?", "%s") if self.pg else sql
    def x(self, sql, params=()):
        self.cur.execute(self._sql(sql), params); return self.cur
    def q(self, sql, params=()):
        self.cur.execute(self._sql(sql), params)
        rows = self.cur.fetchall()
        return [dict(r) for r in rows]
    def one(self, sql, params=()):
        r = self.q(sql, params); return r[0] if r else None
    def val(self, sql, params=()):
        r = self.one(sql, params); return next(iter(r.values())) if r else None

class DB:
    def __init__(self, url=None):
        url = url or os.getenv("DATABASE_URL") or "sqlite:///paper.db"
        self.pg = url.startswith(("postgres://", "postgresql://"))
        self.lock = threading.RLock()
        self.pipe = self.pg
        if self.pg:
            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool
            self.pool = ConnectionPool(url, min_size=1, max_size=int(os.getenv("DB_POOL", "5")),
                                       kwargs={"row_factory": dict_row, "autocommit": False}, open=True)
            ident = "BIGSERIAL PRIMARY KEY"
        else:
            path = url.split("sqlite:///", 1)[-1] or ":memory:"
            self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
            self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA journal_mode=WAL"); self.conn.execute("PRAGMA busy_timeout=5000")
            ident = "INTEGER PRIMARY KEY AUTOINCREMENT"
        if self.pg:                   # check once that the connection supports pipelining (see batch)
            try: assert self.batch([("SELECT 1 AS x", ()), ("SELECT 2 AS x", ())]) == [[{"x": 1}], [{"x": 2}]]
            except Exception as e: self.pipe = False; print("database: pipelining unavailable, sending queries one by one:", e)
        with self.tx() as t:
            for stmt in SCHEMA.replace("{ID}", ident).split(";"):
                if stmt.strip(): t.x(stmt)
            for table, col, decl in MIGRATIONS:
                cols = ({r["name"] for r in t.q("SELECT column_name AS name FROM information_schema.columns "
                                                 "WHERE table_schema=current_schema() AND table_name=?", (table,))} if self.pg
                        else {r["name"] for r in t.q(f"PRAGMA table_info({table})")})
                if col not in cols: t.x(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
            if self.pg:
                # Supabase exposes the public schema through its REST API using the public anon key.
                # RLS with no policies blocks that API completely; this server's own connection owns the
                # tables and is unaffected. Without this, anyone could read every user's data.
                for tb in TABLES: t.x(f"ALTER TABLE {tb} ENABLE ROW LEVEL SECURITY")

    @contextmanager
    def tx(self):
        """One transaction. SQLite serialises through a lock; Postgres uses a pooled connection."""
        if self.pg:
            with self.pool.connection() as conn:   # commits on success, rolls back on error
                with conn.cursor() as cur:
                    yield _Tx(cur, True)
        else:
            with self.lock:
                cur = self.conn.cursor(); cur.execute("BEGIN IMMEDIATE")
                try:
                    yield _Tx(cur, False); cur.execute("COMMIT")
                except BaseException:
                    cur.execute("ROLLBACK"); raise

    def batch(self, stmts):
        """Run several statements that need no shared transaction (reads, or a single self-contained
        write) and return their rows, one list per statement.

        On Postgres they all go to the server in one network round trip (pipeline mode, outside a
        transaction), instead of one round trip per statement plus BEGIN and COMMIT. That matters
        when the web server and the database are far apart."""
        if not self.pg:
            with self.tx() as t: return [t.q(sql, p) for sql, p in stmts]
        with self.pool.connection() as conn:
            conn.autocommit = True
            try:
                if not self.pipe:     # a connection pooler that can't pipeline: still one trip per statement, no BEGIN/COMMIT
                    return [[dict(r) for r in conn.execute(sql.replace("?", "%s"), p).fetchall()] for sql, p in stmts]
                with conn.pipeline():
                    curs = []
                    for sql, p in stmts:
                        cur = conn.cursor(); cur.execute(sql.replace("?", "%s"), p); curs.append(cur)
                return [[dict(r) for r in cur.fetchall()] for cur in curs]
            finally:
                conn.autocommit = False

    # single statements: one round trip each
    def q(self, sql, params=()):
        return self.batch([(sql, params)])[0]
    def one(self, sql, params=()):
        r = self.q(sql, params); return r[0] if r else None
    def val(self, sql, params=()):
        r = self.one(sql, params); return next(iter(r.values())) if r else None
