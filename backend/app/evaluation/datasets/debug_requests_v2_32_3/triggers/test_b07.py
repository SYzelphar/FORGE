import requests
from requests.adapters import BaseAdapter
from requests.models import Response
from requests.structures import CaseInsensitiveDict


class RedirectOnceAdapter(BaseAdapter):
    """Answers the first request with 303 See Other and the next with 200, recording each method (no network)."""

    def __init__(self):
        super().__init__()
        self.methods = []

    def send(self, request, **kwargs):
        self.methods.append(request.method)
        response = Response()
        response.request = request
        response.url = request.url
        if len(self.methods) == 1:
            response.status_code = 303
            response.headers = CaseInsensitiveDict({"Location": "http://example.com/done"})
        else:
            response.status_code = 200
            response.headers = CaseInsensitiveDict()
        response._content = b""
        response._content_consumed = True
        return response

    def close(self):
        pass


def test_post_answered_with_303_is_followed_with_get():
    adapter = RedirectOnceAdapter()
    session = requests.Session()
    session.mount("http://", adapter)
    session.post("http://example.com/form", data={"name": "x"})
    assert adapter.methods == ["POST", "GET"]
