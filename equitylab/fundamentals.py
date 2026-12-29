"""Statements from the annual securities reports (EDINET), and the ratios built on them.

The earnings summaries give sales, profit, assets, equity and cash flow totals. The annual report adds what the
summaries leave out: gross profit and SG&A, the balance sheet by item (cash, receivables, inventories, debt),
the cash-flow items (capital expenditure, dividends paid, buybacks) and the segments.

  statements(docs, by_doc, financial)  → dict(years=[...], basis, note)     one row per fiscal year, oldest first
  segments(docs, by_doc)               → dict(years=[fy...], rows=[{name, sales, profit, assets}])

Element names differ by accounting standard and, under IFRS, by company. Each field lists patterns in order of
preference; the first pattern that matches an element of the context wins. Sums are used where the statement
has no total line (debt; inventories under Japanese GAAP).
"""
from __future__ import annotations

import re

from . import sources as S
# field → patterns tried in order; each is matched against the whole element name
_ONE = dict(
    sales=(r"NetSales(IFRS)?", r"Revenue(IFRS)?", r"(TotalNetRevenues|SalesRevenues|NetRevenue|Revenues|OperatingRevenues?)IFRS", r"OperatingRevenue[12]?",
           r"RevenuesUSGAAP.*", r"(NetSales|Revenue|OperatingRevenues?|Revenues)(IFRS)?(SummaryOfBusinessResults|KeyFinancialData)"),
    cogs=(r"CostOfSales(IFRS)?", r"CostOfRevenue(IFRS)?", r"OperatingCost[12]?"),
    gross=(r"GrossProfit(IFRS)?", r"OperatingGrossProfit(IFRS)?"),
    sga=(r"SellingGeneralAndAdministrativeExpenses(IFRS)?",),
    op=(r"OperatingIncome", r"OperatingProfitLoss(IFRS)?", r"OperatingIncomeLoss(IFRS)?", r"OperatingIncome(IFRS|USGAAP).*"),
    pretax=(r"IncomeBeforeIncomeTaxes", r"ProfitLossBeforeTax(IFRS)?", r"ProfitLossBeforeIncomeTaxes(IFRS)?", r"IncomeLossBeforeIncomeTaxes.*"),
    tax=(r"IncomeTaxes", r"IncomeTaxExpense(IFRS)?"),
    np=(r"ProfitLossAttributableToOwnersOfParent(IFRS)?", r"NetIncomeLossAttributableToOwnersOfParent.*", r"NetIncome", r"ProfitLoss(IFRS)?"),
    dep=(r"DepreciationAndAmortizationOpeCF(IFRS)?", r"DepreciationAndAmortization.*OpeCF(IFRS)?", r"Depreciation.*OpeCF(IFRS)?"),
    cfo=(r"NetCashProvidedByUsedInOperatingActivities(IFRS)?", r"NetCashProvidedByUsedInOperatingActivities.*"),
    cfi=(r"NetCashProvidedByUsedInInvest(ment|ing)Activities(IFRS)?", r"NetCashProvidedByUsedInInvest(ment|ing)Activities.*"),
    cff=(r"NetCashProvidedByUsedInFinancingActivities(IFRS)?", r"NetCashProvidedByUsedInFinancingActivities.*"),
    capex_note=(r"CapitalExpendituresOverviewOfCapitalExpendituresEtc",),
    rd=(r"ResearchAndDevelopmentExpensesResearchAndDevelopmentActivities", r"ResearchAndDevelopmentExpensesSGA", r"ResearchAndDevelopmentExpenses.*"),
    cash=(r"CashAndDeposits", r"CashAndCashEquivalents(IFRS)?", r"CashAndDueFromBanks.*"),
    st_sec=(r"ShortTermInvestmentSecurities", r"Securities"),
    recv=(r"NotesAndAccountsReceivableTradeAndContractAssets", r"NotesAndAccountsReceivableTrade", r"TradeAndOtherReceivables(CA)?IFRS", r"TradeReceivables.*IFRS",
          r"AccountsReceivableTradeAndContractAssets", r"AccountsReceivableTrade"),
    inv=(r"Inventories(CA)?(IFRS)?",),
    ca=(r"CurrentAssets(IFRS)?", r"TotalCurrentAssetsIFRS"),
    ppe=(r"PropertyPlantAndEquipment(IFRS)?",),
    intang=(r"IntangibleAssets(IFRS)?", r"GoodwillAndIntangibleAssets(IFRS)?"),
    goodwill=(r"Goodwill(IFRS)?",),
    inv_sec=(r"InvestmentSecurities", r"OtherFinancialAssetsNCAIFRS"),
    assets=(r"Assets(IFRS)?", r"TotalAssets.*"),
    pay=(r"NotesAndAccountsPayableTrade", r"TradeAndOtherPayables(CL)?IFRS", r"TradePayables.*IFRS", r"AccountsPayableTrade"),
    cl=(r"CurrentLiabilities(IFRS)?", r"TotalCurrentLiabilitiesIFRS"),
    liab=(r"Liabilities(IFRS)?", r"TotalLiabilitiesIFRS"),
    net_assets=(r"NetAssets", r"Equity(IFRS)?", r"TotalEquityIFRS"),
    nci=(r"NonControllingInterests(IFRS)?",),
    rights=(r"SubscriptionRightsToShares",),
    eq_owner=(r"EquityAttributableToOwnersOfParent(IFRS)?",),
    div_paid=(r"CashDividendsPaidFinCF", r"DividendsPaidToOwnersOfParentFinCFIFRS", r"(Cash)?DividendsPaid(ToShareholders|ToOwners.*)?FinCF(IFRS)?", r"DividendsPaidFinCFIFRS",
              r"DividendsFromSurplus", r"DividendsSSIFRS"),
    buyback=(r"PurchaseOfTreasuryStockFinCF", r"(PaymentsFor)?PurchaseOfTreasuryS(tock|hares).*FinCF(IFRS)?", r"(Reissuance)?RepurchaseOfTreasuryS(tock|hares).*FinCF(IFRS)?",
             r"PurchaseOfTreasuryStock", r"PurchaseOfTreasuryShares(SS)?IFRS"),
)
# field → patterns whose matches are added up
_SUM = dict(
    debt=(r"ShortTermLoansPayable|ShortTermBorrowings|CurrentPortionOfLongTermLoansPayable|CurrentPortionOfBonds(WithSubscriptionRightsToShares)?|ShortTermBondsPayable"
          r"|CommercialPapersLiabilities|BondsPayable|BondsWithSubscriptionRightsToSharesNCL|ConvertibleBond.*|LongTermLoansPayable|LongTermBorrowings",
          r"(BondsAndBorrowings|Borrowings|Bonds|BondsPayable|ShortTermBorrowings|LongTermBorrowings|ShortTermDebt|LongTermDebt|CurrentPortionOfLongTerm(Borrowings|Debt)"
          r"|InterestBearing(Liabilities|Debt)|BondsAndLoansPayable|CommercialPapers?|BorrowingsAndBonds|LoansPayable|CorporateBonds.*)(CL|NCL)IFRS"),
    inv_parts=(r"MerchandiseAndFinishedGoods|Merchandise|FinishedGoods|WorkInProcess|RawMaterialsAndSupplies|RawMaterials|Supplies|SemiFinishedGoods"
               r"|RealEstateForSale(InProcess)?|CostsOnUncompletedConstructionContracts(CNS)?|CostsOnRealEstateBusiness|Goods|InventoriesOther",),
    capex_cf=(r"PurchaseOf(PropertyPlantAndEquipment|IntangibleAssets|NoncurrentAssets|PropertyPlantAndEquipmentAndIntangibleAssets|TangibleFixedAssets|IntangibleFixedAssets"
              r"|TangibleAndIntangibleFixedAssets)InvCF",
              r"(PurchaseOf|AdditionsTo|PaymentsFor(Purchase|Acquisition)Of|AcquisitionOf)(PropertyPlantAndEquipment|IntangibleAssets|FixedAssets|TangibleFixedAssets"
              r"|PropertyPlantAndEquipmentAndIntangibleAssets|InvestmentProperty)\w*InvCFIFRS"),
)
_ONE_RE = {k: tuple(re.compile(p + r"\Z") for p in v) for k, v in _ONE.items()}
_SUM_RE = {k: tuple(re.compile("(?:" + p + r")\Z") for p in v) for k, v in _SUM.items()}
_FLOW = {"sales", "cogs", "gross", "sga", "op", "pretax", "tax", "np", "dep", "cfo", "cfi", "cff", "capex_note", "rd", "div_paid", "buyback", "capex_cf"}

