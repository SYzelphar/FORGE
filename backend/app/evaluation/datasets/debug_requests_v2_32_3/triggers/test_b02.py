from requests.structures import CaseInsensitiveDict


def test_header_lookup_ignores_case():
    headers = CaseInsensitiveDict()
    headers["Content-Type"] = "application/json"
    assert headers["content-type"] == "application/json"
