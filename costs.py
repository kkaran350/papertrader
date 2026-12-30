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

# ---------- futures and options ----------
def fo_charges(side: str, value: float, kind: str) -> float:
    """Indian index F&O (rupees). value is premium x quantity for options, price x quantity for futures.
    ₹20 per order; STT on sells (0.1% of premium for options, 0.02% for futures); NSE transaction charge;
    SEBI fee; stamp duty on buys; GST on brokerage and fees."""
    opt = kind == "OPT"
    brokerage = min(20.0, 0.0003 * value) if not opt else 20.0
    stt = (0.001 if opt else 0.0002) * value if side == "SELL" else 0.0
    txn = (0.0003503 if opt else 0.0000173) * value
    sebi = 0.000001 * value
    stamp = (0.00003 if opt else 0.00002) * value if side == "BUY" else 0.0
    gst = 0.18 * (brokerage + txn + sebi)
    return round(brokerage + stt + txn + sebi + stamp + gst, 2)

def commodity_charges(side: str, value: float) -> float:
    """MCX non-farm futures (rupees): ₹20 or 0.03% brokerage; 0.01% commodity transaction tax on sells;
    0.0021% exchange charge; SEBI fee; 0.002% stamp duty on buys; GST on brokerage and fees."""
    brokerage = min(20.0, 0.0003 * value)
    ctt = 0.0001 * value if side == "SELL" else 0.0
    txn, sebi = 0.000021 * value, 0.000001 * value
    stamp = 0.00002 * value if side == "BUY" else 0.0
    return round(brokerage + ctt + txn + sebi + stamp + 0.18 * (brokerage + txn + sebi), 2)

US_OPTION_FEE = 0.65                                  # dollars per contract, a typical US broker's fee

def us_option_charges(side: str, value_usd: float, contracts: int, fx: float) -> float:
    """Rupees: per-contract fee, regulatory fees on sells, and the currency conversion fee."""
    reg = SEC_FEE * value_usd + 0.00279 * contracts if side == "SELL" else 0.0     # SEC fee + FINRA TAF on options
    return round((US_OPTION_FEE * contracts + reg + US_FX_FEE * value_usd) * fx, 2)
