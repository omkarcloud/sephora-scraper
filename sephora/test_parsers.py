"""Offline tests for sephora/parsers.py against the raw captures in
fixtures/ (taken 2026-12-10 through the package's own fetch.py, as the
site sent them; the ones over 60 KB are packed, .gz).

    python -m pytest sephora/test_parsers.py -q

Fixtures and what each proves:
  search_lipstick.json.gz            a search page: 60 rows, facets, categories
  search_lipstick_sponsored.json.gz  the same search with the site's sponsored rows (62 rows, 12 sponsored)
  search_lipstick_sale.json          rows on sale (list and sale price)
  search_lipstick_mac_ca_fr.json     Canada in French: "22,00 $ - 99,00 $", /ca/fr links
  search_lipstick_past_end.json      page 9 of 3: no rows, no total
  search_redirect_sku.json           a query that is a SKU id: a redirect to its product
  search_no_match.json               no match: errorCode -2 with HTTP 200
  category_moisturizers.json.gz      a category page with its own record (parent, subcategories)
  category_moisturizers_past_end.json      page 14 of 13: no rows, the total kept
  category_moisturizers_far_past_end.json  page 200: no rows, no total, a thinner record
  category_skincare_tatcha.json.gz   a department, filtered by brand and price
  brand_rare_beauty.json.gz          a brand page with its description and FAQ
  brand_rare_beauty_fragrance.json   the brand inside one category
  brands_list.json                   every brand of the US site
  suggestions_lip.json / suggestions_none.json   the search box
  product_P449116.json               a product with five sizes, a video, a value set
  product_P449116_ca_fr.json         the same in Canadian French (a SKU on sale)
  product_P480576_shades.json.gz     24 shades, three out of stock
  product_P513666_sale.json.gz       one shade on sale (onSaleChildSkus)
  product_P528736_no_reviews.json    one SKU, no reviews, no size
  product_P97989778_blush.json.gz    21 shades; HTML in its SEO text, internal codes after its ingredients
  product_P97989778_summary.json.gz  the same product asked with the summary's sentiment source
  page_product_P528736.html.gz       the product page (the fallback upstream) of the same product
  sku_2249696.json                   a SKU record (its product)
  page_menu.html.gz                  a page with the site menu
  page_store_powell.html.gz          a store page (its store id)
  similar_P449116.json               similar products
  stores_san_francisco.json          six stores, one a Sephora at Kohl's
  store_0058.json / store_not_found.json / stores_nowhere.json
  reviews_P519160.json.gz            100 reviews with reviewer attributes and photos
  reviews_P449116_low_verified.json.gz   1 and 2 star reviews of verified purchases
  reviews_P528736_none.json          a product without reviews
  questions_P449116.json.gz          100 questions with 166 answers
  questions_P528736_unanswered.json  one question, no answer
  questions_none.json                no questions
  reviews_P97989778_shades.json.gz / questions_P97989778_shades.json.gz   reviews and questions filed under shades
  barcode_ean_3614272761421.json / barcode_upc_810175611600.json / barcode_none.json
  barcode_upc_840122900020_shade.json    a barcode filed under its product and under its shade (a SKU)
"""
import gzip
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sephora import parsers, refs  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def raw(name):
    opener = gzip.open if name.endswith(".gz") else open
    with opener(os.path.join(FIXTURES, name), "rt", encoding="utf-8") as f:
        return f.read()


def load(name):
    return json.loads(raw(name))


def row(rows, product_id):
    return next(r for r in rows if r["id"] == product_id)


# ---- prices --------------------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("$26.00", (26.0, None)),
    ("$16.00 - $25.00", (16.0, 25.0)),
    ("22,00 $ - 99,00 $", (22.0, 99.0)),
    ("225,00 $", (225.0, None)),
    ("($182.00 value)", (182.0, None)),
    ("$1,250.00", (1250.0, None)),
    ("$20.00 - $20.00", (20.0, None)),
    ("", (None, None)), (None, (None, None)), ("free", (None, None)), (26, (None, None)),
])
def test_price_range(text, expected):
    assert parsers.price_range(text) == expected


def test_pricing_of_a_sku():
    assert parsers.parse_pricing({"listPrice": "$64.00", "salePrice": "$32.00", "valuePrice": "($80.00 value)"}) == {
        "price": 32.0, "price_max": None, "list_price": 64.0, "list_price_max": None, "sale_price": 32.0,
        "sale_price_max": None, "value_price": 80.0, "currency": "USD", "is_on_sale": True}
    empty = parsers.parse_pricing(None, "CA")
    assert empty["price"] is None and empty["currency"] == "CAD" and empty["is_on_sale"] is False


# ---- search --------------------------------------------------------------------------

def test_search_page():
    result = parsers.parse_search(load("search_lipstick.json.gz"))
    assert result["pagination"] == {"page": 1, "items_per_page": 60, "total_pages": 3, "total_count": 173}
    assert len(result["products"]) == 60 and result["redirect"] is None
    assert result["related_searches"][:2] == ["bronzer", "concealer"]
    assert result["categories"][0] == {"id": "cat140006", "name": "Makeup", "product_count": 172}
    first = result["products"][0]
    assert first["id"] == "P510799" and first["brand"] == "MAC Cosmetics" and first["sku_id"] == "2764421"
    assert first["name"] == "M·A·Cximal Silky Matte 12HR Wear Lipstick"
    assert first["link"] == ("https://www.sephora.com/product/mac-cosmetics-m-a-cximal-silky-matte-lipstick-P510799"
                             "?skuId=2764421")
    assert first["image"] == "https://www.sephora.com/productimages/sku/s2764421-main-zoom.jpg"
    assert first["pricing"] == {"price": 16.0, "price_max": 25.0, "list_price": 16.0, "list_price_max": 25.0,
                                "sale_price": None, "sale_price_max": None, "value_price": None, "currency": "USD",
                                "is_on_sale": False}
    assert first["rating"] == 4.59 and first["review_count"] == 783 and first["more_colors_count"] == 27
    assert first["is_bestseller"] is True and first["is_new"] is False and first["is_sponsored"] is False
    assert first["beauty_insider_level"] is None
    assert all(isinstance(r["rating"], (float, type(None))) for r in result["products"])
    assert all(isinstance(r["review_count"], (int, type(None))) for r in result["products"])


