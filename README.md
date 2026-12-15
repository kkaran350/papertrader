# NSE/BSE Paper Trader

Paper trading for Indian equities (NSE and BSE) with live (delayed) prices, P&L, and realistic charges.

**Features:** watchlist · market/limit/SL/SL-M orders · Intraday (MIS, 5x, auto square-off 15:15 IST) and Delivery (CNC) · after-market orders · positions, holdings, order book, trade book · price charts · equity curve · analytics · light/dark theme.

Prices come from Yahoo Finance via `yfinance` (free, unofficial, delayed). Charges are approximate; verify against your broker.

## Run locally
```bash
pip install -r requirements.txt
python -m uvicorn app:app --port 8000
```
Open http://localhost:8000. For testing outside market hours with fake prices: `MOCK=1 ANYTIME=1`.

## Deploy
This is a Python (FastAPI) server, so it can't run on GitHub Pages (static only). Deploy from this repo to any host that runs Docker or Python:

- **Render:** New → Blueprint → select this repo (uses `render.yaml`).
- **Railway / Fly.io / any Docker host:** build the `Dockerfile`; it listens on `$PORT`.
- Set `DB_PATH` to a persistent disk path, otherwise data resets on each deploy.

There is no login: anyone with the URL can trade on the same virtual account, so keep it private or add authentication before sharing.

## Environment variables
`PORT` · `DB_PATH` (SQLite file) · `MOCK=1` (fake prices) · `ANYTIME=1` (ignore market hours)
