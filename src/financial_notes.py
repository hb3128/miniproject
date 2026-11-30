"""Read note tables with explicit annual periods and KRW units."""
import re


def compact(value):
    return "".join(value.split())


def amount(cell, scale):
    if re.fullmatch(r"(?:-?[0-9][0-9,]*|\([0-9][0-9,]*\))", cell):
        return int(cell.replace(",", "").replace("(", "-").replace(")", "")) * scale
    return None


def ratio_note_items(subject, table, rows, scale):
    """Yield only explicitly identified annual note accounts, with original row names."""
    head = compact(subject)
    for row in rows:
        if len(row) not in (2, 3):
            continue
        label, cell = row[-2:]
        name, value = compact(label), amount(cell, scale)
        if value is None:
            continue
        if ("금융수익및금융비용" in head or "금융비용의구성" in head or "금융비용의내역" in head):
            if name in {"이자비용", "이자비용(금융원가)", "이자비용(금융비용)"}:
                yield "이자비용", label, abs(value)
        if name in {"차입금및사채에대한이자비용(리스제외)", "리스부채를제외한차입금및사채의이자비용",
                    "차입금및사채이자비용(리스부채제외)"}:
            yield "산정 대상 차입금에 해당하는 이자비용", label, abs(value)
        if "장부금액" in head and name in {"차입금및사채", "사채및차입금"} and len(row) == 2 and value >= 0:
            yield "이자부차입금", label, value
        for key in ("매출채권", "매입채무"):
            if key not in head or any(word in head for word in ("연령", "손상", "특수관계", "외화", "공정가치")):
                continue
            scopes = {key: "전체", "단기"+key: "유동", "유동"+key: "유동", "장기"+key: "비유동", "비유동"+key: "비유동"}
            if name in scopes and value >= 0 and rows[0][-1:] in (["공시금액"], ["장부금액"]):
                yield f"{scopes[name]} {key}", label, value
        aligned_purchases = name in {"매입채무에대응하는매입액", "매입채무와동일범위의매입액"}
        credit_purchases = ("매입채무" in head and "매입액" in head and name in ("신용매입액", "외상매입액")
                            and any(len(item) == 2 and compact(item[0]) == "매입채무" for item in rows))
        if (aligned_purchases or credit_purchases) and value >= 0:
            yield "매입액", label, value
        if "이자지급" in head and name in {"실제이자지급액", "이자지급액합계"}:
            yield "실제 이자지급액", label, abs(value)
        for kind in ("영업", "재무", "투자"):
            if "이자지급" in head and name in {kind+"활동이자지급액", "이자지급("+kind+")"}:
                yield f"{kind} 이자지급액", label, abs(value)

    bond_labels = {"사채", "차감:유동성사채", "비유동성사채"}
    bond_rows = {("사채" if compact(row[0]) == "계" else compact(row[0])): amount(row[-1], scale)
                 for row in rows if len(row) > 1 and (compact(row[0]) in bond_labels or
                                                     (compact(row[0]) == "계" and "사채" in head))}
    if set(bond_rows) == {"사채", "차감:유동성사채", "비유동성사채"} and None not in bond_rows.values():
        current = abs(bond_rows["차감:유동성사채"])
        if bond_rows["사채"] == current + bond_rows["비유동성사채"]:
            yield "유동성사채 장부금액", "사채 합계 − 비유동성사채", current
    if "금융상품의장부금액" in head:
        for row in rows:
            if len(row) > 1 and compact(row[-2]) == "유동성사채":
                if (value := amount(row[-1], scale)) is not None and value >= 0:
                    yield "유동성사채 장부금액", row[-2], value
    if "차입금" in head and len(rows) > 2:
        key = head.removesuffix("에대한세부정보")
        headers = list(table.find_all("tr"))
        if key in ("유동성장기차입금", "장기차입금") and rows[0] and compact(rows[0][-1]) == "차입금명칭합계":
            if [compact(cell) for cell in rows[1]] == ["", "은행차입금", "리스부채"]:
                for row in rows[2:]:
                    if len(row) > 2 and compact(row[0]) == key:
                        lease, balance = (amount(cell, scale) for cell in row[-2:])
                        if lease is not None and balance is not None and 0 <= lease <= balance:
                            yield f"{key} 포함 리스", "리스부채", lease
                            yield f"{key} 장부금액", row[0], balance
        elif len(headers) > 2 and "유동성차입금합계" in map(compact, rows[2]):
            cells = headers[2].find_all(["td", "te", "th"], recursive=False)
            spans = [cell.get("colspan", "1") for cell in cells]
            if any(not span.isdecimal() for span in spans):
                return
            widths = list(map(int, spans))
            for key, group, row_label in (
                ("유동성장기차입금", "유동성차입금합계", "단기차입금및유동성장기차입금"),
                ("장기차입금", "장기차입금합계", "장기차입금"),
            ):
                pos = next((i for i, label in enumerate(rows[2]) if compact(label) == group), None)
                if not pos or not compact(rows[2][pos-1]).startswith("리스부채"):
                    continue
                for row in rows[3:]:
                    if len(row) != sum(widths) or compact(row[0]) != row_label:
                        continue
                    start = sum(widths[:pos-1])
                    lease, balance = ([amount(cell, scale) for cell in group if cell]
                                      for group in (row[start:start+widths[pos-1]], row[start+widths[pos-1]:start+widths[pos-1]+widths[pos]]))
                    if len(lease) == len(balance) == 1 and None not in (lease[0], balance[0]) and 0 <= lease[0] <= balance[0]:
                        yield f"{key} 포함 리스", rows[2][pos-1], lease[0]
                        yield f"{key} 장부금액", rows[2][pos], balance[0]


