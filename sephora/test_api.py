"""Offline tests for sephora/api.py: what each endpoint asks the site for
and how it puts the answer together. The fetch functions are fakes that
answer from fixtures/; the cache is switched off.

    python -m pytest sephora/test_api.py -q
"""
import gzip
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
from sephora import api, refs, schemas  # noqa: E402
from sephora.fetch import SephoraBlocked, SephoraNotFound  # noqa: E402
from schema_fields import load_query  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def raw(name):
    opener = gzip.open if name.endswith(".gz") else open
    with opener(os.path.join(FIXTURES, name), "rt", encoding="utf-8") as f:
        return f.read()


def load(name):
    return json.loads(raw(name))


def args(schema, **query):
    data, error = load_query(schema, query)
    assert error is None, error
    return data


@pytest.fixture(autouse=True)
def no_cache(monkeypatch):
    monkeypatch.setattr(api, "cached_call", lambda namespace, data, fn, ttl: fn(**data))


class Sent(list):
    """Every fetch call, as (function name, args, kwargs); fake() swaps one
    fetch function for an answer (a value, an exception or a function)."""

    def __init__(self, monkeypatch):
        super().__init__()
        self._monkeypatch = monkeypatch

    def fake(self, name, answer):
        def call(*a, **kw):
            self.append((name, a, kw))
            result = answer(*a, **kw) if callable(answer) else answer
            if isinstance(result, Exception):
                raise result
            return result
        self._monkeypatch.setattr(api, name, call)


@pytest.fixture
def sent(monkeypatch):
    return Sent(monkeypatch)


class Summaries(list):
    """The review-summary call, faked: every call is kept here, apart from
    `sent` (it runs on another thread), and answered with `answer`."""
    answer = {}

    def __call__(self, *a):
        self.append(a)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture(autouse=True)
def summaries(monkeypatch):
    fake = Summaries()
    monkeypatch.setattr(api, "fetch_review_summary", fake)
    return fake


# ---- listings ------------------------------------------------------------------------

def test_search_answer(sent):
    sent.fake("fetch_search", load("search_lipstick.json.gz"))
    out = api.products_search(**args(schemas.ProductsSearchSchema, query="lipstick"))
    assert list(out)[:8] == ["query", "category_id", "country", "language", "currency", "sort", "filters", "redirect"]
    assert out["query"] == "lipstick" and out["sort"] == "relevance" and out["currency"] == "USD"
    assert out["pagination"]["total_count"] == 173 and len(out["products"]) == 60
    assert set(out["filters"]) == {"brand", "min_rating", "on_sale", "new", "min_price", "max_price"} | set(refs.FACETS)
    name, a, kw = sent[0]
    assert a == ("lipstick", 1, None, [], None, None, None, "US", "en")          # the default order sends no sortBy


def test_search_filters_become_the_site_s_refs(sent):
    sent.fake("fetch_search", load("search_lipstick_sale.json"))
    out = api.products_search(**args(schemas.ProductsSearchSchema, query="lipstick", brand="MAC Cosmetics,DIOR",
                                     min_rating="4", on_sale="true", new="true", finish="matte,high_shine",
                                     skin_type="oily_sk", sort="top_rated", min_price="10", max_price="40",
                                     category="cat60270"))
    _, a, _ = sent[0]
    assert a[2] == "TOP_RATED" and a[4:7] == (10.0, 40.0, "cat60270")
    assert a[3] == [("Brand", "MAC Cosmetics"), ("Brand", "DIOR"), ("Rating", '"4"-"inf"'), ("on_sale", "true"),
                    ("isNew", "true"), ("finish", "matte"), ("finish", "highShine"), ("skinType", "oilySk")]
    assert out["category_id"] == "cat60270" and out["sort"] == "top_rated"
    assert out["filters"]["brand"] == ["MAC Cosmetics", "DIOR"] and out["filters"]["finish"] == ["matte", "high_shine"]


def test_search_inside_a_category_given_by_slug_reads_its_id(sent):
    sent.fake("fetch_category", load("category_moisturizers.json.gz"))
    sent.fake("fetch_search", load("search_lipstick_sale.json"))
    out = api.products_search(**args(schemas.ProductsSearchSchema, query="cream", category="moisturizing-cream-oils-mists"))
    assert [c[0] for c in sent] == ["fetch_category", "fetch_search"]
    assert sent[1][1][6] == "cat1230034" and out["category_id"] == "cat1230034"


