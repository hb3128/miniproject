from pathlib import Path
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
import re
from .analysis import FCF, FCF_MARGIN, calculate
from .commentary import annual_pair, commentary
from .disclosures import display_excerpt
from .ai_analysis import financial_review, input_sources
from .guidelines import industry_group, report_guidance
from .report_summary import report_summary
from .report_sections import report_sections
from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT = Path(__file__).resolve().parents[1]
env = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape())
STATEMENT_GROUPS = {
    "재무상태표": ("자산총계", "유동자산", "현금및현금성자산", "매출채권", "계약자산", "재고자산",
               "부채총계", "유동부채", "매입채무", "이자부차입금", "자본총계"),
    "손익계산서": ("매출액", "매출원가", "매출총이익", "판매비와관리비", "영업이익", "이자비용", "당기순이익"),
    "현금흐름표": ("영업활동현금흐름", "영업활동에서 차감한 이자지급액", "실제 이자지급액", "투자활동현금흐름",
                "유형자산 취득 현금지출", "무형자산 취득 현금지출", "재무활동현금흐름"),
}
AREA_METRICS = {
    "성장성": ("매출액증가율", "영업이익증가율"),
    "수익성": ("매출액영업이익률", "자기자본순이익률"),
    "안정성": ("부채비율", "차입금의존도"),
    "유동성": ("유동비율", "당좌비율"),
    "활동성": ("총자산회전율", "매출채권회전율"),
}
RATIO_GROUPS = {
    "성장성": (*AREA_METRICS["성장성"], "당기순이익증가율", "총자산증가율", "자기자본증가율"),
    "수익성": (*AREA_METRICS["수익성"], "매출액총이익률", "매출액순이익률", "총자산순이익률", "듀퐁 ROE 분해"),
    "안정성": (*AREA_METRICS["안정성"], "이자보상배율", "비유동장기적합률", "차입금평균이자율"),
    "유동성": (*AREA_METRICS["유동성"], "현금비율"),
    "활동성": (*AREA_METRICS["활동성"], "재고자산회전율", "매입채무회전율", "매출채권회수일수",
            "재고보유일수", "매입채무지급일수", "영업순환주기", "현금전환주기",
            "재고자산회전율(한국은행식)", "매입채무회전율(한국은행식)"),
    "현금흐름 관련 지표": ("영업현금흐름/매출액", "영업현금흐름/당기순이익", FCF, FCF_MARGIN,
                     "현금흐름이자보상배율", "유형자산 취득지출 보상비율", "영업현금흐름/평균차입금"),
}
PROFIT_TRANSITIONS = ("적자전환", "흑자전환")


def fmt(value, unit="억원"):
    if value is None:
        return "—"
    if unit == "억원":
        if 0 < abs(value) < 50_000_000:
            return ("−" if value < 0 else "") + "<1"
        return f"{value / 100_000_000:,.0f}"
    precision = 2 if unit == "회" else 1
    if 0 < abs(value) < .5 * 10**-precision:
        return ("−" if value < 0 else "") + ("<0.01" if precision == 2 else "<0.1")
    return f"{value:,.{precision}f}"


def chart(periods, keys, unit, *, line=False, compact=False):
    series = [[value(p,k) for k in keys] for p in periods]
    numbers = [v for group in series for v in group if v is not None]
    low, high = min([0]+numbers), max([0]+numbers)
    if compact:
        high = max(high, low + {"%":10,"회":1,"배":1,"일":10}.get(unit,1))
    scale = (58 if compact else 88) / (high-low or 1)
    zero = (83 if compact else 110) + low*scale
    bars, segments = [], []
    points = [40 + (i+.5)*300/len(periods) for i in range(len(periods))]
    for i, group in enumerate(series):
        for j, v in enumerate(group):
            x = points[i] + (j-(len(keys)-1)/2)*38
            y = zero-v*scale if v is not None else zero
            bars.append(dict(x=x, y=y, rect_y=min(y,zero), h=abs(y-zero),
                             label=fmt(v,unit), label_y=y+(-6 if v is None or v>=0 else 12),
                             series=j, present=v is not None, latest=i==len(periods)-1))
            if line and i and v is not None and series[i-1][j] is not None and periods[i]["year"]==periods[i-1]["year"]+1:
                segments.append((points[i-1],zero-series[i-1][j]*scale,x,y))
    return dict(bars=bars,zero=zero,keys=keys,unit=unit,line=line,segments=segments,compact=compact,
                years=list(zip(points,[p["year"] for p in periods])))


