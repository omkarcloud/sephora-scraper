"""Raw JSON / HTML -> clean dicts for every /sephora/* endpoint. Pure
functions, no I/O.

Fixtures (fixtures/, captured 2026-12-10 from www.sephora.com and its
review service, untrimmed unless the name says so) are listed in
test_parsers.py next to the parser each one proves.

What the site writes and what comes out:
  * a price is a text in the page's own language: "$26.00", a range
    "$16.00 - $25.00", "225,00 $" on the French Canadian pages, a value
    note "($182.00 value)" -> numbers, with the currency of the country
  * ratings and review counts are texts in a listing ("4.4857", "1709") and
    numbers in a product -> numbers; a product nobody reviewed has neither
  * descriptions, usage and ingredients are HTML -> plain text
  * a product's sizes and shades are SKUs: the one the page opens on
    (currentSku) plus regularChildSkus and, for the ones on sale,
    onSaleChildSkus; a product with one SKU has neither list
  * a link is a path (/product/...-P449116?skuId=...) -> an absolute link
  * the review service's records carry the writer's account id and, on an
    answer, the address it was sent from: neither is read here
"""
import json
import re

from scraper_utils.dates import iso_day, iso_utc
from scraper_utils.text import clean, html_to_text
from scraper_utils.values import as_dict, as_list, g, number, price_number, rating as _rating, to_int
from sephora import refs
from sephora.refs import CURRENCIES, absolute_link

PAGE_SIZE = 60
NO_MATCH_CODE = -2          # the search call's errorCode for "no match"

_LINK_STORE_RE = re.compile(r'<script id="linkStore"[^>]*>(.*?)</script>', re.S)
_STORE_ID_RE = re.compile(r'"storeId"\s*:\s*"([0-9]{1,6})"')
_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_HOURS_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*([AP]M)\s*-\s*(\d{1,2}):(\d{2})\s*([AP]M)\s*$", re.I)
_STORE_TYPES = {"SEPHORA": "sephora", "SIKLS": "sephora_at_kohls"}


# ---- small helpers -------------------------------------------------------------------

def _flag(value):
    """A real bool as it is; a missing or null flag is None."""
    return value if isinstance(value, bool) else None


def _text(value):
    """HTML or plain text -> plain text; '' and None -> None."""
    if not isinstance(value, str) or not value.strip():
        return None
    if "<" in value and ">" in value:
        return html_to_text(value)
    return clean(value)


def _named(value):
    """A label the site fills with a word when there is none: "None" (a
    product sold in one size has variationType "None"), "na" (skuType)."""
    value = clean(value)
    return None if not value or value.lower() in ("none", "na", "n/a") else value


def _count(value):
    """A count the site writes as a number or as text ("1709"); None when absent."""
    n = to_int(value)
    return n if n is not None and n >= 0 else None


def price_range(value):
    """A price text -> (low, high): "$26.00" -> (26.0, None), "$16.00 -
    $25.00" -> (16.0, 25.0), "22,00 $ - 99,00 $" -> (22.0, 99.0); None,
    '' and a text without a number -> (None, None)."""
    if not isinstance(value, str) or not value.strip():
        return None, None
    parts = [p for p in re.split(r"\s+-\s+", value.strip()) if p]
    low = price_number(parts[0]) if parts else None
    high = price_number(parts[1]) if len(parts) > 1 else None
    if low is not None and high is not None and high <= low:
        high = None
    return (float(low) if low is not None else None), (float(high) if high is not None else None)


def parse_pricing(sku, country="US"):
    """A SKU's (or a listing row's currentSku's) prices. `price` is what a
    shopper pays now: the sale price when there is one, else the list
    price; a `_max` is set only where the site shows a range."""
    sku = as_dict(sku)
    list_low, list_high = price_range(sku.get("listPrice"))
    sale_low, sale_high = price_range(sku.get("salePrice"))
    value_low, _ = price_range(sku.get("valuePrice"))
    return {
        "price": sale_low if sale_low is not None else list_low,
        "price_max": sale_high if sale_low is not None else list_high,
        "list_price": list_low,
        "list_price_max": list_high,
        "sale_price": sale_low,
        "sale_price_max": sale_high,
        "value_price": value_low,
        "currency": CURRENCIES.get((country or "US").upper()),
        "is_on_sale": sale_low is not None,
    }


def _image(link):
    """A product image link at its full size (the listing asks for a
    270 px rendition with ?imwidth=)."""
    if not isinstance(link, str) or not link.strip():
        return None
    link = absolute_link(link.strip())
    return re.sub(r"\?imwidth=\d+(&pb=[^&]*)?$", "", link) if link else None


def _product_id_of(link):
    match = re.search(r"-?(P[0-9]{3,12})(?:[/?#]|$)", link or "")
    return match.group(1) if match else None


def _sku_id_of(link):
    match = re.search(r"[?&]skuId=([0-9]+)", link or "")
    return match.group(1) if match else None


# ---- listings: search, category and brand pages --------------------------------------

def parse_listing_row(row, country="US", language="en"):
    """One product of a result page."""
    row = as_dict(row)
    sku = as_dict(row.get("currentSku"))
    product_id = row.get("productId")
    sku_id = sku.get("skuId")
    return {
        "id": product_id,
        "name": clean(row.get("displayName") or row.get("productName")),
        "brand": clean(row.get("brandName")),
        "link": absolute_link(row.get("targetUrl"), country, language)
        or refs.product_link(product_id, sku_id, country, language),
        "sku_id": sku_id,
        "image": _image(row.get("heroImage")),
        "alternate_image": _image(row.get("altImage")) if row.get("altImage") != row.get("heroImage") else None,
        "pricing": parse_pricing(sku, country),
        "rating": _rating(row.get("rating")),
        "review_count": _count(row.get("reviews")),
        "variation_type": _named(row.get("variationType")),
        "variant_count": _count(row.get("numberOfVariants")),
        "more_colors_count": _count(row.get("moreColors")),
        "swatches": [{"sku_id": s.get("skuId"), "image": _image(s.get("heroImage")),
                      "swatch_image": absolute_link(s.get("swatch"))}
                     for s in as_list(row.get("swatchSelectors")) if isinstance(s, dict)],
        "sku_note": _sku_note(sku.get("skuType")),
        "is_new": _flag(sku.get("isNew")),
        "is_bestseller": _flag(sku.get("isBestseller")),
        "is_limited_edition": _flag(sku.get("isLimitedEdition")),
        "is_limited_time_offer": _flag(sku.get("isLimitedTimeOffer")),
        "is_online_only": _flag(sku.get("isOnlineOnly")),
        "is_sephora_exclusive": _flag(sku.get("isSephoraExclusive")),
        "is_app_exclusive": _flag(sku.get("isAppExclusive")),
        "is_beauty_insider_exclusive": _flag(sku.get("isBI")),
        "beauty_insider_level": _insider_level(sku.get("biExclusiveLevel")),
        "is_sponsored": bool(row.get("sponsored")),
    }


_SKU_CODES = ("standard", "classic", "na", "n/a", "none")


def _sku_note(value):
    """A listing row's skuType: mostly a short note under the product's
    name ("$37.00 value", what a set includes), sometimes an internal code
    (Standard, wf, c, na), which is no note."""
    value = _text(value)
    if not value or len(value) < 4 or value.lower() in _SKU_CODES:
        return None
    return value


