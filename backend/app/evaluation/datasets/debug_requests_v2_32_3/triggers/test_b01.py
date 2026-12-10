from requests.utils import unquote_unreserved


def test_tilde_escape_is_decoded():
    assert unquote_unreserved("http://example.com/%7Euser/a%2Fb") == "http://example.com/~user/a%2Fb"