def value(period, key):
    if key in period["current"]:
        return period["current"][key]
    return period["ratios"].get(key,{}).get("값")


def ratio_display(periods):
    definitions = {key: row for period in periods for key, row in period["ratios"].items()}
    groups = {title:[key for key in keys if key in definitions] for title,keys in RATIO_GROUPS.items()}
    remaining = definitions.keys() - {key for keys in groups.values() for key in keys}
    if remaining:
        groups["기타 지표"] = [key for key in definitions if key in remaining]
    areas = {}
    for area, preferred in AREA_METRICS.items():
        counts = {key:sum(value(p,key) is not None for p in periods) for key in groups[area]}
        # Use comparable series first, preserving preferred order within each group.
        available = [key for key in counts if counts[key]]
        available.sort(key=lambda key: counts[key]<2)
        selected = available[:2]
        excluded = [key for key in preferred if key not in selected]
        reasons = []
        for key in excluded:
            reasons.append(key)
        areas[area] = dict(charts=[chart(periods,[key],definitions[key]["단위"],line=True,compact=True)
                                   for key in selected], reasons=reasons)
    return definitions,groups,areas


def report_text(text, periods):
    """Keep technical terms and evidence identifiers out of narrative display."""
    text = re.sub(r"Python(?:의)?\s*(?:영업손익\s*분해|손익\s*분해)", "영업손익 변동요인 분석", text, flags=re.I)
    text = re.sub(r"Python\s*분석상", "재무데이터 분석 결과", text, flags=re.I)
    text = re.sub(r"(?<![A-Za-z])Python(?![A-Za-z])", "재무데이터", text, flags=re.I)
    text = re.sub(r"(?<![A-Za-z])LLM(?![A-Za-z])|프롬프트|Evidence\s*ID", "분석 기준", text, flags=re.I)
    text = re.sub(r"\s*\([\s,;/〔〕\[\]{}]*E\d+(?:[\s,;/〔〕\[\]{}]+E\d+)*[\s,;/〔〕\[\]{}]*\)", "", text)
    text = re.sub(r"\s*〔E\d+〕|\s*\[E\d+\]|\s*\{E\d+\}", "", text)
    text = re.sub(r"\bE\d+\b", "", text)
    text = re.sub(r"(?<=\d)억원\b", "억 원", text)
    text = re.sub(r"[,;]\s*(?=\))", "", text)
    if periods[-1].get("기간") and periods[-1]["기간"] != "기간 확인 필요":
        text = re.sub(r"\b당기(?=\s|[은는이가에의보다와과도])", f"{periods[-1]['year']}년", text)
    if annual_pair(periods):
        text = re.sub(r"\b전기(?=\s+(?!비교열)|[은는이가에의보다와과도])", f"{periods[-2]['year']}년", text)
        if annual_pair(periods[:-1]):
            text = re.sub(r"\b전전기(?=\s|[은는이가에의보다와과도])", f"{periods[-3]['year']}년", text)
    return text


def company_dates(company):
    established = str(company.get("est_dt") or "")
    try:
        established = datetime.strptime(established,"%Y%m%d").strftime("%Y.%m.%d") if re.fullmatch(r"\d{8}",established) else established
    except ValueError:
        established = ""
    month = str(company.get("acc_mt") or "")
    return established or "—", f"{int(month)}월" if month.isdecimal() and 1<=int(month)<=12 else "—"


def source_label(source):
    text = source["text"]
    parts = text.split(" · ",2)
    return parts[1] if len(parts)>1 else text


def ratio_limits(periods, keys, *, include_missing=False):
    causes = {}
    for period in periods:
        for key in keys:
            item = period["ratios"].get(key, {})
            cause = item.get("사유")
            if include_missing and not cause:
                cause = "공시 계정 또는 산출 결과 없음"
            if cause:
                cause = cause.split("산출 불가 · ")[-1]
                causes.setdefault(cause, {}).setdefault(key, []).append(str(period["year"]))
    return causes


