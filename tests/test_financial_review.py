import json
import os
from datetime import date
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from openai import OpenAIError

from src.ai_analysis import AREAS, financial_review, validate
from src.report_sections import checked_result, fallback_opinion, report_sections
from src.web import sample


class FinancialReviewTests(unittest.TestCase):
    def setUp(self):
        self.facts = {"E1": dict(value="7.5%", label="영업이익률", year=2025, source="손익"),
                      "E2": dict(value="2.0%", label="매출증가율", year=2025, source="손익")}
        self.rows = {area: dict(text="영업이익률은 {E1}입니다.", refs=["E1","E2"],
                                followup="매출 구성을 확인합니다.") for area in AREAS}

    def test_bound_numeric_value(self):
        notes = validate(json.dumps(self.rows),self.facts)
        self.assertEqual(len(notes),5)
        self.assertIn("7.5%",notes[0]["observation"])
        self.assertEqual(notes[0]["figures"], ["2025년 공시 · 매출증가율 2.0%"])

    def test_displays_cited_figures_below_text_only_analysis(self):
        self.rows["성장성"]["text"] = "매출이 증가하면서 영업이익률도 높아졌습니다."
        note = validate(json.dumps(self.rows), self.facts)[0]
        self.assertEqual(note["figures"], ["2025년 공시 · 영업이익률 7.5%", "2025년 공시 · 매출증가율 2.0%"])

    def test_reject_invalid_structure_reference_and_number(self):
        for row in [dict(text="임의 수치 70%",refs=["E1","E2"],followup="확인"),
                    dict(text="{E3}",refs=["E1","E2"],followup="확인"),
                    dict(text="확인",refs=["E1","E9"],followup="확인"), {}]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                validate(json.dumps({**self.rows, "성장성":row}),self.facts)

    def test_keeps_valid_areas_when_one_area_fails(self):
        rows = {**self.rows, "성장성": {**self.rows["성장성"], "text": "근거 없는 70%"}}
        result = validate(json.dumps(rows), self.facts, partial=True)
        self.assertEqual([note["title"] for note in result], list(AREAS[1:]))

    @patch.dict(os.environ, {"OPENAI_API_KEY": "test", "REPORT_AI_REVIEW": "1"})
    @patch("src.ai_analysis.OpenAI")
    def test_missing_numeric_evidence_does_not_invent_ratio_analysis(self, client):
        facts = {"E1": dict(value="산출 불가", label="부채비율", year=2025, source="사업보고서")}
        with patch("src.ai_analysis.packet", return_value={"facts": facts, "periods": [[2025]]}):
            notes, errors = financial_review({}, {}, None)
        self.assertEqual(notes, [])
        self.assertEqual(set(errors), set(AREAS))
        self.assertTrue(all("근거 부족" in reason for reason in errors.values()))
        client.assert_not_called()

    def test_cited_year_is_allowed_but_unverified_number_is_rejected(self):
        row = self.rows["성장성"]
        row["text"] = "2025년 영업이익률은 {E1}입니다."
        self.assertIn("2025년 영업이익률은 7.5%", validate(json.dumps(self.rows), self.facts)[0]["observation"])
        for text in ("2024년 영업이익률은 {E1}입니다.", "2025년 영업이익률은 8.2%입니다."):
            row["text"] = text
            with self.subTest(text=text), self.assertRaises(ValueError):
                validate(json.dumps(self.rows), self.facts)

    @patch("src.ai_analysis.load_dotenv")
    @patch.dict(os.environ,{"OPENAI_API_KEY":"","REPORT_AI_REVIEW":"1"})
    def test_missing_key(self, _):
        self.assertIsNone(financial_review({}, {}, None)[0])

    @patch.dict(os.environ,{"OPENAI_API_KEY":"test","REPORT_AI_REVIEW":"1"})
    @patch("src.ai_analysis.OpenAI")
    def test_retries_only_invalid_area_and_preserves_other_notes(self, constructor):
        client = constructor.return_value.__enter__.return_value
        client.with_options.return_value = client
        growth = self.rows["성장성"]
        invalid = {**self.rows, "성장성": {**growth, "text": "미검증 수치 70%"}}
        def response(rows):
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(rows)))])
        create = client.chat.completions.create
        create.side_effect = [response(invalid), response({"성장성": growth})]
        with patch("src.ai_analysis.packet", return_value={"facts": self.facts}):
            notes, errors = financial_review({}, {}, None)
        self.assertEqual({row["title"] for row in notes}, set(AREAS))
        self.assertEqual(errors, {})
        self.assertEqual(create.call_count, 2)
        self.assertEqual(create.call_args.kwargs["response_format"]["json_schema"]["schema"]["required"], ["성장성"])

    @patch.dict(os.environ, {"OPENAI_API_KEY": "test", "REPORT_AI_REVIEW": "1"})
    @patch("src.ai_analysis.OpenAI")
    def test_invalid_json_retries_all_and_reports_the_final_failure(self, constructor):
        client = constructor.return_value.__enter__.return_value
        client.with_options.return_value = client
        create = client.chat.completions.create
        create.side_effect = [
            SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="{"))]),
            SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=None))]),
        ]
        with patch("src.ai_analysis.packet", return_value={"facts": self.facts}):
            notes, errors = financial_review({}, {}, None)
        self.assertFalse(notes)
        self.assertEqual(set(errors.values()), {"AI 응답 구조 오류"})
        self.assertEqual(create.call_count, 2)
        self.assertIn("JSON 파싱 실패", create.call_args.kwargs["messages"][0]["content"])

    def test_opinion_uses_only_previously_verified_industry_sources(self):
        cutoff = date(2026, 12, 1)
        url = "https://example.org/industry"
        source = {"url": url, "title": "산업 동향", "published": "2026-11-01"}
        passages = {"D1": {"title": "사업의 내용", "text": "주력 사업과 주요 고객 공시"}}
        row = {"text": "주력 사업의 현금창출 여력을 수주 추이와 대조해야 한다.",
               "refs": ["D1"], "web_urls": [url]}
        raw = json.dumps({"opinion": [row], "web_sources": []})
        self.assertFalse(checked_result(raw, passages, {}, {url: "산업 동향"}, cutoff))
        accepted = checked_result(raw, passages, {}, {url: "산업 동향"}, cutoff, verified_sources=[source])
        self.assertEqual(accepted["opinion"][0][1], [source])
        row["text"] = "확인되지 않은 시장점유율 92%입니다."
        raw = json.dumps({"opinion": [row]})
        self.assertFalse(checked_result(raw, passages, {}, {url: "산업 동향"}, cutoff, verified_sources=[source]))

    def test_opinion_requires_inline_financial_evidence_and_returns_matching_sources(self):
        cutoff = date(2026, 12, 1)
        passages = {"D1": {"title": "사업의 내용", "text": "주력 사업과 주요 고객 공시"}}
        facts = {"F1": {"label": "영업이익"}, "F2": {"label": "영업활동현금흐름"}}
        values = {"F1": "8억 원", "F2": "-2억 원"}
        row = {"text": "영업이익이 {F1}이다.", "refs": ["D1", "F1", "F2"], "web_urls": []}
        sources = []
        result = checked_result(json.dumps({"opinion": [row]}), passages, values, {}, cutoff,
                                opinion_facts=facts, opinion_sources=sources)
        self.assertFalse(result)
        row["text"] = "영업이익은 {F1}이나 영업현금흐름은 {F2}이다."
        result = checked_result(json.dumps({"opinion": [row]}), passages, values, {}, cutoff,
                                opinion_facts=facts, opinion_sources=sources)
        self.assertIn("-2억 원", result["opinion"][0][0][0])
        self.assertEqual(sources, list(facts.values()))
        facts["F3"] = {"label": "PF 보증 주석", "current_pf": True}
        values["F3"] = "3억 원"
        result = checked_result(json.dumps({"opinion": [row]}), passages, values, {}, cutoff,
                                opinion_facts=facts)
        self.assertFalse(result)
        row["text"] += " PF 보증액 {F3}은 실제 지급액과 구분한다."
        row["refs"].append("F3")
        result = checked_result(json.dumps({"opinion": [row]}), passages, values, {}, cutoff,
                                opinion_facts=facts)
        self.assertTrue(result["opinion"])

    def test_fallback_opinion_leads_with_cash_gap_and_distinguishes_pf_guarantees(self):
        periods = [
            {"year": year, "receipt": str(year), "기간": f"{year}-01-01 ~ {year}-12-31",
             "current": {"영업이익": profit, "영업활동현금흐름": cash, "매출채권": debt, "이자부차입금": debt},
             "ratios": {"부채비율": {"값": ratio}, "잉여현금흐름": {"값": cash}}}
            for year, profit, cash, debt, ratio in ((2024, -1e8, -2e8, 5e8, 180), (2025, 2e8, -3e8, 6e8, 175))
        ]
        data = {"company": {"stock_name": "검증기업"}, "periods": periods,
                "financial_evidence": [{"name": "부동산 PF 보증금액", "period": "당기", "value": 7e8,
                                        "topic": "우발부채", "location": "PF 보증 주석"}]}
        rows, sources = fallback_opinion(data)
        first, numbers, balance, outlook = rows[0][0][0].rstrip(".").split(". ")
        self.assertIn("흑자로 전환됐으나 영업현금 유출", first)
        self.assertIn("영업활동현금흐름 -2.0억 원 → -3.0억 원", numbers)
        self.assertIn("부채비율은 180.0%에서 175.0%로 낮아졌지만", balance)
        self.assertIn("실제 지급액과 구분", balance)
        self.assertIn("공사대금 회수가 개선돼", outlook)
        self.assertIn("PF 보증 주석", [source["label"] for source in sources])

    @patch("src.report_sections.OpenAI")
    def test_missing_filing_evidence_stays_a_disclosed_narrative_fallback(self, client):
        data = {"periods": [{"receipt": "", "current": {}}]}
        result = report_sections(data, {}, None, live_report=True)
        self.assertTrue(result["_fallback"])
        self.assertEqual(result["_errors"]["industry"], "사업보고서 근거 부족")
        self.assertNotIn("industry", result)
        client.assert_not_called()

    @patch.dict(os.environ,{"OPENAI_API_KEY":"test","REPORT_AI_REVIEW":"1"})
    @patch("src.ai_analysis.OpenAI",side_effect=OpenAIError("test"))
    def test_failure_uses_single_cached_report(self, client):
        sample.cache_clear()
        try:
            html = sample()
            self.assertIn("공시 수치 기반 분석",html)
            self.assertIs(html,sample())
            client.assert_called_once()
        finally:
            sample.cache_clear()