def test_search_facets_name_the_param_and_the_values_to_pass():
    facets = {f["param"]: f for f in parsers.parse_search(load("search_lipstick.json.gz"))["facets"]}
    assert list(facets) == ["min_price, max_price", "brand", "min_rating", "finish", "color_family", "benefits",
                            "ingredient_preferences", "coverage", "formulation", "age_range", "on_sale", "size",
                            "shopping_preferences", "new", "skin_type", "skin_concerns", "sun_protection",
                            "bristle_type"]
    assert facets["min_price, max_price"]["values"][:2] == [
        {"value": "-25", "label": "Under $25", "count": None}, {"value": "25-50", "label": "$25 to $50", "count": None}]
    assert facets["brand"]["values"][0] == {"value": "MAC Cosmetics", "label": "MAC Cosmetics", "count": 15}
    assert [v["value"] for v in facets["min_rating"]["values"]] == [4, 3, 2, 1]
    assert facets["on_sale"]["values"][0]["value"] == "true" and facets["new"]["values"][0]["value"] == "true"
    assert {"value": "long_wearing", "label": "Long-wearing"}.items() <= facets["benefits"]["values"][1].items()
    assert "oily_sk" in [v["value"] for v in facets["skin_type"]["values"]]
    # every value goes back to the site's own token
    for facet in facets.values():
        if facet["param"] in refs.FACETS:
            assert all(refs.facet_value(refs.facet_token(v["value"])) == v["value"] for v in facet["values"])
    assert parsers.facet_values(load("search_lipstick.json.gz"), "Brand")[:2] == ["MAC Cosmetics", "Anastasia Beverly Hills"]


def test_sponsored_rows_are_left_out_unless_asked_for():
    payload = load("search_lipstick_sponsored.json.gz")
    assert len(payload["products"]) == 62
    own = parsers.parse_search(payload)["products"]
    assert len(own) == 50 and not any(r["is_sponsored"] for r in own)
    with_ads = parsers.parse_search(payload, with_sponsored=True)["products"]
    assert len(with_ads) == 62 and sum(r["is_sponsored"] for r in with_ads) == 12


@pytest.mark.parametrize("raw_note, note", [
    ("$37.00 value", "$37.00 value"), ("1x Kissing Jelly\n1x Chocolate Soleil Multi-Use Pencil", "1x Kissing Jelly 1x Chocolate Soleil Multi-Use Pencil"),
    ("Standard", None), ("wf", None), ("c", None), ("na", None), ("", None), (None, None),
])
def test_listing_row_note(raw_note, note):
    row = parsers.parse_listing_row({"productId": "P1", "currentSku": {"skuType": raw_note}})
    assert row["sku_note"] == note


def test_search_rows_on_sale():
    result = parsers.parse_search(load("search_lipstick_sale.json"))
    assert result["pagination"]["total_count"] == 10 and len(result["products"]) == 10
    assert all(r["pricing"]["is_on_sale"] and r["pricing"]["sale_price"] < r["pricing"]["list_price"]
               for r in result["products"])
    tom_ford = row(result["products"], "P513666")
    assert tom_ford["pricing"]["price"] == 32.0 and tom_ford["pricing"]["list_price"] == 64.0


def test_search_canada_in_french():
    result = parsers.parse_search(load("search_lipstick_mac_ca_fr.json"), 1, "CA", "fr")
    assert result["pagination"]["total_count"] == 19
    first = result["products"][0]
    assert first["link"].startswith("https://www.sephora.com/ca/fr/product/") and first["id"] == "P513655"
    assert first["pricing"]["price"] == 22.0 and first["pricing"]["price_max"] == 99.0
    assert first["pricing"]["currency"] == "CAD"
    assert result["facets"][1]["name"] == "Marque" and result["facets"][1]["param"] == "brand"


def test_search_page_past_the_end():
    result = parsers.parse_search(load("search_lipstick_past_end.json"), 9)
    assert result["products"] == [] and result["facets"] == [] and result["redirect"] is None
    assert result["pagination"] == {"page": 9, "items_per_page": 60, "total_pages": 0, "total_count": 0}


def test_search_for_a_sku_id_answers_a_redirect():
    result = parsers.parse_search(load("search_redirect_sku.json"))
    assert result["redirect"] == {"type": "product", "product_id": "P449116", "sku_id": "2249696",
                                  "link": "https://www.sephora.com/product/born-in-roma-P449116?skuId=2249696"}
    assert result["products"] == [] and result["pagination"]["total_count"] == 0


def test_search_no_match():
    payload = load("search_no_match.json")
    assert parsers.is_no_match(payload) is True and parsers.is_no_match(load("search_lipstick_sale.json")) is False
    result = parsers.parse_search(payload)
    assert result["products"] == [] and result["pagination"]["total_count"] == 0 and result["redirect"] is None


def test_parsers_survive_junk():
    for junk in (None, {}, [], "x", {"products": None, "refinements": [None, 3], "categories": "x"}):
        assert parsers.parse_search(junk)["products"] == []
        assert parsers.parse_category_listing(junk)["products"] == []
        assert parsers.parse_brand_listing(junk)["brand"]["id"] is None
        assert parsers.parse_product(junk)["skus"] == []
        assert parsers.parse_reviews(junk, "P1") == {"total": 0, "statistics": None, "reviews": []}
        assert parsers.parse_questions(junk, "P1")["questions"] == []
        assert parsers.parse_similar(junk) == [] and parsers.parse_stores(junk) == []
        assert parsers.parse_brands(junk) == [] and parsers.parse_barcode(junk) == []
        assert parsers.parse_suggestions(junk) == {"suggestions": [], "products": [], "categories": []}
    assert parsers.parse_listing_row({"productId": "P1"})["pricing"]["price"] is None


# ---- categories ----------------------------------------------------------------------

