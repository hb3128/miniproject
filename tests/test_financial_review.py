import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from openai import OpenAIError

from src.ai_analysis import AREAS, financial_review, validate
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

    @patch.dict(os.environ,{"OPENAI_API_KEY":"test","REPORT_AI_REVIEW":"1"})
    @patch("src.ai_analysis.OpenAI",side_effect=OpenAIError("test"))
    def test_failure_uses_single_cached_report(self, client):
        sample.cache_clear()
        try:
            html = sample()
            self.assertIn("Python 규칙 기반 분석",html)
            self.assertIs(html,sample())
            client.assert_called_once()
        finally:
            sample.cache_clear()