def comparative_trade_items(subject, rows, scale):
    """Extract separate trade balances only from unambiguous two-period summary columns."""
    context = compact(subject)
    if not rows or not any(key in context for key in ("매출채권", "매입채무")):
        return
    if any(term in context for term in ("연령", "특수관계", "외화", "손상", "공정가치")):
        return
    headers = [compact(cell) for cell in rows[0]]
    if len(headers) != 3 or headers[1:] != ["당기말", "전기말"]:
        return
    for row in rows[1:]:
        if len(row) != len(headers):
            continue
        label = compact(row[0])
        for key in ("매출채권", "매입채무"):
            aliases = {key: "전체", f"유동{key}": "유동", f"단기{key}": "유동",
                       f"비유동{key}": "비유동", f"장기{key}": "비유동"}
            if label not in aliases:
                continue
            for period, cell in zip(("당기", "전기"), row[1:]):
                if (value := amount(cell, scale)) is not None and value >= 0:
                    yield period, f"{aliases[label]} {key}", row[0], value


def financial_notes(doc):
    result = {"연결": [], "별도": []}
    for title in doc.find_all("title"):
        heading = title.get_text(" ", strip=True)
        heading_key = compact(heading)
        if "재무제표주석" not in heading_key:
            continue
        scope = "연결" if "연결" in heading_key else "별도"
        tables = title.parent.find_all("table")
        for index, table in enumerate(tables[1:], 1):
            caption = tables[index-1].get_text(" ", strip=True)
            match = re.fullmatch(r"(.*?)\s*(당기|전기)\s*\(단위\s*[:：]\s*(백만원|천원|원)\s*\)", caption)
            unit_only = re.fullmatch(r"(.*?)\s*\(단위\s*[:：]\s*(백만원|천원|원)\s*\)", caption)
            if not match and unit_only and len(caption) <= 180:
                subject, unit = unit_only.groups()
                if not subject:
                    previous = tables[index-2].get_text(" ", strip=True) if index >= 2 else ""
                    subject = previous if len(previous) <= 120 else ""
                if any(key in compact(subject) for key in ("매출채권", "매입채무")):
                    note_rows = [[cell.get_text(" ", strip=True)
                                  for cell in row.find_all(["td", "te", "th"], recursive=False)]
                                 for row in table.find_all("tr")]
                    scale = {"원": 1, "천원": 1000, "백만원": 1000000}[unit]
                    for period, key, label, value in comparative_trade_items(subject, note_rows, scale):
                        result[scope].append(dict(topic="산식 원천", name=key, period=period, value=value,
                                                  location=f"{heading} · 표 {index+1} · {subject} · {label} ({period}말, {unit})"))
            if not match or len(caption) > 180:
                continue
            subject, period, unit = match.groups()
            if not subject and period == "전기" and index >= 4 and not tables[index-2].get_text(strip=True):
                earlier = tables[index-4].get_text(" ", strip=True)
                if len(earlier) <= 180 and re.search(r"당기\s*\(단위", earlier):
                    subject = earlier.split("당기", 1)[0].strip()
            ratio_subject = subject
            if not ratio_subject:
                previous_elements = (element for element in table.previous_siblings if getattr(element, "name", None))
                for _, previous in zip(range(8), previous_elements):
                    candidate = previous.get_text(" ", strip=True)
                    if len(candidate) <= 85 and re.match(r"^\d+[.)]\s*", candidate):
                        ratio_subject = candidate
                        break
            is_segment = "영업부문" in subject
            is_cash = any(term in subject for term in ("영업활동현금흐름", "영업으로부터 창출", "영업활동으로 창출"))
            is_pf = "부동산PF관련우발부채종합요약표" in compact(subject)
            bond_table = table.find(string=re.compile(r"차감\s*:\s*유동성\s*사채")) is not None
            ratio_table = bond_table or any(word in compact(ratio_subject) for word in
                              ("차입금", "사채", "금융비용", "금융상품의장부금액", "금융부채의장부금액",
                               "매출채권", "매입채무", "매입액", "이자지급"))
            if not (is_segment or is_cash or ratio_table or is_pf):
                continue
            scale = {"원": 1, "천원": 1000, "백만원": 1000000}[unit]
            location = f"{heading} · 표 {index+1} · {subject} ({period}, {unit})"
            rows = [[cell.get_text(" ", strip=True) for cell in row.find_all(["td", "te", "th"], recursive=False)]
                    for row in table.find_all("tr")]
            if is_pf and rows and rows[0] and compact(rows[0][-1]) == "부동산PF약정의구분합계":
                for row in rows[1:]:
                    if len(row) == 4 and row[0] == "보증금액":
                        parts = [amount(cell, scale) for cell in row[1:]]
                        if None not in parts and sum(parts[:2]) == parts[2]:
                            result[scope].append(dict(topic="우발부채", name="부동산 PF 보증금액",
                                                      period=period, value=parts[2], location=location))
            if ratio_table and rows:
                for key, label, value in ratio_note_items(ratio_subject, table, rows, scale):
                    result[scope].append(dict(topic="산식 원천", name=key, period=period, value=value,
                                              location=f"{heading} · 표 {index+1} · {ratio_subject} · {label} ({period}, {unit})"))
            if is_segment and any("보고부문" in row for row in rows):
                header = []
                for row in rows:
                    if len(row) < 2:
                        continue
                    if not row[0]:
                        header = row[1:]
                    elif (row[0] in ("순매출액", "수익(매출액)", "영업이익(손실)", "영업손익")
                          and len(header) == len(set(header))
                          and len(row)-1 in (len(header), len(header)+1)):
                        for name, cell in zip(header, row[1:]):
                            value = amount(cell, scale)
                            if name and "합계" not in name and value is not None:
                                result[scope].append(dict(topic="부문", metric=row[0], name=name,
                                                          period=period, value=value, location=location))
            elif is_cash:
                for row in rows:
                    if len(row) < 2:
                        continue
                    label = row[-2]
                    value = amount(row[-1], scale)
                    if value is not None and (label in ("감가상각비", "감가상각비에 대한 조정", "무형자산상각비")
                                              or label.endswith(("감소(증가)", "증가(감소)"))
                                              or " - 영업활동" in label):
                        result[scope].append(dict(topic="영업현금", name=label, period=period,
                                                  value=value, location=location))
    return result
