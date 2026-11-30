"""Source-backed inputs for the consolidated borrowing and working-capital ratios."""
import re
from collections import defaultdict

from .financial_notes import amount, note_sections


def compact(text):
    return "".join(text.split())


TRADE = "매출채권"
PAYABLE = "매입채무"
LOANS = "이자부차입금"
INTEREST = "이자비용"
LOAN_INTEREST = "산정 대상 차입금에 해당하는 이자비용"
OPERATING_INTEREST = "영업활동에서 차감한 이자지급액"
PAID_INTEREST = "실제 이자지급액"
PURCHASES = "매입액"
SOURCE_KEYS = (LOANS, INTEREST, LOAN_INTEREST, TRADE, PAYABLE, PURCHASES,
               OPERATING_INTEREST, PAID_INTEREST)
PERIOD_COLUMNS = {"당기": "thstrm_amount", "전기": "frmtrm_amount"}
SCALE = {"원": 1, "천원": 1000, "백만원": 1000000}
CAPTION = re.compile(r"(.*?)\s*\(\s*단위\s*[:：]\s*(백만원|천원|원)\s*\)\s*$")

BS_IDS = {
    "ifrs-full_TradeReceivables": "trade_total",
    "ifrs-full_CurrentTradeReceivables": "trade_current",
    "dart_ShortTermTradeReceivable": "trade_current",
    "ifrs-full_NoncurrentTradeReceivables": "trade_long",
    "ifrs-full_TradePayables": "payable_total",
    "ifrs-full_TradeAndOtherCurrentPayablesToTradeSuppliers": "payable_current",
    "dart_ShortTermTradePayables": "payable_current",
    "ifrs-full_ShorttermBorrowings": "short",
    "ifrs-full_CurrentPortionOfLongtermBorrowings": "current_debt",
    "ifrs-full_CurrentPortionOfNoncurrentLoansReceived": "current_loan",
    "ifrs-full_CurrentPortionOfNoncurrentBondsIssued": "current_bond",
    "ifrs-full_NoncurrentPortionOfNoncurrentLoansReceived": "long",
    "ifrs-full_NoncurrentPortionOfNoncurrentBondsIssued": "bond",
    "dart_LongTermBorrowingsGross": "long",
    "dart_BondsIssued": "bond",
    "ifrs-full_CurrentLeaseLiabilities": "separate_current_lease",
    "ifrs-full_NoncurrentLeaseLiabilities": "separate_long_lease",
    "ifrs-full_LeaseLiabilities": "separate_lease",
    "ifrs-full_ContractAssets": "contract_total",
    "ifrs-full_CurrentContractAssets": "contract_current",
    "dart_ShortTermDueFromCustomersForContractWorkNet": "contract_current",
    "ifrs-full_NoncurrentContractAssets": "contract_long",
}
BS_LABELS = {
    "매출채권": "trade_current", "유동매출채권": "trade_current", "매출채권합계": "trade_total",
    "비유동매출채권": "trade_long", "장기매출채권": "trade_long",
    "매입채무": "payable_current", "유동매입채무": "payable_current", "매입채무합계": "payable_total",
    "장기매입채무": "payable_long", "비유동매입채무": "payable_long",
    "단기차입금": "short", "유동성장기부채": "current_debt",
    "유동성장기차입금": "current_loan", "유동성사채": "current_bond",
    "장기차입금": "long", "비유동장기차입금": "long", "사채": "bond", "비유동성사채": "bond",
    "단기차입금및유동성장기차입금": "all_current",
    "기타이자부금융부채": "other_debt", "기타이자부채": "other_debt",
    "리스부채제외차입금합계": "loans_total", "차입금합계(리스부채제외)": "loans_total",
    "계약자산": "contract_total", "유동계약자산": "contract_current",
    "비유동계약자산": "contract_long",
}
DEBT_COMPONENTS = ("short", "all_current", "current_debt", "current_loan", "current_bond", "long", "bond", "other_debt")
CF_IDS = {
    "ifrs-full_InterestPaidClassifiedAsOperatingActivities": "cash_operating",
    "ifrs-full_InterestPaidClassifiedAsFinancingActivities": "cash_financing",
    "ifrs-full_InterestPaidClassifiedAsInvestingActivities": "cash_investing",
    "ifrs-full_InterestPaid": "cash_total",
}
CF_LABELS = {
    "이자지급(영업)": "cash_operating", "이자지급(재무)": "cash_financing",
    "이자지급(영업활동)": "cash_operating", "이자의지급(영업활동)": "cash_operating",
    "이자지급(재무활동)": "cash_financing", "이자의지급(재무활동)": "cash_financing",
    "이자지급(투자)": "cash_investing", "영업활동이자지급액": "cash_operating",
    "재무활동이자지급액": "cash_financing", "투자활동이자지급액": "cash_investing",
    "이자지급액합계": "cash_total", "총이자지급액": "cash_total",
    "이자의지급": "cash_unknown", "이자지급": "cash_unknown", "이자지급액": "cash_unknown",
}
INTEREST_LABELS = {"이자비용", "이자비용(금융원가)", "이자비용(금융비용)"}
LOAN_INTEREST_LABELS = {"차입금및사채이자비용(리스제외)", "차입금및사채의이자비용(리스제외)",
                       "차입금및사채이자비용(리스부채제외)"}


