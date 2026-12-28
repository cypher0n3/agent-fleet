"""Tests of the live load reading.

Cite R-FLEET-145 and docs/specs/backend-capacity.md#counting-use: unreadable is `unknown`, never `0`, and Ollama's
loaded models are never requests in flight.
"""

import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from .backend_support import backend_load

PROM = {"load": {"type": "prometheus", "path": "/metrics", "metric": "requests_processing"},
        "endpoint": "http://h.example:1/"}
OLLAMA = {"load": {"type": "ollama_ps", "path": "/api/ps"}, "endpoint": "http://h.example:1"}


def serving(text):
    """Return a fetch that serves `text`."""
    return lambda url, timeout: text


def failing(error):
    """Return a fetch that fails."""
    def fetch(url, timeout):
        raise error
    return fetch


class Reading(unittest.TestCase):
    """What a page says."""

    def read(self, entry, text):
        """Read the entry from a served page."""
        return backend_load.read(entry, 3, serving(text))

    def test_prometheus_in_flight_with_and_without_labels(self):
        for text in ("# HELP x\nrequests_processing 3\n", 'requests_processing{slot="0"} 3.0\n'):
            with self.subTest(text):
                self.assertEqual(self.read(PROM, text).in_flight, 3)
        self.assertEqual(self.read(PROM, "requests_processing 0\n").in_flight, 0)

    def test_a_missing_or_bad_gauge_is_unknown_and_not_zero(self):
        for text in ("other 4\n", "requests_processing NaN\n", "requests_processing +Inf\n",
                     "requests_processing -1\n", "requests_processing 1e\n", ""):
            with self.subTest(text):
                self.assertIsNone(self.read(PROM, text).in_flight)

    def test_the_url_joins_the_endpoint_and_the_path_once(self):
        seen = []
        backend_load.read(PROM, 5, lambda url, timeout: seen.append((url, timeout)) or "")
        self.assertEqual(seen, [("http://h.example:1/metrics", 5)])

    def test_ollama_reports_models_loaded_and_never_in_flight(self):
        found = self.read(OLLAMA, '{"models": [{"name": "a"}, {"name": "b"}]}')
        self.assertEqual((found.in_flight, found.models_loaded), (None, 2))
        self.assertEqual(found.text(4), "load unknown (2 models loaded)")
        self.assertEqual(found.record(), {"in_flight": "unknown", "models_loaded": 2})

    def test_an_unparsable_ollama_page_is_unknown(self):
        for text in ("nope", "[]", '{"models": 3}'):
            with self.subTest(text):
                self.assertEqual(self.read(OLLAMA, text), backend_load.Load())

    def test_a_failed_read_or_no_load_setting_is_unknown(self):
        for error in (OSError("down"), ValueError("bad url")):
            with self.subTest(error):
                self.assertEqual(backend_load.read(PROM, 1, failing(error)), backend_load.Load())
        self.assertEqual(backend_load.read({"endpoint": "http://h"}, 1, serving("x")), backend_load.Load())

    def test_the_wording_and_the_record(self):
        found = backend_load.Load(in_flight=3)
        self.assertEqual((found.text(4), found.record()), ("load 3 of 4", {"in_flight": 3}))
        self.assertEqual(backend_load.Load().text(4), "load unknown")
        self.assertEqual(backend_load.Load().record(), {"in_flight": "unknown"})


def _answer(handler):
    """Answer a request with the metrics page, or a 404."""
    body = b"requests_processing 2\n" if handler.path == "/metrics" else b""
    handler.send_response(200 if body else 404)
    handler.end_headers()
    handler.wfile.write(body)


Page = type("Page", (BaseHTTPRequestHandler,), {"do_GET": _answer, "log_message": lambda *args: None})


class RealFetch(unittest.TestCase):
    """The real fetch against a local server."""

    def test_it_reads_a_page_and_refuses_a_non_http_address(self):
        server = HTTPServer(("127.0.0.1", 0), Page)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        self.assertEqual(backend_load.read({"endpoint": base, **{"load": PROM["load"]}}, 3).in_flight, 2)
        self.assertEqual(backend_load.read({"endpoint": base, "load": {**PROM["load"], "path": "/none"}}, 3),
                         backend_load.Load())
        with self.assertRaises(OSError):
            backend_load.urllib_fetch("file:///etc/passwd", 1)
