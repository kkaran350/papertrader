"""Screener fallback for companies Yahoo has no figures for (a small made-up page in Screener's layout)."""
import fundamentals as f, screener

def table(sid, title, head, rows):
    th = "".join(f"<th>{h}</th>" for h in [""] + head)
    trs = "".join("<tr><td class='text'>" + k + "</td>" + "".join(f"<td>{v}</td>" for v in vals) + "</tr>" for k, vals in rows)
    return f'<section id="{sid}"><h2>{title}</h2><table><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table></section>'

YRS = ["Mar 2024", "Mar 2025", "Mar 2026", "TTM"]
PAGE = ('<li><span class="name">Face Value</span><span class="nowrap value">₹ <span class="number">10.0</span></span></li>'
        + table("quarters", "Half Yearly Results", ["Sep 2025", "Mar 2026", "Sep 2026"],
                [("Sales +", ["40", "50", "60"]), ("Operating Profit", ["8", "10", "12"]), ("Interest", ["1", "1", "1"]),
                 ("Profit before tax", ["6", "8", "10"]), ("Tax %", ["25%", "25%", "25%"]), ("Net Profit +", ["4.5", "6", "7.5"])])
        + table("profit-loss", "Profit &amp; Loss", YRS,
                [("Sales +", ["60", "80", "100", "110"]), ("Operating Profit", ["9", "12", "15", "16"]), ("Interest", ["1", "1", "2", "2"]),
                 ("Depreciation", ["0.5", "0.5", "1", "1"]), ("Profit before tax", ["7.5", "10.5", "12", "13"]),
                 ("Tax %", ["25%", "25%", "25%", ""]), ("Net Profit +", ["5.6", "7.9", "9", "9.8"]), ("Dividend Payout %", ["0%", "10%", "20%", ""])])
        + table("balance-sheet", "Balance Sheet", YRS[:3], [("Equity Capital", ["10", "10", "10"]), ("Reserves", ["30", "38", "47"]),
                ("Borrowings +", ["10", "8", "5"]), ("Total Liabilities", ["60", "65", "70"]), ("Fixed Assets +", ["20", "22", "25"]),
                ("Total Assets", ["60", "65", "70"])])
        + table("cash-flow", "Cash Flows", YRS[:3], [("Cash from Operating Activity +", ["5", "7", "9"]),
                ("Cash from Investing Activity +", ["-2", "-3", "-3"]), ("Cash from Financing Activity +", ["-1", "-2", "-4"]),
                ("Free Cash Flow", ["3", "4", "6"])]))

def test_page_symbol():
    assert screener.page_symbol("APRAMEYA-SM.NS") == "APRAMEYA" and screener.page_symbol("TCS.BO") == "TCS"
    assert screener.page_symbol("AAPL.US") is None and screener.page_symbol("^NSEI") is None

def test_parse_and_build():
    raw = screener.parse(PAGE)
    assert raw["half_yearly"] and raw["annual"]["periods"] == ["2024-03-31", "2025-03-31", "2026-03-31"]   # TTM column dropped
    assert raw["annual"]["rows"]["Operating Revenue"][-1] == 100 * 1e7
    assert raw["balance"]["rows"]["Ordinary Shares Number"][-1] == 1e7          # ₹10 crore of ₹10 shares
    out = f.build(raw, 200.0)
    r = {x["label"]: x["value"] for x in out["ratios"]}
    assert r["Market cap"] == 200 and r["P/E"] == round(200 / 9, 1) and r["Debt / equity"] == 0.09
    assert out["source"] == "Screener.in" and out["tables"]["quarterly"]["title"] == "Half-yearly"
    assert "note" not in out["tables"]["quarterly"] and out["latest_label"] == "latest half-year"
    assert out["tables"]["pl"]["periods"][-1] == "Mar 2026"

def test_used_only_when_yahoo_has_nothing(monkeypatch):
    monkeypatch.delenv("MOCK", raising=False)
    empty = {"periods": [], "rows": {}}
    monkeypatch.setattr(f, "yahoo_raw", lambda y, t: {k: empty for k in ("annual", "quarterly", "balance", "cashflow")})
    calls = []
    monkeypatch.setattr(screener, "fetch", lambda s: calls.append(s) or PAGE)
    f._cache.clear()
    assert f.raw_for("TESTSME-SM.NS")["source"] == "Screener.in" and calls == ["TESTSME"]
    assert f.raw_for("TESTSME-SM.NS") and calls == ["TESTSME"]                  # cached
    assert f.raw_for("NOPE.US", "USD") is None and calls == ["TESTSME"]          # never for US stocks
    f._cache.clear()
