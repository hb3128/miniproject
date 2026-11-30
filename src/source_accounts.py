"""Normalize ratio inputs from statement lines and same-scope filing notes."""
import re

from .financial_notes import amount, compact

AR = "매출채권"
AP = "매입채무"
DEBT = "이자부차입금"
INTEREST = "이자비용"
BORROWING_COST = "산정 대상 차입금에 해당하는 이자비용"
PAID = "실제 이자지급액"
OPERATING_PAID = "영업활동에서 차감한 이자지급액"
PURCHASES = "매입액"
INPUTS = (AR, AP, DEBT, INTEREST, BORROWING_COST, PAID, OPERATING_PAID, PURCHASES)
BALANCES = (AR, AP, DEBT)

TRADE_IDS = {
    AR: {"전체": {"TradeReceivables"}, "유동": {"CurrentTradeReceivables"},
         "비유동": {"NoncurrentTradeReceivables"}},
    AP: {"전체": {"TradePayables"}, "유동": {"CurrentTradePayables", "TradeAndOtherCurrentPayablesToTradeSuppliers"},
         "비유동": {"NoncurrentTradePayables"}},
}
TRADE_NAMES = {
    AR: {"전체": {"매출채권", "외상매출금및받을어음"}, "유동": {"단기매출채권", "유동매출채권"},
         "비유동": {"장기매출채권", "비유동매출채권"}},
    AP: {"전체": {"매입채무", "외상매입금및지급어음"}, "유동": {"단기매입채무", "유동매입채무"},
         "비유동": {"장기매입채무", "비유동매입채무"}},
}
DEBT_GROUPS = {
    "전체": ({"Borrowings"}, {"차입금및사채", "사채및차입금", "이자부차입금합계"}),
    "단기": ({"ShorttermBorrowings", "CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings"},
           {"단기차입금", "유동차입금", "단기차입금및유동성장기차입금"}),
    "유동성장기": ({"CurrentPortionOfLongtermBorrowings", "CurrentPortionOfNoncurrentLoansReceived"},
               {"유동성장기부채", "유동성장기차입금"}),
    "장기": ({"LongtermBorrowings", "NoncurrentPortionOfNoncurrentLoansReceived"},
           {"장기차입금", "비유동차입금"}),
    "유동사채": ({"CurrentBondsIssuedAndCurrentPortionOfNoncurrentBondsIssued", "CurrentPortionOfNoncurrentBondsIssued"},
             {"유동사채", "유동성사채", "단기사채"}),
    "비유동사채": ({"NoncurrentPortionOfNoncurrentBondsIssued"}, {"사채", "비유동사채", "비유동성사채"}),
    "기타이자부": (set(), {"기타이자부금융부채", "기타이자부부채"}),
    "유동기타이자부": (set(), {"유동기타이자부금융부채"}),
    "비유동기타이자부": (set(), {"비유동기타이자부금융부채"}),
}

CF_INTEREST = {
    "영업": ("InterestPaidClassifiedAsOperatingActivities", {"이자지급(영업)", "영업활동이자지급"}),
    "재무": ("InterestPaidClassifiedAsFinancingActivities", {"이자지급(재무)", "재무활동이자지급"}),
    "투자": ("InterestPaidClassifiedAsInvestingActivities", {"이자지급(투자)", "투자활동이자지급"}),
}


def match(row, ids, names):
    identifier = row["account_id"]
    return identifier.removeprefix("ifrs-full_") in ids or compact(row["account_nm"]) in names


def resolve(items):
    valid = [item for item in items if item[0] is not None]
    return valid[0] if valid and len({value for value, _ in valid}) == 1 else None


def total(items):
    return sum(value for value, _ in items), " + ".join(dict.fromkeys(source for _, source in items))


