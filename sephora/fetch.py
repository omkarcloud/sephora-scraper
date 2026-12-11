"""Sephora transport: plain curl_cffi on the calls www.sephora.com's own
pages make. No browser, no login. One session per request thread and per
TLS profile on the exit config.SEPHORA_EXIT names (the server's own IP in
production); a retryable failure drops the session, so the retry rides a
fresh connection.

Upstreams (every surface answered 200 on 2026-12-10):

  the catalog API   https://www.sephora.com/api/v2/catalog  (chrome TLS)
    search/?type=keyword&q&currentPage[&sortBy&ref&pl&ph&node]
                  a result page of 60 with facets (`refinements`) and the
                  categories the hits fall in. A filter is
                  ref=filters[<facet>]=<value>, repeated; pl / ph bound the
                  price. callAdSvc=false leaves the sponsored rows out
                  (with them a page is 62 rows, 12 sponsored, and 10 of the
                  60 own rows are pushed off the page). A query that is a
                  product or SKU id answers `searchRedirectTarget` instead
                  of rows; no match answers HTTP 200 with errorCode -2; a
                  page past the end answers without `products`.
    search/?type=typeAhead&q&searchSuggestions&productSuggestions&categorySuggestions
                  the search box: terms, products and categories.
    categories/<slug or cat id>/seo    a category's listing with its
                  parent, its subcategories and their counts. Unknown: 404.
    brands/<slug or brand id>/seo[?categorySeoName]   a brand's listing
                  with its description. Unknown: 404.
    groupedBrandsList                  every brand of a country, A to Z.

  the product service   https://www.sephora.com/gway/v1/dotcom/productservice/v3/catalog
    products/<P id>   one product with every SKU. The id is case-sensitive
                  and a slug is unknown here. Unknown: 404 with a JSON
                  error. (The /api/v3/catalog/products and /skus paths the
                  site's scripts name answer 429 / 403 to plain HTTP and
                  are never called.) With sentimentSource=seph_sentiment
                  it adds Sephora's AI review summary, and swaps the review
                  counts and quotes for the summary's themes: the summary
                  is a second call, made beside the first (api.py).
    skus/<sku id>     one SKU with the product it belongs to.

  the product page  https://www.sephora.com/product/<P id>  (edge101 TLS:
                  the chrome profile is refused on this page from the
                  server's own IP). Its script#linkStore JSON holds the
                  same product object; it is the fallback when the product
                  service fails. An unknown id redirects to
                  /search?keyword=productnotcarried.
    any page      the same script holds the site menu (megaNav). Pages are
                  asked without cookies: each one sets the visitor's
                  country as a cookie, and a later /ca/ page asked with it
                  comes back as the US page.

  the graph         POST https://www.sephora.com/gway/v1/graph  a persisted
                  query for a product's similar products.

  stores            https://www.sephora.com/api/v3/util/stores  (needs the
                  anonymous access token in a Seph-Access-Token header:
                  401 "Missing Seph-Access-Token" without it)
    ?latitude&longitude&country&radius&autoExpand=0   stores within a
                  radius in miles, nearest first; the site caps the radius
                  at 100 and has no paging.
    /<store id>   one store; an unknown id answers {"stores": []}.
    The token comes from POST /gway/v1/dotcom/auth/v2/refreshToken with an
    empty body: plain HTTP, valid one hour, not tied to the address that
    earned it. One token is shared by every thread (identity_pool.Pool).

  the review service  https://api.bazaarvoice.com/data  (the product page's
                  own calls, each with the page's passkey)
    reviews.json    a page of reviews (Limit at most 100, Offset at most
                    300,000) with the product's review statistics
    questions.json  a page of questions with their answers
    products.json   the review service's record of a product; Filter=EAN:
                    finds a product by its barcode
    An error (a wrong limit, sort or passkey) comes with HTTP 200 and
    HasErrors.

Failure taxonomy (scraper_errors, mapped to HTTP by route_glue):
  SephoraUpstreamError  transport failure / 5xx / unexpected body      retryable
  SephoraBlocked        401 / 403 / 429 / a page where JSON was due    retryable
  SephoraBadRequest     the site rejected the parameters               never retried
  SephoraNotFound       unknown product / category / brand / store     never retried
"""
import json
import re
import threading
import uuid
from urllib.parse import quote, urlencode