FINANCIAL = {"Banks", "Insurance", "Securities & Commodity Futures", "Other Financing Business", "Securities and Commodities Futures"}


def _r(x, n=4):
    return round(x, n) if x is not None else None


def _div(a, b, n=4):
    return round(a / b, n) if a is not None and b else None


def _avg(a, b):
    return (a + b) / 2 if a is not None and b is not None else a


def _ctx_values(f: dict, ctx: str) -> dict:
    """element → value for one context of one document."""
    out = {}
    for (e, cx), v in f.items():
        if cx == ctx:
            x = S.num(v)
            if x is not None and e not in out:
                out[e] = x
    return out


def _extract(f: dict, period: str, cons: bool) -> dict:
    """One fiscal year (period = 'CurrentYear' or 'Prior1Year') of one document."""
    tail = "" if cons else "_NonConsolidatedMember"
    dur, ins = _ctx_values(f, period + "Duration" + tail), _ctx_values(f, period + "Instant" + tail)
    row = {}
    for k, pats in _ONE_RE.items():
        src = dur if k in _FLOW else ins
        row[k] = next((src[e] for p in pats for e in src if p.match(e)), None)
    for k, pats in _SUM_RE.items():
        src = dur if k in _FLOW else ins
        hit = [src[e] for p in pats for e in src if p.match(e)]
        row[k] = sum(hit) if hit else None
    row["_ifrs"] = any(e.endswith("IFRS") for e in ins)
    return row