def test_category_listing():
    result = parsers.parse_category_listing(load("category_moisturizers.json.gz"))
    assert result["pagination"] == {"page": 1, "items_per_page": 60, "total_pages": 13, "total_count": 734}
    category = result["category"]
    assert category["id"] == "cat1230034" and category["name"] == "Moisturizers"
    assert category["slug"] == "moisturizing-cream-oils-mists" and category["level"] == 1
    assert category["link"] == "https://www.sephora.com/shop/moisturizing-cream-oils-mists"
    assert category["product_count"] == 734
    assert category["parent"] == {"id": "cat150006", "name": "Skincare", "slug": "skincare",
                                  "link": "https://www.sephora.com/shop/skincare"}
    assert category["breadcrumbs"] == [category["parent"]]
    assert category["subcategories"][1] == {"id": "cat60097", "name": "Face Creams", "slug": "face-creams",
                                            "link": "https://www.sephora.com/shop/face-creams", "product_count": 483}
    assert len(category["subcategories"]) == 6 and len(category["related_categories"]) == 6
    assert category["related_links"][0]["link"].startswith("https://www.sephora.com/shop/")
    assert category["seo_title"] == "Face Moisturizers | Sephora"
    first = result["products"][0]
    assert first["id"] == "P519160" and first["variation_type"] == "Size" and first["variant_count"] == 1
    assert first["swatches"][0] == {"sku_id": "2898419", "swatch_image": None,
                                    "image": "https://www.sephora.com/productimages/sku/s2898419-main-zoom.jpg"}
    assert any(s["swatch_image"] for r in result["products"] for s in r["swatches"])
    assert "brand" in [f["param"] for f in result["facets"]]


def test_category_pages_past_the_end():
    past = parsers.parse_category_listing(load("category_moisturizers_past_end.json"), 14)
    assert past["products"] == [] and past["pagination"]["total_count"] == 734 and past["pagination"]["page"] == 14
    assert past["category"]["id"] == "cat1230034"
    far = parsers.parse_category_listing(load("category_moisturizers_far_past_end.json"), 200)
    assert far["products"] == [] and far["pagination"]["total_count"] == 0
    assert far["category"]["id"] == "cat1230034" and far["category"]["subcategories"] == []


def test_department_filtered_by_brand_and_price():
    result = parsers.parse_category_listing(load("category_skincare_tatcha.json.gz"))
    assert result["pagination"]["total_count"] == 28 and len(result["products"]) == 28
    assert {r["brand"] for r in result["products"]} == {"Tatcha"}
    assert all(50 <= r["pricing"]["price"] <= 100 or (r["pricing"]["price_max"] or 0) >= 50 for r in result["products"])
    category = result["category"]
    assert category["id"] == "cat150006" and category["level"] == 0 and category["parent"] is None
    assert category["breadcrumbs"] == [] and len(category["subcategories"]) > 5


# ---- brands --------------------------------------------------------------------------

def test_brand_listing():
    result = parsers.parse_brand_listing(load("brand_rare_beauty.json.gz"))
    brand = result["brand"]
    assert brand["id"] == "6317" and brand["name"] == "Rare Beauty by Selena Gomez"
    assert brand["slug"] == "rare-beauty-by-selena-gomez" and brand["link"].endswith("/brand/rare-beauty-by-selena-gomez")
    assert brand["description"].startswith("Created by Selena Gomez") and "<" not in brand["description"]
    assert brand["faq"][0]["question"] == "Is Rare Beauty sold at Sephora?"
    assert brand["faq"][0]["answer"].startswith("Yes. Rare Beauty by Selena Gomez is available at Sephora")
    assert "makeup favorites across face" in brand["faq"][0]["answer"]         # text inside a link is kept
    assert result["pagination"] == {"page": 1, "items_per_page": 60, "total_pages": 2, "total_count": 72}
    assert result["categories"][0] == {
        "id": "cat140006", "name": "Makeup", "slug": "makeup-cosmetics", "product_count": 52,
        "link": "https://www.sephora.com/brand/rare-beauty-by-selena-gomez/makeup-cosmetics"}
    assert len(result["products"]) == 60 and {r["brand"] for r in result["products"]} == {"Rare Beauty by Selena Gomez"}


def test_brand_inside_a_category():
    result = parsers.parse_brand_listing(load("brand_rare_beauty_fragrance.json"))
    assert result["pagination"]["total_count"] == 19 and result["brand"]["id"] == "6317"
    assert [c["slug"] for c in result["categories"]] == ["fragrance"]


def test_rich_text():
    doc = {"json": {"nodeType": "document", "content": [
        {"nodeType": "paragraph", "content": [{"nodeType": "text", "value": "One "},
                                              {"nodeType": "entry-hyperlink", "content": [{"nodeType": "text", "value": "two"}]}]},
        {"nodeType": "paragraph", "content": [{"nodeType": "text", "value": " three  four "}]}]}}
    assert parsers.rich_text(doc) == "One two\nthree four"
    assert parsers.rich_text(None) is None and parsers.rich_text({"json": {"nodeType": "document", "content": []}}) is None


def test_brands_list():
    brands = parsers.parse_brands(load("brands_list.json"))
    assert len(brands) == 373
    assert brands[0] == {"id": "6801", "name": "AAVRANI", "slug": "aavrani", "letter": "A", "plain_name": "AAVRANI",
                         "link": "https://www.sephora.com/brand/aavrani"}
    ami = next(b for b in brands if b["id"] == "7103")
    assert ami["name"] == "Ami Colé" and ami["plain_name"] == "Ami Cole"
    assert {b["letter"] for b in brands} >= {"A", "S", "#"} and all(b["slug"] for b in brands)
    assert parsers.parse_brands(load("brands_list.json"), "CA", "fr")[0]["link"] == "https://www.sephora.com/ca/fr/brand/aavrani"


# ---- suggestions ---------------------------------------------------------------------