def test_a_brand_typed_another_way_is_asked_again_the_site_s_way(sent):
    empty = {"keyword": "lipstick", "products": [], "totalProducts": 0, "refinements": []}

    def answer(query, page, sort, pairs, *rest):
        brands = [v for k, v in pairs if k == "Brand"]
        if brands == ["mac cosmetics"]:
            return empty
        return load("search_lipstick.json.gz") if not brands else load("search_lipstick_sale.json")
    sent.fake("fetch_search", answer)
    out = api.products_search(**args(schemas.ProductsSearchSchema, query="lipstick", brand="mac cosmetics"))
    assert [[v for k, v in c[1][3] if k == "Brand"] for c in sent] == [["mac cosmetics"], [], ["MAC Cosmetics"]]
    assert out["filters"]["brand"] == ["MAC Cosmetics"] and out["products"]


def test_a_brand_typed_another_way_is_asked_again_on_a_later_page_too(sent):
    def answer(query, page, sort, pairs, *rest):
        brands = [v for k, v in pairs if k == "Brand"]
        if brands == ["mac cosmetics"]:
            return load("search_lipstick_past_end.json")
        return load("search_lipstick.json.gz") if not brands else load("search_lipstick_sale.json")
    sent.fake("fetch_search", answer)
    out = api.products_search(**args(schemas.ProductsSearchSchema, query="lipstick", brand="mac cosmetics", page="2"))
    # the site's spelling is read from page 1 of the unfiltered listing, then page 2 is asked again
    assert [(c[1][1], [v for k, v in c[1][3] if k == "Brand"]) for c in sent] == [
        (2, ["mac cosmetics"]), (1, []), (2, ["MAC Cosmetics"])]
    assert out["filters"]["brand"] == ["MAC Cosmetics"] and out["products"] and out["pagination"]["page"] == 2


def test_an_unknown_brand_is_an_empty_page(sent):
    sent.fake("fetch_search", lambda q, p, s, pairs, *r: load("search_lipstick.json.gz") if not pairs
              else {"keyword": q, "products": [], "totalProducts": 0})
    out = api.products_search(**args(schemas.ProductsSearchSchema, query="lipstick", brand="No Such Brand"))
    assert out["products"] == [] and out["pagination"]["total_count"] == 0 and len(sent) == 2


def test_search_page_past_the_end_keeps_the_total(sent):
    sent.fake("fetch_search", lambda q, page, *r: load("search_lipstick_past_end.json") if page > 3
              else load("search_lipstick.json.gz"))
    out = api.products_search(**args(schemas.ProductsSearchSchema, query="lipstick", page="9"))
    assert out["products"] == []
    assert out["pagination"] == {"page": 9, "items_per_page": 60, "total_pages": 3, "total_count": 173}


def test_search_no_match_and_redirect(sent):
    sent.fake("fetch_search", load("search_no_match.json"))
    out = api.products_search(**args(schemas.ProductsSearchSchema, query="3614273224581"))
    assert out["products"] == [] and out["pagination"]["total_count"] == 0 and out["redirect"] is None
    sent.fake("fetch_search", load("search_redirect_sku.json"))
    out = api.products_search(**args(schemas.ProductsSearchSchema, query="2249696"))
    assert out["redirect"]["product_id"] == "P449116" and out["products"] == []


def test_sponsored_rows_follow_the_switch(sent, monkeypatch):
    sent.fake("fetch_search", load("search_lipstick_sponsored.json.gz"))
    assert len(api.products_search(**args(schemas.ProductsSearchSchema, query="lipstick"))["products"]) == 50
    monkeypatch.setattr(config, "SEPHORA_SPONSORED_ROWS", True)
    rows = api.products_search(**args(schemas.ProductsSearchSchema, query="lipstick"))["products"]
    assert len(rows) == 62 and sum(r["is_sponsored"] for r in rows) == 12


