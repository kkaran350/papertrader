# PaperTrader: NSE/BSE paper trading

A free website where people sign up and practise trading Indian stocks (NSE and BSE) with ₹10 lakh of virtual money.

**Features:** email/Google login · per-user accounts · watchlist · market/limit/SL/SL-M orders · Intraday (MIS, 5x, auto square-off 15:15 IST) and Delivery (CNC) · after-market orders · positions, holdings, order book, trade book · realistic Indian charges · price charts · equity curve · analytics · public leaderboard (opt-out) · profile, reset and account deletion · Terms and Privacy pages · light/dark theme.

## How it works
```
Browser (static/app.js)  ──login──▶  Supabase Auth  (email/password, Google, password reset)
        │  JWT in every request
        ▼
FastAPI server (app.py)  ──verifies JWT──▶ engine.py (orders, fills, P&L per user)
        │                                       │
        │  one background worker for all users: │  matches resting orders, 15:15 square-off,
        │  marks accounts to market, snapshots  │  leaderboard values
        ▼                                       ▼
Market data (data.py, Yahoo, delayed)    Postgres (Supabase), SQLite locally
```
One server process does all background work, so run **one instance** (the free plan does).

**Stock search** covers every company listed on NSE (main board and SME), from NSE's official
lists saved in `symbols_nse.csv`. Companies listed only on BSE, and listings newer than that file,
are found through Yahoo's search. SME stocks trade under Yahoo's `SYMBOL-SM` tickers. To pick up
new listings, refresh the file and commit it:
```
python scripts/update_symbols.py
```

**Financials** appear under each stock's chart: about 4 years of yearly figures (profit & loss,
balance sheet, cash flow) and the last 5 quarters, all from Yahoo and shown in ₹ crore. On top
of those sit key ratios worked out from the live price, a Good / Average / Weak health check, and
plain-English strengths and warnings (`fundamentals.py`). Statements are cached for 12 hours.
Companies that report to Yahoo in US dollars (Infosys, for one) are converted at today's rate.
SME companies usually have no figures on Yahoo.

## Run locally (no accounts needed)
```bash
pip install -r requirements.txt
AUTH_MODE=dev MOCK=1 ANYTIME=1 python -m uvicorn app:app --port 8000
```
Open http://localhost:8000 and log in with any email. `MOCK=1` uses fake prices and `ANYTIME=1` ignores market hours; drop both for real prices. On Windows `cmd`, set each variable first with `set AUTH_MODE=dev` and so on.

Tests: `pip install pytest && pytest -q tests` (add `TEST_PG_URL=postgresql://...` to also test on Postgres).

## Deploy for free: Supabase + Render

### 1. Supabase (login + database)
1. Create a free project at https://supabase.com.
2. **Project Settings → API**: copy the **Project URL** and the **anon / publishable key**. If your project still shows a legacy **JWT secret**, copy it too.
3. **Connect** (top bar) → **Session pooler** → copy the connection string and put your database password in it. Use the pooler, not "Direct connection" (Render can't reach Supabase's IPv6-only direct address).
4. **Authentication → Sign In / Providers**: Email is on by default. To offer Google, enable it there and follow Supabase's guide to create a Google OAuth client.
5. **Authentication → Emails → SMTP settings**: Supabase's built-in email sender only sends a handful of emails per hour, enough for testing only. Before launch, connect a free SMTP provider (such as Resend or Brevo) so sign-up confirmations and password resets arrive.

The server creates its tables on first start and turns on Row Level Security for them. That blocks Supabase's public REST API from reading user data; the server's own connection is unaffected.

### 2. Render (the website)
1. https://render.com → **New → Blueprint** → choose this repo. It reads `render.yaml`.
2. Fill in `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_ANON_KEY`, plus `SUPABASE_JWT_SECRET` (legacy projects only) and `SUPABASE_SERVICE_ROLE_KEY` (optional: lets *Delete account* also remove the login; keep it secret).
3. Deploy, then copy your site URL (e.g. `https://papertrader.onrender.com`).

### 3. Connect them
- Supabase → **Authentication → URL Configuration**: set **Site URL** to your Render URL and add it under **Redirect URLs**.
- GitHub repo → **Settings → Secrets and variables → Actions → Variables** → add `SITE_URL` = your Render URL. The `keep-alive` workflow then pings the site every 10 minutes, all day, because the free Render plan sleeps after ~15 idle minutes (waking takes 30-60 s) and resting orders only execute while it's awake. One always-on service uses ~744 of Render's 750 free hours a month; if you run other free Render services, switch the workflow to market hours only (see the comment in it).
- **Put Render and Supabase in the same region.** Every page refresh talks to the database, so distance adds up. Supabase shows its region under Project Settings → General; pick the same one when creating the Render service (Render can't move an existing service, so create a new one there and delete the old). `/api/health` reports `db_ms`, the time for one trip to the database: a few ms when they are together, ~150 ms when one is in the US and the other in Europe.

### 4. Before going public
- Fill in the `[PLACEHOLDERS]` in `static/terms.html` and `static/privacy.html` (your name, contact email, city, date).
- Market data: Yahoo prices are unofficial and their terms don't permit public redistribution. For a public site, plan for a licensed data feed.

### Free-tier limits (check current pricing pages)
- Render free: sleeps when idle (first visit takes ~30-60 s), limited CPU/RAM and monthly hours.
- Supabase free: 500 MB database; projects with no activity for a week are paused.
- When you outgrow them: a small always-on Render instance plus Supabase Pro is roughly $10-30/month.

## Environment variables
| Variable | Purpose |
|---|---|
| `AUTH_MODE` | `supabase` (default) or `dev` (local only, no passwords) |
| `DATABASE_URL` | Postgres URL; defaults to `sqlite:///paper.db` |
| `SUPABASE_URL`, `SUPABASE_ANON_KEY` | Login (both are safe to expose to browsers) |
| `SUPABASE_JWT_SECRET` | Only for projects on the legacy HS256 JWT secret |
| `SUPABASE_SERVICE_ROLE_KEY` | Optional, server-side only: deletes logins on account deletion |
| `MOCK=1`, `ANYTIME=1` | Fake prices / ignore market hours (testing) |

Charges are approximate and prices may be delayed. Virtual money only; not investment advice.
