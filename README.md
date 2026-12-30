# PaperTrader: NSE, BSE and US paper trading

A free website where people sign up and practise trading Indian stocks (NSE and BSE) and US stocks with ₹10 lakh of virtual money.

**Features:** email login (Google optional) · per-user accounts · watchlist · market/limit/SL/SL-M orders · Intraday (MIS, 5x, auto square-off 15:15 IST) and Delivery (CNC) · after-market orders · positions, holdings, order book, trade book · realistic Indian charges · US stocks and ETFs in the same rupee account · F&O: NIFTY and BANK NIFTY futures and options (simulated) and real US options · commodity futures in rupees (simulated, 10 min delayed) · NSE and NYSE holidays · price charts · equity curve · analytics · public leaderboard (opt-out) · profile, reset and account deletion · Terms and Privacy pages · light/dark theme.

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

**Live prices** (`live.py`). One loop on the server fetches the prices that open pages are showing
about every 2 seconds while their market is open: watchlists, positions, the stock on screen, the
indices and anything with an open order. It fetches them in batches of 20 per Yahoo request, at most
200 stocks a round, most-watched first. Each page keeps one connection open (`/api/stream`,
server-sent events) and the server pushes only the prices that changed. The watchlist, ticker
tape, chart and order ticket update from it. The 5-second dashboard refresh still runs for
positions, P&L and orders. If the connection drops, the page reconnects and keeps working on the
refresh meanwhile.
- **As of.** The chart and the order ticket show when the exchange last traded at that price
  ("as of 12:31:05 IST · 2 s ago"), not when we fetched it.
- **Slows down when Yahoo pushes back.** If Yahoo refuses a request or drops most of the prices,
  the loop waits 4, then 8, then at most 15 seconds, and the page says updates are slowed. It speeds
  back up step by step once Yahoo answers again. When markets are shut it fetches once a minute.
- **Orders.** Limit and stop orders are checked against these prices every second. The list of
  open orders is read from the database at most every 5 seconds, or right after an order is placed,
  canceled or filled, so faster checks cost no extra queries.
- Yahoo's prices are themselves a few seconds behind the exchange, and BSE-only stocks about 15
  minutes. This brings what you see to within roughly 2 to 4 seconds of Yahoo.

**Stock search** covers every company listed on NSE (main board and SME), from NSE's official
lists saved in `symbols_nse.csv`. Companies listed only on BSE, and listings newer than that file,
are found through Yahoo's search. SME stocks trade under Yahoo's `SYMBOL-SM` tickers. To pick up
new listings, refresh the file and commit it:
```
python scripts/update_symbols.py        # NSE list (symbols_nse.csv)
python scripts/update_symbols.py us     # US list (symbols_us.csv)
```

**Financials** appear under each stock's chart: about 4 years of yearly figures (profit & loss,
balance sheet, cash flow) and the last 5 quarters, all from Yahoo and shown in ₹ crore. On top
of those sit key ratios worked out from the live price, a Good / Average / Weak health check, and
plain-English strengths and warnings (`fundamentals.py`). Statements are cached for 12 hours.
Companies that report to Yahoo in US dollars (Infosys, for one) are converted at today's rate.
SME companies usually have no figures on Yahoo, so for any Indian company Yahoo has nothing for, the
figures are read from its public Screener.in page instead (`screener.py`): at most one request every
3 seconds across the site, each page cached for a day, credited to Screener. SME companies report
every six months, so they get a half-yearly table instead of a quarterly one.

**US stocks.** About 11,700 US stocks and ETFs (NASDAQ, NYSE, NYSE American, NYSE Arca, Cboe)
from Nasdaq's public symbol files, saved in `symbols_us.csv`. Internally they carry a `.US`
suffix (`AAPL.US`); users can type `US:AAPL`. How they work:
- **One rupee account.** Prices are shown in $, but cash, charges, P&L and portfolio value stay
  in ₹, converted at the live USD/INR rate. Each holding remembers the rate it was bought at, so
  its P&L includes currency moves.
- **Delivery only, whole shares.** No intraday or short selling: investors in India can't do
  those in US markets.
- **Charges:** $0 brokerage, a currency conversion fee on every buy and sell (0.5%, set by
  `US_FX_FEE`), and the SEC fee and FINRA TAF on sells.
- **Hours:** 9:30 AM to 4 PM New York time, which is 8:00 PM to 2:30 AM IST in winter and
  7:00 PM to 1:30 AM IST in US summer (daylight saving is handled). NYSE holidays and early
  closes are respected; NSE holidays now are too. Orders wait for their own market to open.
- **Header:** S&P 500, NASDAQ, DOW and USD/INR next to the Indian indices; whichever market is
  open is shown first.
- **Financials** are in $ million. For ADRs (TSMC, HDFC Bank, Infosys) the price-based ratios are
  hidden, because one ADR can stand for several shares.

