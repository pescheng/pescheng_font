"""Pescheng Font desktop app: the same interface as the web version, served by a tiny local
server that runs the full engine (HarfBuzz self-test, pathops, hinting…).

    python -m kurdifont.app        (or KurdiFont.exe)
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .legacy import convert_docx
from . import naming
from .webapi import convert_api

_NAMES_LOCK = threading.Lock()

UI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui.html")


class Handler(BaseHTTPRequestHandler):
    server_version = "PeschengFont"

    def log_message(self, *a):
        pass

    def _send(self, code, body: bytes, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            with open(UI, "rb") as f:
                self._send(200, f.read(), "text/html; charset=utf-8")
        else:
            self._send(404, b"{}")

    def do_POST(self):
        # only accept requests from our own page
        origin = self.headers.get("Origin")
        if origin and not origin.startswith(("http://127.0.0.1", "http://localhost")):
            self._send(403, b"{}")
            return
        n = int(self.headers.get("Content-Length", 0))
        data = json.loads(self.rfile.read(n) or b"{}")
        work = tempfile.mkdtemp(prefix="kurdifont-")
        try:
            if self.path == "/api/convert":
                ext = ".otf" if data["name"].lower().endswith(".otf") else ".ttf"
                src = os.path.join(work, "input" + ext)
                with open(src, "wb") as f:
                    f.write(base64.b64decode(data["font"]))
                donor = ""
                if data.get("donor"):
                    donor = os.path.join(work, "donor.ttf")
                    with open(donor, "wb") as f:
                        f.write(base64.b64decode(data["donor"]))
                with _NAMES_LOCK:      # Pescheng numbering lives in the user's settings
                    data["opts"]["numbering"] = naming.load_store()
                    r = convert_api(data["opts"], src, data["name"], donor,
                                    os.path.join(work, "out"), selftest=True)
                    if "error" not in r:
                        naming.save_store(r["numbering"])
                if "error" in r:
                    out = {"error": r["error"]}
                else:
                    files = {}
                    for k, p in r.pop("paths").items():
                        if k == "css":
                            files[k] = open(p, encoding="utf-8").read()
                        else:
                            files[k] = base64.b64encode(open(p, "rb").read()).decode()
                    out = {"r": r, "files": files}
            elif self.path == "/api/names":
                with _NAMES_LOCK:
                    if data.get("reset"):
                        naming.save_store({})
                    out = {"numbering": naming.load_store()}
            elif self.path == "/api/docx":
                src, dst = os.path.join(work, "in.docx"), os.path.join(work, "out.docx")
                with open(src, "wb") as f:
                    f.write(base64.b64decode(data["data"]))
                s = convert_docx(src, dst, data.get("enc") or None, data.get("font", ""))
                out = {"s": s, "data": base64.b64encode(open(dst, "rb").read()).decode()}
            else:
                self._send(404, b"{}")
                return
            self._send(200, json.dumps(out).encode())
        except Exception as e:
            self._send(200, json.dumps({"error": f"{type(e).__name__}: {e}"}).encode())
        finally:
            shutil.rmtree(work, ignore_errors=True)


def _open_app_window(url: str):
    """Open the interface in an app-style window (Edge/Chrome) or the browser."""
    candidates = []
    if sys.platform.startswith("win"):
        pf = [os.environ.get(k, "") for k in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA")]
        for base in pf:
            candidates += [os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"),
                           os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")]
    elif sys.platform == "darwin":
        candidates += ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                       "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]
    else:
        candidates += [shutil.which(n) or "" for n in ("google-chrome", "chromium", "microsoft-edge")]
    for exe in candidates:
        if exe and os.path.exists(exe):
            try:
                subprocess.Popen([exe, f"--app={url}", "--window-size=1280,900"])
                return
            except OSError:
                pass
    webbrowser.open(url)


def serve(port: int = 0, open_window: bool = True):
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    print(f"Pescheng Font: {url}   (Ctrl+C to quit)")
    if open_window:
        threading.Timer(0.4, _open_app_window, args=(url,)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return httpd


def main():
    serve(int(os.environ.get("KURDIFONT_PORT", "0")),
          open_window=os.environ.get("KURDIFONT_NO_WINDOW") != "1")


if __name__ == "__main__":
    main()
