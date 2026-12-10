import requests


def test_session_prepares_a_request_with_an_extra_header():
    session = requests.Session()
    prepared = session.prepare_request(requests.Request("GET", "http://example.com/", headers={"X-Trace": "1"}))
    assert prepared.headers["X-Trace"] == "1"
