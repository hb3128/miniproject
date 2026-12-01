"""Local corporate research web app."""
import json
import os
import re
import socket
import webbrowser
from collections import OrderedDict
from concurrent.futures import Future
from datetime import date
from errno import EADDRINUSE
from functools import lru_cache
from hashlib import sha256
from html import escape
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from tempfile import NamedTemporaryFile
from threading import Lock, Thread
from unicodedata import normalize
from urllib.parse import parse_qs, quote, urlsplit
from urllib.request import urlopen
from uuid import uuid4

from bs4 import BeautifulSoup, SoupStrainer
from dotenv import load_dotenv

from .disclosures import companies, report
from .pdf_export import export_pdf
from .report import ROOT, env, render


company_list_lock = Lock()
VERSION_PATH = "/__app_version"
REPORT_HISTORY_SIZE = 32
report_lock = Lock()
report_jobs = {}
report_documents = OrderedDict()
complete_reports = OrderedDict()


class LocalServer(ThreadingHTTPServer):
    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.allow_reuse_address = False
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def search_key(text):
    return "".join(normalize("NFKC", text).casefold().split())


@lru_cache(maxsize=1)
def company_index(day):
    cache = ROOT / "output" / "cache" / "company-directory.json"
    try:
        stored_day, directory = json.loads(cache.read_text(encoding="utf8"))
    except (OSError, ValueError):
        stored_day = None
    if stored_day != day.isoformat() or not isinstance(directory, list) or not directory:
        directory = companies(day)
        temporary = None
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=cache.parent, delete=False, mode="w", encoding="utf8") as file:
                temporary = file.name
                json.dump((day.isoformat(), directory), file, ensure_ascii=False)
            os.replace(temporary, cache)
            temporary = None
        except OSError:
            pass  # The in-memory index can still serve requests.
        finally:
            if temporary is not None:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass
    return [(name, code, stock, search_key(name)) for name, code, stock in directory]


def current_index():
    with company_list_lock:
        return company_index(date.today())


def warm_index():
    try:
        current_index()
    except Exception:
        pass  # A search retries the download and reports errors through the normal route.


def company_matches(query):
    matches = []
    for name, code, stock, key in current_index():
        if query in key or code.startswith(query) or (stock and stock.startswith(query)):
            exact = query in (key, code, stock)
            prefix = key.startswith(query) or bool(stock and stock.startswith(query))
            matches.append((name, code, stock, exact, prefix))
    matches.sort(key=lambda row: (not row[3], not row[4], not row[2], len(row[0]), row[0], row[1]))
    return matches


class ReportDocument:
    def __init__(self, code, snapshot_id, html):
        self.code = code
        self.snapshot_id = snapshot_id
        self.html = html
        self.pdf = None
        self.pdf_lock = Lock()

    def download(self):
        with self.pdf_lock:
            if self.pdf is None:
                self.pdf = export_pdf(self.html)
            return self.pdf