import config
import egress
import identity_pool
from scraper_errors import BadRequest, Blocked, NotFound, UpstreamError
from scraper_utils import retry, sessions
from sephora.refs import SITE, locale, site_prefix

API_IMPERSONATE = "chrome"
API_TIMEOUT = 25
PAGE_TIMEOUT = 40

CATALOG = SITE + "/api/v2/catalog"
PRODUCT_SERVICE = SITE + "/gway/v1/dotcom/productservice/v3/catalog"
GRAPH = SITE + "/gway/v1/graph"
STORES = SITE + "/api/v3/util/stores"
TOKEN = SITE + "/gway/v1/dotcom/auth/v2/refreshToken"
REVIEW_SERVICE = "https://api.bazaarvoice.com/data"
REVIEW_API_VERSION = "5.4"

PAGE_SIZE = 60                  # the site's own page; pageSize is honoured up to 200 (300, 500 and 1000 answered 200 rows)
MAX_REVIEWS_PAGE = 100          # "limit cannot be greater than 100"
MAX_REVIEWS_OFFSET = 300000     # "Specified offset of 300001 exceeds the maximum allowed."
MAX_RADIUS_MILES = 100          # a larger radius answers the same stores as 100
SIMILAR_POD = "similar-products-test"      # the product page's own recommendation slot
SIMILAR_CLIENT = "ciojs-2.1502.11"         # the search client the page names in the call

# The headers each kind of call carries on the site's own pages. The
# session adds what a browser sets by itself: user-agent, the sec-ch-ua
# client hints, accept-language (it follows the exit) and accept-encoding.
_FETCH_HEADERS = {
    "accept": "*/*",
    "priority": "u=1, i",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
}
CATALOG_HEADERS = {**_FETCH_HEADERS, "x-requested-source": "rwd"}
REVIEW_HEADERS = {**_FETCH_HEADERS, "origin": SITE, "referer": SITE + "/", "sec-fetch-site": "cross-site"}
STORES_REFERER = SITE + "/happening/stores/sephora-near-me"


def _keyed_headers(referer):
    """A call the page authorises with its public client key."""
    return {**_FETCH_HEADERS, "referer": referer, "x-api-key": config.SEPHORA_API_KEY}


def _graph_headers(referer):
    return {**_keyed_headers(referer), "apollographql-client-name": "UFE_CLIENT",
            "apollographql-client-version": "29", "content-type": "application/json", "origin": SITE}


def _token_headers():
    return {**_keyed_headers(STORES_REFERER), "content-type": "application/json", "origin": SITE,
            "x-caused-by-url": "anonymous_flow_headscript", "x-requested-source": "web"}


class SephoraUpstreamError(UpstreamError):
    """Transport failure, 5xx or an unexpected payload: retryable."""


class SephoraBlocked(SephoraUpstreamError, Blocked):
    """401 / 403 / 429, or a page where JSON was expected: retryable."""


class SephoraTokenRefused(SephoraBlocked):
    """The store API refused the access token: a new one is earned."""


class SephoraBadRequest(BadRequest):
    """The site rejected the parameters: never retried."""


class SephoraNotFound(NotFound):
    """No such product, category, brand or store: never retried."""


# ---- sessions ------------------------------------------------------------------------

# One curl session per request thread and per TLS profile (a curl handle
# must not be shared across threads): "api" speaks as Chrome, "page" as the
# profile the product page lets in. The calls carry no cookie of ours.
_local = threading.local()
_SESSION_CAP = 2


def _impersonate(kind):
    return config.SEPHORA_PAGE_IMPERSONATE if kind == "page" else API_IMPERSONATE


def _session(kind="api"):
    return sessions.keyed(sessions.thread_store(_local), kind,
                          lambda: egress.exit_session(config.SEPHORA_EXIT, impersonate=_impersonate(kind)),
                          _SESSION_CAP)


def _drop_session(kind="api"):
    """Close the thread's session so the retry rides a fresh connection / exit."""
    sessions.drop_keyed(sessions.thread_store(_local), kind)


