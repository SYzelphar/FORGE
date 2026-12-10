from requests.utils import should_bypass_proxies


def test_no_proxy_cidr_range_is_bypassed():
    assert should_bypass_proxies("http://192.168.1.15/status", no_proxy="192.168.1.0/24")
