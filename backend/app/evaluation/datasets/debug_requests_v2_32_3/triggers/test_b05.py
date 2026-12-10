import requests
from requests.adapters import HTTPAdapter


class FakeRaw:
    """The few attributes of a urllib3 response that HTTPAdapter.build_response reads (no network)."""

    def __init__(self, body, headers):
        self.status = 200
        self.reason = "OK"
        self.headers = headers
        self._body = body

    def stream(self, chunk_size, decode_content=True):
        yield self._body


def test_text_uses_the_declared_charset():
    request = requests.Request("GET", "http://example.com/").prepare()
    raw = FakeRaw("café".encode("utf-8"), {"Content-Type": "text/html; charset=utf-8"})
    response = HTTPAdapter().build_response(request, raw)
    assert response.text == "café"
