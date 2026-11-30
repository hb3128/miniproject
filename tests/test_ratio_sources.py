import unittest

from bs4 import BeautifulSoup

from src.analysis import calculate
from src.disclosures import accounts
from src.financial_notes import segment_rows
from src.ratio_sources import (INTEREST, LOANS, OPERATING_INTEREST, PAID_INTEREST, PAYABLE,
                               PURCHASES, TRADE, note_sources, ratio_sources)


def statement(sheet, name, identifier, current, previous=None, **metadata):
    return {
        "sj_div": sheet, "account_nm": name, "account_id": identifier,
        "thstrm_amount": current, "frmtrm_amount": previous,
        "currency": "KRW", "account_detail": "-", **metadata,
    }


def notes(*groups):
    xml = "<section-2><title>3. 연결재무제표 주석</title>" + "".join(groups) + "</section-2>"
    return note_sources(BeautifulSoup(xml, "html.parser"))


class RatioSourceTests(unittest.TestCase):
    def test_loan_subtotals_and_embedded_leases_use_each_amount_once(self):
        disclosures = notes("""
          <table-group><title>12. 차입금 (연결)</title>
          <p>당기 (단위 : 원)</p>
          <table>
            <tr><td></td><td colspan="2">은행차입금</td><td colspan="2">리스 부채</td><td>합계</td></tr>
            <tr><td>유동성장기차입금</td><td></td><td>27</td><td></td><td>13</td><td>40</td></tr>
            <tr><td>장기차입금</td><td></td><td>75</td><td></td><td>25</td><td>100</td></tr>
          </table></table-group>
        """)
        rows = [
            statement("BS", "단기차입금", "-", 50, 30),
            statement("BS", "유동성장기부채", "ifrs-full_CurrentPortionOfLongtermBorrowings", 60, 45),
            statement("BS", "유동성장기차입금", "ifrs-full_CurrentPortionOfNoncurrentLoansReceived", 40, 30),
            statement("BS", "유동성사채", "ifrs-full_CurrentPortionOfNoncurrentBondsIssued", 20, 15),
            statement("BS", "장기차입금", "-", 100, 80),
            statement("BS", "사채", "-", 20, 15),
            statement("BS", "기타 이자부 금융부채", "-", 4, 3),
        ]
        results = ratio_sources(rows, disclosures)
        current, evidence, _ = results["당기"]
        self.assertEqual(current[LOANS], 196)
        self.assertIn("리스부채 제외", evidence[LOANS])
        self.assertIn("유동성장기차입금 내 리스부채", evidence[LOANS])
        self.assertIn("비유동 장기차입금 내 리스부채", evidence[LOANS])
        self.assertIn("표 1", evidence[LOANS])
        self.assertNotIn(LOANS, results["전기"][0])
        self.assertIn("분리 불가", results["전기"][2][LOANS])

    def test_verified_subaccounts_and_two_period_interest_columns(self):
        disclosures = notes("""
          <table-group><title>5. 매출채권 및 기타채권 (연결)</title>
          <p>당기 (단위 : 천원)</p><table>
             <tr><td></td><td>총장부금액</td><td>장부금액 합계</td></tr>
             <tr><td>유동매출채권</td><td>73</td><td>70</td></tr>
             <tr><td>계약자산</td><td>444</td><td>400</td></tr>
          </table>
          <p>전기 (단위 : 천원)</p><table>
             <tr><td></td><td>총장부금액</td><td>장부금액 합계</td></tr>
             <tr><td>유동매출채권</td><td>50</td><td>45</td></tr>
          </table></table-group>
          <table-group><title>10. 금융수익 및 금융비용 (연결)</title>
          <p>(단위 : 천원)</p><table>
            <tr><td>구분</td><td>당기</td><td>전기</td></tr>
            <tr><td>금융비용</td><td>50</td><td>60</td></tr>
            <tr><td>이자비용</td><td>(7)</td><td>(11)</td></tr>
          </table></table-group>
        """)
        rows = [
            statement("BS", "매출채권 및 기타채권", "ifrs-full_CurrentTradeReceivables", 550000, 440000),
            statement("BS", "매입채무 및 기타채무", "-", 400000, 300000),
            statement("IS", "매출원가", "ifrs-full_CostOfSales", 500000, 600000),
        ]
        source = ratio_sources(rows, disclosures, construction=True)
        current, _, issues = source["당기"]
        self.assertEqual(current[TRADE], 70000)
        self.assertEqual(source["전기"][0][TRADE], 45000)
        self.assertEqual(current["계약자산"], 400000)
        self.assertEqual((current[INTEREST], source["전기"][0][INTEREST]), (7000, 11000))
        self.assertNotIn(PAYABLE, current)
        self.assertIn("계정과목 분리 불가", issues[PAYABLE])
        self.assertIn("업종 특성상 적용 제한", issues[PURCHASES])

    def test_cash_flow_interest_adds_back_only_operating_and_deduplicates_total(self):
        rows = [
            statement("CF", "이자의 지급", "ifrs-full_InterestPaidClassifiedAsOperatingActivities", -12),
            statement("CF", "이자지급(재무)", "-", -8),
            statement("CF", "이자지급액합계", "-", -20),
        ]
        current, _, issues = ratio_sources(rows, None)["당기"]
        self.assertEqual(current[OPERATING_INTEREST], 12)
        self.assertEqual(current[PAID_INTEREST], 20)
        self.assertIn("원천 데이터 수집 실패", issues[INTEREST])
        current["영업활동현금흐름"] = 88
        ratios = calculate(current, {}, {}, days=366, comparable=True)
        self.assertEqual(ratios["현금흐름이자보상배율"]["값"], 5)

    def test_unknown_cash_class_and_explicit_zero_have_distinct_results(self):
        rows = [
            statement("CF", "이자의 지급", "ifrs-full_InterestPaidClassifiedAsOperatingActivities", 0),
            statement("CF", "이자지급", "-", 10),
        ]
        current, _, issues = ratio_sources(rows, notes())["당기"]
        self.assertEqual(current[OPERATING_INTEREST], 0)
        self.assertNotIn(PAID_INTEREST, current)
        self.assertIn("분리 불가", issues[PAID_INTEREST])
        ratios = calculate({"영업이익": 30, INTEREST: 0}, {}, {}, days=365, comparable=True)
        self.assertEqual(ratios["이자보상배율"]["사유"], "이자비용 0 이하")

    def test_statement_uses_direct_ifrs_selling_and_administrative_expense(self):
        rows = [statement("CIS", "판매비와관리비", "ifrs-full_SellingGeneralAndAdministrativeExpense", 99, 55)]
        current, prior, evidence = accounts(rows)
        self.assertEqual((current["판매비와관리비"], prior["판매비와관리비"]), (99, 55))
        self.assertIn("ifrs-full_SellingGeneralAndAdministrativeExpense", evidence["판매비와관리비"])

    def test_segment_mapping_keeps_disclosed_business_columns(self):
        rows = [["", "기업 전체 총계", "기업 전체 총계 합계"],
                ["", "보고부문", "보고부문"],
                ["", "가 부문", "나 부문", "가 부문", "합계"],
                ["매출액", "120", "90", "400", "700"],
                ["영업이익", "20", "(5)", "70", "100"]]
        result = list(segment_rows(rows, 1000, "당기", "주석"))
        self.assertEqual([(row["name"], row["value"]) for row in result],
                         [("가 부문", 120000), ("나 부문", 90000), ("가 부문", 20000), ("나 부문", -5000)])