def numbered_tables(section):
    """Read caption and note number without borrowing a unit from another table."""
    for index, table in enumerate(section.find_all("table"), 1):
        group = table.find_parent("table-group")
        first = group.find("title", recursive=False) if group else None
        heading = first.get_text(" ", strip=True) if first else ""
        if not re.match(r"^\d+\.\s", heading) or len(heading) > 160:
            heading = ""
        for sibling in table.previous_siblings:
            if not getattr(sibling, "name", None):
                continue
            caption = sibling.get_text(" ", strip=True)
            if caption:
                break
        else:
            continue
        match = CAPTION.fullmatch(caption) if len(caption) <= 180 else None
        if match:
            yield index, heading, *match.groups(), table


def table_cells(table):
    return [[(compact(cell.get_text(" ", strip=True)), cell)
             for cell in row.find_all(["td", "te", "th", "tu"], recursive=False)]
            for row in table.find_all("tr") if row.find_parent("table") is table]


def total_cell(labels, values, names, context=()):
    """Find an explicit total, allowing a broad row label with no named subcomponent."""
    if not labels or labels[-1] not in names or any(amount(label, 1) is not None for label in labels):
        return None
    if len(labels) == 1 or all(label in context for label in labels[:-1]):
        return values[-1]
    return None


def lease_columns(cells, scale):
    """Locate the lease subcolumns by colspan and match the carrying-amount rows."""
    lease_spans = set()
    matched = {}
    for cells_in_row in cells:
        column, lease_positions, numbers, first = 0, [], {}, ""
        for label, cell in cells_in_row:
            colspan = int(cell.get("colspan", "1"))
            if column == 0:
                first = label
            if label == "리스부채" or label.startswith("리스부채-"):
                lease_positions.extend(range(column, column + colspan))
            value = amount(label, scale)
            if value is not None:
                numbers[column] = value
            column += colspan
        if not numbers:
            lease_spans.update(lease_positions)
            continue
        if first in ("유동성장기차입금", "단기차입금및유동성장기차입금", "장기차입금"):
            values = [value for column, value in numbers.items() if column in lease_spans]
            if len(values) == 1:
                matched["lease_long" if first == "장기차입금" else "lease_current"] = values[0]
    return matched


