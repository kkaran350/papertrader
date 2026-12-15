import os, threading, time
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from data import get_provider, INDICES
from engine import Engine
from symbols import search as sym_search

eng = Engine(get_provider(), db=os.getenv("DB_PATH", "paper_v2.db"), enforce_hours=os.getenv("ANYTIME") != "1")
app = FastAPI(title="NSE/BSE Paper Trader")

def loop():
    n = 0
    while True:
        try:
            eng.process_open_orders()
            if n % 6 == 0: eng.dashboard()      # keeps the equity curve ticking with the browser closed
        except Exception as e: print("loop error:", e)
        n += 1; time.sleep(5)
threading.Thread(target=loop, daemon=True).start()

class Order(BaseModel):
    symbol: str; side: str; qty: int; product: str = "CNC"; type: str = "MARKET"
    limit_price: float | None = None; trigger_price: float | None = None
class Reset(BaseModel):
    capital: float = 1_000_000

@app.get("/")
def index(): return FileResponse(os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html"))
@app.get("/api/dashboard")
def dashboard(extra: str = ""): return eng.dashboard([s for s in extra.split(",") if s])
@app.get("/api/quote")
def quote(symbol: str):
    try: return eng.p.quote(symbol)
    except Exception: raise HTTPException(404, f"No price for {symbol}")
@app.get("/api/history")
def history(symbol: str, range: str = "1D"):
    try: return eng.p.history(symbol, range)
    except Exception: raise HTTPException(404, "No chart data")
@app.get("/api/search")
def search(q: str): return sym_search(q)
@app.get("/api/estimate")
def estimate(symbol: str, side: str, qty: int, price: float, product: str): return eng.estimate(symbol, side, qty, price, product)
@app.post("/api/order")
def order(o: Order): return eng.place(o.symbol, o.side, o.qty, o.product, o.type, o.limit_price, o.trigger_price)
@app.delete("/api/order/{oid}")
def cancel(oid: int): eng.cancel(oid); return {"ok": True}
@app.post("/api/watchlist/{symbol}")
def wl_add(symbol: str):
    if not eng.wl_add(symbol): raise HTTPException(404, "Unknown symbol")
    return {"ok": True}
@app.delete("/api/watchlist/{symbol}")
def wl_del(symbol: str): eng.wl_remove(symbol); return {"ok": True}
@app.get("/api/equity")
def equity(): return eng.equity_curve()
@app.get("/api/analytics")
def analytics(): return eng.analytics()
@app.post("/api/reset")
def reset(r: Reset): eng.reset(r.capital); return {"ok": True}
