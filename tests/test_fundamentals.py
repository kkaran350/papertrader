import pytest
import fundamentals as F

CR = F.CR
YEARS = ["2023-03-31", "2024-03-31", "2025-03-31", "2026-03-31"]
QTRS = ["2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
cr = lambda *v: [None if x is None else x * CR for x in v]

def company(**over):
    sales = cr(100, 121, 146.41, 177.16)                       # +21% a year
    raw = {
        "annual": {"periods": YEARS, "rows": {
            "Operating Revenue": sales, "Normalized EBITDA": [s * .2 for s in sales], "EBIT": [s * .18 for s in sales],
            "Interest Expense": cr(1, 1, 1, 1), "Pretax Income": [s * .13 for s in sales], "Tax Provision": [s * .03 for s in sales],
            "Net Income Common Stockholders": [s * .1 for s in sales]}},
        "quarterly": {"periods": QTRS, "rows": {"Operating Revenue": cr(40, 44, 45, 46, 48),
                                                "Net Income Common Stockholders": cr(4, 4.5, 4.5, 4.5, 4.5)}},
        "balance": {"periods": YEARS, "rows": {"Stockholders Equity": cr(50, 55, 60, 65), "Total Debt": cr(2, 2, 2, 2),
                                               "Total Assets": cr(80, 85, 90, 95), "Ordinary Shares Number": [1e7] * 4}},
        "cashflow": {"periods": YEARS, "rows": {"Operating Cash Flow": cr(9, 11, 13, 16), "Capital Expenditure": cr(-2, -2, -2, -2),
                                                "Cash Dividends Paid": cr(-3, -4, -5, -6)}},
    }
    for path, v in over.items():
        st, row = path.split(".", 1); raw[st]["rows"][row] = v
    return raw

def test_healthy_company():
    f = F.build(company(), price=200)                          # 1 crore shares at ₹200 = ₹200 crore
    r = {x["label"]: x["value"] for x in f["ratios"]}
    assert f["kind"] == "company" and r["Market cap"] == 200
    assert r["P/E"] == pytest.approx(200 / 18, abs=.05)        # last four quarters: 4.5 × 4, shown to 1 decimal
    assert r["ROE"] == pytest.approx(17.716 / 62.5 * 100, abs=.1) and r["Debt / equity"] == .03
    assert {s["area"]: s["grade"] for s in f["score"]} == {"Growth": "good", "Profitability": "good", "Balance sheet": "good", "Cash flow": "good"}
    assert "Almost debt-free" in f["pros"] and any("grew 21% a year" in p for p in f["pros"]) and f["cons"] == []
    pl = f["tables"]["pl"]
    assert pl["periods"] == ["Mar 2023", "Mar 2024", "Mar 2025", "Mar 2026"]
    eps = next(x for x in pl["rows"] if x["label"] == "EPS (₹)")["values"]
    assert eps[-1] == pytest.approx(17.72, abs=.01)
    assert f["charts"]["labels"] == ["FY23", "FY24", "FY25", "FY26"] and f["note"] is None

def test_losses_negative_net_worth_and_one_offs():
    f = F.build(company(**{"annual.Net Income Common Stockholders": cr(5, 4, 3, -20), "balance.Stockholders Equity": cr(10, 5, 1, -15),
                           "annual.Total Unusual Items": cr(0, 0, 0, -30), "annual.Pretax Income": cr(6, 5, 4, -20),
                           "quarterly.Net Income Common Stockholders": cr(1, -2, -3, -4, -5)}), price=50)
    r = {x["label"]: x["value"] for x in f["ratios"]}
    assert r["P/E"] is None and r["ROE"] is None and r["Price / book"] is None
    score = {s["area"]: s for s in f["score"]}
    assert score["Profitability"]["grade"] == "weak" and score["Balance sheet"]["grade"] == "weak"
    cons = " | ".join(f["cons"])
    assert "Negative net worth" in cons and "Made a loss" in cons and "one-off losses" in cons

def test_bank_is_judged_differently():
    raw = company(**{"annual.Interest Income": cr(150, 170, 190, 210)})
    del raw["annual"]["rows"]["Normalized EBITDA"]
    f = F.build(raw, price=200)
    labels = [x["label"] for x in f["ratios"]]
    assert f["kind"] == "financial" and "ROA" in labels and "Debt / equity" not in labels
    assert [s["area"] for s in f["score"]][-1] == "Profit trend"
    assert any(x["label"] == "Interest earned" for x in f["tables"]["pl"]["rows"])

def test_gaps_filled_from_other_rows_and_notes():
    raw = company(**{"quarterly.Net Income Common Stockholders": cr(4, None, 4.5, 4.5, None),
                     "quarterly.Net Income": cr(4, 4.4, 4.5, 4.5, 4.6)})
    raw["converted"] = {"from": "USD", "rate": 92.0}
    f = F.build(raw, price=200)
    q = next(x for x in f["tables"]["quarterly"]["rows"] if x["label"] == "Net profit")["values"]
    assert q == [4, 4.4, 4.5, 4.5, 4.6]
    assert "USD" in f["note"] and "92.00" in f["note"]

def test_api(monkeypatch, tmp_path):
    from test_api import make_client, tok
    c = make_client(monkeypatch, tmp_path, "supabase")
    r = c.get("/api/fundamentals?symbol=NSE:RELIANCE", headers=tok("u1"))
    assert r.status_code == 200
    j = r.json()
    assert j["name"] == "Reliance Industries" and len(j["ratios"]) == 8 and j["tables"]["pl"]["rows"]
    assert c.get("/api/fundamentals?symbol=^NSEI", headers=tok("u1")).status_code == 400
    assert c.get("/api/fundamentals?symbol=NSE:RELIANCE").status_code == 401