def note_sources(doc):
    """Read approved consolidated note rows with explicitly identified periods and KRW units."""
    facts = {period: defaultdict(list) for period in PERIOD_COLUMNS}
    embedded_leases = False
    for scope, _, section in note_sections(doc):
        if scope != "연결":
            continue
        embedded_leases |= any(
            re.search(r"리스부채는.{0,90}(?:유동성장기부채|장기차입금).{0,55}분류", compact(text))
            for text in section.stripped_strings if "리스부채" in text and "장기차입금" in text
        )
        for index, heading, caption, unit, table in numbered_tables(section):
            kind = compact(heading)
            title = compact(caption)
            period = re.search(r"(당기|전기)(?:말)?$", title)
            if not kind:
                continue
            loan_table = bool(re.search(r"^\d+\.(?:차입금|사채|차입금및사채)\(연결\)$", kind))
            interest_table = re.search(r"^\d+\.(?:금융수익및금융비용|금융수익과금융비용|금융손익)\(연결\)$", kind)
            trade_table = bool(re.match(r"^\d+\.매출채권", kind))
            payable_table = bool(re.match(r"^\d+\.매입채무", kind))
            cash_table = bool(re.match(r"^\d+\.(?:현금흐름표|현금흐름)\(연결\)$", kind))
            if not any((loan_table, interest_table, trade_table, payable_table, cash_table)):
                continue
            cells = table_cells(table)
            if not cells:
                continue
            location = f"연결재무제표 주석 · {heading} · 표 {index}"
            scale = SCALE[unit]

            def add(key, value, column_period, label):
                facts[column_period][key].append((value, f"{location} · {column_period} · {label} ({unit})"))

            if period and loan_table:
                leases = lease_columns(cells, scale)
                embedded_leases |= bool(leases)
                for key, value in leases.items():
                    label = "유동성장기차입금 내 리스부채" if key == "lease_current" else "비유동 장기차입금 내 리스부채"
                    add(key, value, period[1], label)
            headers = [label for row in cells[:3] for label, _ in row]
            carrying = any(label in ("장부금액", "장부금액합계", "순장부금액") for label in headers)
            period_labels = [label.removesuffix("말") for label, _ in cells[0]]
            dual_period = period_labels[-2:] in (["당기","전기"], ["전기","당기"])
            if not period and not dual_period:
                continue
            for row in cells[1:]:
                texts = [label for label, _ in row]
                numbers = [amount(label, scale) for label in texts]
                numeric = [value for value in numbers if value is not None]
                if not numeric:
                    continue
                first_number = next(i for i, value in enumerate(numbers) if value is not None)
                labels = [label for label in texts[:first_number] if label]
                if not labels:
                    continue
                values = [(period[1], numbers[-1])] if period else list(zip(period_labels[-2:], numbers[-2:]))
                for column_period, value in values:
                    if value is None:
                        continue
                    label = labels[-1]
                    key = None
                    if interest_table and (dual_period or len(numeric) == 1):
                        if total_cell(labels, numeric, INTEREST_LABELS, {"금융원가", "금융비용", "금융비용합계"}) is not None:
                            key = INTEREST
                        elif total_cell(labels, numeric, LOAN_INTEREST_LABELS, {"금융원가", "금융비용", "금융비용합계"}) is not None:
                            key = LOAN_INTEREST
                    elif trade_table and carrying:
                        if label in ("매출채권", "매출채권합계") and len(labels) == 1:
                            key = "trade_total"
                        elif label in ("유동매출채권", "단기매출채권"):
                            key = "trade_current"
                        elif label in ("장기매출채권", "비유동매출채권"):
                            key = "trade_long"
                        elif label in ("미청구공사", "단기미청구공사", "계약자산"):
                            key = "contract_current"
                    elif payable_table:
                        if carrying and label in ("매입채무", "매입채무합계") and len(labels) == 1:
                            key = "payable_total"
                        elif label in ("매입채무에대응하는매입액", "매입채무와동일범위의매입액") or (
                            re.fullmatch(r"\d+\.매입채무\(연결\)", kind) and label in ("매입액", "매입액합계")
                        ):
                            key = PURCHASES
                    elif loan_table and (dual_period or len(numeric) == 1) and len(labels) == 1:
                        candidate = BS_LABELS.get(label)
                        if candidate == "loans_total" or (
                            candidate in DEBT_COMPONENTS and carrying
                        ):
                            key = candidate
                        elif label in LOAN_INTEREST_LABELS:
                            key = LOAN_INTEREST
                    elif cash_table:
                        key = CF_LABELS.get(label)
                    if key:
                        add(key, abs(value) if key in (INTEREST, LOAN_INTEREST) or key.startswith("cash_") else value,
                            column_period, label)
    return facts, embedded_leases


