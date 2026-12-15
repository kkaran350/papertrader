"""Approximate Indian equity charges (Zerodha-style schedule). Verify against your broker."""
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