def _retrying(fn, kind="api"):
    """fn() under the shared retry policy: only SephoraUpstreamError
    (Blocked included) is retried; NotFound and BadRequest surface at once."""
    return retry.run(fn, config, SephoraUpstreamError, lambda e: _drop_session(kind))


# ---- one request ---------------------------------------------------------------------

def query_string(pairs):
    """[(name, value)] -> a query string written the way the site's pages
    write it: brackets, '=' and '*' inside a value stay as they are
    (ref=filters[Brand]=MAC%20Cosmetics), None values are left out."""
    return urlencode([(k, v) for k, v in pairs if v is not None], quote_via=quote, safe="[]=*")


def _error_message(payload):
    """The first message of the site's {errorCode, errorMessages} body."""
    messages = payload.get("errorMessages") if isinstance(payload, dict) else None
    if isinstance(messages, list) and messages:
        return str(messages[0])[:200]
    return ""


def _decode(resp, label):
    try:
        payload = resp.json()
    except Exception:
        raise SephoraBlocked(f"non-JSON answer for {label}: {resp.text[:120]!r}")
    if not isinstance(payload, dict):
        raise SephoraUpstreamError(f"unexpected payload for {label}: {resp.text[:120]!r}")
    return payload


def _classify(resp, label):
    """A 200 / 201 passes. 404 with the site's JSON error -> NotFound; 400
    -> BadRequest with the site's message; 401 / 403 / 429 -> Blocked (a
    refusal of the store token is told apart); anything else -> upstream
    error. An exit outside the US and Canada is redirected to another
    country's site, which answers 403: Blocked as well."""
    status = resp.status_code
    if status in (200, 201):
        return
    is_json = "json" in (resp.headers.get("content-type") or "")
    if status == 404 and is_json:
        raise SephoraNotFound(f"{label} not found")
    if status == 400 and is_json:
        raise SephoraBadRequest(_error_message(_decode(resp, label)) or f"the site rejected {label}")
    if status == 401 and "Seph-Access-Token" in (resp.text or "")[:200]:
        raise SephoraTokenRefused(f"access token refused for {label}")
    if status in (401, 403, 429):
        raise SephoraBlocked(f"HTTP {status} for {label}")
    raise SephoraUpstreamError(f"HTTP {status} for {label}")


def _request(method, url, label, headers, body=None, kind="api", timeout=API_TIMEOUT):
    try:
        if method == "POST":
            return _session(kind).post(url, headers=headers, data=body, timeout=timeout)
        return _session(kind).get(url, headers=headers, timeout=timeout)
    except Exception as e:
        raise SephoraUpstreamError(f"request failed for {label}: {type(e).__name__}: {e}")


def _get_json(url, label, headers):
    """GET -> the decoded JSON object, retried."""
    def once():
        resp = _request("GET", url, label, headers)
        _classify(resp, label)
        return _decode(resp, label)
    return _retrying(once)


# ---- the catalog API -----------------------------------------------------------------

_CLIENT_ID = str(uuid.uuid4())      # the search client id a page makes up once per visitor; any value answers


def _country_pairs(country, language):
    return [("loc", locale(country, language)), ("ch", "rwd"), ("countryCode", (country or "US").upper())]


def _listing_pairs(page, sort, refs, min_price, max_price):
    """The paging, sort and filter params every listing call takes. `refs`
    are (facet key, value) pairs; a price bound left open is the site's
    own word for it (min / max)."""
    pairs = [("currentPage", page)]
    if sort:
        pairs.append(("sortBy", sort))
    pairs += [("ref", f"filters[{key}]={value}") for key, value in refs or ()]
    if min_price is not None or max_price is not None:
        pairs += [("pl", _price_bound(min_price, "min")), ("ph", _price_bound(max_price, "max")), ("ptype", "manual")]
    return pairs


def _price_bound(value, open_word):
    if value is None:
        return open_word
    return int(value) if float(value).is_integer() else value