def test_category_products(sent):
    sent.fake("fetch_category", load("category_moisturizers.json.gz"))
    out = api.categories_products(**args(schemas.CategoriesProductsSchema, category="cat1230034", size="mini",
                                         sort="new", country="ca"))
    assert list(out)[:6] == ["category", "country", "language", "currency", "sort", "filters"]
    assert out["category"]["id"] == "cat1230034" and "product_count" not in out["category"]
    assert out["currency"] == "CAD" and out["sort"] == "new" and out["filters"]["size"] == ["mini"]
    _, a, _ = sent[0]
    assert a == ("cat1230034", 1, "NEW", [("sizeRefinement", "mini")], None, None, "CA", "en")


def test_category_page_far_past_the_end_takes_record_and_total_from_page_one(sent):
    sent.fake("fetch_category", lambda category, page, *r: load("category_moisturizers_far_past_end.json") if page > 13
              else load("category_moisturizers.json.gz"))
    out = api.categories_products(**args(schemas.CategoriesProductsSchema, category="cat1230034", page="200"))
    assert out["products"] == [] and out["pagination"]["total_count"] == 734 and out["pagination"]["page"] == 200
    assert out["category"]["level"] == 1 and len(out["category"]["subcategories"]) == 6


def test_unknown_category_and_brand(sent):
    sent.fake("fetch_category", SephoraNotFound("x"))
    with pytest.raises(SephoraNotFound) as e:
        api.categories_products(**args(schemas.CategoriesProductsSchema, category="nope"))
    assert str(e.value) == "category nope not found"
    sent.fake("fetch_brand", SephoraNotFound("x"))
    with pytest.raises(SephoraNotFound) as e:
        api.brands_products(**args(schemas.BrandsProductsSchema, brand="rare-beauty"))
    assert str(e.value) == "brand rare-beauty not found"


def test_brand_products(sent):
    sent.fake("fetch_brand", load("brand_rare_beauty_fragrance.json"))
    out = api.brands_products(**args(schemas.BrandsProductsSchema, brand="6317", category="fragrance", on_sale="true"))
    assert out["brand"]["id"] == "6317" and "product_count" not in out["brand"] and out["category"] == "fragrance"
    assert "brand" not in out["filters"] and out["filters"]["on_sale"] is True
    _, a, _ = sent[0]
    assert a == ("6317", 1, None, [("on_sale", "true")], None, None, "fragrance", "US", "en")


def test_brand_category_given_by_id_becomes_its_slug(sent):
    sent.fake("fetch_category", load("category_moisturizers.json.gz"))
    sent.fake("fetch_brand", load("brand_rare_beauty_fragrance.json"))
    out = api.brands_products(**args(schemas.BrandsProductsSchema, brand="6317", category="cat1230034"))
    assert sent[1][1][6] == "moisturizing-cream-oils-mists" and out["category"] == "moisturizing-cream-oils-mists"


# ---- products ------------------------------------------------------------------------

def test_details(sent):
    sent.fake("fetch_product", load("product_P449116_ca_fr.json"))
    out = api.products_details(**args(schemas.ProductsDetailsSchema, product="P449116", country="ca", language="fr"))
    assert list(out)[:4] == ["country", "language", "id", "name"]
    assert out["country"] == "CA" and out["language"] == "fr" and out["pricing"]["currency"] == "CAD"
    assert sent[0][1] == ("P449116", "CA", "fr")


def test_details_carries_the_review_summary(sent, summaries):
    sent.fake("fetch_product", load("product_P97989778_blush.json.gz"))
    summaries.answer = load("product_P97989778_summary.json.gz")
    out = api.products_details(**args(schemas.ProductsDetailsSchema, product="P97989778"))
    assert out["review_summary"].startswith("Reviews often mention noticeable pigmentation and smooth blendability")
    assert summaries == [("P97989778", "US", "en")]
    # the counts and quotes come from the product's own call, not from the summary's
    assert out["review_sentiments"][3] == {
        "sentiment": "satisfaction", "type": "pros", "review_count": 5840,
        "quote": "I have shades Hope, Virtue, and Love but for some reason I always default to Bliss."}


def test_a_summary_call_that_fails_leaves_only_the_summary_out(sent, summaries):
    sent.fake("fetch_product", load("product_P97989778_blush.json.gz"))
    summaries.answer = SephoraBlocked("HTTP 403")
    out = api.products_details(**args(schemas.ProductsDetailsSchema, product="P97989778"))
    assert out["review_summary"] is None and out["id"] == "P97989778" and out["sku_count"] == 21