**F&O (futures and options).** The F&O tab has an option chain for NIFTY, BANK NIFTY and US
stocks (`derivs.py`). Contracts are traded in lots; quantity is lots × lot size.
- **Indian F&O is simulated.** No free, live feed of NSE F&O prices exists, so prices are worked
  out from the live index and India VIX with the Black-76 formula (with a small volatility smile).
  They move, decay over time and react to volatility like real ones, but they are not exchange
  prices; the app labels them "SIM". Symbols look like `NIFTY26DEC2925800CE.FO` and
  `NIFTY26DEC29FUT.FO`.
- **Contracts:** NIFTY lot 65 with weekly (Tuesday) and monthly expiries; BANK NIFTY lot 30,
  monthly only; three monthly futures each. An expiry on an NSE holiday moves to the trading day
  before it.
- **Carry forward (NRML).** Positions stay open until you exit them or they expire. Buying an
  option costs the premium. Writing an option blocks the premium plus 10% of the strike's value
  (`OPT_SHORT_MARGIN`); futures block 12% of their value (`FUT_MARGIN`).
- **Expiry:** contracts expire at 3:30 PM IST on expiry day, and within a minute the server
  settles them: options at their intrinsic value, futures at the index level.
- **Charges:** ₹20 per order, STT on sells, exchange, SEBI, stamp duty and GST at F&O rates.
- **US options are real.** Chains come from Yahoo Finance (mid of bid and ask, else last price),
  one contract = 100 shares, symbols are OCC codes plus `.OP` (`AAPL301220C00300000.OP`). Buying
  only: writing options isn't open to investors in India. $0.65 per contract plus the currency
  conversion fee. Expired contracts settle at intrinsic value at 4 PM New York time.

## Commodities

The Commodities tab has rupee futures styled on MCX's smaller contracts, with the same charts,
watchlist, order types, short selling and P&L as everything else (`commodities.py`).

| Contract | One lot | Priced per | Margin | Expires (or the trading day before) |
|---|---|---|---|---|
| Gold Mini | 100 g | 10 g | 10% | 5th |
| Silver Mini | 5 kg | kg | 15% | last day of Feb, Apr, Jun, Aug, Nov |
| Crude Oil Mini | 10 barrels | barrel | 25% | 19th |
| Natural Gas Mini | 250 mmBtu | mmBtu | 25% | 26th |
| Copper | 2,500 kg | kg | 10% | last day |

- **Prices are simulated and about 10 minutes late.** MCX has no free feed and its website refuses
  automated access, so nothing comes from MCX. Price = US future (COMEX/NYMEX, from Yahoo) x unit
  conversion x USD/INR x import duty (15% gold and silver, 5.5% copper) x a small premium for later months. Checked against
  MCX's reported 28 Dec 2026 closes: gold, crude and gas were within about 0.2%, silver about 2.3%
  low and copper about 2.4% high. Charts use today's dollar rate for past bars, and jump a little
  when Yahoo's US future rolls to the next month.
- **Hours:** 9 AM to 11:30 PM IST, 11:55 PM during US winter time. On most stock-market holidays only
  the evening session (from 5 PM) runs. MCX's own holiday list may differ slightly.
- **Simplified:** margins, expiry days and copper's duty are approximations; check MCX's circulars
  before relying on them.
- **Expiry:** open positions settle at the last price; watched contracts roll to the next month.
- **Charges:** ₹20 or 0.03% brokerage, 0.01% CTT on sells, 0.0021% exchange charge, SEBI fee, stamp
  duty on buys, GST.
- **Leaderboard:** commodity profits and losses are left out of rankings. With a live feed elsewhere,
  anyone could trade against prices that are 10 minutes old.
- **Live prices later:** a licensed MCX feed only needs to replace `quote()` and `history()` in
  `commodities.py`.

## Admin console
Set `ADMIN_EMAILS` on Render to your own login email (comma-separate several). Those accounts,
once their email is confirmed, get a **🛡 Admin** button (in the account menu on phones) that opens:
- **Overview:** accounts, activity today, orders and trades, money across all accounts, charges,
  sign-ups over 30 days, the most-traded symbols this week and server status.
- **Users:** search by name or email, sort, and open any account to see its holdings, positions,
  orders, trades, watchlist and equity curve (read-only).
- **Actions:** add or remove virtual cash (with a note), rename, hide from the leaderboard, reset,
  suspend (cancels open orders and blocks login; suspended accounts drop off the leaderboard) and
  delete. Admins can't be suspended or deleted from the console.
- **Audit log:** every admin action, who did it and when.

