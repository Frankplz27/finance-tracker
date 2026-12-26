"""Personal Finance Tracker, phase 1. ALL DATA BELOW IS SAMPLE DATA."""
import math, os, secrets
from datetime import date, timedelta
from pathlib import Path
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials

DATA_DATE = date(2026, 12, 24)
BANDS = {"1M": 2, "6M": 3, "1Y": 4, "3Y": 4, "Since buy": 4}
STOCK_CAP, SECTOR_CAP, OVERLAP_CAP = 10, 25, 40

def H(id, name, kind, qty, price, months, cost, g, bg, **x):
    return dict(id=id, name=name, kind=kind, qty=qty, price=price, held=months,
                cost=cost, g=g, bg=bg, day=0.4, week=1.0, history=40) | x

HOLDINGS = [
 H("s1","Sample Bank","Stock",60,1600,30,1350,12,11,sector="Financials",cap="Large",ratios={"P/E":18,"ROE %":15,"Debt/equity":None}),
 H("s2","Sample Software","Stock",25,3400,20,3700,-6,10,sector="IT",cap="Large",day=-5.6,week=-7,ratios={"P/E":27,"ROE %":24,"Debt/equity":0.1}),
 H("s3","Sample Pharma","Stock",40,900,14,720,28,13,sector="Healthcare",cap="Mid",ratios={"P/E":31,"ROE %":17,"Debt/equity":0.3}),
 H("s4","Sample Infra","Stock",200,140,5,150,-4,8,sector="Industrials",cap="Small",history=5,week=-11,ratios={"P/E":None,"ROE %":None,"Debt/equity":1.4}),
 H("f1","Sample Large Cap Fund","Fund",1500,92,36,68,13,12,category="Large cap",ratios={"Expense %":0.7},top={"Sample Bank":9,"Alpha":30,"Beta":25}),
 H("f2","Sample Flexi Cap Fund","Fund",2000,61,24,50,10,12,category="Flexi cap",ratios={"Expense %":0.9},top={"Sample Bank":8,"Alpha":28,"Beta":22}),
]

def series(h, key):
    """Made-up monthly prices, oldest first, ending today."""
    seed = sum(map(ord, h["id"]))
    out = []
    for back in range(h["history"], -1, -1):
        wobble = 1 + 0.015 * (math.sin((back + seed) / 2) - math.sin(seed / 2))
        out.append(h["price"] * (1 + h[key] / 100) ** (-back / 12) * wobble)
    return out

def returns(h):
    own, bench = series(h, "g"), series(h, "bg")
    rows = []
    for label, months in [("1M",1),("6M",6),("1Y",12),("3Y",36),("Since buy",h["held"])]:
        if months < 1 or months > h["history"]:
            rows.append(dict(period=label, own=None, bench=None, label="Not enough data"))
            continue
        def ret(s, start):
            r = s[-1] / start
            return ((r ** (12 / months) if months > 12 else r) - 1) * 100
        a = ret(own, h["cost"] if label == "Since buy" else own[-1 - months])
        b = ret(bench, bench[-1 - months])
        gap, band = a - b, BANDS[label]
        tag = "Outperforming" if gap > band else "Underperforming" if gap < -band else "In line"
        rows.append(dict(period=label, own=round(a,1), bench=round(b,1), label=tag))
    return rows

def xirr(flows):
    """flows: (date, amount). Solved by bisection."""
    start = min(d for d, _ in flows)
    npv = lambda r: sum(a / (1 + r) ** ((d - start).days / 365) for d, a in flows)
    lo, hi = -0.99, 10.0
    if npv(lo) * npv(hi) > 0:
        return None
    for _ in range(100):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if npv(lo) * npv(mid) > 0 else (lo, mid)
    return round(mid * 100, 1)

