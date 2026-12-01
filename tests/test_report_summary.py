import json
import unittest
from unittest.mock import patch

from bs4 import BeautifulSoup

from src.commentary import FULL_CASH_REVIEW, commentary
from src.disclosures import display_excerpt
from src.report import ROOT, chart, render, report_text, rule_based_ratio
from src.report_summary import report_summary


class ReportSummaryTests(unittest.TestCase):
    def test_liquidity_analysis_keeps_observed_cash_adjustments_in_the_body(self):
        data = json.loads((ROOT / "data/kakao.json").read_text(encoding="utf8"))
        cash_evidence = [
            {"topic": "영업현금", "name": "감가상각비", "period": period,
             "value": value, "location": location}
            for period, value, location in (("당기", 200_000_000, "당기 주석표"),
                                            ("전기", 100_000_000, "전기 주석표"))
        ]
        result = commentary(data["periods"], {}, cash_evidence)
        liquidity = next(note for note in result["notes"] if note["title"] == "유동성")
        self.assertIn("감가상각비(+1.0억 원)", liquidity["meaning"])
        self.assertIn("주석상 조정액의 변동", liquidity["meaning"])
        self.assertIn("단기 만기 일정", liquidity["question"])
        self.assertNotIn(FULL_CASH_REVIEW, liquidity["meaning"])
        self.assertIn(FULL_CASH_REVIEW, result["cash_explanation"]["text"])
        self.assertEqual(result["cash_explanation"]["locations"], ["당기 주석표", "전기 주석표"])

    def test_display_excerpt_uses_complete_original_sentences_and_preserves_source_number(self):
        first = "나. 수주 및 판매전략 1) 증가율은 4.3%입니다(비교 기준: 2025. 12.)."
        second = "다음 공시의 사업 진행 상황을 설명합니다."
        fragment = " 끝맺음이 없는 마지막 문구"
        text = f"{first} {second}{fragment}"
        self.assertEqual(display_excerpt("4. 매출 및 수주상황", text, limit=18),
                         {"title": "매출 및 수주상황", "original_number": "4", "text": first})
        self.assertEqual(display_excerpt("4. 매출 및 수주상황", text, limit=len(text))["text"],
                         f"{first} {second}")
        self.assertIsNone(display_excerpt("1. 사업의 내용", "계약금액 4.3% 및 수주잔고"))

    @patch("src.report.financial_review", return_value=(None, "테스트"))
    def test_filing_excerpts_number_display_order_without_editing_analysis_evidence(self, review):
        data = json.loads((ROOT / "data/kakao.json").read_text(encoding="utf8"))
        data["display_excerpts"] = [
            display_excerpt("4. 매출 및 수주상황", "본문의 원문 번호 1)와 금액 4.3%를 보존합니다."),
            display_excerpt("2. 우발부채 등에 관한 사항", "공시 원문에 기재된 조건입니다."),
        ]
        page = BeautifulSoup(render(data), "html.parser")
        headings = page.select("#industry details h4")
        self.assertEqual([h.contents[0].strip() for h in headings],
                         ["1. 매출 및 수주상황", "2. 우발부채 등에 관한 사항"])
        self.assertEqual([h.small.get_text(strip=True) for h in headings], ["· 원문 4", "· 원문 2"])
        self.assertEqual(review.call_args.args[0]["business_evidence"], data["business_evidence"])

    def test_rule_based_stability_links_opposite_directions_to_filing_sources(self):
        periods = [
            {"year": 2024, "receipt": "20250301000001", "기간": "2024-01-01 ~ 2024-12-31"},
            {"year": 2025, "receipt": "20260301000001", "기간": "2025-01-01 ~ 2025-12-31"},
        ]
        for period, debt, borrow in zip(periods, (180, 175), (12, 14)):
            period["ratios"] = {
                "부채비율": {"값": debt, "단위": "%", "산식": "부채 ÷ 자본"},
                "차입금의존도": {"값": borrow, "단위": "%", "산식": "이자부차입금 ÷ 자산"},
            }
        result = rule_based_ratio(
            {"title": "안정성", "key": "부채비율", "meaning": "자본 대비 전체 부채 부담이 줄었습니다."},
            periods, "비교 문장 검증 실패",
        )
        self.assertIn("2024년 12.0%, 2025년 14.0%", result["meaning"])
        self.assertIn("두 비율의 방향이 엇갈려", result["meaning"])
        self.assertEqual({source["receipt"] for source in result["sources"]},
                         {period["receipt"] for period in periods})
    @patch("src.report.financial_review", return_value=(None, "테스트"))
    def test_statement_rows_require_an_observed_amount_in_any_year(self, review):
        data = json.loads((ROOT / "data/kakao.json").read_text(encoding="utf8"))
        first, middle, latest = (period["current"] for period in data["periods"])
        first["계약자산"] = None
        middle["계약자산"] = None
        latest.pop("계약자산", None)
        for current in (first, middle, latest):
            current["실제 이자지급액"] = None
            current.pop("유형자산 취득 현금지출", None)
        first["유형자산 취득 현금지출"] = 0

        page = BeautifulSoup(render(data), "html.parser")
        rows = {
            row.th.get_text(strip=True): [cell.get_text(strip=True) for cell in row.select("td")]
            for row in page.select("#statements tbody tr")
        }
        self.assertNotIn("계약자산", rows)
        self.assertNotIn("실제 이자지급액", rows)
        self.assertEqual(rows["유형자산 취득 현금지출"], ["0", "—", "—"])
        reviewed = review.call_args.args[0]["periods"]
        self.assertIsNone(reviewed[0]["current"]["계약자산"])
        self.assertNotIn("계약자산", reviewed[2]["current"])
        self.assertEqual(reviewed[0]["current"]["유형자산 취득 현금지출"], 0)

    @patch("src.report.financial_review", return_value=(None, "테스트"))
    def test_kakao_sections_keep_separate_roles_and_evidence(self, _):
        data = json.loads((ROOT / "data/kakao.json").read_text(encoding="utf8"))
        page = BeautifulSoup(render(data), "html.parser")
        overview = page.select_one("#overview")
        synthesis = page.select_one("#risk")
        opinion = page.select_one("#opinion")
        self.assertEqual(len(overview.select(".kpi")), 4)
        self.assertEqual(len(overview.select("figure")), 2)
        self.assertEqual(len(overview.select(".overview-point")), 4)
        self.assertTrue(all(1 <= len(group.select("li")) <= 3 for group in overview.select(".overview-point")))
        self.assertIn("이익 개선만큼", synthesis.get_text())
        self.assertIn("사업보고서 발췌", page.select_one("#industry").get_text())
        self.assertTrue(synthesis.select('a[href="#filing-2025"]'))
        self.assertIn("가용현금", opinion.select_one(".analysis-limits").get_text())
        self.assertEqual(len(opinion.select(".monitoring-table tbody tr")), 3)
        self.assertNotIn(opinion.select_one(".opinion-judgment").get_text(), overview.get_text())

    @patch("src.report.report_sections")
    @patch("src.report.financial_review", return_value=(None, "테스트"))
    def test_live_report_routes_structured_statements_to_e_sections(self, _, section_review):
        section_review.return_value = {
            "industry": [(("산업 근거",), [], [])],
            "opinion": [(("종합 판단",), [], [])],
            "monitoring": [(("관찰 지표", "판단 조건"), [], [])],
        }
        data = json.loads((ROOT / "data/kakao.json").read_text(encoding="utf8"))
        page = BeautifulSoup(render(data, live_report=True), "html.parser")
        supplied = section_review.call_args.kwargs["analysis"]
        self.assertTrue(section_review.call_args.kwargs["live_report"])
        self.assertTrue(supplied["comparison_basis"])
        for row in supplied["statements"]:
            self.assertIn(row["text"], page.select_one("#statements").get_text())
        self.assertEqual(len(page.select("#statements table")), 3)
        self.assertIn("산업 근거", page.select_one("#industry").get_text())
        self.assertIn("종합 판단", page.select_one("#opinion .opinion-judgment").get_text())
        self.assertIn("판단 조건", page.select_one("#opinion .monitoring-table").get_text())

    def test_missing_data_is_reported_without_zero_assumptions(self):
        review = report_summary({"current": {}, "ratios": {}}, {"comparison": {}, "summary": "실적 확인 필요"}, None)
        self.assertEqual(review["relationships"], [])
        self.assertIn("투자 후 잉여현금흐름을 산출할 수 없습니다.", review["limits"][0])
        self.assertIn("비교 가능한 전기 수치가 부족", review["limits"][-1])
        self.assertIn("부채비율을 확인할 수 없어", review["judgment"][-1])

    @patch("src.report.financial_review", return_value=(None, "테스트"))
    def test_all_ratio_areas_have_charts_or_explicit_limits(self, _):
        data = json.loads((ROOT / "data/kakao.json").read_text(encoding="utf8"))
        page = BeautifulSoup(render(data), "html.parser")
        for area in page.select(".ratio-readings .reading"):
            self.assertTrue(area.select(".compact-chart"))
            self.assertLessEqual(len(area.select(".compact-chart")), 2)
        expected = {key for period in data["periods"] for key, ratio in period["ratios"].items()
                    if ratio["값"] is not None or ratio.get("사유") in ("적자전환", "흑자전환")}
        displayed = {row.th.get_text(strip=True).split(" (")[0]
                     for row in page.select(".ratio-table tbody tr:not(.ratio-group)")}
        self.assertLessEqual(expected, displayed)
        self.assertIn("1995.02.16", page.select_one("#company-overview").get_text())

    @patch("src.report.financial_review", return_value=(None, "테스트"))
    def test_ratio_table_keeps_zero_and_transitions_and_lists_hidden_metrics(self, _):
        data = json.loads((ROOT / "data/kakao.json").read_text(encoding="utf8"))
        for i, period in enumerate(data["periods"]):
            period["ratios"]["매입채무회전율"] = {
                "값": None, "사유": "당기 매입액 · 공시자료 부족", "단위": "회", "산식": "매입액 ÷ 평균 매입채무",
            }
            period["ratios"]["이자보상배율"] = {
                "값": 0 if i == 1 else None, "사유": None if i == 1 else "이자비용 누락", "단위": "배",
                "산식": "영업이익 ÷ 이자비용",
            }
            period["ratios"]["영업이익증가율"].update(값=None, 사유=("전기 적자", "적자전환", "흑자전환")[i])
        page = BeautifulSoup(render(data), "html.parser")
        rows = {row.th.get_text(strip=True).split(" (")[0]: [td.get_text(strip=True) for td in row.select("td")]
                for row in page.select(".ratio-table tr:has(td)")}
        self.assertNotIn("매입채무회전율", rows)
        self.assertEqual(rows["이자보상배율"], ["—", "0.0", "—"])
        self.assertEqual(rows["영업이익증가율"], ["—", "적자전환", "흑자전환"])
        appendix = page.select_one("#ratio-limits").get_text(" ", strip=True)
        self.assertIn("비교표에서 제외된 지표", appendix)
        self.assertIn("당기 매입액 · 공시자료 부족 · 매입채무회전율 (2023, 2024, 2025년)", appendix)

    def test_ratio_chart_keeps_a_gap_and_distinguishes_zero(self):
        periods = [dict(year=year, current={}, ratios={"매출액증가율": {"값": amount}})
                   for year, amount in [(2023,-6),(2024,None),(2025,0)]]
        result = chart(periods, ["매출액증가율"], "%", line=True, compact=True)
        self.assertEqual(result["segments"], [])
        self.assertEqual([point["present"] for point in result["bars"]], [True,False,True])
        self.assertGreater(result["bars"][0]["y"], result["zero"])
        self.assertEqual(result["bars"][-1]["y"], result["zero"])
        self.assertEqual(result["bars"][1]["label"], "—")

    def test_public_narrative_omits_internal_terms_and_ids(self):
        periods = [{"year":2024,"기간":"2024-01-01 ~ 2024-12-31"},
                   {"year":2025,"기간":"2025-01-01 ~ 2025-12-31"}]
        text = report_text("Python의 영업손익 분해에서 당기에는 이익이 늘었습니다(〔E244〕). 전기 대비 개선입니다.", periods)
        self.assertEqual(text,"영업손익 변동요인 분석에서 2025년에는 이익이 늘었습니다. 2024년 대비 개선입니다.")
        self.assertNotIn("Python", report_text("Python에서 비용을 대조했습니다.", periods))

    @patch("src.report.financial_review")
    def test_detailed_ratio_sources_are_in_the_appendix(self, review):
        data = json.loads((ROOT / "data/kakao.json").read_text(encoding="utf8"))
        review.return_value = ([dict(title="성장성", observation="영업손익을 확인했습니다.", meaning="", question="",
                                     sources=[dict(text="E1 · 2025년 판관비 · CIS · ifrs-full_Test",
                                                   receipt="123", year=2025)])], "")
        page = BeautifulSoup(render(data), "html.parser")
        self.assertNotIn("ifrs-full_Test", page.select_one("#ratios").get_text())
        self.assertIn("ifrs-full_Test", page.select_one("#sources").get_text())
        self.assertTrue(page.select_one('#ratios a[href="#analysis-source-1"]'))