def test_suggestions():
    result = parsers.parse_suggestions(load("suggestions_lip.json"))
    assert result["suggestions"][:3] == ["lip gloss", "lip balm", "lip stain"] and len(result["suggestions"]) == 10
    assert len(result["products"]) == 10
    assert result["products"][0] == {
        "id": "P511921", "name": "Le Chouchou Softening + Smoothing Peptide Daily Lip Balm", "brand": "EADEM",
        "link": "https://www.sephora.com/product/P511921?skuId=2960730", "sku_id": "2960730",
        "image": "https://www.sephora.com/productimages/sku/s2960730-main-zoom-1.jpg", "rating": 4.42,
        "review_count": 3282}
    assert result["categories"][0] == {"name": "Lip Brushes", "slug": "lip-brushes-lipstick-brushes",
                                       "link": "https://www.sephora.com/shop/lip-brushes-lipstick-brushes"}


def test_suggestions_for_a_nonsense_word():
    result = parsers.parse_suggestions(load("suggestions_none.json"))
    assert result["suggestions"] == [] and result["categories"] == []       # the site still offers products


# ---- products ------------------------------------------------------------------------

def test_product():
    product = parsers.parse_product(load("product_P449116.json"))
    assert product["id"] == "P449116" and product["type"] == "standard"
    assert product["name"] == "Donna Born in Roma Eau de Parfum with Bourbon Vanilla & Jasmine"
    assert product["link"] == "https://www.sephora.com/product/born-in-roma-P449116"
    assert product["brand"] == {"id": "1169", "name": "Valentino", "slug": "valentino",
                                "link": "https://www.sephora.com/brand/valentino",
                                "description": "Valentino available at Sephora."}
    assert [c["name"] for c in product["breadcrumbs"]] == ["Fragrance", "Women", "Perfume"]
    assert product["category"] == {"id": "cat60148", "name": "Perfume", "slug": "perfume",
                                   "link": "https://www.sephora.com/shop/perfume"}
    assert product["summary"] == "A floral fragrance inspired by Roman street style."
    assert product["description"].startswith("Fragrance Family: Floral\n\nScent Type: Warm Florals")
    assert product["how_to_use"].startswith("Suggested Usage:\n-Apply to pulse points")
    assert product["ingredients"].startswith("Alcohol, Parfum/Fragrance, Aqua/Water")
    for text in (product["description"], product["how_to_use"], product["ingredients"]):
        assert "<" not in text and "&amp;" not in text
    assert product["rating"] == 4.53 and product["review_count"] == 3045 and product["loves_count"] > 600000
    assert product["variation_type"] == "Size + Concentration + Formulation"
    assert product["pricing"] == {"price": 180.0, "price_max": None, "list_price": 180.0, "list_price_max": None,
                                  "sale_price": None, "sale_price_max": None, "value_price": None, "currency": "USD",
                                  "is_on_sale": False, "lowest_price": 37.0, "highest_price": 180.0}
    assert product["current_sku_id"] == "2249696" and product["sku_count"] == 5
    assert [s["id"] for s in product["skus"]] == ["2249696", "2249688", "2370435", "2249670", "3002409"]
    assert [s["pricing"]["price"] for s in product["skus"]] == [180.0, 145.0, 37.0, 110.0, 150.0]
    assert [s["size"] for s in product["skus"]][:2] == ["3.4 oz/100 ml", "1.7 oz/50 ml"]
    assert product["skus"][4]["pricing"]["value_price"] == 182.0
    assert product["has_samples"] is True and product["review_summary"] is None
    assert product["seo_title"] == "Donna Born In Roma Eau de Parfum - Valentino | Sephora"
    assert product["related_links"][0] == {"name": "Vanilla Bourbon Perfume",
                                           "link": "https://www.sephora.com/buy/vanilla-bourbon-perfume"}
    assert product["review_sentiments"][1] == {
        "sentiment": "smell", "type": "pros", "review_count": 1168,
        "quote": "Donna Born In Roma Eau de Parfum with Bourbon Vanilla & Jasmine is a beautiful smell, I love it!"}
    assert ".internal." not in json.dumps(product)


def test_product_sku():
    sku = parsers.parse_product(load("product_P449116.json"))["skus"][0]
    assert sku["link"] == "https://www.sephora.com/product/born-in-roma-P449116?skuId=2249696"
    assert sku["type"] == "Standard" and sku["variation_value"] == "3.4 oz/100 ml"
    assert sku["image"] == "https://www.sephora.com/productimages/sku/s2249696-main-zoom.jpg"
    assert sku["swatch_image"] == "https://www.sephora.com/productimages/sku/s2249696+sw-42.jpg"
    assert len(sku["images"]) == 7 and sku["images"][0]["link"] == sku["image"] and sku["images"][1]["alt"].endswith("Image 2")
    assert sku["highlights"][0] == {"name": "Layerable Scent", "description": None}
    assert sku["attributes"] == [{"name": "formulation", "values": ["spray"]},
                                 {"name": "fragrance_family", "values": ["floral"]},
                                 {"name": "fragrance_type", "values": ["warm_florals"]}]
    assert sku["disclosures"] == "Flammable" and sku["max_purchase_quantity"] == 10
    assert sku["is_out_of_stock"] is False and sku["is_only_few_left"] is False and sku["is_returnable"] is True
    assert sku["is_coming_soon"] is None           # only a sold-out SKU carries this flag
    assert sku["shipping"] == {"message": "free shipping", "is_free_shipping": True, "is_pickup_eligible": True,
                               "is_reserve_in_store_eligible": True, "is_same_day_eligible": True,
                               "is_hazmat_restricted_in_hawaii": True}
    assert sku["auto_replenish"] == {"is_eligible": True, "frequency": 3, "frequency_unit": "months",
                                     "discount_percent": 5, "price": 171.0}
    assert sku["pay_later"] == {"is_klarna_eligible": True, "is_afterpay_eligible": True,
                                "is_paypal_pay_later_eligible": True}


def test_product_video_takes_its_details_from_the_page_markup():
    video = parsers.parse_product(load("product_P449116.json"))["videos"][0]
    assert video["id"] == "6390393728112"
    assert video["title"] == "Why Valentino Donna Born in Roma is the Ultimate Fragrance Staple"
    assert video["link"] == "https://players.brightcove.net/6072792324001/default_default/index.html?videoId=6390393728112"
    assert video["thumbnail"] == "https://www.sephora.com/contentimages/VideoImagePXM/P449116av2-thumbnail.png"
    assert video["uploaded_at"] == "2026-03-04T08:00:00Z" and video["duration_seconds"] == 34
    assert video["description"].startswith("In this quick video review") and video["transcript"].startswith("As someone with")
    assert video["languages"] == ["fr_CA", "en_US", "en_CA"]


