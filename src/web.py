"""Local corporate research web app."""
import json
import re
import webbrowser
from datetime import date
from functools import lru_cache
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from unicodedata import normalize
from urllib.parse import parse_qs, urlsplit

from .disclosures import companies, report
from .pdf_export import export_pdf
from .report import ROOT, env, render


company_list_lock = Lock()


def search_key(text):
    return "".join(normalize("NFKC", text).casefold().split())


def company_matches(query):
    with company_list_lock:
        directory = companies(date.today())
    matches = []
    for name, code, stock in directory:
        key = search_key(name)
        if query in key or code.startswith(query) or (stock and stock.startswith(query)):
            exact = query in (key, code, stock)
            prefix = key.startswith(query) or bool(stock and stock.startswith(query))
            matches.append((name, code, stock, exact, prefix))
    matches.sort(key=lambda row: (not row[3], not row[4], not row[2], len(row[0]), row[0], row[1]))
    return matches


@lru_cache(maxsize=24)
def live(code, day):
    return render(report(code,day),live_report=True)


@lru_cache(maxsize=1)
def sample():
    return render(json.loads((ROOT/"data/kakao.json").read_text(encoding="utf8")))


def search_page(body, *, is_home=False, has_error=False):
    css = (ROOT/"static/report.css").read_text(encoding="utf8")
    return env.get_template("search.html").render(css=css, body=body, is_home=is_home, has_error=has_error)


class Handler(BaseHTTPRequestHandler):
    def send_content(self, status, content_type, payload):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def suggestions(self, query):
        key = search_key(query)
        try:
            matches = company_matches(key)[:8] if key and len(query) <= 100 else []
            response = {"companies": [
                {"name": name, "code": code, "stock": stock}
                for name, code, stock, _, _ in matches
            ]}
            status = 200
        except ValueError as exc:
            status, response = 503, {"message": str(exc)}
        except Exception:
            status, response = 502, {"message": "기업 후보를 불러올 수 없습니다. 잠시 후 다시 검색해 주세요."}
        self.send_content(status, "application/json; charset=utf-8",
                          json.dumps(response, ensure_ascii=False).encode("utf8"))

    def do_GET(self):
        url = urlsplit(self.path)
        args = parse_qs(url.query)
        if url.path == "/static/company-search.js":
            self.send_content(200, "text/javascript; charset=utf-8",
                              (ROOT / "static/company-search.js").read_bytes())
            return
        if url.path == "/suggest":
            self.suggestions(args.get("q", [""])[0])
            return
        status = 200
        try:
            if url.path == "/pdf":
                code = args.get("code",[""])[0]
                if code and not re.fullmatch(r"\d{8}",code):
                    raise ValueError("기업 고유번호를 확인해 주세요.")
                document = live(code,date.today()) if code else sample()
                pdf = export_pdf(document)
                self.send_response(200)
                self.send_header("Content-Type","application/pdf")
                self.send_header("Content-Disposition",f'attachment; filename="financial-report-{code or "00258801"}.pdf"')
                self.send_header("Content-Length",str(len(pdf)))
                self.end_headers()
                self.wfile.write(pdf)
                return
            if url.path == "/":
                page = search_page('<a class="sample-link" href="/sample">카카오 예시 보고서 보기 ↗</a>', is_home=True)
            elif url.path == "/sample":
                page = sample()
            elif url.path == "/search":
                query = args.get("q", [""])[0].strip()
                key = search_key(query)
                if not key or len(query)>100:
                    raise ValueError("기업명이나 종목코드를 입력해 주세요.")
                hits = company_matches(key)
                exact = [row for row in hits if row[3]]
                if len(exact) == 1 or len(hits) == 1:
                    code = (exact or hits)[0][1]
                    self.send_response(303)
                    self.send_header("Location", f"/report?code={code}")
                    self.end_headers()
                    return
                links = "".join(f'<a class="candidate" href="/report?code={code}">{escape(name)}　{escape(stock) or "비상장"} · {code}</a>' for name,code,stock,_,_ in hits[:50])
                page = search_page(f'<h2>{escape(query)} · 검색 결과 {len(hits)}건</h2>'+ (links or "일치하는 기업이 없습니다. 기업명이나 종목코드를 확인해 다시 검색하세요.") + ("<p>상위 50건입니다. 기업명을 더 입력해 주세요.</p>" if len(hits)>50 else ""))
            elif url.path == "/report":
                code = args.get("code",[""])[0]
                if not re.fullmatch(r"\d{8}",code):
                    raise ValueError("기업 검색 결과에서 기업을 선택해 주세요.")
                page = live(code,date.today())
            else:
                status,page = 404,search_page("페이지를 찾을 수 없습니다.", has_error=True)
        except ValueError as exc:
            status,page = 400,search_page(escape(str(exc)), has_error=True)
        except Exception:
            status,page = 502,search_page("공시 자료를 처리할 수 없습니다. 잠시 후 다시 조회해 주세요.", has_error=True)
        self.send_content(status, "text/html; charset=utf-8", page.encode("utf8"))


def serve(port, open_browser=False):
    with ThreadingHTTPServer(("127.0.0.1",port),Handler) as server:
        url = f"http://127.0.0.1:{server.server_port}"
        print(url,flush=True)
        if open_browser:
            webbrowser.open(url)
        server.serve_forever()
