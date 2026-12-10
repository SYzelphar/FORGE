from requests.models import Response
from requests.structures import CaseInsensitiveDict


def test_link_header_next_page():
    response = Response()
    response.headers = CaseInsensitiveDict({
        "Link": '<https://api.example.com/items?page=2>; rel="next", <https://api.example.com/items?page=5>; rel="last"'
    })
    assert response.links["next"]["url"] == "https://api.example.com/items?page=2"