def fetch_search(query, page=1, sort=None, refs=(), min_price=None, max_price=None, node=None,
                 country="US", language="en"):
    """One search result page, sponsored rows left out unless
    config.SEPHORA_SPONSORED_ROWS asks for them. The raw answer is
    returned as it is, whatever its shape (rows, a redirect to a product,
    errorCode -2 for no match): parsers.parse_search reads them all."""
    pairs = [("type", "keyword"), ("q", query), ("includeEDD", "true"), ("content", "true"),
             ("includeRegionsMap", "true"), ("page", PAGE_SIZE)]
    pairs += _listing_pairs(page, sort, refs, min_price, max_price)
    pairs += [("loc", locale(country, language)), ("ch", "rwd"), ("user-segment", "external-app"),
              ("countryCode", (country or "US").upper()),
              ("callAdSvc", "true" if config.SEPHORA_SPONSORED_ROWS else "false"), ("constructorSessionID", 1),
              ("constructorClientID", _CLIENT_ID), ("targetSearchEngine", "nlp")]
    if node:
        pairs.append(("node", node))
    referer = f"{SITE}{site_prefix(country, language)}/search?{query_string([('keyword', query)])}"
    return _get_json(f"{CATALOG}/search/?{query_string(pairs)}", f"search {query!r}",
                     {**CATALOG_HEADERS, "referer": referer})


def fetch_suggestions(query, terms, products, categories, country="US", language="en"):
    """What the search box suggests for the start of a search text."""
    pairs = [("type", "typeAhead"), ("q", query), ("searchSuggestions", terms), ("productSuggestions", products),
             ("categorySuggestions", categories), ("constructorSessionID", 1), ("constructorClientID", _CLIENT_ID),
             ("targetSearchEngine", "nlp"), ("user-segment", "external-app")]
    if (country or "US").upper() != "US":
        pairs += [("loc", locale(country, language)), ("countryCode", country.upper())]
    return _get_json(f"{CATALOG}/search/?{query_string(pairs)}", f"suggestions {query!r}",
                     {**CATALOG_HEADERS, "referer": SITE + site_prefix(country, language) + "/"})


def _seo_listing(kind, ref, label, referer, page, sort, refs, min_price, max_price, country, language, extra=()):
    pairs = [("targetSearchEngine", "nlp")] + _listing_pairs(page, sort, refs, min_price, max_price)
    pairs += [("pageSize", PAGE_SIZE), ("content", "true"), ("includeRegionsMap", "true")]
    pairs += _country_pairs(country, language) + list(extra)
    payload = _get_json(f"{CATALOG}/{kind}/{quote(ref, safe='')}/seo?{query_string(pairs)}", label,
                        {**CATALOG_HEADERS, "referer": referer})
    if payload.get("errorCode"):
        raise SephoraUpstreamError(f"{label} answered an error: {_error_message(payload)!r}")
    return payload


def fetch_category(category, page=1, sort=None, refs=(), min_price=None, max_price=None,
                   country="US", language="en"):
    """One page of a category's listing with the category's own record
    (parent, subcategories with counts). Unknown category -> NotFound."""
    referer = f"{SITE}{site_prefix(country, language)}/shop/{category}"
    return _seo_listing("categories", category, f"category {category}", referer, page, sort, refs,
                        min_price, max_price, country, language)


def fetch_brand(brand, page=1, sort=None, refs=(), min_price=None, max_price=None, category=None,
                country="US", language="en"):
    """One page of a brand's listing with the brand's own record. `category`
    (a category slug) keeps the brand's products of that category. Unknown
    brand -> NotFound."""
    referer = f"{SITE}{site_prefix(country, language)}/brand/{brand}"
    extra = [("categorySeoName", category)] if category else []
    return _seo_listing("brands", brand, f"brand {brand}", referer, page, sort, refs,
                        min_price, max_price, country, language, extra)


def fetch_brands(country="US", language="en"):
    """Every brand the country's site sells, grouped by first letter."""
    pairs = [("ch", "rwd"), ("loc", locale(country, language))]
    payload = _get_json(f"{CATALOG}/groupedBrandsList?{query_string(pairs)}", "brands list",
                        {**CATALOG_HEADERS, "referer": f"{SITE}{site_prefix(country, language)}/brands-list"})
    if not isinstance(payload.get("groupedBrands"), dict):
        raise SephoraUpstreamError(f"brands list answered no groups: {str(payload)[:120]!r}")
    return payload


# ---- the product service -------------------------------------------------------------

SUMMARY_SOURCE = "seph_sentiment"      # the sentiment source that brings the AI review summary