def headline_metrics(periods):
    latest = periods[-1]
    previous = periods[-2] if annual_pair(periods) else None
    comparisons = {}
    if previous:
        for key in ("매출액", "영업이익"):
            growth = latest["ratios"].get(key+"증가율", {})
            before = growth.get("입력", {}).get("전기 "+key)
            if before is not None and growth.get("사유") != "비교 기간 불일치":
                comparisons[key] = int(before)
    baseline = None
    if len(comparisons) == 2:
        baseline = comparisons.copy()
        if baseline["매출액"] > 0:
            baseline["매출액영업이익률"] = baseline["영업이익"]/baseline["매출액"]*100
    metrics = []
    for name, key, unit in (("매출액","매출액","억원"),("영업이익","영업이익","억원"),
                            ("영업이익률","매출액영업이익률","%"),("부채비율","부채비율","%")):
        current = value(latest,key)
        prior = value(previous,key) if previous else None
        basis = "전년 대비"
        if baseline and key in baseline:
            prior = baseline[key]
            basis = "전기 비교열 대비"
        delta = None
        if current is not None and prior is not None:
            if unit == "%":
                delta = f"{current-prior:+.1f}%p"
            elif prior > 0 and current >= 0:
                delta = f"{(current-prior)/prior:+.1%}"
            elif key == "영업이익" and current*prior < 0:
                delta = "흑자전환" if current>0 else "적자전환"
            else:
                delta = f"{(current-prior)/1e8:+,.0f}억원"
        metrics.append(dict(name=name,value=fmt(current,unit),unit=unit,delta=delta,basis=basis))
    return metrics


def analysis_lead(text):
    """Use the existing opening sentence as a visual lead."""
    parts = re.split(r"(?<=[.!?])(?=\s)", text, maxsplit=1)
    return parts[0], parts[1] if len(parts) == 2 else ""


def rule_based_ratio(note, periods, reason):
    secondary_metrics = {
        "성장성": ("매출액영업이익률", "외형과 이익률을 함께 봐야 매출 변동이 본업 수익성으로 이어졌는지 판단할 수 있습니다."),
        "수익성": ("총자산순이익률", "영업이익률은 매출 대비 본업의 이익을, 총자산순이익률은 자산 대비 최종 이익을 보여줍니다."),
        "안정성": ("차입금의존도", "부채비율은 자본 대비 전체 부채를, 차입금의존도는 자산 대비 이자부차입금을 보여줍니다."),
        "유동성": ("현금비율", "유동비율의 장부상 여유와 현금으로 즉시 부담할 수 있는 단기부채의 비중을 함께 볼 수 있습니다."),
        "활동성": ("매출채권회전율", "총자산의 매출 창출 효율과 매출채권의 회전 속도를 함께 볼 수 있습니다."),
    }
    secondary, interpretation = secondary_metrics[note["title"]]
    latest = periods[-1]
    previous = periods[-2] if annual_pair(periods) else None
    sources = []
    for period in (previous, latest):
        if period is None or not period.get("receipt"):
            continue
        for key in (note["key"], secondary):
            ratio = period["ratios"].get(key, {})
            if ratio.get("값") is None:
                continue
            locations = [location for _, location in input_sources(key, period)]
            evidence = " / ".join(dict.fromkeys([ratio["산식"], *locations]))
            sources.append(dict(text=f"공시 · {period['year']}년 {key} · {evidence}",
                                year=period["year"], receipt=period["receipt"]))
    meaning = note["meaning"]
    current = latest["ratios"].get(secondary, {})
    if current.get("값") is not None:
        unit = current["단위"]
        shown = fmt(current["값"], unit) + unit
        old = previous["ratios"].get(secondary, {}).get("값") if previous else None
        if old is not None:
            shown = f"{previous['year']}년 {fmt(old, unit)}{unit}, {latest['year']}년 {shown}"
        else:
            shown = f"{latest['year']}년 {shown}"
        parts = [meaning, f"{secondary} 수치는 {shown}입니다."]
        if latest["ratios"].get(note["key"], {}).get("값") is not None:
            parts.append(interpretation)
            if note["title"] == "안정성" and old is not None:
                old_debt = previous["ratios"].get(note["key"], {}).get("값")
                new_debt = latest["ratios"][note["key"]]["값"]
                if old_debt is not None and (new_debt - old_debt) * (current["값"] - old) < 0:
                    parts.append("두 비율의 방향이 엇갈려 자본 대비 전체 부채 부담과 자산 대비 차입금 부담을 따로 평가해야 합니다.")
        meaning = " ".join(filter(None, parts))
    return {**note, "meaning": meaning, "sources": sources, "fallback": reason}