def statements(docs: list[tuple], by_doc: dict, financial: bool = False) -> dict:
    """docs: (doc_id, fiscal-year end) oldest first; by_doc: doc_id → {(element, context): value}."""
    raw: dict[str, dict] = {}
    basis = None
    for n, (d, end) in enumerate(docs):
        f = by_doc.get(d) or {}
        cons = any((e, "CurrentYearInstant") in f for e in ("Assets", "AssetsIFRS", "TotalAssetsUSGAAPSummaryOfBusinessResults"))
        if not cons and not any((e, "CurrentYearInstant_NonConsolidatedMember") in f for e in ("Assets",)):
            continue
        basis = "consolidated" if cons else "parent only"
        if n == 0 or (docs[n - 1][1][:4] != str(int(end[:4]) - 1)):      # the year before the first report held, from its comparative column
            prev = _extract(f, "Prior1Year", cons)
            if prev.get("assets") is not None and prev.get("np") is not None:
                raw.setdefault(f"{int(end[:4]) - 1}{end[4:]}", prev)
        raw[end] = _extract(f, "CurrentYear", cons)
    years = []
    prev = None
    for fy in sorted(raw):
        r = raw[fy]
        if r["assets"] is None:
            continue
        if r["inv"] is None:
            r["inv"] = r["inv_parts"]
        if r["gross"] is None and r["sales"] is not None and r["cogs"] is not None:
            r["gross"] = r["sales"] - r["cogs"]
        if r["sga"] is None and r["gross"] is not None and r["op"] is not None and r["cogs"] is not None:
            r["sga"] = r["gross"] - r["op"] if r["gross"] - r["op"] >= 0 else None
        eq = r["eq_owner"]
        if eq is None and r["net_assets"] is not None:
            eq = r["net_assets"] - (r["nci"] or 0) - (r["rights"] or 0)
        cash = (r["cash"] or 0) + (r["st_sec"] or 0) if r["cash"] is not None else None
        debt = r["debt"]
        if debt is None and r["liab"] is not None and not r["_ifrs"]:
            debt = 0.0                                            # Japanese GAAP names are fixed: no loan or bond line means no debt
        if debt is not None and r["liab"] is not None and debt > r["liab"] * 1.001:
            debt = None                                           # matched a subtotal as well as its parts
        if financial:
            debt = cash = None                                    # deposits and policy reserves are not debt; the measures do not apply
        intang = r["intang"]                                      # IFRS shows goodwill on its own line, Japanese GAAP inside intangible assets
        if r["_ifrs"] and r["goodwill"] is not None:
            intang = (intang or 0) + r["goodwill"]
        capex = abs(r["capex_cf"]) if r["capex_cf"] else r["capex_note"]
        div = abs(r["div_paid"]) if r["div_paid"] is not None else None
        bb = abs(r["buyback"]) if r["buyback"] is not None else None
        sales, op, npf, ta = r["sales"], r["op"], r["np"], r["assets"]
        p = prev or {}
        a_ta, a_eq = _avg(ta, p.get("assets")), _avg(eq, p.get("equity"))
        tax_rate = None
        if r["tax"] is not None and r["pretax"] and r["pretax"] > 0:
            tax_rate = min(0.5, max(0.0, r["tax"] / r["pretax"]))
        ic = eq + debt if eq is not None and debt is not None else None
        a_ic = _avg(ic, p.get("ic"))
        y = dict(
            fy=fy, sales=sales, cogs=r["cogs"], gross=r["gross"], sga=r["sga"], op=op, pretax=r["pretax"], tax=r["tax"], np=npf, dep=r["dep"], rd=r["rd"],
            cfo=r["cfo"], cfi=r["cfi"], cff=r["cff"], capex=capex, fcf=r["cfo"] - capex if r["cfo"] is not None and capex is not None and not financial else None,
            div_paid=div, buyback=bb, returned=(div or 0) + (bb or 0) if div is not None or bb is not None else None,
            cash=cash, recv=r["recv"], inv=r["inv"], ca=r["ca"], ppe=r["ppe"], intang=intang,
            goodwill=r["goodwill"], inv_sec=r["inv_sec"], assets=ta, pay=r["pay"], cl=r["cl"], liab=r["liab"], debt=debt, net_assets=r["net_assets"], equity=eq, ic=ic,
            net_cash=cash - debt if cash is not None and debt is not None else None,
            gross_m=_div(r["gross"], sales), sga_r=_div(r["sga"], sales), op_m=_div(op, sales), net_m=_div(npf, sales), rd_r=_div(r["rd"], sales),
            tax_rate=_r(tax_rate), turnover=_div(sales, a_ta), leverage=_div(a_ta, a_eq, 3) if a_eq and a_eq > 0 else None,
            roe=_div(npf, a_eq) if a_eq and a_eq > 0 else None, roa=_div(npf, a_ta),
            roic=_div(op * (1 - (tax_rate if tax_rate is not None else 0.3)), a_ic) if op is not None and a_ic and a_ic > 0 else None,
            eq_ratio=_div(eq, ta), de=_div(debt, eq, 3) if eq and eq > 0 else None, net_de=_div(debt - cash, eq, 3) if debt is not None and cash is not None and eq and eq > 0 else None,
            current=_div(r["ca"], r["cl"], 2), dso=_div(r["recv"] * 365, sales, 1) if r["recv"] is not None else None,
            dio=_div(r["inv"] * 365, r["cogs"], 1) if r["inv"] is not None else None, dpo=_div(r["pay"] * 365, r["cogs"], 1) if r["pay"] is not None else None,
            payout_total=_div((div or 0) + (bb or 0), npf) if (div is not None or bb is not None) and npf and npf > 0 else None,
            capex_dep=_div(capex, r["dep"], 2) if capex is not None else None)
        y["ccc"] = _r(y["dso"] + y["dio"] - y["dpo"], 1) if None not in (y["dso"], y["dio"], y["dpo"]) else None
        years.append(y)
        prev = y
    return dict(years=years[-7:], basis=basis, financial=financial)


