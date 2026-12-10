import requests


def test_none_header_removes_the_session_default():
    session = requests.Session()
    request = requests.Request("GET", "http://example.com/", headers={"Accept-Encoding": None})
    prepared = session.prepare_request(request)
    assert "Accept-Encoding" not in prepared.headers