def render(data, live_report=False, *, embedded=False, download_url=None):
    periods = []
    for period in data["periods"]:
        ratios = period["ratios"]
        if period["receipt"] and FCF not in ratios:
            updated = calculate(period["current"], {}, {}, days=1, comparable=False, securities=industry_group(data["company"].get("induty_code") or "") == "증권업 · 잠정 참고")
            ratios = {**ratios, FCF: updated[FCF], FCF_MARGIN: updated[FCF_MARGIN]}
        periods.append({**period, "ratios": ratios})
    data = {**data, "periods": periods}
    latest = periods[-1]
    charts = [chart(periods,["매출액"],"억원"),chart(periods,["매출액영업이익률"],"%",line=True),
              chart(periods,["당기순이익","영업활동현금흐름"],"억원")]
    company = data["company"]
    industry = {"63120":"포털 및 기타 인터넷 정보 매개 서비스업","264":"통신 및 방송 장비 제조업",
                "411":"건물 건설업","471":"종합 소매업","201":"기초 화학물질 제조업"}
    code = company.get("induty_code") or ""
    guide, rules = report_guidance(code)
    sector = industry.get(code,industry.get(code[:3],f"산업분류 {code}"))
    analysis = commentary(periods, rules, data.get("financial_evidence", ()), guide)
    review = report_summary(latest, analysis, guide)
    if live_report:
        # These sections use the Python analysis; AI ratio notes affect only their own display.
        with ThreadPoolExecutor(max_workers=1) as executor:
            ratio_review = executor.submit(financial_review, data, analysis, guide)
            section_analysis = report_sections(data, review, guide, live_report=True, analysis=analysis)
            ai_notes, reason = ratio_review.result()
    else:
        ai_notes, reason = financial_review(data, analysis, guide)
        section_analysis = {}
    errors = reason if isinstance(reason, dict) else {}
    analysis["mode"] = "AI 분석" if ai_notes else "공시 수치 기반 분석"
    if live_report or ai_notes or errors:
        by_title = {note["title"]: note for note in (ai_notes or [])}
        if by_title and len(by_title) < len(analysis["notes"]):
            analysis["mode"] = f"AI 분석 {len(by_title)}개 영역 · 공시 수치 기반 분석 {len(analysis['notes'])-len(by_title)}개 영역"
        analysis["notes"] = [
            by_title[note["title"]] if note["title"] in by_title else
            rule_based_ratio(note, periods, errors.get(note["title"], reason if isinstance(reason, str) else "AI 응답 검증 실패"))
            for note in analysis["notes"]
        ]
    definitions, ratio_groups, area_charts = ratio_display(periods)
    hidden_ratios = {key for key in definitions if not any(
        row.get("값") is not None or row.get("사유") in PROFIT_TRANSITIONS
        for period in periods if (row := period["ratios"].get(key))
    )}
    ratio_groups = {group: [key for key in keys if key not in hidden_ratios]
                    for group, keys in ratio_groups.items()}
    established, closing_month = company_dates(company)
    reported_statement_accounts = {
        key for keys in STATEMENT_GROUPS.values() for key in keys
        if any(period["current"].get(key) is not None for period in periods)
    }
    filing_excerpts = data.get("display_excerpts")
    if filing_excerpts is None:
        original = data.get("business_evidence") or [{"title": "회사의 개요", "text": data.get("excerpt", "")}]
        filing_excerpts = [item for row in original if (item := display_excerpt(row["title"], row["text"]))]
    return env.get_template("report.html").render(**data, live_report=live_report, embedded=embedded,
              filing_excerpts=filing_excerpts,
              download_url=download_url, latest=latest, charts=charts, fmt=fmt,
              incomplete_ratios=live_report and len(ai_notes or ()) < len(analysis["notes"]),
              analysis=analysis,review=review,section_analysis=section_analysis,guide=guide,fcf_keys=[FCF, FCF_MARGIN],
              value=value,statement_groups=STATEMENT_GROUPS,reported_statement_accounts=reported_statement_accounts,
              sector=sector,kpis=headline_metrics(periods),area_charts=area_charts,
              ratio_limits=ratio_limits(periods, [key for key in definitions if key not in hidden_ratios]),
              hidden_ratio_limits=ratio_limits(periods, [key for key in definitions if key in hidden_ratios], include_missing=True),
              profit_transitions=PROFIT_TRANSITIONS,
              ratio_definitions=definitions,ratio_groups=ratio_groups,established=established,closing_month=closing_month,
              analysis_lead=analysis_lead,narrative=lambda text:report_text(text,periods),source_label=source_label,
              css=(ROOT/"static/report.css").read_text(encoding="utf8"))