def test_a_slow_summary_is_not_waited_for(sent, summaries, monkeypatch):
    import threading
    release = threading.Event()
    monkeypatch.setattr(api, "SUMMARY_WAIT", 0.2)
    monkeypatch.setattr(api, "fetch_review_summary", lambda *a: release.wait(5) and {})
    sent.fake("fetch_product", load("product_P97989778_blush.json.gz"))
    out = api.products_details(**args(schemas.ProductsDetailsSchema, product="P97989778"))
    release.set()
    assert out["review_summary"] is None and out["sku_count"] == 21


def test_a_failed_product_waits_for_its_summary_call(sent, summaries):
    """No summary call outlives the request: a test's fakes are still in place when it runs."""
    sent.fake("fetch_product", SephoraNotFound("x"))
    with pytest.raises(SephoraNotFound):
        api.products_details(**args(schemas.ProductsDetailsSchema, product="P000001"))
    assert summaries == [("P000001", "US", "en")]


def test_details_by_sku_id_looks_the_product_up(sent):
    sent.fake("fetch_sku", load("sku_2249696.json"))
    sent.fake("fetch_product", load("product_P449116.json"))
    out = api.products_details(**args(schemas.ProductsDetailsSchema, product="2249696"))
    assert out["id"] == "P449116" and [c[0] for c in sent] == ["fetch_sku", "fetch_product"]
    sent.fake("fetch_sku", SephoraNotFound("x"))
    with pytest.raises(SephoraNotFound) as e:
        api.products_details(**args(schemas.ProductsDetailsSchema, product="99999999"))
    assert str(e.value) == "SKU 99999999 not found"


def test_details_falls_back_to_the_product_page(sent):
    sent.fake("fetch_product", SephoraBlocked("HTTP 403"))
    sent.fake("fetch_product_page", raw("page_product_P528736.html.gz"))
    out = api.products_details(**args(schemas.ProductsDetailsSchema, product="P528736"))
    assert out["id"] == "P528736" and out["pricing"]["price"] == 61.0
    assert [c[0] for c in sent] == ["fetch_product", "fetch_product_page"]


def test_unknown_product_is_not_looked_for_on_the_page(sent):
    sent.fake("fetch_product", SephoraNotFound("x"))
    sent.fake("fetch_product_page", "never")
    with pytest.raises(SephoraNotFound) as e:
        api.products_details(**args(schemas.ProductsDetailsSchema, product="P000001"))
    assert str(e.value) == "product P000001 not found" and [c[0] for c in sent] == ["fetch_product"]


def test_reviews(sent):
    sent.fake("fetch_reviews", load("reviews_P449116_low_verified.json.gz"))
    out = api.products_reviews(**args(schemas.ProductsReviewsSchema, product="P449116", page="2", rating="2,1",
                                      verified_only="true", sort="lowest_rating", language="all"))
    assert list(out) == ["product", "sort", "filters", "statistics", "reviews", "pagination"]
    assert out["product"] == {"id": "P449116", "name": "Donna Born in Roma Eau de Parfum with Bourbon Vanilla & Jasmine",
                              "brand": "Valentino", "link": "https://www.sephora.com/product/born-in-roma-P449116",
                              "image": "https://www.sephora.com/productimages/sku/s2249696-main-zoom.jpg"}
    assert out["sort"] == "lowest_rating" and out["filters"]["rating"] == [1, 2] and out["filters"]["language"] == "all"
    assert out["pagination"] == {"page": 2, "items_per_page": 100, "total_pages": 1, "total_count": 23}
    _, a, _ = sent[0]
    assert a == ("P449116", 100, 100, "Rating:asc", [1, 2], True, False, False, None, None)


def test_reviews_of_a_product_without_any(sent):
    sent.fake("fetch_reviews", load("reviews_P528736_none.json"))
    sent.fake("fetch_product", load("product_P528736_no_reviews.json"))
    out = api.products_reviews(**args(schemas.ProductsReviewsSchema, product="P528736"))
    assert out["reviews"] == [] and out["pagination"]["total_count"] == 0 and out["statistics"]["review_count"] == 0
    assert out["product"]["id"] == "P528736" and out["product"]["brand"] == "m.ph by Mary Phillips"