def test_every_video_gets_its_player_link():
    videos = parsers.parse_product(load("product_P97989778_blush.json.gz"))["videos"]
    assert [v["id"] for v in videos] == ["6371493942112", "6371494043112", "6371494352112", "6371493651112"]
    assert all(v["link"] == parsers.VIDEO_PLAYER.format(v["id"]) for v in videos)
    titled = [v for v in videos if v["title"]]
    assert [v["title"] for v in titled] == ["Perfect Blush Routine: Rare Beauty Liquid & Powder Combo Tutorial"]
    assert titled[0]["uploaded_at"] == "2025-04-14T07:00:00Z" and titled[0]["description"].startswith("Learn how to")
    assert titled[0]["transcript"] is None                          # "[MUSIC PLAYING]" is no transcript
    assert videos[0]["title"] is None                               # "P97989778av01.mp4" is a file name, not a title
    assert videos[0]["thumbnail"] == "https://www.sephora.com/contentimages/VideoImagePXM/P97989778av01-thumbnail.png"


def test_product_use_it_with():
    item = parsers.parse_product(load("product_P449116.json"))["use_it_with"][0]
    assert item["product_id"] == "P524869" and item["sku_id"] == "2967719" and item["brand"] == "Valentino"
    assert item["link"] == "https://www.sephora.com/product/vanilla-bliss-hair-body-mist-P524869?skuId=2967719"
    assert item["pricing"]["price"] == 39.0 and item["pricing"]["list_price"] == 49.0 and item["pricing"]["is_on_sale"]
    assert item["is_limited_edition"] is True


def test_product_canada_in_french():
    product = parsers.parse_product(load("product_P449116_ca_fr.json"), "CA", "fr")
    assert product["link"] == "https://www.sephora.com/ca/fr/product/born-in-roma-P449116"
    assert product["pricing"]["price"] == 225.0 and product["pricing"]["currency"] == "CAD"
    assert product["pricing"]["lowest_price"] == 48.0
    assert product["category"]["name"] == "Parfum" and product["category"]["link"].startswith("https://www.sephora.com/ca/fr/shop/")
    assert product["skus"][0]["shipping"]["message"] == "Expédition gratuite"
    on_sale = [s for s in product["skus"] if s["pricing"]["is_on_sale"]]
    assert [s["id"] for s in on_sale] == ["3002409"] and on_sale[0]["pricing"]["sale_price"] == 148.75


def test_product_with_shades():
    product = parsers.parse_product(load("product_P480576_shades.json.gz"))
    assert product["sku_count"] == 24 and product["variation_type"] == "Color"
    assert len({s["id"] for s in product["skus"]}) == 24
    first = product["skus"][0]
    assert first["variation_value"] == "Peony" and first["variation_description"] == "soft cool-toned nude pink"
    assert {"name": "finish", "values": ["matte"]} in first["attributes"]
    assert first["highlights"][1] == {"name": "Cruelty-Free",
                                      "description": "Finished product and ingredients are not tested on animals."}
    assert product["skus"][1]["id"] == "2519270" and product["skus"][1]["variation_value"] == "Haze"
    assert sum(1 for s in product["skus"] if s["is_out_of_stock"]) == 3
    sold_out = next(s for s in product["skus"] if s["is_out_of_stock"])
    assert sold_out["id"] == "2519353" and sold_out["has_back_in_stock_reminder"] is True
    assert sold_out["is_coming_soon"] is False and sold_out["is_store_only"] is False
    assert product["skus"][1]["has_back_in_stock_reminder"] is None       # only a sold-out shade carries the three flags
    assert len(product["use_it_with"]) == 1 and product["videos"] == []
    assert product["seo_description"].startswith("Shop Anastasia Beverly Hills’s Matte & Satin Velvet Lipstick")


def test_product_with_a_shade_on_sale():
    product = parsers.parse_product(load("product_P513666_sale.json.gz"))
    assert product["sku_count"] == 14 and product["pricing"]["is_on_sale"] is False
    assert product["pricing"]["lowest_price"] == 32.0 and product["pricing"]["highest_price"] == 64.0
    on_sale = [s for s in product["skus"] if s["pricing"]["is_on_sale"]]
    assert len(on_sale) == 1 and on_sale[0]["id"] == "2806289" and on_sale[0]["variation_value"] == "Cherry Lush"
    assert on_sale[0]["pricing"]["price"] == 32.0 and on_sale[0]["pricing"]["list_price"] == 64.0
    assert on_sale[0]["is_out_of_stock"] is True


def test_sparse_product_without_reviews():
    product = parsers.parse_product(load("product_P528736_no_reviews.json"))
    assert product["id"] == "P528736" and product["sku_count"] == 1
    assert product["rating"] is None and product["review_count"] is None and product["loves_count"] > 0
    assert product["skus"][0]["size"] is None and product["variation_type"] is None
    assert product["videos"] == [] and product["use_it_with"] == [] and product["review_sentiments"] == []
    assert product["pricing"]["price"] == 61.0 and product["pricing"]["lowest_price"] == 61.0
    assert product["has_samples"] is False


def test_product_text_is_plain():
    product = parsers.parse_product(load("product_P97989778_blush.json.gz"))
    assert product["seo_description"] == ("Shop Rare Beauty’s Soft Pinch Liquid Blush at Sephora. This weightless, "
                                          "long-lasting liquid blush blends and builds beautifully for a soft, healthy flush.")
    raw_skus = {s["skuId"]: s for s in load("product_P97989778_blush.json.gz")["regularChildSkus"]}
    assert "&lt;CK0082&gt;" in raw_skus["2518959"]["ingredientDesc"]           # the site's internal reference
    shade = next(s for s in product["skus"] if s["id"] == "2518959")
    assert shade["ingredients"].endswith("Red 28 Lake (CI 45410), Blue 1 Lake (CI 42090)].")
    assert not any("<" in (s["ingredients"] or "") for s in product["skus"])


