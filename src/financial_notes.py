"""Read note tables with explicit annual periods and KRW units."""
import re


def amount(cell, scale):
    if re.fullmatch(r"(?:-?[0-9][0-9,]*|\([0-9][0-9,]*\))", cell):
        return int(cell.replace(",", "").replace("(", "-").replace(")", "")) * scale
    return None


def financial_notes(doc):
    result = {"연결": [], "별도": []}
    for title in doc.find_all("title"):
        heading = title.get_text(" ", strip=True)
        compact = "".join(heading.split())
        if "재무제표주석" not in compact:
            continue
        scope = "연결" if "연결" in compact else "별도"
        tables = title.parent.find_all("table")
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
            is_segment = "영업부문" in subject
            is_cash = any(term in subject for term in ("영업활동현금흐름", "영업으로부터 창출", "영업활동으로 창출"))
            if not (is_segment or is_cash):
                continue
            scale = {"원": 1, "천원": 1000, "백만원": 1000000}[unit]
            location = f"{heading} · 표 {index+1} · {subject} ({period}, {unit})"
            rows = [[cell.get_text(" ", strip=True) for cell in row.find_all(["td", "te", "th"], recursive=False)]
                    for row in table.find_all("tr")]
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
