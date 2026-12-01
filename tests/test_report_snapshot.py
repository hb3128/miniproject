import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from io import BytesIO
from threading import Barrier
from unittest.mock import Mock, patch
from urllib.parse import unquote

from src import web


class ReportSnapshotTests(unittest.TestCase):
    def setUp(self):
        for state in (web.report_documents, web.complete_reports, web.report_jobs):
            state.clear()
            self.addCleanup(state.clear)

    def test_failed_analysis_is_retried_and_old_pdf_keeps_original_text(self):
        day = date(2026, 12, 1)
        original = '<section data-analysis-mode="fallback">original</section>'
        fresh = '<section>fresh</section>'
        with patch.object(web, 'report', return_value={}), \
             patch.object(web, 'render', side_effect=[original, fresh]) as render, \
             patch.object(web, 'export_pdf', side_effect=lambda html: html.encode()) as pdf:
            first = web.live('00126380', day, b'v1')
            second = web.live('00126380', day, b'v1')
            self.assertIsNot(first, second)
            self.assertIs(web.report_documents[first.snapshot_id], first)
            self.assertEqual(first.download(), original.encode())
            self.assertEqual(first.download(), original.encode())
            self.assertEqual(second.download(), fresh.encode())
            self.assertEqual(render.call_count, 2)
            self.assertEqual(pdf.call_count, 2)

    def test_reuse_depends_on_current_filing_inputs_and_config(self):
        day = date(2026, 12, 1)
        old = {'scope': '연결', 'periods': [{'receipt': '20260301000001'}]}
        new = {'scope': '별도', 'periods': [{'receipt': '20261201000001'}]}
        with patch.object(web, 'report', side_effect=[old, old.copy(), new, new]), \
             patch.object(web, 'render', return_value='<section>verified</section>') as render:
            first = web.live('00126380', day, b'v1')
            self.assertIs(web.live('00126380', day, b'v1'), first)
            corrected = web.live('00126380', day, b'v1')
            self.assertIsNot(corrected, first)
            self.assertIsNot(web.live('00126380', day, b'v2'), corrected)
            self.assertEqual(render.call_count, 3)

    def test_concurrent_downloads_share_one_conversion_and_failure_can_retry(self):
        document = web.ReportDocument('00126380', 'snapshot', 'same HTML')
        ready = Barrier(2)
        def download():
            ready.wait(timeout=3)
            return document.download()
        with patch.object(web, 'export_pdf', side_effect=[OSError('failed'), b'pdf']) as export:
            with self.assertRaises(OSError):
                document.download()
            with ThreadPoolExecutor(max_workers=2) as executor:
                results = list(executor.map(lambda _: download(), range(2)))
            self.assertEqual(results, [b'pdf', b'pdf'])
            self.assertEqual(export.call_count, 2)

    def test_download_route_uses_the_open_report_and_rejects_another_company(self):
        first = web.ReportDocument("00126380", "first", "<h1>삼성전자</h1>")
        second = web.ReportDocument("00164478", "second", "<h1>현대건설</h1>")
        web.report_documents.update(first=first, second=second)
        with patch.object(web, "live") as live, \
             patch.object(web, "export_pdf", side_effect=lambda html: html.encode()):
            for doc, name in ((first, "삼성전자"), (second, "현대건설"), (first, "삼성전자")):
                response = self.download_request(f"code={doc.code}&snapshot={doc.snapshot_id}")
                response.send_response.assert_called_once_with(200)
                headers = dict(call.args for call in response.send_header.call_args_list)
                self.assertIn(f"{name}_기업분석보고서.pdf", unquote(headers["Content-Disposition"]))
                self.assertEqual(response.wfile.getvalue(), doc.html.encode())
            mismatch = self.download_request(f"code={second.code}&snapshot={first.snapshot_id}")
            mismatch.send_response.assert_called_once_with(400)
            live.assert_not_called()

    def download_request(self, query):
        handler = web.Handler.__new__(web.Handler)
        handler.path = f"/pdf?{query}"
        handler.wfile = BytesIO()
        handler.send_response = Mock()
        handler.send_header = Mock()
        handler.end_headers = Mock()
        handler.do_GET()
        return handler
