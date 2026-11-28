import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory


def export_pdf(html):
    browsers = [shutil.which("chromium"), shutil.which("google-chrome")]
    for root in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        base = Path(os.environ.get(root, ""))
        browsers.extend([base/"Microsoft/Edge/Application/msedge.exe",
                         base/"Google/Chrome/Application/chrome.exe"])
    browser = next((p for p in browsers if p and Path(p).is_file()), None)
    if not browser:
        raise ValueError("PDF 생성용 브라우저를 찾을 수 없습니다. 보고서에서 인쇄를 선택해 PDF로 저장하세요.")
    with TemporaryDirectory() as directory:
        folder = Path(directory)
        source, target = folder/"report.html", folder/"report.pdf"
        source.write_text(html, encoding="utf8")
        subprocess.run([str(browser), "--headless", "--disable-gpu", "--no-first-run",
                        "--no-pdf-header-footer", f"--user-data-dir={folder/'profile'}",
                        f"--print-to-pdf={target}", source.as_uri()],check=True,timeout=65,
                       stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        return target.read_bytes()