def test_review_summary():
    plain, summarized = load("product_P97989778_blush.json.gz"), load("product_P97989778_summary.json.gz")
    assert parsers.review_summary(plain) is None and parsers.review_summary({}) is None
    text = parsers.review_summary(summarized)
    assert text.startswith("Reviews often mention noticeable pigmentation and smooth blendability")
    assert parsers.parse_product(plain)["review_summary"] is None
    assert parsers.parse_product(plain, summary=text)["review_summary"] == text
    assert parsers.parse_product(summarized)["review_summary"] == text          # a record with its own summary
    # the summary's source swaps the review counts for its few themes
    assert [s["sentiment"] for s in parsers.parse_product(summarized)["review_sentiments"]][:2] == ["Blendability", "Dryness"]
    assert parsers.parse_product(plain)["review_sentiments"][3]["review_count"] == 5840


def test_product_page_carries_the_same_product():
    from_page = parsers.page_product(raw("page_product_P528736.html.gz"))
    assert from_page["productId"] == "P528736"
    page, service = parsers.parse_product(from_page), parsers.parse_product(load("product_P528736_no_reviews.json"))
    for key in page:
        if key not in ("skus", "loves_count"):
            assert page[key] == service[key], key
    assert page["skus"][0]["id"] == service["skus"][0]["id"] and page["skus"][0]["pricing"] == service["skus"][0]["pricing"]
    assert parsers.page_product("<html><body>no data</body></html>") is None
    assert parsers.page_product(raw("page_menu.html.gz")) is None           # a page of another kind
    assert parsers.link_store('<script id="linkStore" type="text/json">{not json</script>') is None


def test_sku_record_names_its_product():
    assert parsers.sku_product_id(load("sku_2249696.json")) == "P449116"
    assert parsers.sku_product_id({"targetUrl": "/product/x-P123456?skuId=9"}) == "P123456"
    assert parsers.sku_product_id({}) is None and parsers.sku_product_id(None) is None


def test_similar_products():
    rows = parsers.parse_similar(load("similar_P449116.json"))
    assert [r["id"] for r in rows] == ["P514437", "P504312", "P526126", "P501198", "P504996", "P502245"]
    first = rows[0]
    assert first["name"] == "Donna Born in Roma Extradose Parfum with Vanilla & Blackcurrant"
    assert first["brand"] == "Valentino" and first["sku_id"] == "2837060"
    assert first["link"] == "https://www.sephora.com/product/born-in-roma-donna-extradose-P514437?skuId=2837060"
    assert first["image"] == "https://www.sephora.com/productimages/sku/s2837060-main-zoom.jpg"
    assert first["pricing"] == {"price": 120.0, "price_max": 205.0, "list_price": 120.0, "list_price_max": 205.0,
                                "sale_price": None, "sale_price_max": None, "value_price": None, "currency": "USD",
                                "is_on_sale": False}
    assert rows[2]["pricing"]["price_max"] is None
    assert first["rating"] == 4.75 and first["review_count"] > 1000
    assert {"name": "fragrance_family", "values": ["floral"]} in first["attributes"]
    assert {"name": "brand", "values": ["Valentino"]} in first["attributes"]
    assert first["review_sentiments"][0]["sentiment"] == "smell" and first["review_sentiments"][0]["type"] == "pros"
    assert first["recommendation_type"] == "alternative_items" and "__typename" not in json.dumps(rows)


# ---- the menu ------------------------------------------------------------------------

def test_menu():
    menu = parsers.parse_menu(raw("page_menu.html.gz"))
    assert [i["name"] for i in menu] == ["Gifts & Value Sets", "New", "Makeup", "Skincare", "Fragrance", "Hair",
                                         "Bath & Body", "Mini Size", "Brands", "Gift Cards", "Sale & Offers"]
    assert parsers.count_menu(menu) == 463
    makeup = menu[2]
    assert makeup["type"] == "category" and makeup["category"] == "makeup-cosmetics"
    assert makeup["link"] == "https://www.sephora.com/shop/makeup-cosmetics"
    lip = next(c for c in makeup["children"] if c["name"] == "Lip")
    assert lip["children"][1] == {"name": "Lip Gloss", "type": "category", "category": "lip-gloss", "brand": None,
                                  "link": "https://www.sephora.com/shop/lip-gloss", "children": []}
    brands = menu[8]
    assert brands["type"] == "link" and brands["link"] == "https://www.sephora.com/brands-list"
    collection = next(c for c in brands["children"] if c["name"] == "SEPHORA COLLECTION")
    assert collection["type"] == "brand" and collection["brand"] == "sephora-collection"
    sale = menu[10]
    assert sale["type"] == "group" and sale["link"] is None
    assert sale["children"][0] == {"name": "All Sale", "type": "search", "category": None, "brand": None,
                                   "link": "https://www.sephora.com/sale", "children": []}

    def every(items):
        for item in items:
            yield item
            yield from every(item["children"])
    kinds = {i["type"] for i in every(menu)}
    assert kinds == {"category", "brand", "page", "search", "link", "group"}
    assert all(i["name"] for i in every(menu))
    assert all(i["category"] for i in every(menu) if i["type"] == "category")
    assert parsers.parse_menu("<html></html>") is None
    assert parsers.parse_menu(raw("page_menu.html.gz"), "CA", "fr")[2]["link"] == "https://www.sephora.com/ca/fr/shop/makeup-cosmetics"


# ---- stores --------------------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("10:00AM-08:00PM", ("10:00", "20:00")), ("09:30AM-09:30PM", ("09:30", "21:30")),
    ("12:00PM-06:00PM", ("12:00", "18:00")), ("12:00AM-11:59PM", ("00:00", "23:59")),
    ("", (None, None)), (None, (None, None)), ("Closed", (None, None)),
])
def test_opening_hours(text, expected):
    assert parsers.opening_hours(text) == expected


