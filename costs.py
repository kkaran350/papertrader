"""Approximate trading charges: Indian equity (Zerodha-style schedule) and US stocks bought from India.
Verify against your broker."""
import os

def charges(side: str, value: float, intraday=False, exchange="NS") -> float:
    brokerage = min(20.0, 0.0003 * value) if intraday else 0.0           # delivery is free at many brokers
    if intraday: stt = 0.00025 * value if side == "SELL" else 0.0
    else:        stt = 0.001 * value                                       # both sides on delivery
    txn = (0.0000297 if exchange == "NS" else 0.0000375) * value         # NSE / BSE transaction charge
    sebi = 0.000001 * value
    gst = 0.18 * (brokerage + txn + sebi)
    stamp = (0.00003 if intraday else 0.00015) * value if side == "BUY" else 0.0
    dp = 15.93 if (not intraday and side == "SELL") else 0.0              # depository charge incl. GST
    return round(brokerage + stt + txn + sebi + gst + stamp + dp, 2)

# ---------- US stocks, bought from India with rupees ----------
US_FX_FEE = float(os.getenv("US_FX_FEE", "0.005"))   # currency conversion fee on each buy and sell (0.5%); set 0 to turn off
SEC_FEE = 20.60 / 1_000_000                           # SEC Section 31 fee on sells: $20.60 per $1M (from 4 Apr 2026)
TAF_PER_SHARE, TAF_MAX = 0.000166, 8.30               # FINRA trading activity fee on sells, approximately

def us_charges(side: str, value_usd: float, qty: int, fx: float) -> float:
    """Rupees. No brokerage; US regulatory fees on sells; a currency conversion fee both ways."""
    reg = SEC_FEE * value_usd + min(TAF_PER_SHARE * qty, TAF_MAX) if side == "SELL" else 0.0
    return round((reg + US_FX_FEE * value_usd) * fx, 2)