# ── segments ─────────────────────────────────────────────────────────────────────────────────────────
_OTHER = "OperatingSegmentsNotIncludedInReportableSegmentsAndOtherRevenueGeneratingBusinessActivitiesMember"
_SEG_SALES = re.compile(r"ExternalCustomers|RevenueToCustomers|SalesToCustomers")
_SEG_TOTAL = re.compile(r"^(NetSales|Revenues?|OperatingRevenue1?|SalesRevenues|\w*Revenue)(IFRS)?$")
# the profit measure a company reports by segment, in order of preference
_SEG_PROFIT = ((re.compile(r"SegmentProfit|SegmentIncome"), "segment profit"), (re.compile(r"OperatingProfitLoss|OperatingIncome"), "operating profit"),
               (re.compile(r"^(ProfitLossBeforeTax|IncomeBeforeIncomeTaxes)"), "pre-tax profit"),
               (re.compile(r"^ProfitLossAttributableToOwnersOfParent"), "net income"), (re.compile(r"^GrossProfit"), "gross profit"))
_SEG_ASSETS = re.compile(r"^(Assets|SegmentAssets)(IFRS)?$")


def seg_name(member: str) -> str:
    if member == _OTHER:
        return "Other"
    m = re.sub(r"^.*?(?:E\d{5}-\d{3})", "", member)
    m = re.sub(r"(ReportableSegments?Member|Member)$", "", m)
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", m).strip() or member