def test_stores():
    stores = parsers.parse_stores(load("stores_san_francisco.json"))
    assert [(s["id"], s["name"], s["type"], s["distance_miles"]) for s in stores] == [
        ("0058", "POWELL", "sephora", 1), ("0196", "UNION STREET", "sephora", 1.8),
        ("0382", "EMBARCADERO", "sephora", 1.8), ("0632", "STONESTOWN", "sephora", 4.6),
        ("800981", "AT KOHL'S COLMA", "sephora_at_kohls", 7.3), ("1172", "DALY CITY", "sephora", 7.7)]
    powell = stores[0]
    assert powell["slug"] == "san-francisco-powell-street"
    assert powell["link"] == "https://www.sephora.com/happening/stores/san-francisco-powell-street"
    assert powell["address"] == {"line1": "33 POWELL ST", "line2": None, "mall": None, "city": "SAN FRANCISCO",
                                 "state": "CA", "postal_code": "94102-2811", "country": "US"}
    assert powell["phone"] == "4153629360" and powell["timezone"] == "America/Los_Angeles"
    assert powell["latitude"] == 37.78494 and powell["longitude"] == -122.40793
    assert [h["day"] for h in powell["hours"]] == ["monday", "tuesday", "wednesday", "thursday", "friday",
                                                   "saturday", "sunday"]
    assert powell["hours"][6] == {"day": "sunday", "opens": "10:00", "closes": "18:00", "is_closed": False}
    closed = next(h for h in powell["special_hours"] if h["is_closed"])
    assert closed == {"start_date": "2026-12-25", "end_date": "2026-12-25", "opens": None, "closes": None,
                      "is_closed": True, "reason": "Store Closed"}
    assert all(h["reason"] is None for h in powell["special_hours"] if not h["is_closed"])
    assert len(powell["curbside_hours"]) == 7 and powell["opened_on"] == "2003-06-27" and powell["closes_on"] is None
    assert powell["district"] == {"id": "D78", "name": "San Francisco District"}
    assert powell["is_pickup_available"] is True and powell["is_virtual"] is False
    kohls = stores[4]
    assert kohls["curbside_hours"] == [] and kohls["is_pickup_available"] is False and len(kohls["hours"]) == 7


def test_one_store_and_no_store():
    store = parsers.parse_stores(load("store_0058.json"))
    assert len(store) == 1 and store[0]["id"] == "0058" and store[0]["distance_miles"] is None
    assert parsers.parse_stores(load("store_not_found.json")) == []
    assert parsers.parse_stores(load("stores_nowhere.json")) == []


def test_store_page_names_its_store():
    assert parsers.store_id_of_page(raw("page_store_powell.html.gz")) == "0058"
    assert parsers.store_id_of_page("") is None and parsers.store_id_of_page(None) is None


# ---- reviews -------------------------------------------------------------------------

def test_reviews_page():
    result = parsers.parse_reviews(load("reviews_P519160.json.gz"), "P519160")
    assert result["total"] == 3096 and len(result["reviews"]) == 100
    first = result["reviews"][0]
    assert first["id"] == "423520855" and first["product_id"] == "P519160" and first["sku_id"] is None and first["rating"] == 5
    assert first["title"] == "Hailey did NOT disappoint!! Xoxo" and first["text"].startswith("STUNNINGGG")
    assert first["is_recommended"] is True and first["submitted_at"] == "2026-12-10T00:28:14Z"
    assert first["language"] == "en_US" and first["author"]["nickname"] == "jmoney67531"
    assert list(first["author"]) == ["nickname", "attributes"]
    assert first["author"]["attributes"][:2] == [
        {"name": "skin_type", "label": "Skin Type", "value": "normal_sk", "value_label": "Normal"},
        {"name": "age_range", "label": "Age Range", "value": "20s", "value_label": "20's"}]
    assert not any(a["name"] in ("incentivized_review", "staff_context")
                   for r in result["reviews"] for a in r["author"]["attributes"])
    assert sum(r["is_verified_purchase"] for r in result["reviews"]) == 58
    assert sum(r["is_incentivized"] for r in result["reviews"]) == 27
    assert sum(r["is_staff"] for r in result["reviews"]) == 2
    assert {r["product_id"] for r in result["reviews"]} == {"P519160", "P517513"}      # a sibling product's reviews too
    with_photo = next(r for r in result["reviews"] if r["photos"])
    photo = with_photo["photos"][0]
    assert photo["link"].startswith("https://photos-us.bazaarvoice.com/photo/") and photo["thumbnail"] != photo["link"]
    assert photo["caption"] is None                                 # the app's placeholder caption is not a caption
    assert all(isinstance(r["helpful_count"], int) for r in result["reviews"])


def test_reviews_filed_under_a_shade_name_the_product_and_the_shade():
    result = parsers.parse_reviews(load("reviews_P97989778_shades.json.gz"), "P97989778")
    joy = next(r for r in result["reviews"] if r["sku_id"] == "2354140")
    assert joy["product_id"] == "P97989778" and joy["product_name"] == "Soft Pinch Liquid Blush Joy"
    assert {r["product_id"] for r in result["reviews"]} == {"P97989778"}
    assert all(r["sku_id"] and r["sku_id"].isdigit() for r in result["reviews"])
    assert parsers.filed_under("P449117") == ("P449117", None)
    assert parsers.filed_under("2354140", {}) == (None, "2354140")         # a shade the answer does not place
    assert parsers.filed_under(None) == (None, None)
    questions = parsers.parse_questions(load("questions_P97989778_shades.json.gz"), "P97989778")["questions"]
    assert {(q["product_id"], q["sku_id"]) for q in questions} == {("P97989778", None), ("P97989778", "2911741")}