def fetch_product(product_id, country="US", language="en", sentiment_source=None):
    """One product with every SKU, from the product service. Unknown id ->
    NotFound. With sentiment_source=SUMMARY_SOURCE (what the page sends when
    its review summary is on) the answer adds `sentimentsSummary`, Sephora's
    AI summary of the reviews, and its `sentiments` become that summary's
    few themes in place of the review service's counts and quotes."""
    pairs = [("channel", "rwd")] + [p for p in _country_pairs(country, language) if p[0] != "ch"]
    pairs += [("includeRnR", "true"), ("sentiments", 6), ("addCurrentSkuToProductChildSkus", "true"),
              ("includeConfigurableSku", "true")]
    if sentiment_source:
        pairs.append(("sentimentSource", sentiment_source))
    referer = f"{SITE}{site_prefix(country, language)}/product/{product_id}"
    payload = _get_json(f"{PRODUCT_SERVICE}/products/{product_id}?{query_string(pairs)}", f"product {product_id}",
                        _keyed_headers(referer))
    if not payload.get("productId"):
        raise SephoraUpstreamError(f"product {product_id} answered no productId: {str(payload)[:120]!r}")
    return payload


def fetch_review_summary(product_id, country="US", language="en"):
    """The product record with Sephora's AI review summary (sentimentsSummary).
    The product service sends the summary only with this sentiment source,
    and the source swaps the review counts and quotes for the summary's
    themes, so the summary is a call of its own."""
    return fetch_product(product_id, country, language, sentiment_source=SUMMARY_SOURCE)


def fetch_sku(sku_id, country="US", language="en"):
    """One SKU with the product it belongs to. Unknown id -> NotFound."""
    pairs = [("countryCode", (country or "US").upper()), ("loc", locale(country, language))]
    payload = _get_json(f"{PRODUCT_SERVICE}/skus/{sku_id}?{query_string(pairs)}", f"sku {sku_id}",
                        _keyed_headers(SITE + "/"))
    if not payload.get("skuId"):
        raise SephoraUpstreamError(f"sku {sku_id} answered no skuId: {str(payload)[:120]!r}")
    return payload


# ---- pages ---------------------------------------------------------------------------

NOT_CARRIED = "productnotcarried"       # an unknown product id is redirected to a search for this word


_RENDERED_RE = re.compile(r'renderQueryParams\s*=\s*\{[^}]*?"country"\s*:\s*"([A-Za-z]{2})"[^}]*?"language"\s*:\s*"([A-Za-z]{2})"')


def page_locale(html):
    """The country and language a page says it was rendered for:
    ("CA", "fr"); (None, None) when the page does not say."""
    match = _RENDERED_RE.search(html or "")
    return (match.group(1).upper(), match.group(2).lower()) if match else (None, None)


def _page(url, label, country=None, language=None):
    """GET a page as a browser opens it for the first time -> (final URL,
    HTML). The session sends its own profile's headers and no cookie: every
    page sets the visitor's country as a cookie (by the address it came
    from), and the next page asked with that cookie is redirected to that
    country's copy, so a Canadian page would come back as the US one. With
    `country`, a page rendered for another country or language is a
    refusal. A 404 page -> NotFound."""
    def once():
        session = _session("page")
        session.cookies.clear()
        try:
            resp = session.get(url, timeout=PAGE_TIMEOUT)
        except Exception as e:
            raise SephoraUpstreamError(f"request failed for {label}: {type(e).__name__}: {e}")
        if resp.status_code == 404:
            raise SephoraNotFound(f"{label} not found")
        if resp.status_code != 200:
            _classify(resp, label)
        text = resp.text or ""
        if 'id="linkStore"' not in text:
            raise SephoraBlocked(f"{label} came without its page data ({len(text)} bytes)")
        if country:
            rendered = page_locale(text)
            if rendered != (country.upper(), (language or "en").lower()):
                raise SephoraBlocked(f"{label} came rendered for {rendered}, not for {country} {language}")
        return str(resp.url), text
    return _retrying(once, kind="page")


def fetch_product_page(product_id, country="US", language="en"):
    """The product page's HTML (its script#linkStore holds the product).
    Unknown id -> NotFound (the site redirects it to a search page)."""
    label = f"product page {product_id}"
    final, text = _page(f"{SITE}{site_prefix(country, language)}/product/{product_id}", label, country, language)
    if NOT_CARRIED in final or "/product/" not in final:
        raise SephoraNotFound(f"product {product_id} not found")
    return text


