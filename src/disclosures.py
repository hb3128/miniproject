"""Open DART annual reports and conservative statement mapping (KRW)."""
import io
import os
import re
import zipfile
from datetime import date
from functools import lru_cache
from xml.etree import ElementTree as ET

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv

from .analysis import CAPEX_ACCOUNTS, calculate
from .financial_notes import financial_notes
from .guidelines import industry_group


def fetch(endpoint, **params):
    load_dotenv()
    key = os.getenv("DART_API_KEY")
    if not key:
        raise ValueError(".env에 DART_API_KEY를 설정해 주세요.")
    try:
        response = requests.get("https://opendart.fss.or.kr/api/" + endpoint,
                                params=dict(crtfc_key=key, **params), timeout=(8, 45))
        response.raise_for_status()
    except requests.RequestException:
        raise ValueError("DART 연결에 실패했습니다. 잠시 후 다시 조회해 주세요.") from None
    if endpoint.endswith(".xml") and response.content.startswith(b"PK"):
        return zipfile.ZipFile(io.BytesIO(response.content))
    if endpoint.endswith(".xml"):
        raise ValueError("DART 원문을 열 수 없습니다. 인증키와 조회 한도를 확인해 주세요.")
    obj = response.json()
    if obj["status"] == "013":
        return {}
    if obj["status"] != "000":
        raise ValueError("DART 조회 오류 " + obj["status"] + " · " + obj["message"])
    return obj


@lru_cache(maxsize=1)
def companies(today):
    with fetch("corpCode.xml") as archive:
        root = ET.fromstring(archive.read("CORPCODE.xml"))
    return [(r.findtext("corp_name"), r.findtext("corp_code"), (r.findtext("stock_code") or "").strip())
            for r in root.findall("list")]


# Only consolidated totals. Avoid attributing parent-only income or segment rows to the group.
ACCOUNTS = {
    "BS": {"자산총계":"ifrs-full_Assets", "부채총계":"ifrs-full_Liabilities",
           "매출채권":"ifrs-full_TradeReceivables","매입채무":"ifrs-full_TradePayables",
           "자본총계":"ifrs-full_Equity", "유동자산":"ifrs-full_CurrentAssets",
           "유동부채":"ifrs-full_CurrentLiabilities","재고자산":"ifrs-full_Inventories",
           "현금및현금성자산":"ifrs-full_CashAndCashEquivalents",
           "비유동자산":"ifrs-full_NoncurrentAssets","비유동부채":"ifrs-full_NoncurrentLiabilities"},
    "IS": {"매출액":"ifrs-full_Revenue","영업이익":"dart_OperatingIncomeLoss",
           "당기순이익":"ifrs-full_ProfitLoss","매출총이익":"ifrs-full_GrossProfit",
           "판매비와관리비":"dart_TotalSellingGeneralAdministrativeExpenses",
           "이자비용":"ifrs-full_InterestExpense","매출원가":"ifrs-full_CostOfSales"},
    "CF": {"투자활동현금흐름":"ifrs-full_CashFlowsFromUsedInInvestingActivities",
           "재무활동현금흐름":"ifrs-full_CashFlowsFromUsedInFinancingActivities",
           "영업활동현금흐름":"ifrs-full_CashFlowsFromUsedInOperatingActivities",
           "유형자산 취득 현금지출":"ifrs-full_PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
           "무형자산 취득 현금지출":"ifrs-full_PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities",
           "기초현금":"dart_CashAndCashEquivalentsAtBeginningOfPeriodCf",
           "기말현금":"dart_CashAndCashEquivalentsAtEndOfPeriodCf",
           "현금 환율변동효과":"ifrs-full_EffectOfExchangeRateChangesOnCashAndCashEquivalents"}
}


def accounts(rows):
    current, prior, evidence = {}, {}, {}
    for sheet, fields in ACCOUNTS.items():
        for name, identifier in fields.items():
            for division in ([sheet, "CIS"] if sheet == "IS" else [sheet]):
                hits = [r for r in rows if r["sj_div"] == division and r["account_id"] == identifier
                        and r.get("currency") == "KRW" and r.get("account_detail", "-") in ("-", "", None)]
                if not hits and name in CAPEX_ACCOUNTS:
                    label = name[:4] + "의취득"
                    hits = [r for r in rows if r["sj_div"] == "CF" and r.get("currency") == "KRW"
                            and r.get("account_detail", "-") in ("-", "", None)
                            and "".join(r["account_nm"].split()) in (label, label.replace("의", ""))]
                if len(hits) != 1:
                    continue
                row = hits[0]
                for column, out in [("thstrm_amount", current), ("frmtrm_amount", prior)]:
                    raw = str(row.get(column, "")).replace(",", "").strip()
                    if re.fullmatch(r"-?\d+", raw):
                        out[name] = abs(int(raw)) if name == "매출원가" or name in CAPEX_ACCOUNTS else int(raw)
                evidence[name] = f"{division} · {row['account_nm']} · {row['account_id']}"
                break
    if all(k in current for k in ("자산총계","부채총계","자본총계")) and current["자산총계"] != current["부채총계"] + current["자본총계"]:
        raise ValueError("재무상태표 합계가 일치하지 않아 원문 확인이 필요합니다.")
    return current, prior, evidence