def test_review_statistics():
    stats = parsers.parse_reviews(load("reviews_P519160.json.gz"), "P519160")["statistics"]
    assert stats["average_rating"] == 3.95 and stats["review_count"] == 3122
    assert stats["recommended_count"] == 2298 and stats["not_recommended_count"] == 824
    assert stats["rating_distribution"] == [{"rating": 5, "count": 1980}, {"rating": 4, "count": 278},
                                            {"rating": 3, "count": 133}, {"rating": 2, "count": 197},
                                            {"rating": 1, "count": 534}]
    assert stats["photo_count"] == 623 and stats["first_review_at"] == "2025-08-15T14:19:59Z"
    assert stats["incentivized_count"] == 1261 and stats["staff_count"] == 49
    assert [a["name"] for a in stats["reviewer_attributes"]] == [
        "skin_tone", "skin_type", "eye_color", "hair_color", "age_range", "skin_concerns", "hair_type", "hair_concerns"]
    skin = stats["reviewer_attributes"][1]
    assert skin["label"] == "Skin Type" and {"value": "combo_sk", "label": "Combination", "count": 902} in skin["values"]
    empty = parsers.parse_review_statistics({})
    assert empty["review_count"] == 0 and empty["average_rating"] is None
    assert empty["rating_distribution"] == [{"rating": s, "count": 0} for s in (5, 4, 3, 2, 1)]
    assert set(empty) == set(stats)


def test_filtered_reviews():
    result = parsers.parse_reviews(load("reviews_P449116_low_verified.json.gz"), "P449116")
    assert result["total"] == 23 and len(result["reviews"]) == 23
    assert {r["rating"] for r in result["reviews"]} == {1, 2}
    assert all(r["is_verified_purchase"] for r in result["reviews"])
    assert result["statistics"]["review_count"] == 3106           # the product's own total, not the filter's


def test_product_without_reviews():
    payload = load("reviews_P528736_none.json")
    assert parsers.parse_reviews(payload, "P528736") == {"total": 0, "statistics": None, "reviews": []}
    assert parsers.review_product(payload, "P528736") is None


def test_the_writer_is_never_identified():
    """The review service sends each writer's account id and, on an answer,
    the address it was sent from. Neither may reach an answer of ours."""
    reviews, questions = load("reviews_P519160.json.gz"), load("questions_P449116.json.gz")
    author_id = reviews["Results"][0]["AuthorId"]
    answer = next(iter(questions["Includes"]["Answers"].values()))
    assert author_id and answer["IPAddress"] and answer["AuthorId"]
    out = json.dumps([parsers.parse_reviews(reviews, "P519160"), parsers.parse_questions(questions, "P449116")])
    for secret in (author_id, answer["IPAddress"], answer["AuthorId"], questions["Results"][0]["AuthorId"]):
        assert secret not in out
    ips = {a["IPAddress"] for a in questions["Includes"]["Answers"].values() if a.get("IPAddress")}
    assert len(ips) > 50 and not any(ip in out for ip in ips)
    assert "author_id" not in out and "ip_address" not in out


# ---- questions -----------------------------------------------------------------------

def test_questions_page():
    result = parsers.parse_questions(load("questions_P449116.json.gz"), "P449116")
    assert result["total"] == 150 and len(result["questions"]) == 100
    assert result["statistics"]["question_count"] == 150 and result["statistics"]["answer_count"] == 292
    assert sum(len(q["answers"]) for q in result["questions"]) == 166
    question = result["questions"][1]
    assert question["id"] == "8674384" and question["product_id"] == "P449117" and question["sku_id"] is None
    assert question["question"].startswith("How can I tell which bottle I am going to receive?")
    assert question["submitted_at"] == "2026-10-18T14:45:37Z"
    assert question["author"] == {"nickname": "JessicaM27"} and question["answer_count"] == 1
    assert question["answers"] == [{
        "id": "9033992", "text": "You click on the size that you want. Not sure how else to explain.",
        "submitted_at": "2026-10-22T04:19:52Z", "language": "en_US", "author": {"nickname": "LoloParks", "badges": []},
        "is_best_answer": False, "is_brand_answer": False, "is_featured": False, "is_syndicated": False,
        "helpful_count": 0, "not_helpful_count": 0}]
    assert any(a["is_best_answer"] for q in result["questions"] for a in q["answers"])


def test_question_without_answers_and_no_questions():
    one = parsers.parse_questions(load("questions_P528736_unanswered.json"), "P528736")
    assert one["total"] == 1 and one["questions"][0]["answers"] == [] and one["questions"][0]["answer_count"] == 0
    assert one["statistics"]["question_count"] == 1
    none = parsers.parse_questions(load("questions_none.json"), "P000001")
    assert none["total"] == 0 and none["questions"] == [] and none["statistics"]["question_count"] is None


# ---- barcodes ------------------------------------------------------------------------

def test_barcode_lookup():
    rows = parsers.parse_barcode(load("barcode_ean_3614272761421.json"))
    assert len(rows) == 1
    product = rows[0]
    assert product["id"] == "P449116" and product["brand"] == {"id": "1169", "name": "Valentino"}
    assert product["type"] == "product" and product["product_id"] == "P449116"
    assert product["link"] == "https://www.sephora.com/product/born-in-roma-P449116"
    assert product["image"] == "https://www.sephora.com/productimages/sku/s2249696-main-zoom.jpg"
    assert product["eans"] == ["3614272761421", "3614272761438", "3614272761445"] and product["upcs"] == []
    assert product["category_id"] == "cat60148" and product["is_active"] is True
    assert product["rating"] == 4.54 and product["review_count"] > 3000
    by_upc = parsers.parse_barcode(load("barcode_upc_810175611600.json"))[0]
    assert by_upc["id"] == "P519160" and by_upc["upcs"] == ["810175611600"] and by_upc["gtins"] == ["00810175611600"]
    assert parsers.parse_barcode(load("barcode_none.json")) == []


def test_barcode_of_a_shade():
    rows = parsers.parse_barcode(load("barcode_upc_840122900020_shade.json"))
    assert [(r["id"], r["type"], r["product_id"], r["name"]) for r in rows] == [
        ("P97989778", "product", "P97989778", "Soft Pinch Liquid Blush"),
        ("2362093", "sku", "P97989778", "Soft Pinch Liquid Blush Lucky")]
    assert rows[1]["upcs"] == ["840122900020"] and len(rows[0]["upcs"]) == 15
    assert rows[1]["image"] == "https://www.sephora.com/productimages/sku/s2362093-main-zoom.jpg"
    # a shade whose record names no family still finds its product in its link
    record = dict(load("barcode_upc_840122900020_shade.json")["Results"][1], FamilyIds=[])
    assert parsers.parse_barcode_product(record)["product_id"] == "P97989778"
