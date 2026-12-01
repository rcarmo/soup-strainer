import codecs
from pathlib import Path
import http.server
import io
import importlib.util
import threading

import pytest


_SPEC = importlib.util.spec_from_file_location(
    "soup_strainer_demo", Path(__file__).parents[1] / "demo.py"
)
assert _SPEC is not None and _SPEC.loader is not None
demo = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(demo)


@pytest.fixture
def charset_server():
    class CharsetHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            payload = "Zażółć gęślą jaźń".encode("iso-8859-2")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=iso-8859-2")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), CharsetHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/article"
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_fetch_honours_http_content_type_charset(monkeypatch):
    payload = "Żółć zażółć gęślą jaźń".encode("iso-8859-2")

    class Response(io.BytesIO):
        headers = {"Content-Type": "text/html; charset=ISO-8859-2"}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.close()

    response = Response(payload)
    from email.message import Message

    response.headers = Message()
    response.headers["Content-Type"] = "text/html; charset=ISO-8859-2"
    observed = {}

    def open_url(request, timeout):
        observed["timeout"] = timeout
        return response

    monkeypatch.setattr(demo, "urlopen", open_url)

    assert demo.fetch("https://example.test/article") == "Żółć zażółć gęślą jaźń"
    assert observed["timeout"] == demo.TIMEOUT


def test_transport_latin1_uses_html_windows_1252_mapping():
    payload = b'Quote: \x93caf\xe9\x94'

    assert demo._decode_transport(payload, "iso-8859-1") == 'Quote: “café”'


def test_transport_unknown_or_non_text_codecs_fall_back_to_byte_sniffing():
    payload = b"ascii with byte \xff"

    assert demo._decode_transport(payload, "unknown-label") is payload
    assert demo._decode_transport(payload, "base64") is payload
    assert demo._decode_transport(b"A\x80", "x-user-defined") == "A\uf780"
    assert set(demo._decode_transport(b"A\x1b$)C", "iso-2022-kr")) == {"�"}


def test_fetch_preserves_bom_over_transport_charset(monkeypatch):
    payload = codecs.BOM_UTF8 + "café".encode("utf-8")

    class Response(io.BytesIO):
        def __init__(self):
            super().__init__(payload)
            from email.message import Message

            self.headers = Message()
            self.headers["Content-Type"] = "text/html; charset=iso-8859-1"

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.close()

    monkeypatch.setattr(demo, "urlopen", lambda request, timeout: Response())

    assert demo.fetch("https://example.test/bom") == payload


def test_fetch_from_real_local_http_server_uses_declared_charset(charset_server):
    assert demo.fetch(charset_server) == "Zażółć gęślą jaźń"


def test_main_reports_short_http_body_without_traceback(monkeypatch, capsys):
    from http.client import IncompleteRead

    monkeypatch.setattr("sys.argv", ["demo.py", "https://example.test/article"])
    monkeypatch.setattr(
        demo, "fetch", lambda source: (_ for _ in ()).throw(IncompleteRead(b"short", 20))
    )

    assert demo.main() == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("error: ")
    assert "Traceback" not in captured.err


def test_main_reports_file_errors_without_traceback(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["demo.py", "/missing/soup-strainer-page.html"])

    assert demo.main() == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("error: ")
    assert "Traceback" not in captured.err