def test_reviews_page_without_rows_keeps_the_product_s_statistics(sent):
    # filters that matched nothing: the answer carries no record of the product (as for one without reviews)
    sent.fake("fetch_reviews", lambda product, limit, offset, sort, ratings, *rest: load("reviews_P528736_none.json")
              if ratings else load("reviews_P449116_low_verified.json.gz"))
    sent.fake("fetch_product", load("product_P449116.json"))
    out = api.products_reviews(**args(schemas.ProductsReviewsSchema, product="P449116", rating="3", query="zzzz"))
    assert out["reviews"] == [] and out["pagination"]["total_count"] == 0 and out["filters"]["rating"] == [3]
    assert out["statistics"]["review_count"] == 3106 and out["statistics"]["average_rating"] == 4.54
    assert out["product"]["id"] == "P449116" and out["product"]["brand"] == "Valentino"
    # the statistics are read from the unfiltered first page
    assert [c[1][1:] for c in sent] == [(100, 0, "SubmissionTime:desc", [3], False, False, False, "zzzz", "en"),
                                        (100, 0, "SubmissionTime:desc", [], False, False, False, None, "en")]


def test_reviews_of_an_unknown_product_are_a_404(sent):
    sent.fake("fetch_reviews", load("reviews_P528736_none.json"))
    sent.fake("fetch_product", SephoraNotFound("x"))
    with pytest.raises(SephoraNotFound) as e:
        api.products_reviews(**args(schemas.ProductsReviewsSchema, product="P000001"))
    assert str(e.value) == "product P000001 not found"
    assert [(c[0], c[1][1:]) for c in sent if c[0] == "fetch_product"] == [("fetch_product", ("US", "en")),
                                                                         ("fetch_product", ("CA", "en"))]


def test_questions(sent):
    sent.fake("fetch_questions", load("questions_P449116.json.gz"))
    out = api.products_questions(**args(schemas.ProductsQuestionsSchema, product="P449116", sort="most_answered"))
    assert list(out) == ["product", "sort", "query", "statistics", "questions", "pagination"]
    assert out["sort"] == "most_answered" and out["product"]["id"] == "P449116"
    assert out["pagination"] == {"page": 1, "items_per_page": 100, "total_pages": 2, "total_count": 150}
    assert sent[0][1] == ("P449116", 100, 0, "TotalAnswerCount:desc", None)


def test_similar_checks_the_product_first(sent):
    sent.fake("fetch_product", load("product_P449116.json"))
    sent.fake("fetch_similar", load("similar_P449116.json"))
    out = api.products_similar(**args(schemas.ProductsSimilarSchema, product="P449116", limit="4"))
    assert out["count"] == 4 and len(out["products"]) == 4 and out["product"]["id"] == "P449116"
    assert sent[1][1] == ("P449116", 4, "US", "en")
    sent.fake("fetch_product", SephoraNotFound("x"))
    with pytest.raises(SephoraNotFound):                    # the site would answer rows for an unknown id
        api.products_similar(**args(schemas.ProductsSimilarSchema, product="P000001"))


@pytest.mark.parametrize("barcode, forms", [
    ("3614272761421", [("EAN", "3614272761421")]),
    ("810175611600", [("UPC", "810175611600"), ("EAN", "0810175611600")]),
    ("0810175611600", [("EAN", "0810175611600"), ("UPC", "810175611600")]),
    ("00810175611600", [("UPC", "810175611600"), ("EAN", "0810175611600")]),
    ("12345670", [("EAN", "12345670"), ("UPC", "000012345670"), ("EAN", "0000012345670")]),
])
def test_barcode_forms(barcode, forms):
    assert api.barcode_forms(barcode) == forms


def test_barcode_of_a_shade(sent):
    sent.fake("fetch_barcode", lambda digits, kind: load("barcode_upc_840122900020_shade.json") if kind == "UPC"
              else load("barcode_none.json"))
    out = api.products_barcode(**args(schemas.ProductsBarcodeSchema, barcode="840122900020"))
    assert out["matched_as"] == "upc" and out["count"] == 2
    assert [(p["id"], p["type"], p["product_id"]) for p in out["products"]] == [
        ("P97989778", "product", "P97989778"), ("2362093", "sku", "P97989778")]


