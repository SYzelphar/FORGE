import requests


def test_form_body_has_a_content_length():
    prepared = requests.Request("POST", "http://example.com/form", data={"name": "x"}).prepare()
    assert prepared.headers["Content-Length"] == "6"  # len("name=x")