def _seg_year(f: dict, period: str) -> dict:
    out: dict[str, dict] = {}
    for (e, cx), v in f.items():
        m = re.match(r"(CurrentYear|Prior1Year)(Duration|Instant)_(.+)$", cx)
        if not m or m.group(1) != period or "NonConsolidated" in cx:
            continue
        member = m.group(3)
        if "_" in member.replace("jpcrp030000-asr_", ""):
            continue
        if member != _OTHER and (not re.search(r"ReportableSegments?Member$", member) or member in ("ReportableSegmentsMember", "OtherReportableSegmentsMember")):
            continue
        x = S.num(v)
        if x is None:
            continue
        s = out.setdefault(member, {})
        if "Intersegment" in e or "Adjust" in e or "OtherSegments" in e:
            continue
        if _SEG_SALES.search(e):
            s["sales"] = x
        elif _SEG_TOTAL.match(e):
            s.setdefault("sales_total", x)
        elif _SEG_ASSETS.match(e):
            s["assets"] = x
        else:
            for rank, (pat, _) in enumerate(_SEG_PROFIT):
                if pat.search(e) and rank < s.get("_rank", 99):
                    s["profit"], s["_rank"] = x, rank
                    break
    for s in out.values():
        if "sales" not in s and "sales_total" in s:
            s["sales"] = s["sales_total"]
    return {k: s for k, s in out.items() if "sales" in s or "profit" in s}


def segments(docs: list[tuple], by_doc: dict) -> dict:
    """Sales, profit and assets of each reportable segment by fiscal year. A segment keeps its row for as long as the
    company keeps its name: a reorganisation starts new rows."""
    per: dict[str, dict] = {}
    for n, (d, end) in enumerate(docs):
        f = by_doc.get(d) or {}
        if n == 0:
            prev = _seg_year(f, "Prior1Year")
            if prev:
                per[f"{int(end[:4]) - 1}{end[4:]}"] = prev
        cur = _seg_year(f, "CurrentYear")
        if cur:
            per[end] = cur
    years = sorted(per)[-6:]
    if not years:
        return dict(years=[], rows=[])
    members: dict[str, float] = {}
    for fy in years:
        for m, s in per[fy].items():
            members[m] = max(members.get(m, 0), abs(s.get("sales") or 0)) if fy != years[-1] else members.get(m, 0) + 1e18 + abs(s.get("sales") or 0)
    rows = []
    for m in sorted(members, key=lambda k: (k == _OTHER, -members[k])):
        g = lambda key: [per[fy].get(m, {}).get(key) for fy in years]
        rows.append(dict(name=seg_name(m), sales=g("sales"), profit=g("profit"), assets=g("assets")))
    ranks = [s["_rank"] for s in per[years[-1]].values() if "_rank" in s]
    return dict(years=years, rows=rows[:12], profit=_SEG_PROFIT[min(ranks)][1] if ranks else None)