def fetch_menu_page(country="US", language="en"):
    """A light page of the site, for the menu every page carries."""
    return _page(f"{SITE}{site_prefix(country, language)}/brands-list", "site menu", country, language)[1]


def fetch_store_page(slug):
    """A store's page (it names the store's id). Unknown slug -> NotFound."""
    final, text = _page(f"{SITE}/happening/stores/{slug}", f"store page {slug}")
    if "/happening/stores/" not in final:
        raise SephoraNotFound(f"store {slug} not found")
    return text


# ---- the graph -----------------------------------------------------------------------

def similar_body(product_id, limit, country="US", language="en"):
    """The page's own persisted query for a product's similar products."""
    return {
        "operationName": "SimilarProductRecommendations",
        "extensions": {"persistedQuery": {"version": 1, "sha256Hash": config.SEPHORA_SIMILAR_QUERY_HASH}},
        "variables": {
            "request": {
                "client": SIMILAR_CLIENT, "s": 1, "id": _CLIENT_ID, "locale": locale(country, language),
                "userSegments": "external-app",
                "variationsMap": {"values": {
                    "minListPrice": {"aggregation": "min", "field": "data.currentSku.listPriceFloat"},
                    "maxListPrice": {"aggregation": "max", "field": "data.currentSku.listPriceFloat"},
                    "minSalePrice": {"aggregation": "min", "field": "data.currentSku.salePriceFloat"},
                    "maxSalePrice": {"aggregation": "max", "field": "data.currentSku.salePriceFloat"}},
                    "dtype": "object"},
                "numResults": limit, "podId": SIMILAR_POD, "itemIds": [product_id]},
            "quantity": 3, "sentimentTypes": ["PROS"], "sentimentSources": ["BV"]},
    }


def fetch_similar(product_id, limit, country="US", language="en"):
    """Products similar to one product. The site answers rows for an id it
    does not know as well, so the caller checks the product first."""
    label = f"similar products of {product_id}"
    body = json.dumps(similar_body(product_id, limit, country, language), separators=(",", ":"))
    headers = _graph_headers(f"{SITE}{site_prefix(country, language)}/product/{product_id}")

    def once():
        resp = _request("POST", GRAPH, label, headers, body=body)
        _classify(resp, label)
        payload = _decode(resp, label)
        if payload.get("errors") and not payload.get("data"):
            raise SephoraUpstreamError(f"{label} error: {str(payload['errors'])[:200]}")
        return payload
    return _retrying(once)


# ---- stores --------------------------------------------------------------------------

def _mint_token(key, hint):
    """Earn the anonymous access token the way every page does on load."""
    def once():
        resp = _request("POST", TOKEN, "access token", _token_headers(), body="{}")
        _classify(resp, "access token")
        payload = _decode(resp, "access token")
        token = payload.get("accessToken")
        if not token:
            raise SephoraUpstreamError(f"access token call answered none: {str(payload)[:120]!r}")
        try:
            expires_at = float(payload.get("atExp")) - 60
        except (TypeError, ValueError):
            expires_at = None
        return identity_pool.Identity(token, expires_at=expires_at)
    return _retrying(once)


# One token for every thread. It lives an hour (atExp) and is not tied to
# an address; a refusal replaces it once for all threads.
_tokens = identity_pool.Pool("sephora", _mint_token, max_age=lambda: config.SEPHORA_TOKEN_MAX_AGE)


def _with_token(url, label):
    """GET a store call with the shared token; a refused token is replaced
    once and the call sent again."""
    def call(ident):
        resp = _request("GET", url, label, {**_keyed_headers(STORES_REFERER), "Seph-Access-Token": ident.value})
        _classify(resp, label)
        return _decode(resp, label)

    def once():
        ident = _tokens.get()
        try:
            return call(ident)
        except SephoraTokenRefused:
            return call(_tokens.get(replace=ident))
    payload = _retrying(once)
    if not isinstance(payload.get("stores"), list):
        raise SephoraUpstreamError(f"{label} answered no list: {str(payload)[:120]!r}")
    return payload