def _insider_level(value):
    """biExclusiveLevel: "none" for everyone, else the member tier."""
    return _named(value)


def parse_rows(payload, country="US", language="en", with_sponsored=False):
    rows = [parse_listing_row(r, country, language) for r in as_list(as_dict(payload).get("products"))
            if isinstance(r, dict)]
    return rows if with_sponsored else [r for r in rows if not r["is_sponsored"]]


def parse_facets(payload):
    """The filters a result page offers, each with the param that takes it
    and the values to pass. The store and delivery filters need a store or
    a postcode and are left out, as is the shopper's saved preferences."""
    facets = []
    for facet in as_list(as_dict(payload).get("refinements")):
        if not isinstance(facet, dict):
            continue
        label = clean(facet.get("displayName"))
        kind = facet.get("type")
        if kind == "range":
            facets.append({"name": label, "param": "min_price, max_price", "values": [
                {"value": _price_bounds(v.get("refinementValue")), "label": clean(v.get("refinementValueDisplayName")),
                 "count": None}
                for v in as_list(facet.get("values")) if isinstance(v, dict) and "ptype" not in (v.get("refinementValue") or "")]})
            continue
        values, param = [], None
        for v in as_list(facet.get("values")):
            match = re.match(r"filters\[([^\]]+)\]=(.*)$", as_dict(v).get("refinementValue") or "")
            if not match:
                continue
            key, token = match.group(1), match.group(2)
            param = refs.FACET_PARAMS.get(key)
            if not param or not token:
                param = None
                continue
            values.append({"value": _facet_value(key, token), "label": clean(v.get("refinementValueDisplayName")),
                           "count": _count(v.get("count"))})
        if param and values:
            facets.append({"name": label, "param": param, "values": values})
    return facets


def _facet_value(key, token):
    if key == refs.RATING_FACET:
        match = re.match(r'"?(\d)"?-', token)
        return int(match.group(1)) if match else token
    if key in (refs.NEW_FACET, refs.SALE_FACET):
        return token
    if key == refs.BRAND_FACET:
        return token
    return refs.facet_value(token)


def _price_bounds(value):
    """'pl=25&ph=50' -> '25-50'; an open end is left empty ('-25', '100-')."""
    match = re.match(r"pl=([^&]*)&ph=([^&]*)", value or "")
    if not match:
        return None
    low, high = match.group(1), match.group(2)
    return f"{'' if low == 'min' else low}-{'' if high == 'max' else high}"


def parse_result_categories(payload):
    """The categories a search's products fall in, with counts:
    [{id, name, product_count}]. The id is what `category` takes."""
    return [{"id": cat.get("nodeStr"), "name": clean(cat.get("displayName")),
             "product_count": _count(cat.get("recordCount"))}
            for cat in as_list(as_dict(payload).get("categories")) if isinstance(cat, dict) and cat.get("nodeStr")]


def parse_brand_categories(payload, country="US", language="en"):
    """The categories a brand's products fall in: [{id, name, slug, link,
    product_count}]. The slug is what brands/products takes as `category`."""
    rows = []
    for cat in as_list(as_dict(payload).get("categories")):
        if not isinstance(cat, dict) or not cat.get("nodeStr"):
            continue
        link = cat.get("targetUrl")
        rows.append({"id": cat.get("nodeStr"), "name": clean(cat.get("displayName")),
                     "slug": link.rstrip("/").rsplit("/", 1)[-1] if isinstance(link, str) and link.count("/") >= 3 else None,
                     "link": absolute_link(link, country, language),
                     "product_count": _count(cat.get("recordCount"))})
    return rows


