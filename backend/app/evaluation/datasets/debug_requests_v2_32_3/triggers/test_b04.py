import requests


def test_basic_auth_header_matches_curl():
    prepared = requests.Request("GET", "http://example.com/", auth=("user", "pass")).prepare()
    assert prepared.headers["Authorization"] == "Basic dXNlcjpwYXNz"  # base64("user:pass")