def normalize_ratio_accounts(rows, notes, column, period, *, notes_failed=False, construction=False):
    """Return verified amounts, their source locations, and individual missing-input reasons."""
    rows = [row for row in rows if row.get("fs_div", "CFS") == "CFS" and row.get("currency") == "KRW"
            and row.get("account_detail", "-") in ("-", "", None)]
    relevant = [item for item in notes if item["topic"] == "산식 원천" and item["period"] == period]
    sources, values, limits = {}, {}, {}

    def put(key, fact, *, ambiguous=False, limit=None):
        if fact is not None:
            values[key], sources[key] = fact
        else:
            limits[key] = limit or ("원천 데이터 수집 실패 · 사업보고서 주석" if notes_failed else
                                    "계정과목 분리 불가" if ambiguous else "공시자료 부족")

    def line(row):
        return amount(str(row.get(column, "")).strip(), 1), (
            f"{row['sj_div']} · {row['account_nm']} · {row['account_id']} · {period} ({column}, 원)")

    def note(key):
        return resolve([(item["value"], item["location"]) for item in relevant if item["name"] == key])

    bs = [row for row in rows if row["sj_div"] == "BS"]
    cf = [row for row in rows if row["sj_div"] == "CF"]
    for key, groups in TRADE_IDS.items():
        trade = {}
        ambiguous = any(key in compact(row["account_nm"]) and re.search("기타|계약", row["account_nm"])
                        for row in bs)
        for scope, ids in groups.items():
            names = TRADE_NAMES[key][scope]
            matches = [line(row) for row in bs if match(row, ids, names)]
            if scope == "전체" and any(match(row, groups["유동"], TRADE_NAMES[key]["유동"]) for row in bs):
                matches = [line(row) for row in bs if match(row, ids, set())]
            trade[scope] = resolve(matches) or note(f"{scope} {key}")
        fact = trade["전체"]
        if trade["유동"]:
            pieces = total([trade["유동"], trade["비유동"]]) if trade["비유동"] else None
            if fact and pieces and fact[0] != pieces[0]:
                fact, ambiguous = None, True
            else:
                fact = fact or pieces or trade["유동"]
        elif fact and trade["비유동"] and fact[1].startswith("BS") and "TradeReceivables" not in fact[1] and "TradePayables" not in fact[1]:
            fact = total([fact, trade["비유동"]])
        put(key, fact, ambiguous=ambiguous)

    debt_rows = {group: [row for row in bs if match(row, ids, names)]
                 for group, (ids, names) in DEBT_GROUPS.items()}
    components = {group: resolve([line(row) for row in matches]) for group, matches in debt_rows.items() if matches}
    debt = note(DEBT)
    explicit_other = [fact for group, fact in components.items() if "기타이자부" in group]
    if debt and explicit_other:
        # The combined borrowings/bonds row gives no reconciliation for additional instruments.
        debt = None
    if not debt and components and all(fact is not None and fact[0] >= 0 for fact in components.values()):
        lease_separate = any(row["account_id"] in ("ifrs-full_CurrentLeaseLiabilities", "ifrs-full_NoncurrentLeaseLiabilities",
                                                "ifrs-full_LeaseLiabilities") for row in bs)
        if lease_separate:
            chosen = components.copy()
            if "전체" in chosen:
                if compact(debt_rows["전체"][0]["account_nm"]) in DEBT_GROUPS["전체"][1]:
                    debt = chosen["전체"]
            else:
                combined = any("CurrentBorrowingsAndCurrentPortion" in row["account_id"]
                               or "단기차입금및유동성장기차입금" == compact(row["account_nm"])
                               for row in debt_rows["단기"])
                overlapping_other = "기타이자부" in chosen and any(
                    key in chosen for key in ("유동기타이자부", "비유동기타이자부"))
                if not ((combined and "유동성장기" in chosen) or overlapping_other):
                    debt = total(list(chosen.values()))
        elif {"단기", "유동성장기", "장기", "비유동사채"} <= components.keys() and "전체" not in components:
            current_long = note("유동성장기차입금 장부금액")
            long = note("장기차입금 장부금액")
            current_lease = note("유동성장기차입금 포함 리스")
            long_lease = note("장기차입금 포함 리스")
            bond_current = note("유동성사채 장부금액")
            if all(part is not None for part in (current_long, long, current_lease, long_lease, bond_current)):
                if (current_long[0] + bond_current[0] == components["유동성장기"][0]
                        and long[0] == components["장기"][0]
                        and ("유동사채" not in components or components["유동사채"][0] == bond_current[0])):
                    components.pop("유동사채", None)
                    combined, location = total(list(components.values()))
                    debt = combined - current_lease[0] - long_lease[0], (
                        f"{location} − {current_lease[1]} − {long_lease[1]} · 유동성사채 대조 {bond_current[1]}")
    put(DEBT, debt, ambiguous=bool(components or relevant))
    interest_lines = [line(row) for row in rows if row["sj_div"] in ("IS", "CIS") and
                      match(row, {"InterestExpense"}, {"이자비용", "이자비용(금융원가)", "이자비용(금융비용)"})]
    interest = resolve(interest_lines) or note(INTEREST)
    put(INTEREST, (abs(interest[0]), interest[1]) if interest else None)
    matching_cost = note(BORROWING_COST) if debt is not None else None
    put(BORROWING_COST, matching_cost, ambiguous=bool(interest))

    classified = {kind: [line(row) for row in cf if match(row, {identifier}, names)]
                  for kind, (identifier, names) in CF_INTEREST.items()}
    groups = {kind: resolve(facts) or note(f"{kind} 이자지급액") for kind, facts in classified.items()}
    gross = resolve([line(row) for row in cf if row["account_id"] == "ifrs-full_InterestPaid"]) or note(PAID)
    unclassified = [row for row in cf if compact(row["account_nm"]) in ("이자지급", "이자의지급")
                    and not any(match(row, {identifier}, names) for identifier, names in CF_INTEREST.values())]
    ambiguous_payment = bool(unclassified or any(classified[kind] and not fact for kind, fact in groups.items()))
    paid_groups = [(abs(fact[0]), fact[1]) for fact in groups.values() if fact is not None]
    if gross:
        paid = abs(gross[0]), gross[1]
    else:
        paid = total(paid_groups) if paid_groups and not ambiguous_payment else None
    operating = groups["영업"]
    if operating is not None:
        operating = abs(operating[0]), operating[1]
    elif gross and paid_groups and not ambiguous_payment and sum(v for v, _ in paid_groups) == abs(gross[0]):
        operating = 0, f"{gross[1]} · 전액 비영업활동 이자지급에 대사"
    put(PAID, paid, ambiguous=ambiguous_payment)
    put(OPERATING_PAID, operating, ambiguous=bool(paid or ambiguous_payment))
    purchases = note(PURCHASES)
    put(PURCHASES, purchases, limit=("업종 특성상 적용 제한 · 공사원가에서 매입채무 대응 매입액 미분리"
                                     if construction and not purchases else None))
    for key, ids, names in (
        ("계약자산", {"CurrentContractAssets", "ContractAssets"}, {"계약자산", "미청구공사"}),
        ("미수금", {"OtherCurrentReceivables"}, {"미수금"}),
    ):
        source = resolve([line(row) for row in bs if match(row, ids, names)
                          and (key != "미수금" or compact(row["account_nm"]) == "미수금")])
        if source:
            put(key, source)
    return values, sources, limits