def statement_sources(rows):
    entries = {period: defaultdict(list) for period in PERIOD_COLUMNS}
    combined = set()
    for row in rows:
        if row.get("currency") != "KRW" or row.get("account_detail") not in ("-", "", None):
            continue
        sheet, identifier, label = (row.get(key, "") for key in ("sj_div", "account_id", "account_nm"))
        name = compact(label)
        key = None
        if sheet == "BS":
            if "매출채권" in name and re.search(r"기타.{0,4}채권|계약자산", name):
                combined.add(TRADE)
                continue
            if "매입채무" in name and re.search(r"기타.{0,4}채무", name):
                combined.add(PAYABLE)
                continue
            key = BS_IDS.get(identifier) or BS_LABELS.get(name)
            if not key and re.search(r"차입금|사채", name):
                combined.add(LOANS)
        elif sheet in ("IS", "CIS"):
            if identifier == "ifrs-full_InterestExpense" or name in INTEREST_LABELS:
                key = INTEREST
            elif name in LOAN_INTEREST_LABELS:
                key = LOAN_INTEREST
            elif name == "매입채무에대응하는매입액":
                key = PURCHASES
        elif sheet == "CF":
            key = CF_IDS.get(identifier) or CF_LABELS.get(name)
        if not key:
            continue
        for period, column in PERIOD_COLUMNS.items():
            value = amount(str(row.get(column, "")).strip(), 1)
            if value is not None and (key in (INTEREST, LOAN_INTEREST) or key.startswith("cash_")):
                value = abs(value)
            entries[period][key].append((value, f"{sheet} · {label} · {identifier} · {column} (원)"))
    return entries, combined


def one(source, key):
    values = source.get(key, ())
    if values and values[0][0] is not None and len({value for value, _ in values}) == 1:
        return values[0]
    return None


def summed(items):
    return sum(value for value, _ in items), " + ".join(location for _, location in items)


def balance(statement, notes, kind, is_combined):
    total = one(notes, kind + "_total") or one(statement, kind + "_total")
    current = one(statement, kind + "_current") or one(notes, kind + "_current")
    long = one(statement, kind + "_long") or one(notes, kind + "_long")
    if total:
        if current and total[0] < current[0]:
            return None
        if long and current and total[0] != current[0] + long[0]:
            return None
        return total
    if current and not is_combined:
        return summed([current, long]) if long else current
    if isolated := one(notes, kind + "_current"):
        return summed([isolated, long]) if long else isolated
    return None


