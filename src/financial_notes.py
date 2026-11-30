"""Read note tables with explicit annual periods and KRW units."""
import re


def amount(cell, scale):
    if re.fullmatch(r"(?:-?[0-9][0-9,]*|\([0-9][0-9,]*\))", cell):
        return int(cell.replace(",", "").replace("(", "-").replace(")", "")) * scale
    return None


def note_sections(doc):
    for title in doc.find_all("title"):
        heading = title.get_text(" ", strip=True)
        compact = "".join(heading.split())
        if "재무제표주석" in compact:
            yield "연결" if "연결" in compact else "별도", heading, title.parent


SEGMENT_METRICS = {
    "매출액": "부문 매출", "순매출액": "순매출액", "수익(매출액)": "부문 매출",
    "영업이익": "영업손익", "영업이익(손실)": "영업손익", "영업손익": "영업손익",
    "영업손실": "영업손익",
}


def segment_rows(rows, scale, period, location):
    columns = {}
    has_segment_header = False
    for row in rows:
        if not row:
            continue
        label = "".join(row[0].split())
        if any("보고부문" == cell.strip() for cell in row):
            has_segment_header = True
        elif not label and not columns and (has_segment_header or len(rows) < 16):
            if row[1:] and not any(cell in ("기업 전체 총계", "영업부문", "부문", "지역") for cell in row):
                for index, name in enumerate(row[1:], 1):
                    if name and not any(term in name for term in ("합계", "조정", "제거", "총계")):
                        columns.setdefault(name, index)
        elif label in SEGMENT_METRICS and columns:
            for name, index in columns.items():
                value = amount(row[index], scale) if index < len(row) else None
                if value is not None:
                    if label == "영업손실":
                        value = -abs(value)
                    yield dict(topic="부문", metric=SEGMENT_METRICS[label], name=name, period=period,
                               value=value, location=location)


def financial_notes(doc):
    result = {"연결": [], "별도": []}
    for scope, heading, section in note_sections(doc):
        tables = section.find_all("table")
        for index, table in enumerate(tables[1:], 1):
            caption = tables[index-1].get_text(" ", strip=True)
            match = re.fullmatch(r"(.*?)\s*(당기|전기)\s*\(단위\s*[:：]\s*(백만원|천원|원)\s*\)", caption)
            if not match or len(caption) > 180:
                continue
            subject, period, unit = match.groups()
            if not subject and period == "전기" and index >= 4 and not tables[index-2].get_text(strip=True):
                earlier = tables[index-4].get_text(" ", strip=True)
                if len(earlier) <= 180 and re.search(r"당기\s*\(단위", earlier):
                    subject = earlier.split("당기", 1)[0].strip()
            group = table.find_parent("table-group")
            group_title = group.find("title", recursive=False) if group else None
            group_name = "".join(group_title.stripped_strings).replace(" ", "") if group_title else ""
            is_segment = "영업부문" in subject or (
                not subject and ("부문별보고" in group_name or "영업부문" in group_name)
            )
            is_cash = any(term in subject for term in ("영업활동현금흐름", "영업으로부터 창출", "영업활동으로 창출"))
            is_construction = "건설계약" in subject or "건설계약" in group_name
            is_pf = "부동산PF관련우발부채종합요약표" in "".join(subject.split())
            if not (is_segment or is_cash or is_construction or is_pf):
                continue
            scale = {"원": 1, "천원": 1000, "백만원": 1000000}[unit]
            location = f"{heading} · 표 {index+1} · {subject} ({period}, {unit})"
            rows = [[cell.get_text(" ", strip=True) for cell in row.find_all(["td", "te", "th"], recursive=False)]
                    for row in table.find_all("tr")]
            if is_pf and rows and rows[0] and "".join(rows[0][-1].split()) == "부동산PF약정의구분합계":
                for row in rows[1:]:
                    if len(row) == 4 and row[0] == "보증금액":
                        parts = [amount(cell, scale) for cell in row[1:]]
                        if None not in parts and sum(parts[:2]) == parts[2]:
                            result[scope].append(dict(topic="우발부채", name="부동산 PF 보증금액",
                                                      period=period, value=parts[2], location=location))
            if is_segment and not any("지역" == cell for row in rows[:5] for cell in row):
                result[scope].extend(segment_rows(rows, scale, period, location))
            elif is_construction:
                for row in rows:
                    if len(row) >= 2 and "".join(row[0].split()) == "건설계약수주잔고":
                        amounts = [v for cell in row[1:] if (v := amount(cell, scale)) is not None]
                        if len(amounts) == 1:
                            result[scope].append(dict(topic="건설계약", name="건설계약 수주잔고",
                                                      period=period, value=amounts[0], location=location))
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
