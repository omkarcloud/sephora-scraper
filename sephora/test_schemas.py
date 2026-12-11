"""Offline tests for the /sephora/* request schemas and the reference
resolvers.

    python -m pytest sephora/test_schemas.py -q
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from schema_fields import load_query  # noqa: E402
from sephora import refs, schemas  # noqa: E402

PRODUCT_LINK = "https://www.sephora.com/product/born-in-roma-P449116"


def ok(schema, query):
    data, error = load_query(schema, query)
    assert error is None, error
    return data


def bad(schema, query, field):
    data, error = load_query(schema, query)
    assert data is None and field in error["errors"], error
    return error["errors"][field][0]


# ---- refs --------------------------------------------------------------------------

@pytest.mark.parametrize("value, expected", [
    ("P449116", "P449116"), (" p449116 ", "P449116"), ("P97989778", "P97989778"),
    (PRODUCT_LINK, "P449116"), (PRODUCT_LINK + "?skuId=2249688&icid2=x#reviews", "P449116"),
    ("https://www.sephora.com/product/P449116", "P449116"),
    ("https://www.sephora.com/ca/en/product/born-in-roma-P449116", "P449116"),
    ("https://www.sephora.com/ca/fr/product/born-in-roma-P449116?skuId=1", "P449116"),
    ("www.sephora.com/product/born-in-roma-P449116", "P449116"), ("//sephora.com/product/x-p449116/", "P449116"),
    ("/product/anastasia-beverly-hills-matte-satin-velvet-lipstick-P480576", "P480576"),
    ("born-in-roma-P449116", "P449116"),
    ("2249696", "sku:2249696"), ("28822", "sku:28822"),
])
def test_resolve_product(value, expected):
    assert refs.resolve_product(value) == expected


@pytest.mark.parametrize("value", [
    "", "lipstick", "P12", "1234", "P449116,P480576", "https://www.ulta.com/product/x-P449116",
    "https://www.sephora.com/shop/skincare", "https://www.sephora.com/product/", "https://www.sephora.com/",
    "https://www.sephora.fr/p/x-P449116.html", "cat1230034", "P449116x",
])
def test_resolve_product_rejects(value):
    with pytest.raises(ValueError) as e:
        refs.resolve_product(value)
    assert "sephora.com" in str(e.value)


@pytest.mark.parametrize("value, expected", [
    ("moisturizing-cream-oils-mists", "moisturizing-cream-oils-mists"), ("cat1230034", "cat1230034"),
    ("CAT1230034", "cat1230034"), (" Skincare ", "skincare"),
    ("https://www.sephora.com/shop/skincare", "skincare"),
    ("https://www.sephora.com/shop/face-creams?currentPage=2&ref=filters[Brand]=Tatcha", "face-creams"),
    ("https://www.sephora.com/ca/fr/shop/perfume", "perfume"), ("/shop/lipstick", "lipstick"),
])
def test_resolve_category(value, expected):
    assert refs.resolve_category(value) == expected


@pytest.mark.parametrize("value", ["", "face creams", "https://www.sephora.com/brand/dior", PRODUCT_LINK,
                                   "https://example.com/shop/skincare", "a/b", "-x", "x" * 121])
def test_resolve_category_rejects(value):
    with pytest.raises(ValueError):
        refs.resolve_category(value)


@pytest.mark.parametrize("value, expected", [
    ("rare-beauty-by-selena-gomez", "rare-beauty-by-selena-gomez"), ("6317", "6317"), ("Dior", "dior"),
    ("https://www.sephora.com/brand/rare-beauty-by-selena-gomez", "rare-beauty-by-selena-gomez"),
    ("https://www.sephora.com/brand/sephora-collection/makeup-cosmetics", "sephora-collection"),
    ("https://www.sephora.com/ca/en/brand/dior?x=1", "dior"), ("/brand/5-sens", "5-sens"),
])
def test_resolve_brand(value, expected):
    assert refs.resolve_brand(value) == expected


@pytest.mark.parametrize("value", ["", "Rare Beauty", "https://www.sephora.com/shop/skincare",
                                   "https://www.sephora.com/brands-list", "https://example.com/brand/dior"])
def test_resolve_brand_rejects(value):
    with pytest.raises(ValueError):
        refs.resolve_brand(value)


@pytest.mark.parametrize("value, expected", [
    ("0058", "0058"), ("58", "0058"), ("1876", "1876"), ("800981", "800981"), ("12345678", None),
    ("https://www.sephora.com/happening/stores/san-francisco-powell-street", "slug:san-francisco-powell-street"),
    ("/happening/stores/one-loudoun?x=1", "slug:one-loudoun"), ("san-francisco-powell-street", "slug:san-francisco-powell-street"),
])
def test_resolve_store(value, expected):
    if expected is None:                # too long for a store number
        with pytest.raises(ValueError):
            refs.resolve_store(value)
    else:
        assert refs.resolve_store(value) == expected


@pytest.mark.parametrize("value", ["", "powell", "https://www.sephora.com/happening/stores/sephora-near-me",
                                   "https://www.sephora.com/happening/stores", PRODUCT_LINK, "Powell Street"])
def test_resolve_store_rejects(value):
    with pytest.raises(ValueError):
        refs.resolve_store(value)


def test_resolve_barcode():
    assert refs.resolve_barcode("3614272761421") == "3614272761421"
    assert refs.resolve_barcode(" 8 10175-61160 0 ") == "810175611600"
    for junk in ("", "1234567", "123456789012345", "36142727614AB"):
        with pytest.raises(ValueError):
            refs.resolve_barcode(junk)


def test_links_and_locales():
    assert refs.locale() == "en-US" and refs.locale("CA") == "en-CA" and refs.locale("CA", "fr") == "fr-CA"
    assert refs.locale("US", "fr") == "en-US"
    assert refs.absolute_link("/shop/skincare") == "https://www.sephora.com/shop/skincare"
    assert refs.absolute_link("/shop/skincare", "CA", "fr") == "https://www.sephora.com/ca/fr/shop/skincare"
    assert refs.absolute_link("/ca/en/shop/skincare", "CA") == "https://www.sephora.com/ca/en/shop/skincare"
    assert refs.absolute_link("/product/x-P1?skuId=2") == "https://www.sephora.com/product/x-P1?skuId=2"
    assert refs.absolute_link("https://productgraph-prod.prod.internal.sephora.com:443/v1/x") is None
    assert refs.absolute_link(None) is None and refs.absolute_link(" ") is None
    assert refs.product_link("P1", "2", "CA") == "https://www.sephora.com/ca/en/product/P1?skuId=2"
    assert refs.slug_of("/brand/dior/makeup", "brand") == "dior" and refs.slug_of("/shop/x", "brand") is None
    assert refs.slug_of("https://www.sephora.com/ca/fr/shop/perfume?x=1", "shop") == "perfume"


SITE_TOKENS = ["longWearing", "oilySk", "20s", "warmspicy", "fsaHsa", "spfUnderFifteen", "oliveYoungKbeautyEdit",
               "warmSweetGourmands", "giftSet", "highShine", "matte", "frizzHr", "blackOwnedBrands", "drySk"]


@pytest.mark.parametrize("token", SITE_TOKENS)
def test_facet_values_go_back_to_the_site_token(token):
    value = refs.facet_value(token)
    assert value == value.lower() and refs.facet_token(value) == token
    assert refs.facet_token(token) == token             # the site's own spelling passes too


def test_facet_value_keeps_a_token_it_cannot_restore():
    assert refs.facet_value("notSureST") == "notSureST"         # not_sure_st would come back as notSureSt
    assert refs.facet_value(None) is None and refs.facet_value("") is None
    assert refs.snake("IncentivizedReview") == "incentivized_review" and refs.snake(None) is None


def test_every_facet_has_a_param():
    assert set(refs.FACET_PARAMS.values()) == set(refs.FACETS) | {"brand", "min_rating", "new", "on_sale"}
    listing = schemas.CategoriesProductsSchema().fields
    for name in refs.FACETS:
        assert name in listing and listing[name].metadata["description"]


# ---- listings ------------------------------------------------------------------------

def test_search_defaults():
    data = ok(schemas.ProductsSearchSchema, {"query": " lipstick "})
    assert data["query"] == "lipstick" and data["page"] == 1 and data["sort"] == "RELEVANCY"
    assert data["country"] == "US" and data["language"] == "en" and data["category"] is None
    assert all(data[name] is None for name in list(refs.FACETS) + ["brand", "min_rating", "on_sale", "new",
                                                                   "min_price", "max_price"])


def test_search_filters():
    data = ok(schemas.ProductsSearchSchema, {
        "query": "lipstick", "page": "3", "sort": "Price_Low_To_High", "brand": "MAC Cosmetics, DIOR,DIOR",
        "min_rating": "4", "on_sale": "true", "new": "1", "min_price": "10", "max_price": "40.5",
        "finish": "matte, high_shine", "skin_type": "oilySk", "category": "https://www.sephora.com/shop/lipstick",
        "country": "CA", "language": "FR"})
    assert data["page"] == 3 and data["sort"] == "PRICE_LOW_TO_HIGH" and data["brand"] == ["MAC Cosmetics", "DIOR"]
    assert data["min_rating"] == 4 and data["on_sale"] is True and data["new"] is True
    assert data["min_price"] == 10.0 and data["max_price"] == 40.5
    assert data["finish"] == ["matte", "high_shine"] and data["skin_type"] == ["oilySk"]
    assert data["category"] == "lipstick" and data["country"] == "CA" and data["language"] == "fr"
    assert ok(schemas.ProductsSearchSchema, {"query": "x", "sort": "", "country": ""})["sort"] == "RELEVANCY"


def test_search_rejects():
    assert "Missing" in bad(schemas.ProductsSearchSchema, {}, "query")
    assert "relevance" in bad(schemas.ProductsSearchSchema, {"query": "x", "sort": "cheapest"}, "sort")
    assert "us" in bad(schemas.ProductsSearchSchema, {"query": "x", "country": "fr"}, "country")
    assert "country=ca" in bad(schemas.ProductsSearchSchema, {"query": "x", "language": "fr"}, "language")
    assert "true" in bad(schemas.ProductsSearchSchema, {"query": "x", "on_sale": "false"}, "on_sale")
    bad(schemas.ProductsSearchSchema, {"query": "x", "min_rating": "5"}, "min_rating")
    bad(schemas.ProductsSearchSchema, {"query": "x", "min_rating": "0"}, "min_rating")
    bad(schemas.ProductsSearchSchema, {"query": "x", "min_price": "-1"}, "min_price")
    assert "above" in bad(schemas.ProductsSearchSchema, {"query": "x", "min_price": "50", "max_price": "10"}, "min_price")
    bad(schemas.ProductsSearchSchema, {"query": "x", "page": "0"}, "page")
    bad(schemas.ProductsSearchSchema, {"query": "x", "page": "501"}, "page")
    assert "Unknown" in bad(schemas.ProductsSearchSchema, {"query": "x", "colour": "red"}, "colour")
    assert "sephora.com" in bad(schemas.ProductsSearchSchema, {"query": "x", "category": "not a category"}, "category")


def test_category_and_brand_listings():
    data = ok(schemas.CategoriesProductsSchema, {"category": "cat1230034", "sort": "new", "size": "mini"})
    assert data["category"] == "cat1230034" and data["sort"] == "NEW" and data["size"] == ["mini"]
    assert "Missing" in bad(schemas.CategoriesProductsSchema, {}, "category")
    data = ok(schemas.BrandsProductsSchema, {"brand": "https://www.sephora.com/brand/rare-beauty-by-selena-gomez",
                                             "category": "makeup-cosmetics", "page": "2"})
    assert data["brand"] == "rare-beauty-by-selena-gomez" and data["category"] == "makeup-cosmetics" and data["page"] == 2
    assert "sephora.com" in bad(schemas.BrandsProductsSchema, {"brand": "Rare Beauty"}, "brand")
    assert "Missing" in bad(schemas.BrandsProductsSchema, {}, "brand")


# ---- products ------------------------------------------------------------------------

def test_details():
    assert ok(schemas.ProductsDetailsSchema, {"product": PRODUCT_LINK}) == {
        "product": "P449116", "country": "US", "language": "en"}
    assert ok(schemas.ProductsDetailsSchema, {"product": "2249696", "country": "ca", "language": "fr"}) == {
        "product": "sku:2249696", "country": "CA", "language": "fr"}
    assert "sephora.com" in bad(schemas.ProductsDetailsSchema, {"product": "lipstick"}, "product")
    assert "Missing" in bad(schemas.ProductsDetailsSchema, {}, "product")
    assert "Unknown" in bad(schemas.ProductsDetailsSchema, {"product": "P449116", "url": PRODUCT_LINK}, "url")


def test_reviews():
    data = ok(schemas.ProductsReviewsSchema, {"product": "P449116"})
    assert data == {"product": "P449116", "page": 1, "sort": "SubmissionTime:desc", "rating": None,
                    "verified_only": None, "exclude_incentivized": None, "with_photos": None, "query": None,
                    "language": "en"}
    data = ok(schemas.ProductsReviewsSchema, {"product": "P449116", "page": "4", "sort": "most_helpful",
                                              "rating": "1, 2,2", "verified_only": "true", "with_photos": "yes",
                                              "exclude_incentivized": "1", "query": "vanilla", "language": "all"})
    assert data["page"] == 4 and data["sort"] == "TotalPositiveFeedbackCount:desc" and data["rating"] == ["1", "2"]
    assert data["verified_only"] is True and data["with_photos"] is True and data["exclude_incentivized"] is True
    assert data["query"] == "vanilla" and data["language"] == "all"
    assert "newest" in bad(schemas.ProductsReviewsSchema, {"product": "P449116", "sort": "best"}, "sort")
    assert "not one of" in bad(schemas.ProductsReviewsSchema, {"product": "P449116", "rating": "6"}, "rating")
    bad(schemas.ProductsReviewsSchema, {"product": "P449116", "page": "3001"}, "page")
    bad(schemas.ProductsReviewsSchema, {"product": "P449116", "language": "de"}, "language")
    bad(schemas.ProductsReviewsSchema, {"product": "P449116", "query": "x" * 101}, "query")


def test_questions_similar_barcode_suggestions():
    data = ok(schemas.ProductsQuestionsSchema, {"product": "P449116", "sort": "most_answered"})
    assert data == {"product": "P449116", "page": 1, "sort": "TotalAnswerCount:desc", "query": None}
    bad(schemas.ProductsQuestionsSchema, {"product": "P449116", "sort": "most_helpful"}, "sort")
    assert ok(schemas.ProductsSimilarSchema, {"product": "P449116"}) == {
        "product": "P449116", "limit": 6, "country": "US", "language": "en"}
    assert ok(schemas.ProductsSimilarSchema, {"product": "P449116", "limit": "30"})["limit"] == 30
    bad(schemas.ProductsSimilarSchema, {"product": "P449116", "limit": "31"}, "limit")
    assert ok(schemas.ProductsBarcodeSchema, {"barcode": "3614272761421"}) == {"barcode": "3614272761421"}
    assert "8 to 14 digits" in bad(schemas.ProductsBarcodeSchema, {"barcode": "P449116"}, "barcode")
    assert ok(schemas.SearchSuggestionsSchema, {"query": "lip"}) == {
        "query": "lip", "limit": 10, "country": "US", "language": "en"}
    bad(schemas.SearchSuggestionsSchema, {"query": "lip", "limit": "21"}, "limit")
    bad(schemas.SearchSuggestionsSchema, {}, "query")


# ---- categories, brands, stores ------------------------------------------------------

def test_categories_and_brands_lists():
    assert ok(schemas.CategoriesListSchema, {}) == {"category": None, "country": "US", "language": "en"}
    assert ok(schemas.CategoriesListSchema, {"category": "/shop/skincare", "country": "ca"})["category"] == "skincare"
    assert ok(schemas.BrandsListSchema, {"country": "CA", "language": "fr"}) == {"country": "CA", "language": "fr"}
    assert "country=ca" in bad(schemas.BrandsListSchema, {"language": "fr"}, "language")
    assert "Unknown" in bad(schemas.BrandsListSchema, {"letter": "A"}, "letter")


def test_stores():
    assert ok(schemas.StoresSearchSchema, {"latitude": "37.7749", "longitude": "-122.4194"}) == {
        "latitude": 37.7749, "longitude": -122.4194, "radius": 25, "country": "US"}
    data = ok(schemas.StoresSearchSchema, {"latitude": "43.65", "longitude": "-79.38", "radius": "100", "country": "ca"})
    assert data["radius"] == 100 and data["country"] == "CA"
    assert "Missing" in bad(schemas.StoresSearchSchema, {"longitude": "-122.4"}, "latitude")
    assert "Missing" in bad(schemas.StoresSearchSchema, {"latitude": "37.7", "longitude": ""}, "longitude")
    assert "between" in bad(schemas.StoresSearchSchema, {"latitude": "91", "longitude": "0"}, "latitude")
    assert "between" in bad(schemas.StoresSearchSchema, {"latitude": "0", "longitude": "-181"}, "longitude")
    bad(schemas.StoresSearchSchema, {"latitude": "abc", "longitude": "0"}, "latitude")
    bad(schemas.StoresSearchSchema, {"latitude": "1", "longitude": "1", "radius": "101"}, "radius")
    bad(schemas.StoresSearchSchema, {"latitude": "1", "longitude": "1", "radius": "0"}, "radius")
    assert ok(schemas.StoresDetailsSchema, {"store": "58"}) == {"store": "0058"}
    assert ok(schemas.StoresDetailsSchema, {"store": "https://www.sephora.com/happening/stores/one-loudoun"}) == {
        "store": "slug:one-loudoun"}
    assert "store id" in bad(schemas.StoresDetailsSchema, {"store": "Powell Street"}, "store")


def test_every_field_is_described():
    for name in dir(schemas):
        cls = getattr(schemas, name)
        if isinstance(cls, type) and issubclass(cls, schemas.BaseSchema) and name.endswith("Schema") and not name.startswith("_"):
            for field_name, field in cls().fields.items():
                assert field.metadata.get("description"), f"{name}.{field_name}"
