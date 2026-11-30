from pathlib import Path
from .analysis import FCF, FCF_MARGIN, calculate
from .commentary import commentary
from .ai_analysis import financial_review
from .guidelines import industry_group, report_guidance
from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT = Path(__file__).resolve().parents[1]
env = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape())
MAIN = ["매출액","영업이익","당기순이익","영업활동현금흐름","자산총계","부채총계","자본총계","현금및현금성자산","투자활동현금흐름","재무활동현금흐름"]


def fmt(value, unit="억원"):
    if value is None:
        return "—"
    if unit == "억원":
        return f"{value / 100_000_000:,.0f}"
    return f"{value:,.1f}"


def chart(periods, keys, unit):
    series = [[value(p,k) for k in keys] for p in periods]
    numbers = [v for group in series for v in group if v is not None]
    low, high = min([0]+numbers), max([0]+numbers)
    scale = 87 / (high-low or 1)
    zero = 110 + low*scale
    bars = []
    for i, group in enumerate(series):
        for j, v in enumerate(group):
            x = 50 + i*110 + (j-(len(keys)-1)/2)*38
            bars.append(dict(x=x,y=zero-(max(0,v or 0))*scale,h=abs(v or 0)*scale,
                             label=fmt(v,unit),label_y=zero-v*scale+(-5 if v>=0 else 12) if v is not None else zero-5,
                             series=j))
    return dict(bars=bars,zero=zero,keys=keys,unit=unit)


def value(period, key):
    if key in period["current"]:
        return period["current"][key]
    return period["ratios"].get(key,{}).get("값")


def render(data, live_report=False, *, embedded=False):
    periods = []
    for period in data["periods"]:
        ratios = period["ratios"]
        if period["receipt"] and FCF not in ratios:
            updated = calculate(period["current"], {}, {}, days=1, comparable=False, securities=industry_group(data["company"].get("induty_code") or "") == "증권업 · 잠정 참고")
            ratios = {**ratios, FCF: updated[FCF], FCF_MARGIN: updated[FCF_MARGIN]}
        periods.append({**period, "ratios": ratios})
    data = {**data, "periods": periods}
    latest = periods[-1]
    charts = [chart(periods,["매출액"],"억원"),chart(periods,["매출액영업이익률"],"%"),
              chart(periods,["당기순이익","영업활동현금흐름"],"억원")]
    company = data["company"]
    industry = {"63120":"포털 및 기타 인터넷 정보 매개 서비스업","264":"통신 및 방송 장비 제조업",
                "411":"건물 건설업","471":"종합 소매업","201":"기초 화학물질 제조업"}
    code = company.get("induty_code") or ""
    sector = industry.get(code,industry.get(code[:3],f"산업분류 {code}"))
    guide, rules = report_guidance(code)
    analysis = commentary(periods, rules, data.get("financial_evidence", ()), guide)
    ai_notes, reason = financial_review(data, analysis, guide)
    errors = reason if isinstance(reason, dict) else {}
    analysis["mode"] = "AI 분석" if ai_notes else f"Python 규칙 기반 분석 · {reason if isinstance(reason, str) else 'AI 응답 검증 실패'}"
    if ai_notes or errors:
        by_title = {note["title"]: note for note in (ai_notes or [])}
        if by_title and len(by_title) < len(analysis["notes"]):
            analysis["mode"] = f"AI 분석 {len(by_title)}개 영역 · 나머지는 Python 규칙 기반 분석"
        analysis["notes"] = [
            by_title.get(note["title"], {**note, "fallback": errors.get(note["title"], "AI 응답 검증 실패")})
            for note in analysis["notes"]
        ]
    return env.get_template("report.html").render(**data,live_report=live_report,embedded=embedded,latest=latest,charts=charts,fmt=fmt,
              analysis=analysis,guide=guide,fcf_keys=[FCF, FCF_MARGIN],
              value=value,main=MAIN,sector=sector,css=(ROOT/"static/report.css").read_text(encoding="utf8"))
