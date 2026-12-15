# Built-in search list (NSE tickers). Any other valid NSE/BSE symbol can still be typed manually.
POPULAR = """RELIANCE|Reliance Industries
TCS|Tata Consultancy Services
HDFCBANK|HDFC Bank
INFY|Infosys
ICICIBANK|ICICI Bank
SBIN|State Bank of India
ITC|ITC Ltd
BHARTIARTL|Bharti Airtel
LT|Larsen & Toubro
KOTAKBANK|Kotak Mahindra Bank
AXISBANK|Axis Bank
HINDUNILVR|Hindustan Unilever
BAJFINANCE|Bajaj Finance
BAJAJFINSV|Bajaj Finserv
MARUTI|Maruti Suzuki
SUNPHARMA|Sun Pharmaceutical
TITAN|Titan Company
ASIANPAINT|Asian Paints
NTPC|NTPC Ltd
POWERGRID|Power Grid Corp
ONGC|Oil & Natural Gas Corp
COALINDIA|Coal India
TATAMOTORS|Tata Motors
TATASTEEL|Tata Steel
JSWSTEEL|JSW Steel
HCLTECH|HCL Technologies
WIPRO|Wipro
TECHM|Tech Mahindra
ULTRACEMCO|UltraTech Cement
NESTLEIND|Nestle India
M&M|Mahindra & Mahindra
ADANIENT|Adani Enterprises
ADANIPORTS|Adani Ports
BAJAJ-AUTO|Bajaj Auto
EICHERMOT|Eicher Motors
HEROMOTOCO|Hero MotoCorp
DRREDDY|Dr Reddys Laboratories
CIPLA|Cipla
DIVISLAB|Divis Laboratories
BRITANNIA|Britannia Industries
GRASIM|Grasim Industries
HINDALCO|Hindalco Industries
INDUSINDBK|IndusInd Bank
APOLLOHOSP|Apollo Hospitals
SBILIFE|SBI Life Insurance
HDFCLIFE|HDFC Life Insurance
BPCL|Bharat Petroleum
TATACONSUM|Tata Consumer Products
ZOMATO|Zomato
PAYTM|One97 Communications
IRCTC|IRCTC
YESBANK|Yes Bank
IDEA|Vodafone Idea
SUZLON|Suzlon Energy
HAL|Hindustan Aeronautics
BEL|Bharat Electronics
VEDL|Vedanta
PNB|Punjab National Bank
BANKBARODA|Bank of Baroda
DMART|Avenue Supermarts
PIDILITIND|Pidilite Industries
XTRANET|Xtranet Technologies""".split("\n")
POPULAR = [tuple(x.split("|", 1)) for x in POPULAR]
NAMES = {s: n for s, n in POPULAR}

def search(q: str, limit=8):
    q = q.strip().upper()
    if not q: return []
    starts = [(s, n) for s, n in POPULAR if s.startswith(q)]
    contains = [(s, n) for s, n in POPULAR if (q in s or q in n.upper()) and (s, n) not in starts]
    return [{"symbol": s, "name": n} for s, n in (starts + contains)[:limit]]
