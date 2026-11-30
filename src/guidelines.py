"""프로젝트 가이드의 표와 공시 업종코드를 보고서에 연결한다."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# 좁은 업종코드가 확인된 경우에만 가이드 행을 선택한다.
INDUSTRIES = (
    (("282",), "제조업 · 배터리·소재"),
    (("201", "2621"), "제조업 · 화학·디스플레이"),
    (("62", "631"), "서비스업 · IT·플랫폼"),
    (("47",), "유통"),
    (("41", "42"), "건설"),
    (("51",), "항공"),
    (("501", "502"), "해운 · 가스선"),
    (("312", "3191"), "방산·철도 등 수주산업"),
    (("66121",), "증권업 · 잠정 참고"),
)


def industry_group(code):
    return next((name for prefixes, name in INDUSTRIES if code.startswith(prefixes)), None)


def guide_table(filename, heading):
    text = (ROOT / filename).read_text(encoding="utf-8-sig")
    section = text.split(heading, 1)[1].split("\n## ", 1)[0]
    rows = [line.strip().strip("|").split("|") for line in section.splitlines()
            if line.strip().startswith("|")]
    return [tuple(value.strip() for value in row) for row in rows[2:]]


def financial_guidance():
    return (ROOT / "재무분석 가이드라인.md").read_text(encoding="utf-8-sig")


def report_guidance(code):
    group = industry_group(code)
    rows = guide_table("산업별 분석가이드라인.md", "## 사업별 질문과 확인 자료")
    industry = next((row for row in rows if row[0] == group), None)
    findings = guide_table("재무분석 가이드라인.md", "## Ⅳ~Ⅶ에서 사용할 분석 규칙")
    return industry, {title: (checks, judgment) for title, checks, judgment in findings}
