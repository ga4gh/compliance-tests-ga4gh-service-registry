from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import xml.etree.ElementTree as ET

import pytest

from registry_compliance.__main__ import junit
from registry_compliance.transport import Transport, Unavailable
from test_specification import SERVICE, INFO, T
from test_suite import Fixture, run, response


@contextmanager
def server(handler):
    httpd = ThreadingHTTPServer(("127.0.0.1",0),handler)
    th = threading.Thread(target=httpd.serve_forever, daemon=True)
    th.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_port}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        th.join()


class Handler(BaseHTTPRequestHandler):
    seen = []
    def do_GET(self):
        self.seen.append(self.path)
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/target")
            self.end_headers()
            return
        if self.path == "/huge":
            self.send_response(200)
            self.send_header("Content-Type","application/json")
            self.end_headers()
            self.wfile.write(b"x"*1024)
            return
        status = 200
        if self.path == "/service-info":
            body = INFO
        elif self.path == "/services":
            body = [SERVICE]
        elif self.path == "/services/types":
            body = [T]
        elif self.path == "/services/org.example.drs":
            body = SERVICE
        else:
            body = {"status":404,"title":"Not found"}
            status = 404
        self.send_response(status)
        self.send_header("Content-Type","application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())
    def log_message(self,*args):
        pass


def test_transport_budget_redirect_and_body():
    Handler.seen.clear()
    with server(Handler) as url:
        t = Transport(url,max_requests=2,max_bytes=100)
        assert t.get("/redirect").status == 302
        assert "/target" not in Handler.seen
        with pytest.raises(Unavailable,match="byte limit"):
            t.get("/huge")
        with pytest.raises(Unavailable, match="budget"):
            t.get("/services")
        assert t.count == 2


@pytest.mark.parametrize("url", ["ftp://example.org","https://u:p@example.org",
    "https://example.org?q=x","https://example.org#x","https://", "not a URL"])
def test_invalid_base_url(url):
    with pytest.raises(ValueError):
        Transport(url)


def test_token_only_https():
    with pytest.raises(ValueError):
        Transport("http://localhost",token="secret")


def test_transport_relative_paths():
    t = Transport("https://example.org")
    with pytest.raises(ValueError):
        t.get("//other")
    assert t.count == 0


def test_cli_offline_end_to_end(tmp_path):
    with server(Handler) as url:
        out = tmp_path/"report.json"
        xml = tmp_path/"junit.xml"
        env = {k:v for k,v in os.environ.items() if k != "GA4GH_REGISTRY_TOKEN"}
        p = subprocess.run([sys.executable,"-m","registry_compliance","--base-url",url,
                            "--output",str(out),"--junit",str(xml)],
                            env=env,text=True,capture_output=True,timeout=30)
        assert p.returncode == 0, p.stderr
        doc = json.loads(out.read_text())
        assert doc["outcome"] == "PASS"
        assert doc["base_url"] == url
        assert doc["requests"] == 5
        root = ET.parse(xml).getroot()
        assert root.find("testsuite").attrib["failures"] == "0"


def test_junit_marks_core_failure_and_skips_extension():
    fixture = Fixture({"/services/org.example.missing":response({"status":404,"error":"Not Found"},404),
                       "/services?type=org.ga4gh%3Adrs%3A1.2.0":response([])})
    doc = run(fixture,planet=True)
    root = ET.fromstring(junit(doc))
    assert root.find("./testsuite[@name='core']").attrib["failures"] == "1"
    assert root.find("./testsuite[@name='extension']").attrib["failures"] == "0"
    assert root.find("./testsuite[@name='extension']").attrib["skipped"] == "1"