def fetch_stores(latitude, longitude, radius, country="US"):
    """The stores within `radius` miles of a point, nearest first."""
    pairs = [("latitude", latitude), ("longitude", longitude), ("country", (country or "US").upper()),
             ("radius", min(radius, MAX_RADIUS_MILES)), ("autoExpand", 0)]
    return _with_token(f"{STORES}?{query_string(pairs)}", f"stores near {latitude},{longitude}")


def fetch_store(store_id):
    """One store by its id; an id the site does not know answers no rows."""
    return _with_token(f"{STORES}/{quote(store_id, safe='')}", f"store {store_id}")


# ---- the review service --------------------------------------------------------------

_REVIEW_BAD_PARAM = ("ERROR_PARAM_INVALID", "ERROR_BAD_REQUEST")


def _review_get(resource, pairs, passkey, label):
    pairs = list(pairs) + [("passkey", passkey), ("apiversion", REVIEW_API_VERSION), ("Locale", "en_US")]
    payload = _get_json(f"{REVIEW_SERVICE}/{resource}?{query_string(pairs)}", label, REVIEW_HEADERS)
    if payload.get("HasErrors"):
        errors = payload.get("Errors") or [{}]
        code, message = str(errors[0].get("Code") or ""), str(errors[0].get("Message") or "")[:200]
        if any(code.startswith(c) for c in _REVIEW_BAD_PARAM) and "passkey" not in message.lower():
            raise SephoraBadRequest(message or f"the review service rejected {label}")
        raise SephoraUpstreamError(f"{label} error: {code} {message}")
    if not isinstance(payload.get("Results"), list):
        raise SephoraUpstreamError(f"unexpected {label} payload: {str(payload)[:160]!r}")
    return payload


def fetch_reviews(product_id, limit, offset, sort, ratings=(), verified_only=False, exclude_incentivized=False,
                  with_photos=False, query=None, language="en"):
    """One page of a product's reviews plus its review statistics. A
    product without reviews (or unknown to the service) answers no rows.
    `language` keeps the reviews written in it ("en", "fr"); None keeps all."""
    pairs = []
    if language:
        pairs.append(("Filter", f"contentlocale:{language}*"))
    pairs.append(("Filter", f"ProductId:{product_id}"))
    if ratings:
        pairs.append(("Filter", "Rating:eq:" + ",".join(str(r) for r in ratings)))
    if verified_only:
        pairs.append(("Filter", "contextdatavalue_VerifiedPurchaser:true"))
    if exclude_incentivized:
        pairs.append(("Filter", "contextdatavalue_IncentivizedReview:false"))
    if with_photos:
        pairs.append(("Filter", "HasPhotos:eq:true"))
    if query:
        pairs.append(("Search", '"' + query.replace('"', " ") + '"'))
    pairs += [("Sort", sort), ("Limit", min(limit, MAX_REVIEWS_PAGE)), ("Offset", offset),
              ("Include", "Products,Comments"), ("Stats", "Reviews")]
    return _review_get("reviews.json", pairs, config.SEPHORA_REVIEWS_PASSKEY, f"reviews {product_id}")


def fetch_questions(product_id, limit, offset, sort, query=None):
    """One page of a product's questions with their answers."""
    pairs = [("Filter", f"ProductId:{product_id}")]
    if query:
        pairs.append(("Search", '"' + query.replace('"', " ") + '"'))
    pairs += [("Sort", sort), ("Limit", min(limit, MAX_REVIEWS_PAGE)), ("Offset", offset),
              ("Include", "Products,Answers"), ("Stats", "Questions"),
              ("Sort_Answers", "TotalPositiveFeedbackCount:desc,SubmissionTime:desc")]
    return _review_get("questions.json", pairs, config.SEPHORA_QUESTIONS_PASSKEY, f"questions {product_id}")


def fetch_barcode(barcode, kind="EAN"):
    """The review service's products filed under a barcode: `kind` is the
    list it is looked up in, EAN or UPC."""
    pairs = [("Filter", f"{kind}:{barcode}"), ("Stats", "Reviews")]
    return _review_get("products.json", pairs, config.SEPHORA_REVIEWS_PASSKEY, f"barcode {barcode}")