def borrowings(statement, notes, embedded_leases, unmatched, notes_available):
    def get(key):
        return one(statement, key) or one(notes, key)

    total = get("loans_total")
    if total:
        return total[0], f"{total[1]} · 리스부채 제외"
    if unmatched or any(len({value for value, _ in statement.get(key, ())}) > 1 for key in DEBT_COMPONENTS):
        return None
    current_loan, current_bond = (get(key) for key in ("current_loan", "current_bond"))
    current_debt = get("current_debt")
    split_leases = get("separate_lease") or (get("separate_current_lease") and get("separate_long_lease"))
    if not notes_available and (current_debt or get("all_current") or get("long")) and not split_leases:
        return None
    if current_debt and current_loan and current_bond and current_debt[0] != current_loan[0] + current_bond[0]:
        return None
    current_parts = [current_debt] if current_debt else [item for item in (current_loan, current_bond) if item]
    short, all_current = (get(key) for key in ("short", "all_current"))
    covered = {"short", "current_debt", "current_loan", "current_bond"} if all_current else (
        {"current_loan", "current_bond"} if current_debt else set()
    )
    if any(key in statement and key not in covered and get(key) is None for key in DEBT_COMPONENTS):
        return None
    if all_current and short and current_parts and all_current[0] != short[0] + sum(item[0] for item in current_parts):
        return None
    current_parts = [all_current] if all_current else [item for item in (short, *current_parts) if item]
    long = get("long")
    noncurrent = [item for item in (long, get("bond")) if item]
    other = get("other_debt")
    components = [*current_parts, *noncurrent, *([other] if other else [])]
    if not components or any(value < 0 for value, _ in components):
        return None
    value, location = summed(components)
    if embedded_leases:
        current_lease, long_lease = (one(notes, key) for key in ("lease_current", "lease_long"))
        current_long_balance = current_debt or current_loan
        if not (current_lease and long_lease and current_parts and long
                and current_long_balance and 0 <= current_lease[0] <= current_long_balance[0]
                and 0 <= long_lease[0] <= long[0]):
            return None
        leases, lease_location = summed([current_lease, long_lease])
        value -= leases
        location += f" − ({lease_location})"
    return value, location + " · 리스부채 제외"


def interest_payments(statement, notes):
    def get(key):
        return one(statement, key) or one(notes, key)

    operating = get("cash_operating")
    keys = ("cash_operating", "cash_financing", "cash_investing")
    classified = [item for key in keys if (item := get(key))]
    total = get("cash_total")
    if total:
        if sum(value for value, _ in classified) > total[0]:
            return None, None
    elif (classified and "cash_unknown" not in statement and "cash_unknown" not in notes
          and all(key not in statement or get(key) for key in keys)):
        total = summed(classified)
    return operating, total


def ratio_sources(rows, notes_data, *, construction=False):
    """Keep unavailable values absent and return a reason for each requested input."""
    columns, combined = statement_sources(rows)
    note_columns, embedded_leases = notes_data if notes_data is not None else ({}, False)
    output = {}
    for period, statement in columns.items():
        notes = note_columns.get(period, {})
        values, locations, issues = {}, {}, {}
        operating, paid = interest_payments(statement, notes)
        mapped = {
            LOANS: borrowings(statement, notes, embedded_leases, LOANS in combined, notes_data is not None),
            INTEREST: one(statement, INTEREST) or one(notes, INTEREST),
            LOAN_INTEREST: one(statement, LOAN_INTEREST) or one(notes, LOAN_INTEREST),
            TRADE: balance(statement, notes, "trade", TRADE in combined),
            PAYABLE: balance(statement, notes, "payable", PAYABLE in combined),
            PURCHASES: one(statement, PURCHASES) or one(notes, PURCHASES),
            OPERATING_INTEREST: operating,
            PAID_INTEREST: paid,
        }
        if construction:
            mapped["계약자산"] = balance(statement, notes, "contract", False)
        for key, item in mapped.items():
            if item is not None and item[0] >= 0:
                values[key], locations[key] = item
                continue
            unclassified_interest = (
                key in (OPERATING_INTEREST, PAID_INTEREST) and (
                    statement.get("cash_unknown") or notes.get("cash_unknown")
                    or (key == OPERATING_INTEREST and paid is not None)
                )
            )
            if unclassified_interest:
                reason = "계정과목 분리 불가"
            elif notes_data is None:
                reason = "원천 데이터 수집 실패 · 연결 주석 확인 불가"
            elif key in combined or (key == LOANS and embedded_leases) or (
                key == LOAN_INTEREST and mapped[INTEREST] is not None
            ):
                reason = "계정과목 분리 불가"
            elif key == PURCHASES and construction:
                reason = "업종 특성상 적용 제한 · 공사원가에서 매입채무와 동일 범위의 매입액 미확인"
            else:
                reason = "공시자료 부족"
            issues[key] = reason
        output[period] = values, locations, issues
    return output