## Pro chart
**Chart & financials** opens a candlestick chart built on TradingView's open-source
[Lightweight Charts](https://github.com/tradingview/lightweight-charts). It is Apache 2.0, kept in
`static/vendor/`, and loaded only when the chart opens.
- **Timeframes:** 1m (last 5 days), 5m (1 month), 15m (60 days), 1h (1 year), 1D (5 years), 1W (10 years), from Yahoo.
- **Indicators** (ƒx menu, remembered per browser):
  - over the price: volume, SMA 20/50/200, EMA 9/21, Bollinger Bands, VWAP (intraday);
  - in their own panels: RSI 14 and MACD.
- **Your trades** show as arrows on the bar they happened in, with a dashed line at your average price.
- **Live:** the latest candle moves with each price update; intraday bars are refetched every minute.
- **Also:** candles or line view, a crosshair readout of OHLC, volume and indicator values, and full screen (Esc to leave).
- Times are shown in exchange time: IST, or New York time for US stocks.
- **Drawing tools** (strip beside the chart):
  - **trend line**, **ray**, **horizontal level** (double-click to label it), **rectangle zone**, **Fibonacci retracement** and **text note**;
  - eight colours;
  - drag a drawing to move it, drag its end points to reshape it, **Del** to delete, ✕ to clear all, **Esc** to cancel.
  - Drawings are anchored to time and price, so they keep their place across timeframes.
  - They are saved to your account per stock (up to 150 per chart) and appear on all your devices.
  - On phones, tap the two points.

## Stock scanner (Indian stocks)
The **🔎 Scanner** tab sorts about 120 large NSE stocks, plus any NSE stocks on your watchlist, by
what is true about them today (`scanner.py`):
- **Uptrend / Downtrend:** price against its 50- and 200-day averages.
- **Near 52-week high / low:** within 2%.
- **6-month leaders / laggards:** the top and bottom tenth of these stocks by 6-month change.
- **Oversold / Overbought:** 14-day RSI under 30 or over 70.
- **Golden / Death cross:** the 50-day average crossed the 200-day in the last 10 trading days.
- **Volume spike:** over 2× the usual 20-day volume.

Tap a scan to list its stocks, or a tag on a card to jump to that scan. Each card shows the scan's
key number, every scan the stock matches, its RSI and 1-month, 6-month and 1-year change.

**It describes; it doesn't predict.** This tab used to give buy and sell scores built from these
patterns. Tested on 8 years of daily prices for these stocks (December 2026), against the average
stock over the next 2 to 4 weeks, none won consistently. Trend and momentum helped in 2020 to 2024
and flipped in 2025 and 2026, and "oversold, may bounce" mostly did the opposite. So the scanner makes
no buy or sell calls, which also keeps the site clear of giving stock recommendations to the public.

Two years of daily prices come from one Yahoo request per 60 stocks, refreshed at most every 15
minutes in the background.

## Using the site
- **Ctrl K** (or **/**) opens the command palette: jump to any tab, search a stock and buy, sell
  or watch it, switch theme.
- With a stock selected, **B** buys and **S** sells.
- Dark "terminal" theme by default; the moon button switches to light.

## Run locally (no accounts needed)
```bash
pip install -r requirements.txt
AUTH_MODE=dev MOCK=1 ANYTIME=1 python -m uvicorn app:app --port 8000
```
Open http://localhost:8000 and log in with any email (add `ADMIN_EMAILS=you@x.com` and log in as that email to try the admin console). `MOCK=1` uses fake prices and `ANYTIME=1` ignores market hours; drop both for real prices. On Windows `cmd`, set each variable first with `set AUTH_MODE=dev` and so on.

Tests: `pip install pytest && pytest -q tests` (add `TEST_PG_URL=postgresql://...` to also test on Postgres).

## Deploy for free: Supabase + Render

### 1. Supabase (login + database)
1. Create a free project at https://supabase.com.
2. **Project Settings → API**: copy the **Project URL** and the **anon / publishable key**. If your project still shows a legacy **JWT secret**, copy it too.
3. **Connect** (top bar) → **Session pooler** → copy the connection string and put your database password in it. Use the pooler, not "Direct connection" (Render can't reach Supabase's IPv6-only direct address).
4. **Authentication → Sign In / Providers**: Email is on by default. Google login is optional: enable Google there with a Google OAuth client (redirect URI `https://<project>.supabase.co/auth/v1/callback`), add the site under URL Configuration, then set `GOOGLE_LOGIN=1` on Render to show the "Continue with Google" button. Without it the button is hidden.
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
| `GOOGLE_LOGIN` | `1` shows "Continue with Google" (set up the Google provider in Supabase first). Off by default |
| `ADMIN_EMAILS` | Comma-separated emails that get the admin console (must be confirmed logins) |
| `SUPABASE_SERVICE_ROLE_KEY` | Optional, server-side only: deletes logins on account deletion |
| `US_FX_FEE` | Currency conversion fee on US trades, as a fraction; default `0.005` (0.5%) |
| `MOCK=1`, `ANYTIME=1` | Fake prices / ignore market hours (testing) |
| `LIVE=0` | Turn off the 2-second live price loop (pages fall back to the 5 s refresh) |

Charges are approximate and prices may be delayed. Virtual money only; not investment advice.
