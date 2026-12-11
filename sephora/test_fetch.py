"""Offline tests for sephora/fetch.py: how a request is written, how an
answer is read into the error taxonomy, and how the store token is kept.
No network: the session is a fake.

    python -m pytest sephora/test_fetch.py -q
"""
import json
import os
import sys
from urllib.parse import parse_qsl, urlsplit

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
from sephora import fetch  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def fixture(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as f:
        return f.read()


class Response:
    def __init__(self, status=200, body="{}", content_type="application/json", url="https://www.sephora.com/x"):
        self.status_code, self.text, self.url = status, body, url
        self.headers = {"content-type": content_type}
        self.content = body.encode()

    def json(self):
        return json.loads(self.text)


class Session:
    """Answers each request from `answers` (a list, or a function of the
    call) and remembers what was sent."""

    def __init__(self, answers):
        self.answers, self.calls, self.closed = answers, [], False
        self.cookies = {"site_locale": "us"}        # what an earlier page left behind

    def _answer(self, method, url, headers, data):
        self.calls.append({"method": method, "url": url, "headers": headers or {}, "data": data,
                           "cookies": dict(self.cookies)})
        answer = self.answers(self.calls[-1]) if callable(self.answers) else self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def get(self, url, headers=None, timeout=None):
        return self._answer("GET", url, headers, None)

    def post(self, url, headers=None, data=None, timeout=None):
        return self._answer("POST", url, headers, data)

    def close(self):
        self.closed = True


@pytest.fixture
def site(monkeypatch):
    """One fake session for both TLS profiles, no retry pauses, a clean token pool."""
    holder = {"sessions": [], "answers": []}

    def build(exit, impersonate="chrome"):
        session = Session(holder["answers"])
        session.impersonate, session.exit = impersonate, exit
        holder["sessions"].append(session)
        return session

    monkeypatch.setattr(fetch.egress, "exit_session", build)
    monkeypatch.setattr(config, "RETRY_BACKOFF", 0)
    monkeypatch.setattr(config, "MAX_RETRIES", 3)
    fetch._local.__dict__.clear()
    fetch._tokens.reset()
    yield holder
    fetch._local.__dict__.clear()
    fetch._tokens.reset()


def calls(holder):
    return [c for s in holder["sessions"] for c in s.calls]


def params(url):
    return parse_qsl(urlsplit(url).query, keep_blank_values=True)


# ---- how a request is written --------------------------------------------------------

def test_query_string_is_written_the_site_way():
    assert fetch.query_string([("ref", "filters[Brand]=MAC Cosmetics"), ("ref", 'filters[Rating]="4"-"inf"'),
                               ("Filter", "contentlocale:en*"), ("skip", None), ("q", "a&b")]) == (
        "ref=filters[Brand]=MAC%20Cosmetics&ref=filters[Rating]=%224%22-%22inf%22&Filter=contentlocale%3Aen*&q=a%26b")


def test_search_request(site):
    site["answers"][:] = [Response(body='{"products": []}')]
    fetch.fetch_search("lip stick", page=2, sort="NEW", refs=[("Brand", "DIOR"), ("finish", "matte")],
                       min_price=10, max_price=None, node="cat60270", country="CA", language="fr")
    call = calls(site)[0]
    assert call["url"].startswith("https://www.sephora.com/api/v2/catalog/search/?type=keyword&q=lip%20stick&")
    sent = params(call["url"])
    assert ("currentPage", "2") in sent and ("sortBy", "NEW") in sent and ("node", "cat60270") in sent
    assert [v for k, v in sent if k == "ref"] == ["filters[Brand]=DIOR", "filters[finish]=matte"]
    assert ("pl", "10") in sent and ("ph", "max") in sent and ("ptype", "manual") in sent
    assert ("loc", "fr-CA") in sent and ("countryCode", "CA") in sent
    assert ("callAdSvc", "false") in sent           # the site's sponsored rows are not asked for by default
    assert call["headers"]["x-requested-source"] == "rwd" and call["headers"]["sec-fetch-site"] == "same-origin"
    assert call["headers"]["referer"] == "https://www.sephora.com/ca/fr/search?keyword=lip%20stick"
    assert "accept-language" not in call["headers"] and "user-agent" not in call["headers"]     # the session's own
    assert site["sessions"][0].impersonate == "chrome" and site["sessions"][0].exit == config.SEPHORA_EXIT


def test_default_search_sends_no_sort_no_filter(site):
    site["answers"][:] = [Response(body='{"products": []}')]
    fetch.fetch_search("lipstick")
    names = [k for k, _ in params(calls(site)[0]["url"])]
    assert not {"sortBy", "ref", "pl", "ph", "node"} & set(names) and ("loc", "en-US") in params(calls(site)[0]["url"])


def test_sponsored_rows_are_asked_for_when_the_switch_is_on(site, monkeypatch):
    monkeypatch.setattr(config, "SEPHORA_SPONSORED_ROWS", True)
    site["answers"][:] = [Response(body='{"products": []}')]
    fetch.fetch_search("lipstick")
    assert ("callAdSvc", "true") in params(calls(site)[0]["url"])


def test_category_brand_and_product_requests(site):
    site["answers"][:] = [Response(body='{"products": []}'), Response(body='{"products": []}'),
                          Response(body='{"productId": "P449116"}'), Response(body='{"skuId": "2249696"}')]
    fetch.fetch_category("skincare", page=3, refs=[("on_sale", "true")])
    fetch.fetch_brand("6317", category="makeup-cosmetics")
    fetch.fetch_product("P449116", "CA", "fr")
    fetch.fetch_sku("2249696")
    category, brand, product, sku = calls(site)
    assert category["url"].startswith("https://www.sephora.com/api/v2/catalog/categories/skincare/seo?")
    assert ("currentPage", "3") in params(category["url"]) and ("pageSize", "60") in params(category["url"])
    assert category["headers"]["referer"] == "https://www.sephora.com/shop/skincare"
    assert brand["url"].startswith("https://www.sephora.com/api/v2/catalog/brands/6317/seo?")
    assert ("categorySeoName", "makeup-cosmetics") in params(brand["url"])
    assert product["url"].startswith("https://www.sephora.com/gway/v1/dotcom/productservice/v3/catalog/products/P449116?")
    assert ("loc", "fr-CA") in params(product["url"]) and ("countryCode", "CA") in params(product["url"])
    assert product["headers"]["x-api-key"] == config.SEPHORA_API_KEY
    assert product["headers"]["referer"] == "https://www.sephora.com/ca/fr/product/P449116"
    assert "/api/v3/catalog/" not in product["url"] + sku["url"]         # the paths the site refuses to plain HTTP
    assert sku["url"].startswith("https://www.sephora.com/gway/v1/dotcom/productservice/v3/catalog/skus/2249696?")


def test_the_review_summary_is_a_call_of_its_own(site):
    site["answers"][:] = [Response(body='{"productId": "P97989778"}'), Response(body='{"productId": "P97989778"}')]
    fetch.fetch_product("P97989778")
    fetch.fetch_review_summary("P97989778", "CA", "fr")
    plain, summary = calls(site)
    assert "sentimentSource" not in dict(params(plain["url"]))
    assert ("sentimentSource", "seph_sentiment") in params(summary["url"])
    assert ("loc", "fr-CA") in params(summary["url"]) and summary["headers"]["x-api-key"] == config.SEPHORA_API_KEY
    assert [k for k, _ in params(summary["url"])][:-1] == [k for k, _ in params(plain["url"])]


def test_similar_request_is_the_page_s_persisted_query(site):
    site["answers"][:] = [Response(body='{"data": {"recommendations": {}}}')]
    fetch.fetch_similar("P449116", 12, "CA")
    call = calls(site)[0]
    assert call["method"] == "POST" and call["url"] == "https://www.sephora.com/gway/v1/graph"
    body = json.loads(call["data"])
    assert body["operationName"] == "SimilarProductRecommendations"
    assert body["extensions"]["persistedQuery"] == {"version": 1, "sha256Hash": config.SEPHORA_SIMILAR_QUERY_HASH}
    request = body["variables"]["request"]
    assert request["itemIds"] == ["P449116"] and request["numResults"] == 12 and request["locale"] == "en-CA"
    assert call["headers"]["apollographql-client-name"] == "UFE_CLIENT" and call["headers"]["x-api-key"]
    assert call["headers"]["content-type"] == "application/json" and call["headers"]["origin"] == "https://www.sephora.com"


def test_review_requests(site):
    site["answers"][:] = [Response(body='{"Results": []}'), Response(body='{"Results": []}'),
                          Response(body='{"Results": []}')]
    fetch.fetch_reviews("P449116", 100, 200, "Rating:asc", ratings=[1, 2], verified_only=True,
                        exclude_incentivized=True, with_photos=True, query='van"illa', language="fr")
    fetch.fetch_questions("P449116", 500, 0, "SubmissionTime:desc")
    fetch.fetch_barcode("810175611600", "UPC")
    reviews, questions, barcode = calls(site)
    assert reviews["url"].startswith("https://api.bazaarvoice.com/data/reviews.json?Filter=contentlocale%3Afr*&")
    sent = params(reviews["url"])
    assert [v for k, v in sent if k == "Filter"] == [
        "contentlocale:fr*", "ProductId:P449116", "Rating:eq:1,2", "contextdatavalue_VerifiedPurchaser:true",
        "contextdatavalue_IncentivizedReview:false", "HasPhotos:eq:true"]
    assert ("Search", '"van illa"') in sent and ("Limit", "100") in sent and ("Offset", "200") in sent
    assert ("passkey", config.SEPHORA_REVIEWS_PASSKEY) in sent and ("apiversion", "5.4") in sent
    assert reviews["headers"]["origin"] == "https://www.sephora.com" and reviews["headers"]["sec-fetch-site"] == "cross-site"
    assert ("Limit", "100") in params(questions["url"])                  # the service's largest page
    assert ("passkey", config.SEPHORA_QUESTIONS_PASSKEY) in params(questions["url"])
    assert ("Filter", "UPC:810175611600") in params(barcode["url"])


PAGE = ('<html><script>Sephora.renderQueryParams = {"hash":"x","channel":"FS","country":"%s","language":"%s",'
        '"urlPath":"/x"};</script><script id="linkStore" type="text/json">{}</script></html>')


def test_pages_go_out_as_the_page_profile_with_its_own_headers_and_no_cookie(site):
    page = PAGE % ("US", "en")
    site["answers"][:] = [Response(body=page, content_type="text/html",
                                   url="https://www.sephora.com/product/born-in-roma-P449116")]
    assert fetch.fetch_product_page("P449116") == page
    session = site["sessions"][0]
    assert session.impersonate == config.SEPHORA_PAGE_IMPERSONATE == "edge101"
    assert session.calls[0]["url"] == "https://www.sephora.com/product/P449116" and session.calls[0]["headers"] == {}
    assert session.calls[0]["cookies"] == {}        # the country cookie of an earlier page would redirect this one


def test_a_page_rendered_for_another_country_is_asked_again(site):
    assert fetch.page_locale(PAGE % ("CA", "fr")) == ("CA", "fr") and fetch.page_locale("<html></html>") == (None, None)
    site["answers"][:] = [Response(body=PAGE % ("US", "en"), content_type="text/html"),
                          Response(body=PAGE % ("CA", "fr"), content_type="text/html")]
    assert fetch.fetch_menu_page("CA", "fr") == PAGE % ("CA", "fr")
    assert [c["url"] for c in calls(site)] == ["https://www.sephora.com/ca/fr/brands-list"] * 2
    site["answers"][:] = [Response(body=PAGE % ("US", "en"), content_type="text/html")] * 3
    with pytest.raises(fetch.SephoraBlocked):
        fetch.fetch_menu_page("CA", "en")


# ---- how an answer is read -----------------------------------------------------------

def test_unknown_product_category_and_brand(site):
    for name, call in (("product_not_found.json", lambda: fetch.fetch_product("P000001")),
                       ("category_not_found.json", lambda: fetch.fetch_category("nope")),
                       ("brand_not_found.json", lambda: fetch.fetch_brand("rare-beauty")),
                       ("sku_not_found.json", lambda: fetch.fetch_sku("99999999"))):
        site["answers"][:] = [Response(404, fixture(name))]
        with pytest.raises(fetch.SephoraNotFound):
            call()
    assert len(calls(site)) == 4            # a 404 is final: never retried


def test_unknown_product_page_is_the_site_s_redirect_to_a_search(site):
    site["answers"][:] = [Response(body=PAGE % ("US", "en"), content_type="text/html",
                                   url="https://www.sephora.com/search?keyword=productnotcarried")]
    with pytest.raises(fetch.SephoraNotFound):
        fetch.fetch_product_page("P000001")
    site["answers"][:] = [Response(404, "<html>not found</html>", "text/html", "https://www.sephora.com/error/404")]
    with pytest.raises(fetch.SephoraNotFound):
        fetch.fetch_store_page("no-such-store")


def test_a_refusal_is_retried_on_a_new_session(site):
    site["answers"][:] = [Response(403, fixture("blocked_access_denied.html"), "text/html"),
                          Response(429, "", "text/plain"),
                          Response(body=fixture("search_no_match.json"))]
    assert fetch.fetch_search("3614273224581")["errorCode"] == -2
    assert len(site["sessions"]) == 3 and site["sessions"][0].closed and site["sessions"][1].closed


def test_a_refusal_that_stays_is_blocked(site):
    site["answers"][:] = [Response(403, fixture("blocked_access_denied.html"), "text/html") for _ in range(3)]
    with pytest.raises(fetch.SephoraBlocked):
        fetch.fetch_brands()
    assert len(calls(site)) == 3


def test_other_failures(site):
    site["answers"][:] = [Response(500, "oops", "text/plain")] * 3
    with pytest.raises(fetch.SephoraUpstreamError) as e:
        fetch.fetch_brands()
    assert not isinstance(e.value, fetch.SephoraBlocked)
    site["answers"][:] = [Response(200, "<html>Just a page</html>", "text/html")] * 3
    with pytest.raises(fetch.SephoraBlocked):
        fetch.fetch_search("x")
    site["answers"][:] = [ConnectionError("reset"), Response(body='{"groupedBrands": {}}')]
    assert fetch.fetch_brands() == {"groupedBrands": {}}
    site["answers"][:] = [Response(400, '{"errorCode": 400, "errorMessages": ["bad page"]}')]
    with pytest.raises(fetch.SephoraBadRequest) as e:
        fetch.fetch_category("skincare", page=1)
    assert "bad page" in str(e.value)
    site["answers"][:] = [Response(body="<html>no data here</html>", content_type="text/html")] * 3
    with pytest.raises(fetch.SephoraBlocked):
        fetch.fetch_menu_page()


def test_review_service_errors_come_with_http_200(site):
    site["answers"][:] = [Response(body=fixture("reviews_bad_sort.json"))]
    with pytest.raises(fetch.SephoraBadRequest) as e:
        fetch.fetch_reviews("P449116", 100, 0, "Bogus:desc")
    assert "Invalid sort" in str(e.value) and len(calls(site)) == 1
    bad_key = '{"HasErrors": true, "Errors": [{"Message": "The passKey provided is invalid.", "Code": "ERROR_PARAM_INVALID_API_KEY"}]}'
    site["answers"][:] = [Response(body=bad_key)] * 3
    with pytest.raises(fetch.SephoraUpstreamError):         # ours to fix, not the caller's: never a 400
        fetch.fetch_reviews("P449116", 100, 0, "Rating:asc")


# ---- the store token -----------------------------------------------------------------

TOKEN = '{"accessToken": "tok-%d", "atExp": "%d"}'
REFUSED = Response(401, '{"error":"Missing Seph-Access-Token"}')


def _stores_site(site, refuse=()):
    """A fake site: the token call hands out tok-1, tok-2...; a store call
    answers the stores unless its token is in `refuse`."""
    import time
    minted = []

    def answer(call):
        if call["method"] == "POST":
            minted.append(len(minted) + 1)
            return Response(201, TOKEN % (minted[-1], int(time.time()) + 3600))
        if call["headers"].get("Seph-Access-Token") in refuse:
            return REFUSED
        return Response(body=fixture("store_0058.json"))
    site["answers"] = answer
    return minted


def test_one_token_serves_every_store_call(site):
    minted = _stores_site(site)
    assert fetch.fetch_store("0058")["stores"][0]["storeId"] == "0058"
    fetch.fetch_stores(37.7749, -122.4194, 500, "US")
    fetch.fetch_store("1876")
    assert minted == [1]
    sent = calls(site)
    assert sent[0]["method"] == "POST" and sent[0]["url"].endswith("/gway/v1/dotcom/auth/v2/refreshToken")
    assert sent[0]["data"] == "{}" and sent[0]["headers"]["x-caused-by-url"] == "anonymous_flow_headscript"
    assert [c["headers"]["Seph-Access-Token"] for c in sent[1:]] == ["tok-1"] * 3
    assert sent[1]["headers"]["x-api-key"] == config.SEPHORA_API_KEY
    assert ("radius", "100") in params(sent[2]["url"]) and ("autoExpand", "0") in params(sent[2]["url"])    # the site's cap


def test_a_refused_token_is_replaced_once(site):
    minted = _stores_site(site, refuse=("tok-1",))
    assert fetch.fetch_store("0058")["stores"]
    assert minted == [1, 2]
    assert fetch.fetch_store("0058")["stores"] and minted == [1, 2]      # the new token is kept


def test_an_old_token_is_not_used(site):
    minted = _stores_site(site)
    fetch.fetch_store("0058")
    fetch._tokens.peek().minted_at -= config.SEPHORA_TOKEN_MAX_AGE + 1       # older than we keep one
    fetch.fetch_store("0058")
    assert minted == [1, 2]
    fetch._tokens.peek().expires_at = 1                                     # past the site's own deadline
    fetch.fetch_store("0058")
    assert minted == [1, 2, 3]


def test_token_deadline_is_the_site_s_own_minus_a_minute(site):
    import time
    _stores_site(site)
    fetch.fetch_store("0058")
    left = fetch._tokens.peek().expires_at - time.time()
    assert 3500 < left <= 3540 and config.SEPHORA_TOKEN_MAX_AGE < 3600


def test_store_answer_without_a_list_is_an_upstream_error(site):
    import time
    site["answers"] = lambda call: (Response(201, TOKEN % (1, int(time.time()) + 3600)) if call["method"] == "POST"
                                    else Response(body='{"errorCode": -1}'))
    with pytest.raises(fetch.SephoraUpstreamError):
        fetch.fetch_store("0058")