def test_barcode(sent):
    sent.fake("fetch_barcode", lambda digits, kind: load("barcode_upc_810175611600.json") if kind == "UPC"
              else load("barcode_none.json"))
    out = api.products_barcode(**args(schemas.ProductsBarcodeSchema, barcode="0810175611600"))
    assert out["barcode"] == "0810175611600" and out["matched_as"] == "upc" and out["count"] == 1
    assert out["products"][0]["id"] == "P519160"
    assert [c[1] for c in sent] == [("0810175611600", "EAN"), ("810175611600", "UPC")]
    sent.fake("fetch_barcode", load("barcode_none.json"))
    with pytest.raises(SephoraNotFound) as e:
        api.products_barcode(**args(schemas.ProductsBarcodeSchema, barcode="1234567890123"))
    assert "1234567890123" in str(e.value)


def test_suggestions(sent):
    sent.fake("fetch_suggestions", load("suggestions_lip.json"))
    out = api.search_suggestions(**args(schemas.SearchSuggestionsSchema, query="lip", limit="20"))
    assert list(out) == ["query", "country", "language", "suggestions", "products", "categories"]
    assert sent[0][1] == ("lip", 20, 20, 10, "US", "en")        # categories stop at 10 on the site


# ---- categories, brands, stores ------------------------------------------------------

def test_categories_list(sent):
    sent.fake("fetch_menu_page", raw("page_menu.html.gz"))
    out = api.categories_list(**args(schemas.CategoriesListSchema))
    assert out["count"] == 463 and len(out["categories"]) == 11 and out["country"] == "US"
    sent.fake("fetch_category", load("category_moisturizers.json.gz"))
    one = api.categories_list(**args(schemas.CategoriesListSchema, category="cat1230034"))
    assert one["id"] == "cat1230034" and one["product_count"] == 734 and len(one["subcategories"]) == 6
    assert one["country"] == "US" and "products" not in one


def test_brands_list(sent):
    sent.fake("fetch_brands", load("brands_list.json"))
    out = api.brands_list(**args(schemas.BrandsListSchema))
    assert out["count"] == 373 and out["brands"][0]["slug"] == "aavrani" and out["country"] == "US"


def test_stores(sent):
    sent.fake("fetch_stores", load("stores_san_francisco.json"))
    out = api.stores_search(**args(schemas.StoresSearchSchema, latitude="37.7749", longitude="-122.4194", radius="8"))
    assert out["count"] == 6 and out["radius_miles"] == 8 and out["stores"][0]["distance_miles"] == 1
    assert sent[0][1] == (37.7749, -122.4194, 8, "US")
    sent.fake("fetch_stores", load("stores_nowhere.json"))
    assert api.stores_search(**args(schemas.StoresSearchSchema, latitude="0.1", longitude="0.1"))["stores"] == []


def test_store_details_by_id_and_by_link(sent):
    sent.fake("fetch_store", load("store_0058.json"))
    out = api.stores_details(**args(schemas.StoresDetailsSchema, store="58"))
    assert out["id"] == "0058" and "distance_miles" not in out and sent[0][1] == ("0058",)
    sent.fake("fetch_store_page", raw("page_store_powell.html.gz"))
    link = "https://www.sephora.com/happening/stores/san-francisco-powell-street"
    assert api.stores_details(**args(schemas.StoresDetailsSchema, store=link))["id"] == "0058"
    assert sent[1][:2] == ("fetch_store_page", ("san-francisco-powell-street",)) and sent[2][1] == ("0058",)


def test_unknown_store(sent):
    sent.fake("fetch_store", load("store_not_found.json"))
    with pytest.raises(SephoraNotFound) as e:
        api.stores_details(**args(schemas.StoresDetailsSchema, store="9999"))
    assert str(e.value) == "store 9999 not found"
    sent.fake("fetch_store_page", SephoraNotFound("x"))
    with pytest.raises(SephoraNotFound) as e:
        api.stores_details(**args(schemas.StoresDetailsSchema, store="no-such-store-zz"))
    assert str(e.value) == "store no-such-store-zz not found"