def _pagination(page, total):
    total = total or 0
    return {"page": page, "items_per_page": PAGE_SIZE, "total_pages": -(-total // PAGE_SIZE) if total else 0,
            "total_count": total}


def is_no_match(payload):
    """The search call's own "no match" answer (HTTP 200, errorCode -2)."""
    payload = as_dict(payload)
    return payload.get("errorCode") == NO_MATCH_CODE or "noSearchResult" in as_dict(payload.get("errors"))


def parse_search(payload, page=1, country="US", language="en", with_sponsored=False):
    """A search answer in any of its shapes: rows; a redirect to one
    product (the query was a product or SKU id); "no match"; a page past
    the end (no `products`)."""
    payload = as_dict(payload)
    target = as_dict(payload.get("searchRedirectTarget"))
    redirect = None
    if target.get("targetValue"):
        link = re.sub(r"[?&]keyword=[^&]*$", "", target["targetValue"])
        redirect = {"type": clean(target.get("targetScreen")), "product_id": _product_id_of(link),
                    "sku_id": _sku_id_of(link), "link": absolute_link(link, country, language)}
    rows = parse_rows(payload, country, language, with_sponsored)
    total = _count(payload.get("totalProducts"))
    return {
        "redirect": redirect,
        "related_searches": [clean(s) for s in as_list(payload.get("relatedSearches")) if clean(s)],
        "categories": parse_result_categories(payload),
        "facets": parse_facets(payload),
        "products": rows,
        "pagination": _pagination(page, total),
    }


def _category_node(node, country, language):
    node = as_dict(node)
    link = node.get("targetUrl")
    return {
        "id": node.get("categoryId"),
        "name": clean(node.get("displayName")),
        "slug": refs.slug_of(link, "shop"),
        "link": absolute_link(link, country, language),
        "product_count": _count(node.get("recordCount")),
    }


def _selected_path(nodes, wanted_id):
    """The chain of tree nodes from a root down to the category `wanted_id`
    (the one the listing is of); [] when the tree does not hold it."""
    for node in as_list(nodes):
        if not isinstance(node, dict):
            continue
        if node.get("categoryId") == wanted_id:
            return [node]
        below = _selected_path(node.get("subCategories"), wanted_id)
        if below:
            return [node] + below
    return []


def parse_category(payload, country="US", language="en"):
    """A category's own record from its listing answer: id, name, link,
    product count, the path from its department and its subcategories with
    their counts."""
    payload = as_dict(payload)
    category_id = payload.get("categoryId")
    path = _selected_path(payload.get("categories"), category_id)
    own = path[-1] if path else {}
    parent = as_dict(payload.get("parentCategory"))
    seo_name = payload.get("seoName") or refs.slug_of(payload.get("targetUrl"), "shop")
    return {
        "id": category_id,
        "name": clean(payload.get("displayName")),
        "slug": seo_name,
        "link": absolute_link(payload.get("targetUrl") or payload.get("seoCanonicalUrl"), country, language),
        "product_count": _count(payload.get("totalProducts")),
        "level": to_int(own.get("level")),
        "parent": {"id": parent.get("categoryId"), "name": clean(parent.get("displayName")),
                   "slug": refs.slug_of(parent.get("targetUrl"), "shop"),
                   "link": absolute_link(parent.get("targetUrl"), country, language)} if parent.get("categoryId") else None,
        "breadcrumbs": [{k: v for k, v in _category_node(n, country, language).items() if k != "product_count"}
                        for n in path[:-1]],
        "subcategories": [_category_node(n, country, language) for n in as_list(own.get("subCategories"))
                          if isinstance(n, dict)],
        "related_categories": [{"id": r.get("filterValue"), "name": clean(r.get("displayName"))}
                               for r in as_list(payload.get("relatedCategories"))
                               if isinstance(r, dict) and r.get("filterValue")],
        "related_links": _equity_links(payload),
        "seo_title": clean(payload.get("seoTitle")),
        "seo_description": _text(payload.get("seoMetaDescription")),
    }


def _equity_links(payload):
    """The "related pages" block under a listing: [{name, link}]."""
    return [{"name": clean(l.get("anchorText")), "link": absolute_link(l.get("url"))}
            for l in as_list(g(payload, "linkEquityBlock", "links")) if isinstance(l, dict) and l.get("url")]


def parse_category_listing(payload, page=1, country="US", language="en", with_sponsored=False):
    payload = as_dict(payload)
    return {
        "category": parse_category(payload, country, language),
        "facets": parse_facets(payload),
        "products": parse_rows(payload, country, language, with_sponsored),
        "pagination": _pagination(page, _count(payload.get("totalProducts"))),
    }


def rich_text(node):
    """A rich-text document of the site's CMS ({nodeType, content, value})
    -> its plain text, paragraphs on their own lines."""
    if isinstance(node, dict) and "json" in node:
        node = node["json"]
    if not isinstance(node, dict):
        return None

    def walk(n):
        if not isinstance(n, dict):
            return ""
        if n.get("nodeType") == "text":
            return n.get("value") or ""
        inner = "".join(walk(c) for c in as_list(n.get("content")))
        if n.get("nodeType") in ("paragraph", "list-item") or str(n.get("nodeType")).startswith("heading"):
            return inner.strip() + "\n"
        return inner
    text = re.sub(r"[ \t]+", " ", walk(node))
    text = "\n".join(line.strip() for line in text.splitlines() if line.strip())
    return text or None


def parse_brand(payload, country="US", language="en"):
    """A brand's own record from its listing answer."""
    payload = as_dict(payload)
    description = _text(payload.get("longDescription")) or _text(payload.get("description"))
    faq = [{"question": rich_text(item.get("question")), "answer": rich_text(item.get("answer"))}
           for item in as_list(g(payload, "content", "faqCollection", "items")) if isinstance(item, dict)]
    slug = payload.get("seoName") or refs.slug_of(payload.get("targetUrl"), "brand")
    return {
        "id": payload.get("brandId"),
        "name": clean(payload.get("displayName") or payload.get("shortName")),
        "slug": slug,
        "link": absolute_link(payload.get("targetUrl") or payload.get("seoCanonicalUrl"), country, language),
        "description": description,
        "product_count": _count(payload.get("totalProducts")),
        "faq": [f for f in faq if f["question"]],
        "related_links": _equity_links(payload),
        "seo_title": clean(payload.get("seoTitle")),
        "seo_description": _text(payload.get("seoMetaDescription")),
    }


def parse_brand_listing(payload, page=1, country="US", language="en", with_sponsored=False):
    payload = as_dict(payload)
    return {
        "brand": parse_brand(payload, country, language),
        "categories": parse_brand_categories(payload, country, language),
        "facets": parse_facets(payload),
        "products": parse_rows(payload, country, language, with_sponsored),
        "pagination": _pagination(page, _count(payload.get("totalProducts"))),
    }


def facet_values(payload, key):
    """The raw values a listing's facet `key` offers (how the site writes
    a brand's name, for one)."""
    values = []
    for facet in as_list(as_dict(payload).get("refinements")):
        for v in as_list(as_dict(facet).get("values")):
            match = re.match(r"filters\[([^\]]+)\]=(.*)$", as_dict(v).get("refinementValue") or "")
            if match and match.group(1) == key and match.group(2):
                values.append(match.group(2))
    return values


# ---- brands/list ---------------------------------------------------------------------

def parse_brands(payload, country="US", language="en"):
    """Every brand of the country's site, A to Z as the site lists them."""
    brands = []
    for letter, group in as_dict(as_dict(payload).get("groupedBrands")).items():
        for b in as_list(as_dict(group).get("brands")):
            if not isinstance(b, dict) or not b.get("brandId"):
                continue
            brands.append({
                "id": b.get("brandId"),
                "name": clean(b.get("shortName")),
                "slug": refs.slug_of(b.get("targetUrl"), "brand"),
                "link": absolute_link(b.get("targetUrl"), country, language),
                "letter": letter,
                "plain_name": clean(b.get("normalizedBrandName")),
            })
    return brands


# ---- search/suggestions --------------------------------------------------------------

def parse_suggestions(payload, country="US", language="en"):
    """The search box's answer: search terms, products and categories."""
    payload = as_dict(payload)
    terms, products = [], []
    for item in as_list(payload.get("typeAheadTerms")):
        if not isinstance(item, dict):
            continue
        if item.get("productId"):
            sku = as_dict(item.get("defaultSku"))
            products.append({
                "id": item.get("productId"),
                "name": clean(item.get("productName")),
                "brand": clean(item.get("brandName")),
                "link": refs.product_link(item.get("productId"), sku.get("skuId"), country, language),
                "sku_id": sku.get("skuId"),
                "image": _image(g(sku, "skuImages", "imageUrl")),
                "rating": _rating(item.get("rating")),
                "review_count": _count(item.get("totalReviews")),
            })
        elif clean(item.get("term")):
            terms.append(clean(item.get("term")))
    categories = [{"name": clean(c.get("value")), "slug": refs.slug_of(c.get("url"), "shop"),
                   "link": absolute_link(c.get("url"), country, language)}
                  for c in as_list(payload.get("trendingCategories")) if isinstance(c, dict) and c.get("value")]
    return {"suggestions": terms, "products": products, "categories": categories}


# ---- products/details ----------------------------------------------------------------

def link_store(html):
    """The page data a sephora.com page carries in script#linkStore -> the
    dict; None for a page without one."""
    match = _LINK_STORE_RE.search(html or "")
    if not match:
        return None
    try:
        data = json.loads(match.group(1))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def page_product(html):
    """The product object of a product page (the same object the product
    service answers); None when the page has none."""
    product = g(link_store(html), "page", "product")
    return product if isinstance(product, dict) and product.get("productId") else None


def _sku_images(sku):
    """A SKU's pictures, the main one first: [{link, alt}]."""
    images, seen = [], set()
    for image in [as_dict(sku.get("skuImages"))] + [i for i in as_list(sku.get("alternateImages")) if isinstance(i, dict)]:
        link = _image(image.get("imageUrl") or image.get("image250"))
        if link and link not in seen:
            seen.add(link)
            images.append({"link": link, "alt": clean(image.get("altText"))})
    return images


def _highlights(sku):
    """The badges under a product's name: [{name, description}]."""
    return [{"name": clean(h.get("name")), "description": _text(h.get("description"))}
            for h in as_list(sku.get("highlights")) if isinstance(h, dict) and clean(h.get("name"))]


_INTERNAL_CODE_RE = re.compile(r"\s*<[A-Z]{1,4}[0-9]{2,8}>")


def _ingredients(value):
    """An ingredient list as plain text, without the internal reference the
    site leaves at its end ("…(CI 42090)].<CK0082>")."""
    text = _text(value)
    return (_INTERNAL_CODE_RE.sub("", text).strip() or None) if text else None


def _attributes(sku):
    """The facet values a SKU is filed under: [{name, values}] with the
    names and values the listing filters take."""
    rows = []
    for item in as_list(sku.get("skuRefinements")):
        if not isinstance(item, dict) or not item.get("key"):
            continue
        rows.append({"name": refs.FACET_PARAMS.get(item["key"]) or refs.snake(item["key"]),
                     "values": [refs.facet_value(v) for v in as_list(item.get("values")) if isinstance(v, str)]})
    return rows


def parse_sku(sku, country="US", language="en"):
    """One size or shade of a product."""
    sku = as_dict(sku)
    flags = as_dict(sku.get("actionFlags"))
    return {
        "id": sku.get("skuId"),
        "link": absolute_link(sku.get("targetUrl"), country, language),
        "type": clean(sku.get("typeDisplayName") or sku.get("type")),
        "size": clean(sku.get("size")),
        "variation_type": _named(sku.get("variationTypeDisplayName") or sku.get("variationType")),
        "variation_value": clean(sku.get("variationValue")),
        "variation_description": clean(sku.get("variationDesc")),
        "pricing": parse_pricing(sku, country),
        "image": _image(g(sku, "skuImages", "imageUrl")),
        "swatch_image": absolute_link(sku.get("smallImage")),
        "images": _sku_images(sku),
        "highlights": _highlights(sku),
        "attributes": _attributes(sku),
        "ingredients": _ingredients(sku.get("ingredientDesc")),
        "disclosures": _text(sku.get("skuDisclosures")),
        "max_purchase_quantity": _count(sku.get("maxPurchaseQuantity")),
        "is_out_of_stock": _flag(sku.get("isOutOfStock")),
        "is_only_few_left": _flag(sku.get("isOnlyFewLeft")),
        "is_coming_soon": _flag(sku.get("isComingSoonTreatment")),
        "is_store_only": _flag(sku.get("isShowAsStoreOnlyTreatment")),
        "has_back_in_stock_reminder": _flag(sku.get("isWithBackInStockTreatment")),
        "is_new": _flag(sku.get("isNew")),
        "is_limited_edition": _flag(sku.get("isLimitedEdition")),
        "is_limited_time_offer": _flag(sku.get("isLimitedTimeOffer")),
        "is_online_only": _flag(sku.get("isOnlineOnly")),
        "is_sephora_exclusive": _flag(sku.get("isSephoraExclusive")),
        "is_app_exclusive": _flag(sku.get("isAppExclusive")),
        "is_beauty_insider_only": _flag(sku.get("isBiOnly")),
        "is_beauty_insider_reward": _flag(sku.get("isBiReward")),
        "beauty_insider_level": _insider_level(sku.get("biExclusiveLevel")),
        "is_first_access": _flag(sku.get("isFirstAccess")),
        "is_free": _flag(sku.get("isFree")),
        "is_returnable": _flag(sku.get("isReturnable")),
        "shipping": {
            "message": clean(sku.get("freeShippingMessage")),
            "is_free_shipping": _flag(sku.get("isFreeShippingSku")),
            "is_pickup_eligible": _flag(sku.get("isPickUpEligibleSku")),
            "is_reserve_in_store_eligible": _flag(sku.get("isRopisEligibleSku")),
            "is_same_day_eligible": _flag(sku.get("isSameDayEligibleSku")),
            "is_hazmat_restricted_in_hawaii": _flag(sku.get("hawaiiHazmatFlag")),
        },
        "auto_replenish": {
            "is_eligible": _flag(sku.get("isReplenishmentEligible")),
            "frequency": _count(sku.get("replenishmentFreqNum")),
            "frequency_unit": (clean(sku.get("replenishmentFreqType")) or "").lower() or None,
            "discount_percent": number(sku.get("replenishmentAdjuster"))
            if sku.get("replenishmentAdjusterType") == "P" else None,
            "price": price_range(sku.get("replenishmentAdjusterPrice"))[0],
        },
        "pay_later": {
            "is_klarna_eligible": _flag(flags.get("isKlarnaEligible")),
            "is_afterpay_eligible": _flag(flags.get("isAfterpayEligible")),
            "is_paypal_pay_later_eligible": _flag(flags.get("isPayPalPayLaterEligible")
                                                  if "isPayPalPayLaterEligible" in flags
                                                  else sku.get("isPayPalPayLaterEligible")),
        },
    }


def _breadcrumbs(category, country, language):
    """parentCategory nests leaf -> root: the path root first."""
    path = []
    node = as_dict(category)
    while node.get("categoryId") and len(path) < 10:
        path.append({"id": node.get("categoryId"), "name": clean(node.get("displayName")),
                     "slug": refs.slug_of(node.get("targetUrl"), "shop"),
                     "link": absolute_link(node.get("targetUrl"), country, language)})
        node = as_dict(node.get("parentCategory"))
    return list(reversed(path))


def _companion(sku, country, language):
    """A "use it with" item: a SKU of another product."""
    sku = as_dict(sku)
    return {
        "product_id": sku.get("productId") or _product_id_of(sku.get("targetUrl")),
        "sku_id": sku.get("skuId"),
        "name": clean(sku.get("productName")),
        "brand": clean(sku.get("brandName")),
        "link": absolute_link(sku.get("targetUrl"), country, language),
        "image": _image(sku.get("image") or g(sku, "skuImages", "imageUrl")),
        "size": clean(sku.get("size")),
        "variation_type": _named(sku.get("variationTypeDisplayName") or sku.get("variationType")),
        "variation_value": clean(sku.get("variationValue")),
        "pricing": parse_pricing(sku, country),
        "is_out_of_stock": _flag(sku.get("isOutOfStock")),
        "is_new": _flag(sku.get("isNew")),
        "is_limited_edition": _flag(sku.get("isLimitedEdition")),
        "is_online_only": _flag(sku.get("isOnlineOnly")),
        "is_sephora_exclusive": _flag(sku.get("isSephoraExclusive")),
    }


_DURATION_RE = re.compile(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?$")


def _seconds(duration):
    """An ISO 8601 duration ("PT1M33.5S") -> seconds, rounded; None for anything else."""
    match = _DURATION_RE.match(duration or "")
    if not match or not any(match.groups()):
        return None
    hours, minutes, seconds = (float(x) if x else 0 for x in match.groups())
    return round(hours * 3600 + minutes * 60 + seconds)


# Sephora's videos play in its Brightcove player; the page's own video markup links them this way
# (embedUrl, the same account on every product seen, 2026-12-11), by the video's id (filePath)
VIDEO_PLAYER = "https://players.brightcove.net/6072792324001/default_default/index.html?videoId={}"
_FILE_NAME_RE = re.compile(r"\.(?:mp4|mov|m4v|webm)$", re.I)
_TRANSCRIPT_NOISE_RE = re.compile(r"^\W*\[(?:music|music playing|no audio)\]\W*$", re.I)


def _video_title(*values):
    """A video's title; a bare file name ("P97989778av01.mp4") is none."""
    for value in values:
        value = clean(value)
        if value and not _FILE_NAME_RE.search(value):
            return value
    return None


def _videos_of(raw):
    """A product's videos. The product lists them (id, title, still); the
    page's own video markup, matched by the still, adds the real title, the
    description, the upload date, the length and the transcript where the
    page has it. Every video plays at its player link, built from its id."""
    marked = {}
    for item in as_list(raw.get("schemas")):
        if isinstance(item, dict) and item.get("@type") == "VideoObject" and item.get("thumbnailUrl"):
            marked.setdefault(item["thumbnailUrl"], item)
    videos = []
    for video in as_list(raw.get("productVideos")):
        if not isinstance(video, dict):
            continue
        markup = marked.get(video.get("startImagePath")) or {}
        player = markup.get("embedUrl")
        video_id = clean(video.get("filePath"))
        if isinstance(player, str) and player.startswith("http://"):
            player = "https" + player[4:]
        transcript = _text(markup.get("transcript"))
        videos.append({
            "id": video_id,
            "title": _video_title(markup.get("name"), video.get("videoTitle"), video.get("name")),
            "description": _text(markup.get("description")),
            "link": player or (VIDEO_PLAYER.format(video_id) if video_id and video_id.isdigit() else None),
            "thumbnail": absolute_link(video.get("startImagePath")),
            "uploaded_at": iso_utc(markup.get("uploadDate")),
            "duration_seconds": _seconds(markup.get("duration")),
            "transcript": None if transcript and _TRANSCRIPT_NOISE_RE.match(transcript) else transcript,
            "languages": [l for l in as_list(video.get("availableLocales")) if isinstance(l, str)],
        })
    return videos


def _sentiment(item):
    item = as_dict(item)
    return {"sentiment": clean(item.get("sentiment")), "type": (clean(item.get("type")) or "").lower() or None,
            "review_count": _count(item.get("count")), "quote": clean(g(item, "representativeQuote", "quote"))}


def review_summary(payload):
    """Sephora's AI summary of a product's reviews from a product record
    (the summary call's, or a product page's); None when it has none."""
    return _text(g(payload, "sentimentsSummary", "summary"))


def parse_product(raw, country="US", language="en", summary=None):
    """A product in full, from the product service's answer or from a
    product page's object (page_product): the two are one shape, except
    that the page lists the opening SKU among regularChildSkus as well.
    `summary` is the review summary of the summary call (fetch.py); the
    record's own summary, when it has one, comes first."""
    raw = as_dict(raw)
    details = as_dict(raw.get("productDetails"))
    brand = as_dict(details.get("brand"))
    current = as_dict(raw.get("currentSku"))
    skus, seen = [], set()
    for sku in [current] + as_list(raw.get("regularChildSkus")) + as_list(raw.get("onSaleChildSkus")):
        if isinstance(sku, dict) and sku.get("skuId") and sku["skuId"] not in seen:
            seen.add(sku["skuId"])
            skus.append(parse_sku(sku, country, language))
    opening = skus[0] if skus else parse_sku({}, country, language)
    prices = [s["pricing"]["price"] for s in skus if s["pricing"]["price"] is not None]
    product_id = raw.get("productId")
    breadcrumbs = _breadcrumbs(raw.get("parentCategory"), country, language)
    return {
        "id": product_id,
        "name": clean(details.get("displayName") or raw.get("header1")),
        "brand": {"id": brand.get("brandId"), "name": clean(brand.get("displayName")),
                  "slug": refs.slug_of(brand.get("targetUrl"), "brand"),
                  "link": absolute_link(brand.get("targetUrl"), country, language),
                  "description": _text(brand.get("longDescription")) or _text(brand.get("description"))}
        if brand else None,
        "link": absolute_link(raw.get("targetUrl") or raw.get("seoCanonicalUrl"), country, language)
        or refs.product_link(product_id, None, country, language),
        "type": clean(raw.get("type")),
        "category": breadcrumbs[-1] if breadcrumbs else None,
        "breadcrumbs": breadcrumbs,
        "summary": _text(raw.get("quickLookDescription")),
        "description": _text(details.get("longDescription")) or _text(details.get("shortDescription")),
        "how_to_use": _text(details.get("suggestedUsage")),
        "ingredients": opening["ingredients"],
        "image": opening["image"],
        "pricing": {**opening["pricing"],
                    "lowest_price": min(prices) if prices else None,
                    "highest_price": max(prices) if prices else None},
        "rating": _rating(details.get("rating")),
        "review_count": _count(details.get("reviews")),
        "loves_count": _count(details.get("lovesCount")),
        "variation_type": _named(raw.get("variationTypeDisplayName") or raw.get("variationType")),
        "current_sku_id": opening["id"],
        "sku_count": len(skus),
        "skus": skus,
        "videos": _videos_of(raw),
        "use_it_with": [_companion(s, country, language) for s in as_list(raw.get("ancillarySkus"))
                        if isinstance(s, dict)],
        "review_summary": review_summary(raw) or summary,
        "review_sentiments": [_sentiment(s) for s in as_list(raw.get("sentiments")) if isinstance(s, dict)],
        "related_links": [{"name": clean(l.get("name")), "link": absolute_link(l.get("url"), country, language)}
                          for l in as_list(raw.get("relatedLinks")) if isinstance(l, dict) and l.get("url")],
        "has_samples": _flag(raw.get("hasProductSamples")),
        "seo_title": clean(raw.get("seoTitle")),
        "seo_description": _text(raw.get("seoMetaDescription")),
    }


def _money(value):
    """A price the site sends as a number -> a float; None when absent."""
    value = number(value)
    return float(value) if value is not None else None


def _value_price(value):
    """A value note the site sends as a number or as a price text."""
    return price_range(value)[0] if isinstance(value, str) else _money(value)


def sku_product_id(raw):
    """The product a SKU record belongs to (None when it names none)."""
    raw = as_dict(raw)
    return (g(raw, "primaryProduct", "productId") or raw.get("productId")
            or _product_id_of(raw.get("targetUrl")) or _product_id_of(raw.get("fullSiteProductUrl")))


# ---- products/similar ----------------------------------------------------------------

def parse_similar(payload, country="US", language="en"):
    """A product's similar products. A row carries the lowest and highest
    price of the product's SKUs, not a price of its own."""
    rows = []
    for item in as_list(g(payload, "data", "recommendations", "response", "results")):
        product = as_dict(as_dict(item).get("product"))
        if not product.get("productId"):
            continue
        sku = as_dict(product.get("currentSku"))
        prices = as_dict(item.get("variationsMap"))
        low, high = _money(prices.get("minListPrice")), _money(prices.get("maxListPrice"))
        sale_low, sale_high = _money(prices.get("minSalePrice")), _money(prices.get("maxSalePrice"))
        now_low, now_high = (sale_low, sale_high) if sale_low is not None else (low, high)
        rows.append({
            "id": product.get("productId"),
            "name": clean(item.get("value")),
            "brand": clean(product.get("brandName")),
            "link": absolute_link(product.get("url"), country, language),
            "sku_id": sku.get("skuId") or product.get("variationId"),
            "image": _image(product.get("imageUrl")),
            "variation_value": clean(sku.get("variationValue") or sku.get("colorName")),
            "pricing": {
                "price": now_low,
                "price_max": now_high if now_high != now_low else None,
                "list_price": low,
                "list_price_max": high if high != low else None,
                "sale_price": sale_low,
                "sale_price_max": sale_high if sale_high != sale_low else None,
                "value_price": _value_price(sku.get("constructorValuePrice")),
                "currency": CURRENCIES.get((country or "US").upper()),
                "is_on_sale": sale_low is not None,
            },
            "rating": _rating(product.get("rating")),
            "review_count": _count(product.get("totalReviews")),
            "attributes": [{"name": refs.FACET_PARAMS.get(f.get("name")) or refs.snake(f.get("name")),
                            "values": [v if f.get("name") == refs.BRAND_FACET else refs.facet_value(v)
                                       for v in as_list(f.get("values")) if isinstance(v, str)]}
                           for f in as_list(product.get("facets"))
                           if isinstance(f, dict) and f.get("name") and f.get("name") != "brandId"],
            "review_sentiments": [{"sentiment": clean(s.get("sentiment")),
                                   "type": (clean(s.get("type")) or "").lower() or None,
                                   "review_count": _count(s.get("count"))}
                                  for s in as_list(product.get("sentiments")) if isinstance(s, dict)],
            "is_new": _flag(sku.get("isNew")),
            "is_limited_edition": _flag(sku.get("isLimitedEdition")),
            "is_limited_time_offer": _flag(sku.get("isLimitedTimeOffer")),
            "is_online_only": _flag(sku.get("isOnlineOnly")),
            "is_sephora_exclusive": _flag(sku.get("isSephoraExclusive")),
            "is_app_exclusive": _flag(sku.get("isAppExclusive")),
            "is_beauty_insider_exclusive": _flag(sku.get("isBI")),
            "beauty_insider_level": _insider_level(sku.get("biExclusivityLevel")),
            "recommendation_type": clean(g(item, "strategy", "id")),
        })
    return rows


# ---- categories/list -----------------------------------------------------------------

_MENU_KINDS = {"PageCategory": "category", "PageBrand": "brand", "PageContent": "page", "PageSearch": "search"}


def _menu_item(item, country, language):
    item = as_dict(item)
    link = as_dict(item.get("link"))
    page = as_dict(link.get("page"))
    kind = _MENU_KINDS.get(page.get("type"))
    slug = page.get("slug")
    category = brand = None
    if kind == "category":
        category, href = slug, refs.category_link(slug, country, language)
    elif kind == "brand":
        brand, href = slug, refs.brand_link(slug, country, language)
    elif kind == "page":
        href = absolute_link(f"/beauty/{slug}", country, language) if slug else None
    elif kind == "search":
        href = absolute_link("/sale" if page.get("keyword") == "sale" else f"/search?keyword={page.get('keyword')}",
                             country, language)
    else:
        href = absolute_link(link.get("targetUrl"), country, language)
        target = link.get("targetUrl") or ""
        if href and refs.slug_of(target, "brand") and "/buy/" not in target:
            kind, brand = "brand", refs.slug_of(target, "brand")
        elif href and refs.slug_of(target, "shop"):
            kind, category = "category", refs.slug_of(target, "shop")
        else:
            kind = "link" if href else "group"
    children = [_menu_item(c, country, language) for c in as_list(item.get("items")) if isinstance(c, dict)]
    return {"name": clean(item.get("label")), "type": kind, "category": category, "brand": brand, "link": href,
            "children": [c for c in children if c["name"]]}


def parse_menu(html, country="US", language="en"):
    """The site menu a page carries: a tree of {name, type, category,
    brand, link, children}. `category` is the slug categories/products
    takes; `type` is category, brand, page (an editorial page), search,
    link or group (a heading without a page of its own). None when the
    page carries no menu."""
    menu = g(link_store(html), "page", "headerFooterTemplate", "data", "megaNav")
    if not isinstance(menu, dict) or not isinstance(menu.get("items"), list):
        return None
    items = [_menu_item(i, country, language) for i in menu["items"] if isinstance(i, dict)]
    return [i for i in items if i["name"]]


def count_menu(items):
    return sum(1 + count_menu(i["children"]) for i in items)


# ---- reviews -------------------------------------------------------------------------

_NO_CAPTION = "DummyPhotoCaption"      # what the site's app sends for a photo without a caption


def _photo_link(photo, size):
    return g(photo, "Sizes", size, "Url")


def _photos(row):
    photos = []
    for p in as_list(row.get("Photos")):
        if not isinstance(p, dict):
            continue
        link = _photo_link(p, "large") or _photo_link(p, "normal")
        if link:
            caption = clean(p.get("Caption"))
            photos.append({"id": p.get("Id"), "link": link, "thumbnail": _photo_link(p, "thumbnail"),
                           "caption": None if caption == _NO_CAPTION else caption})
    return photos


def _videos(row):
    return [{"link": v.get("VideoUrl"), "thumbnail": v.get("VideoThumbnailUrl"), "caption": clean(v.get("Caption"))}
            for v in as_list(row.get("Videos")) if isinstance(v, dict) and v.get("VideoUrl")]


_CONTEXT_FLAGS = ("IncentivizedReview", "StaffContext", "VerifiedPurchaser")


def _context_true(row, key):
    value = g(row, "ContextDataValues", key, "Value")
    return str(value).lower() == "true" if value is not None else None


def _author_attributes(row):
    """What the reviewer says about themselves (skin type, age range...):
    [{name, label, value, value_label}], in the page's order."""
    values = as_dict(row.get("ContextDataValues"))
    order = [k for k in as_list(row.get("ContextDataValuesOrder")) if k in values] or list(values)
    rows = []
    for key in order:
        if key in _CONTEXT_FLAGS:
            continue
        item = as_dict(values.get(key))
        rows.append({"name": refs.snake(key), "label": clean(item.get("DimensionLabel")),
                     "value": refs.facet_value(item.get("Value")), "value_label": clean(item.get("ValueLabel"))})
    return rows


def filed_under(record_id, products=None):
    """(product id, SKU id) of the record a review or a question is filed
    under: the product itself (P97989778, None), or one of its shades or
    sizes, whose record in the answer's Includes names its product in
    FamilyIds ("2354140" -> P97989778, "2354140"). The product id is None
    when the answer does not say which product a SKU belongs to."""
    if not isinstance(record_id, str) or not record_id:
        return None, None
    if refs.PRODUCT_ID_RE.match(record_id):
        return record_id, None
    family = next((f for f in as_list(g(products, record_id, "FamilyIds"))
                   if isinstance(f, str) and refs.PRODUCT_ID_RE.match(f)), None)
    return family, record_id


def parse_review(row, products=None):
    """One review. `products` is the answer's Includes.Products, which names
    the product of a review filed under a shade. The writer's account id is
    not read."""
    row = as_dict(row)
    badges = as_dict(row.get("Badges"))
    product_id, sku_id = filed_under(row.get("ProductId"), products)
    return {
        "id": row.get("Id"),
        "product_id": product_id,
        "sku_id": sku_id,
        "product_name": clean(row.get("OriginalProductName")),
        "title": clean(row.get("Title")),
        "text": _text(row.get("ReviewText")),
        "rating": _count(row.get("Rating")),
        "is_recommended": _flag(row.get("IsRecommended")),
        "submitted_at": iso_utc(row.get("SubmissionTime")),
        "language": clean(row.get("ContentLocale")),
        "author": {
            "nickname": clean(row.get("UserNickname")),
            "attributes": _author_attributes(row),
        },
        "is_verified_purchase": "verifiedPurchaser" in badges or bool(_context_true(row, "VerifiedPurchaser")),
        "is_incentivized": "incentivizedReview" in badges or bool(_context_true(row, "IncentivizedReview")),
        "is_staff": "staffContextBadge" in badges or bool(_context_true(row, "StaffContext")),
        "is_featured": _flag(row.get("IsFeatured")),
        "is_ratings_only": _flag(row.get("IsRatingsOnly")),
        "is_syndicated": _flag(row.get("IsSyndicated")),
        "helpful_count": _count(row.get("TotalPositiveFeedbackCount")),
        "not_helpful_count": _count(row.get("TotalNegativeFeedbackCount")),
        "photos": _photos(row),
        "videos": _videos(row),
    }


def _distribution(stats, key):
    """A {dimension: {Label, Values}} map of the review statistics ->
    [{name, label, values: [{value, label, count}]}]."""
    data = as_dict(stats.get(key))
    order = [k for k in as_list(stats.get(key + "Order")) if k in data] or list(data)
    return [{"name": refs.snake(k), "label": clean(as_dict(data[k]).get("Label")),
             "values": [{"value": refs.facet_value(str(v.get("Value"))), "label": clean(v.get("ValueLabel")),
                         "count": _count(v.get("Count"))}
                        for v in as_list(as_dict(data[k]).get("Values")) if isinstance(v, dict)]}
            for k in order]


def parse_review_statistics(stats):
    """A product's review statistics (the block the service sends with
    every page of its reviews); every key is present for an empty block."""
    stats = as_dict(stats)
    spread = {to_int(d.get("RatingValue")): _count(d.get("Count"))
              for d in as_list(stats.get("RatingDistribution")) if isinstance(d, dict)}
    return {
        "average_rating": _rating(stats.get("AverageOverallRating")),
        "review_count": _count(stats.get("TotalReviewCount")) or 0,
        "ratings_only_count": _count(stats.get("RatingsOnlyReviewCount")),
        "recommended_count": _count(stats.get("RecommendedCount")),
        "not_recommended_count": _count(stats.get("NotRecommendedCount")),
        "rating_distribution": [{"rating": stars, "count": spread.get(stars) or 0} for stars in (5, 4, 3, 2, 1)],
        "photo_count": _count(stats.get("TotalPhotoCount")),
        "video_count": _count(stats.get("TotalVideoCount")),
        "featured_count": _count(stats.get("FeaturedReviewCount")),
        "helpful_vote_count": _count(stats.get("HelpfulVoteCount")),
        "not_helpful_vote_count": _count(stats.get("NotHelpfulVoteCount")),
        "first_review_at": iso_utc(stats.get("FirstSubmissionTime")),
        "last_review_at": iso_utc(stats.get("LastSubmissionTime")),
        "reviewer_attributes": [d for d in _distribution(stats, "ContextDataDistribution")
                                if d["name"] not in ("incentivized_review", "staff_context", "verified_purchaser")],
        "incentivized_count": _true_count(stats, "IncentivizedReview"),
        "staff_count": _true_count(stats, "StaffContext"),
    }


def _true_count(stats, key):
    for v in as_list(g(stats, "ContextDataDistribution", key, "Values")):
        if isinstance(v, dict) and str(v.get("Value")).lower() == "true":
            return _count(v.get("Count"))
    return None


def review_product(payload, product_id):
    """The review service's record of `product_id` inside an answer's
    Includes (None when the answer has none: a product without reviews)."""
    products = as_dict(g(payload, "Includes", "Products"))
    record = products.get(product_id)
    return record if isinstance(record, dict) else None


def parse_reviews(payload, product_id):
    """A page of reviews: {total, statistics, reviews}. `statistics` is the
    product's own block, None when the answer carries none."""
    payload = as_dict(payload)
    record = review_product(payload, product_id)
    products = as_dict(g(payload, "Includes", "Products"))
    return {
        "total": _count(payload.get("TotalResults")) or 0,
        "statistics": parse_review_statistics(record.get("ReviewStatistics")) if record else None,
        "reviews": [parse_review(r, products) for r in as_list(payload.get("Results")) if isinstance(r, dict)],
    }


# ---- questions -----------------------------------------------------------------------

def parse_answer(row):
    """One answer. The writer's account id and the address the answer was
    sent from are not read."""
    row = as_dict(row)
    badges = as_dict(row.get("Badges"))
    return {
        "id": row.get("Id"),
        "text": _text(row.get("AnswerText")),
        "submitted_at": iso_utc(row.get("SubmissionTime")),
        "language": clean(row.get("ContentLocale")),
        "author": {"nickname": clean(row.get("UserNickname")), "badges": sorted(refs.snake(b) for b in badges if b)},
        "is_best_answer": _flag(row.get("IsBestAnswer")),
        "is_brand_answer": _flag(row.get("IsBrandAnswer")),
        "is_featured": _flag(row.get("IsFeatured")),
        "is_syndicated": _flag(row.get("IsSyndicated")),
        "helpful_count": _count(row.get("TotalPositiveFeedbackCount")),
        "not_helpful_count": _count(row.get("TotalNegativeFeedbackCount")),
    }


def parse_question(row, answers, products=None):
    row = as_dict(row)
    own = [parse_answer(answers[a]) for a in as_list(row.get("AnswerIds")) if isinstance(answers.get(a), dict)]
    product_id, sku_id = filed_under(row.get("ProductId"), products)
    return {
        "id": row.get("Id"),
        "product_id": product_id,
        "sku_id": sku_id,
        "question": clean(row.get("QuestionSummary")) or _text(row.get("QuestionDetails")),
        "submitted_at": iso_utc(row.get("SubmissionTime")),
        "language": clean(row.get("ContentLocale")),
        "author": {"nickname": clean(row.get("UserNickname"))},
        "answer_count": _count(row.get("TotalAnswerCount")),
        "has_best_answer": _flag(row.get("HasBestAnswer")),
        "is_featured": _flag(row.get("IsFeatured")),
        "is_syndicated": _flag(row.get("IsSyndicated")),
        "helpful_count": _count(row.get("TotalPositiveFeedbackCount")),
        "not_helpful_count": _count(row.get("TotalNegativeFeedbackCount")),
        "answers": own,
    }


def parse_questions(payload, product_id):
    """A page of questions with their answers: {total, statistics, questions}."""
    payload = as_dict(payload)
    answers = as_dict(g(payload, "Includes", "Answers"))
    products = as_dict(g(payload, "Includes", "Products"))
    record = review_product(payload, product_id)
    stats = as_dict(record.get("QAStatistics")) if record else {}
    return {
        "total": _count(payload.get("TotalResults")) or 0,
        "statistics": {
            "question_count": _count(stats.get("TotalQuestionCount")),
            "answer_count": _count(stats.get("TotalAnswerCount")),
            "best_answer_count": _count(stats.get("BestAnswerCount")),
            "featured_question_count": _count(stats.get("FeaturedQuestionCount")),
            "featured_answer_count": _count(stats.get("FeaturedAnswerCount")),
            "helpful_vote_count": _count(stats.get("QuestionHelpfulVoteCount")),
            "first_question_at": iso_utc(stats.get("FirstQuestionTime")),
            "last_question_at": iso_utc(stats.get("LastQuestionTime")),
        },
        "questions": [parse_question(q, answers, products) for q in as_list(payload.get("Results")) if isinstance(q, dict)],
    }


# ---- products/barcode ----------------------------------------------------------------

def parse_barcode_product(record):
    """The review service's record of a product, or of one of its sizes or
    shades (a SKU): its id, which of the two it is, the product it belongs
    to, its name, brand and every barcode it is filed under."""
    record = as_dict(record)
    brand = as_dict(record.get("Brand"))
    gtins = [v.get("Value") for v in as_list(g(record, "Attributes", "GTIN14", "Values"))
             if isinstance(v, dict) and v.get("Value")]
    record_id = record.get("Id")
    is_product = bool(refs.PRODUCT_ID_RE.match(record_id or ""))
    family = next((f for f in as_list(record.get("FamilyIds")) if isinstance(f, str) and refs.PRODUCT_ID_RE.match(f)), None)
    return {
        "id": record_id,
        "type": "product" if is_product else "sku",
        "product_id": record_id if is_product else (family or _product_id_of(record.get("ProductPageUrl"))),
        "name": clean(record.get("Name")),
        "brand": {"id": brand.get("Id") or record.get("BrandExternalId"), "name": clean(brand.get("Name"))},
        "link": absolute_link(record.get("ProductPageUrl")) or refs.product_link(record.get("Id")),
        "image": _image(record.get("ImageUrl")),
        "category_id": record.get("CategoryId"),
        "description": _text(record.get("Description")),
        "eans": [e for e in as_list(record.get("EANs")) if isinstance(e, str)],
        "upcs": [u for u in as_list(record.get("UPCs")) if isinstance(u, str)],
        "gtins": gtins,
        "model_numbers": [m for m in as_list(record.get("ModelNumbers")) if isinstance(m, str)],
        "manufacturer_part_numbers": [m for m in as_list(record.get("ManufacturerPartNumbers")) if isinstance(m, str)],
        "is_active": _flag(record.get("Active")),
        "rating": _rating(g(record, "ReviewStatistics", "AverageOverallRating")),
        "review_count": _count(record.get("TotalReviewCount")
                               if record.get("TotalReviewCount") is not None
                               else g(record, "ReviewStatistics", "TotalReviewCount")),
    }


def parse_barcode(payload):
    """What a barcode lookup found: the product first, then the size or
    shade (SKU) the barcode belongs to, when the service files one."""
    rows = [parse_barcode_product(r) for r in as_list(as_dict(payload).get("Results"))
            if isinstance(r, dict) and r.get("Id")]
    rows.sort(key=lambda r: not refs.PRODUCT_ID_RE.match(r["id"] or ""))
    return rows


# ---- stores --------------------------------------------------------------------------

def _clock(hour, minute, half):
    hour = int(hour) % 12 + (12 if half.upper() == "PM" else 0)
    return f"{hour:02d}:{minute}"


def opening_hours(text):
    """"10:00AM-08:00PM" -> ("10:00", "20:00"); anything else (an empty
    text for a closed day) -> (None, None)."""
    match = _HOURS_RE.match(text or "")
    if not match:
        return None, None
    return _clock(match.group(1), match.group(2), match.group(3)), _clock(match.group(4), match.group(5), match.group(6))


def _week(hours):
    """{mondayHours: "10:00AM-08:00PM", ...} -> one row per day; [] when
    no day has hours (a store without curbside pickup)."""
    hours = as_dict(hours)
    rows = []
    for day in _DAYS:
        opens, closes = opening_hours(hours.get(day + "Hours"))
        rows.append({"day": day, "opens": opens, "closes": closes, "is_closed": opens is None})
    return rows if any(not r["is_closed"] for r in rows) else []


def _special_hours(hours):
    rows = []
    for item in as_list(as_dict(hours).get("specialHours")):
        if not isinstance(item, dict):
            continue
        opens, closes = opening_hours(item.get("storeHours"))
        rows.append({"start_date": iso_day(item.get("startDate")), "end_date": iso_day(item.get("endDate")),
                     "opens": opens, "closes": closes, "is_closed": opens is None,
                     "reason": clean(item.get("reason")) if opens is None else None})
    return rows


def parse_store(raw):
    """One store. Distances are in miles, as the site gives them."""
    raw = as_dict(raw)
    address = as_dict(raw.get("address"))
    hours = as_dict(raw.get("storeHours"))
    link = raw.get("targetUrl") or raw.get("seoCanonicalUrl")
    return {
        "id": raw.get("storeId"),
        "name": clean(raw.get("displayName")),
        "type": _STORE_TYPES.get(raw.get("storeType"), (clean(raw.get("storeType")) or "").lower() or None),
        "slug": refs.slug_of(link, "stores"),
        "link": absolute_link(link),
        "distance_miles": number(raw.get("distance")),
        "address": {
            "line1": clean(address.get("address1")),
            "line2": clean(address.get("address2")),
            "mall": clean(address.get("mallName")),
            "city": clean(address.get("city")),
            "state": clean(address.get("state")),
            "postal_code": clean(address.get("postalCode")),
            "country": clean(address.get("country")),
        },
        "phone": clean(address.get("phone")),
        "latitude": number(raw.get("latitude")),
        "longitude": number(raw.get("longitude")),
        "timezone": clean(hours.get("timeZone") or address.get("locationTimezone")),
        "hours": _week(hours),
        "special_hours": _special_hours(hours),
        "hours_note": clean(hours.get("closedDays")),
        "curbside_hours": _week(raw.get("curbsideHours")),
        "special_message": clean(raw.get("storeSpecialMessage")),
        "district": {"id": clean(address.get("districtId")), "name": clean(address.get("districtName"))},
        "region": {"id": clean(address.get("regionalId")), "name": clean(address.get("regionalName"))},
        "opened_on": iso_day(raw.get("startDate")),
        "closes_on": iso_day(raw.get("endDate")),
        "is_pickup_available": _flag(raw.get("isBopisable")),
        "is_reserve_in_store_available": _flag(raw.get("isRopisable")),
        "is_curbside_available": _flag(raw.get("isCurbsideEnabled")),
        "is_concierge_curbside_available": _flag(raw.get("isConciergeCurbsideEnabled")),
        "is_same_day_delivery_available": _flag(raw.get("samedayDeliveryEnabled")),
        "is_ship_from_store": _flag(raw.get("shipFromStoreEnabled")),
        "is_instacart_available": _flag(raw.get("instacartShoppingEnabled")),
        "is_online_reservation_available": _flag(raw.get("isOnlineReservationEnabled")),
        "has_no_show_fee": _flag(raw.get("isNoShowFeeApplicable")),
        "is_virtual": _flag(raw.get("isVirtual")),
    }


def parse_stores(payload):
    return [parse_store(s) for s in as_list(as_dict(payload).get("stores")) if isinstance(s, dict) and s.get("storeId")]


def store_id_of_page(html):
    """The store id a store page names (None when it names none)."""
    match = _STORE_ID_RE.search(html or "")
    return match.group(1) if match else None