def analyse(h, weight, profile):
    r = {x["period"]: x["label"] for x in h["returns"]}
    lagging = r["6M"] == r["1Y"] == "Underperforming"
    leading = r["6M"] == r["1Y"] == "Outperforming"
    verdict, why = "Hold", ["No rule for a change is triggered."]
    if h["kind"] == "Stock" and weight > STOCK_CAP:
        verdict, why = "Reduce", [f"Weight {weight:.0f}% is above the {STOCK_CAP}% cap."]
    elif lagging:
        verdict, why = "Review", ["Behind its benchmark over both 6M and 1Y."]
    elif leading and weight < STOCK_CAP / 2 and profile["horizon"] >= 3 and profile["risk"] != "low":
        verdict, why = "Add", ["Ahead over 6M and 1Y, with a small weight."]
    if profile["risk"] == "low" and h.get("cap") == "Small":
        verdict, why = "Review", why + ["Small cap with a low risk appetite."]
    if not profile["complete"] and verdict in ("Add", "Reduce"):
        verdict, why = "Review", why + ["Enter your goals before any change is suggested."]
    missing = [k for k, v in h["ratios"].items() if v is None]
    low = r["1Y"] == "Not enough data"
    risks = ["Past returns may not continue.", "Based on sample data."]
    if missing:
        risks.append("Missing: " + ", ".join(missing))
    return dict(verdict=verdict, reasons=why, risks=risks,
                confidence="Low" if low or missing else "Medium")

app = FastAPI()
auth = HTTPBasic()

def login(c: HTTPBasicCredentials = Depends(auth)):
    password = os.getenv("APP_PASSWORD")
    if not password:
        raise HTTPException(503, "Set APP_PASSWORD in your Vercel settings.")
    if not secrets.compare_digest(c.password.encode(), password.encode()):
        raise HTTPException(401, "Wrong password", {"WWW-Authenticate": "Basic"})

@app.get("/", response_class=HTMLResponse, dependencies=[Depends(login)])
def page():
    return (Path(__file__).parent / "page.html").read_text(encoding="utf-8")

@app.get("/api/portfolio", dependencies=[Depends(login)])
def portfolio(goal: str = "", horizon: int = 0, risk: str = ""):
    profile = dict(horizon=horizon, risk=risk, complete=bool(goal and horizon > 0 and risk))
    value = sum(h["qty"] * h["price"] for h in HOLDINGS)
    invested = sum(h["qty"] * h["cost"] for h in HOLDINGS)
    today = sum(h["qty"] * h["price"] * (1 - 1 / (1 + h["day"] / 100)) for h in HOLDINGS)
    flows = [(DATA_DATE - timedelta(days=round(h["held"] * 30.44)), -h["qty"] * h["cost"]) for h in HOLDINGS]
    alloc = {"Asset class": {}, "Stock sector": {}, "Market cap": {}, "Fund category": {}}
    items, alerts = [], []
    for base in HOLDINGS:
        v = base["qty"] * base["price"]
        weight = v / value * 100
        h = base | dict(value=v, pnl=v - base["qty"] * base["cost"], weight=round(weight,1),
                        returns=returns(base), own_series=series(base,"g"), bench_series=series(base,"bg"))
        h["analysis"] = analyse(h, weight, profile)
        items.append(h)
        for group, key in [("Asset class",h["kind"]),("Stock sector",h.get("sector")),
                           ("Market cap",h.get("cap")),("Fund category",h.get("category"))]:
            if key:
                alloc[group][key] = alloc[group].get(key, 0) + v
        if h["kind"] == "Stock" and (h["day"] <= -5 or h["week"] <= -10):
            alerts.append((1, f"{h['name']}: sharp fall (day {h['day']}%, week {h['week']}%)."))
        if all(x["label"] == "Underperforming" for x in h["returns"] if x["period"] in ("6M","1Y")):
            alerts.append((2, f"{h['name']}: sustained underperformance."))
        if h["kind"] == "Stock" and weight > STOCK_CAP:
            alerts.append((3, f"{h['name']}: {weight:.0f}% of your portfolio."))
    for sector, v in alloc["Stock sector"].items():
        if v / value * 100 > SECTOR_CAP:
            alerts.append((3, f"{sector}: {v/value*100:.0f}% of your portfolio."))
    funds = [h for h in HOLDINGS if h["kind"] == "Fund"]
    for i, a in enumerate(funds):
        for b in funds[i+1:]:
            common = sum(min(w, b["top"].get(s, 0)) for s, w in a["top"].items())
            if common > OVERLAP_CAP:
                alerts.append((4, f"{a['name']} and {b['name']} overlap {common}%."))
    return dict(date=str(DATA_DATE), stale=(date.today() - DATA_DATE).days > 4,
                value=value, invested=invested, pnl=value - invested, today=today,
                xirr=xirr(flows + [(DATA_DATE, value)]), profile_complete=profile["complete"],
                allocation=alloc, holdings=items, alerts=[t for _, t in sorted(alerts)])