@lru_cache(maxsize=32)
def filing(receipt):
    start = end = None
    try:
        with fetch("document.xml", rcept_no=receipt) as archive:
            raw = archive.read(receipt + ".xml").decode("utf8")
            doc = BeautifulSoup(raw[raw.find("<DOCUMENT"):], "html.parser")
        dates = [doc.find(attrs={"aunit": key}) for key in ("PERIODFROM", "PERIODTO")]
        if all(dates):
            start, end = (date.fromisoformat(tag["aunitvalue"]) for tag in dates)
        overview = ""
        evidence = []
        for title in doc.find_all("title"):
            heading = title.get_text(" ",strip=True)
            compact = "".join(heading.split())
            overview_section = "사업의개요" in compact
            if not overview_section and not any(term in compact for term in ("주요제품","매출및수주","시장위험","산업의특성","영업실적","영업의개황","손익구조","주주에관한사항")):
                continue
            candidates = []
            for para in title.parent.find_all("p"):
                if para.find_parent("table"):
                    continue
                sentence = " ".join(para.stripped_strings)
                if len(sentence) < 50 or re.match(r"^(?:참고|주석|주\s*\d|※|\(주\d)", sentence):
                    continue
                keywords = ("매출", "사업", "가격", "경쟁", "수요", "고객", "최대주주")
                score = sum(word in sentence for word in keywords)
                candidates.append((score,sentence))
            if candidates:
                sentence = candidates[0][1] if overview_section else max(candidates,key=lambda x:x[0])[1]
                excerpt = sentence[:300] + ("…" if len(sentence)>300 else "")
                if overview_section and not overview:
                    overview = excerpt
                elif not overview_section and len(evidence)<8:
                    evidence.append(dict(title=heading,text=excerpt))
        return start, end, overview, evidence, financial_notes(doc)
    except (ValueError, KeyError, zipfile.BadZipFile):
        pass
    return start, end, "", [], {}


def report(code, cutoff):
    company = fetch("company.json", corp_code=code)
    if not company:
        raise ValueError("기업 정보를 찾을 수 없습니다.")
    periods, scope = [], None
    for year in range(cutoff.year, cutoff.year - 7, -1):
        for candidate in ([scope] if scope else ["CFS","OFS"]):
            rows = fetch("fnlttSinglAcntAll.json", corp_code=code, bsns_year=year,
                         reprt_code="11011", fs_div=candidate).get("list", [])
            if rows:
                break
        if not rows:
            if periods:
                periods.append(dict(year=year, current={}, ratios={}, evidence={}, receipt=""))
        else:
            receipt = rows[0]["rcept_no"]
            if not re.fullmatch(r"\d{14}",receipt) or receipt[:8] > cutoff.strftime("%Y%m%d"):
                continue
            scope = candidate
            current, previous, evidence = accounts(rows)
            start, end, _, _, _ = filing(receipt)
            periods.append(dict(year=year,current=current,previous=previous, start=start,end=end,
                                ratios={},evidence=evidence,receipt=receipt))
        if len(periods) == 4:
            break
    if not periods:
        raise ValueError("해당 기준일까지 조회 가능한 원화 연간 재무제표가 없습니다.")
    for i,p in enumerate(periods[:3]):
        if not p["receipt"]:
            continue
        prior = periods[i+1] if i+1<len(periods) else {}
        start,end = p.pop("start"),p.pop("end")
        previous = p.pop("previous")
        days = (end-start).days+1 if start and end else None
        contiguous = start and prior.get("end") and (start-prior["end"]).days == 1
        comparable = bool(contiguous and prior.get("start") and
                          abs(days-((prior["end"]-prior["start"]).days+1))<=1)
        p["comparative"] = previous if comparable else {}
        p["ratios"] = calculate(p["current"],previous if contiguous else {},previous,
                                days=days or 1,comparable=comparable,
                                securities=industry_group(company.get("induty_code") or "") == "증권업 · 잠정 참고")
        if not days:
            for r in p["ratios"].values():
                if r["단위"]=="일":
                    r.update(값=None,사유="사업기간 확인 필요")
        p["기간"] = f"{start} ~ {end}" if days else "기간 확인 필요"
    latest = periods[0]["receipt"]
    _, _, excerpt, business_evidence, notes = filing(latest)
    scope_name = "연결" if scope=="CFS" else "별도"
    return dict(company=company,scope=scope_name,cutoff=cutoff.isoformat(),
                periods=periods[:3][::-1],excerpt=excerpt,business_evidence=business_evidence,
                financial_evidence=notes.get(scope_name, []))