def live(code, day, version):
    load_dotenv()
    settings = (os.getenv("REPORT_AI_REVIEW", "1"), os.getenv("OPENAI_DEFAULT_MODEL") or "gpt-4o-mini",
                bool(os.getenv("OPENAI_API_KEY")), os.getenv("OPENAI_BASE_URL"))
    key = (code, day, version, settings)
    with report_lock:
        existing = report_jobs.get(key)
        if existing is None:
            job = report_jobs[key] = Future()
    if existing is not None:
        return existing.result()

    try:
        # Recheck the DART inputs, including scope and filing receipts, before reusing analysis.
        data = report(code, day)
        with report_lock:
            previous = complete_reports.get(code)
        if previous is not None and previous[:2] == (key, data):
            document = previous[2]
        else:
            snapshot_id = uuid4().hex
            html = render(data, live_report=True, download_url=f"/pdf?code={code}&snapshot={snapshot_id}")
            document = ReportDocument(code, snapshot_id, html)
        with report_lock:
            if 'data-analysis-mode="fallback"' not in document.html:
                complete_reports[code] = (key, data, document)
                complete_reports.move_to_end(code)
                if len(complete_reports) > REPORT_HISTORY_SIZE:
                    complete_reports.popitem(last=False)
            report_documents[document.snapshot_id] = document
            report_documents.move_to_end(document.snapshot_id)
            if len(report_documents) > REPORT_HISTORY_SIZE:
                report_documents.popitem(last=False)
        job.set_result(document)
        return document
    except Exception as error:
        job.set_exception(error)
        raise
    finally:
        with report_lock:
            del report_jobs[key]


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
        if content_type.startswith("text/html") or self.path == VERSION_PATH:
            self.send_header("Cache-Control", "no-store")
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
        args = parse_qs(url.query, keep_blank_values=True)
        if url.path == VERSION_PATH:
            self.send_content(200, "text/plain; charset=ascii", self.server.source_version)
            return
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
                snapshot_id = args.get("snapshot", [""])[0]
                if "snapshot" in args:
                    with report_lock:
                        document = report_documents.get(snapshot_id)
                        if document is not None and document.code == code:
                            report_documents.move_to_end(snapshot_id)
                        else:
                            document = None
                    if document is None:
                        raise ValueError("열어 둔 보고서가 만료됐습니다. 보고서를 다시 열고 다운로드해 주세요.")
                elif code:
                    document = live(code, date.today(), source_version())
                else:
                    document = None
                html = document.html if document else sample()
                heading = BeautifulSoup(html, "html.parser", parse_only=SoupStrainer("h1")).h1
                name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "_", heading.get_text())
                filename = quote(f"{name}_기업분석보고서.pdf", safe="")
                pdf = document.download() if document else export_pdf(html)
                self.send_response(200)
                self.send_header("Content-Type","application/pdf")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Disposition", f"""attachment; filename="report.pdf"; filename*=UTF-8''{filename}""")
                self.send_header("Content-Length",str(len(pdf)))
                self.end_headers()
                try:
                    self.wfile.write(pdf)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass
                return
            if url.path == "/":
                page = search_page("", is_home=True)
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
                page = live(code, date.today(), source_version()).html
            else:
                status,page = 404,search_page("페이지를 찾을 수 없습니다.", has_error=True)
        except ValueError as exc:
            status,page = 400,search_page(escape(str(exc)), has_error=True)
        except Exception:
            status,page = 502,search_page("공시 자료를 처리할 수 없습니다. 잠시 후 다시 조회해 주세요.", has_error=True)
        self.send_content(status, "text/html; charset=utf-8", page.encode("utf8"))


def source_version():
    digest = sha256(str(ROOT).casefold().encode("utf-8"))
    paths = [ROOT / name for name in ("main.py", "재무비율.txt", "산업별 분석가이드라인.md", "재무분석 가이드라인.md")]
    for directory, pattern in (("src", "*.py"), ("templates", "*.html"), ("static", "*")):
        paths.extend(path for path in (ROOT / directory).glob(pattern) if path.is_file())
    for path in sorted(paths):
        if path.is_file():
            digest.update(path.relative_to(ROOT).as_posix().encode("utf-8"))
            digest.update(sha256(path.read_bytes()).digest())
    return digest.hexdigest().encode("ascii")


def matching_server(url, version):
    try:
        with urlopen(url.rstrip("/") + VERSION_PATH, timeout=1) as response:
            return response.read(len(version) + 1) == version
    except (OSError, HTTPException):
        return False


def serve(port, open_browser=False):
    version = source_version()
    ports = [port]
    if open_browser and port:
        ports.extend(range(port + 1, min(port + 10, 65536)))
        ports.append(0)
    for candidate in ports:
        try:
            server = LocalServer(("127.0.0.1", candidate), Handler)
        except OSError as error:
            if not open_browser or not candidate or (
                error.errno != EADDRINUSE and getattr(error, "winerror", None) not in (10048, 10013)
            ):
                raise
            url = f"http://127.0.0.1:{candidate}/"
            if matching_server(url, version):
                print(url, flush=True)
                webbrowser.open(url)
                return
        else:
            break
    with server:
        Thread(target=warm_index, daemon=True).start()
        server.source_version = version
        url = f"http://127.0.0.1:{server.server_port}"
        print(url,flush=True)
        if open_browser:
            webbrowser.open(url)
        server.serve_forever()
