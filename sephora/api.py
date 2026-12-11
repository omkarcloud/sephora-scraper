"""The /sephora/* endpoint functions (route_glue's route_table calls them
with the schema's loaded kwargs).

Caching (cache.cached_call) sits here, on the upstream pieces as well as
on the answers, so endpoints that read the same thing pay one fetch:

  sephora.product     a product in full: products/details answers it, and
                      products/reviews, products/questions and
                      products/similar check a product exists through it
  sephora.sku         a SKU id's product (every product endpoint takes one)
  sephora.category    a category's own record: categories/list answers it
                      and a search inside a category reads its id from it
  sephora.store_id    the store id behind a store page link

Sponsored rows are left out of every listing (config.SEPHORA_SPONSORED_ROWS
turns them on): with them the site pushes ten of a page's own rows out.

A product's AI review summary needs a call of its own (fetch.py,
fetch_review_summary): it runs on a long-lived pool beside the product
call, and a summary call that fails, or is not back within SUMMARY_WAIT,
leaves the summary null, never the product.
"""
import threading
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from concurrent.futures import wait as wait_futures

import config
from cache import cached_call
from sephora import cache_config as ttl
from sephora import parsers
from sephora import refs
from sephora.fetch import (PAGE_SIZE, SephoraNotFound, SephoraUpstreamError, fetch_barcode, fetch_brand,
                           fetch_brands, fetch_category, fetch_menu_page, fetch_product, fetch_product_page,
                           fetch_questions, fetch_review_summary, fetch_reviews, fetch_search, fetch_similar,
                           fetch_sku, fetch_store, fetch_store_page, fetch_stores, fetch_suggestions)

REVIEWS_PAGE = 100          # the review service's largest page
MAX_SUGGESTED_CATEGORIES = 10
SUMMARY_WORKERS = 8         # review-summary calls running beside product calls at once
SUMMARY_WAIT = 8            # seconds the product waits for its summary once it has its own record (a call takes ~0.5 s)

_SORT_NAMES = {code: name for name, code in refs.SORTS.items()}
_REVIEW_SORT_NAMES = {code: name for name, code in refs.REVIEW_SORTS.items()}
_QUESTION_SORT_NAMES = {code: name for name, code in refs.QUESTION_SORTS.items()}
_FILTER_PARAMS = ("brand", "min_rating", "on_sale", "new", "min_price", "max_price") + tuple(sorted(refs.FACETS))


# ---- products (shared) ---------------------------------------------------------------

def _sku_product(sku):
    product_id = parsers.sku_product_id(fetch_sku(sku))
    if not product_id:
        raise SephoraNotFound(f"SKU {sku} not found")
    return product_id


def _product_id(ref):
    """A resolved `product` value -> the product id; a SKU id is looked up
    (cached: a SKU never changes product)."""
    if not ref.startswith(refs.SKU_PREFIX):
        return ref
    sku = ref[len(refs.SKU_PREFIX):]
    try:
        return cached_call("sephora.sku", {"sku": sku}, _sku_product, ttl.SKU_CACHE)
    except SephoraNotFound:
        raise SephoraNotFound(f"SKU {sku} not found")


_summary_pool = None
_summary_pool_lock = threading.Lock()


def _pool():
    """The long-lived workers that make the review-summary calls. Long-lived,
    so each worker keeps its own HTTP session between calls."""
    global _summary_pool
    with _summary_pool_lock:
        if _summary_pool is None:
            _summary_pool = ThreadPoolExecutor(max_workers=SUMMARY_WORKERS, thread_name_prefix="sephora-summary")
        return _summary_pool


def _product_record(product, country, language):
    """The raw product record. The product service first; when it keeps
    failing, the product page, which carries the same object."""
    try:
        return fetch_product(product, country, language)
    except SephoraNotFound:
        raise SephoraNotFound(f"product {product} not found")
    except SephoraUpstreamError as e:
        print(f"sephora: product service failed for {product} ({type(e).__name__}: {e}); reading the product page")
        raw = parsers.page_product(fetch_product_page(product, country, language))
        if raw is None:
            raise SephoraUpstreamError(f"product page {product} carried no product")
        return raw


def _review_summary(product, country, language):
    """Sephora's AI summary of the product's reviews; None when it has none
    or the call fails (the product is answered without it)."""
    try:
        return parsers.review_summary(fetch_review_summary(product, country, language))
    except Exception as e:                  # a summary never costs the caller the product
        print(f"sephora: review summary of {product} skipped: {type(e).__name__}: {e}")
        return None


def _fetch_product(product, country, language):
    """The product in full, with its review summary: the two calls run side
    by side. A product that fails waits for its summary call to end first
    (at most SUMMARY_WAIT), so no call outlives the request that made it."""
    summary = _pool().submit(_review_summary, product, country, language)
    try:
        raw = _product_record(product, country, language)
    except BaseException:
        wait_futures([summary], timeout=SUMMARY_WAIT)
        raise
    try:
        text = summary.result(timeout=SUMMARY_WAIT)
    except FutureTimeout:
        print(f"sephora: review summary of {product} not back within {SUMMARY_WAIT} s; answered without it")
        text = None
    return {"country": country, "language": language, **parsers.parse_product(raw, country, language, summary=text)}


def _product(product, country="US", language="en"):
    return cached_call("sephora.product", {"product": product, "country": country, "language": language},
                       _fetch_product, ttl.PRODUCT_CACHE)


def _known_product(product):
    """The product's record, from the US site or, for a product only
    Canada sells, from the Canadian one. Unknown to both -> NotFound."""
    try:
        return _product(product)
    except SephoraNotFound:
        return _product(product, "CA")


def products_details(product, country, language):
    return _product(_product_id(product), country, language)


# ---- listings ------------------------------------------------------------------------

def _refs(data, brands=None):
    """The (facet key, value) pairs of a listing call, from the filters the
    caller gave."""
    if brands is None:
        brands = data.get("brand") if isinstance(data.get("brand"), list) else []
    pairs = [(refs.BRAND_FACET, b) for b in brands]
    if data.get("min_rating"):
        pairs.append((refs.RATING_FACET, f'"{data["min_rating"]}"-"inf"'))
    if data.get("on_sale"):
        pairs.append((refs.SALE_FACET, "true"))
    if data.get("new"):
        pairs.append((refs.NEW_FACET, "true"))
    for name, key in sorted(refs.FACETS.items()):
        pairs += [(key, refs.facet_token(v)) for v in data.get(name) or []]
    return pairs


def _applied(data):
    """The filters of the request, as the caller gave them."""
    return {name: data.get(name) for name in _FILTER_PARAMS
            if name != "brand" or data.get(name) is None or isinstance(data.get(name), list)}


def _brand_key(name):
    return "".join(ch for ch in name.casefold() if ch.isalnum())


def _site_brands(brands, unfiltered):
    """How the site writes each brand ("mac cosmetics" -> "MAC Cosmetics"):
    the Brand filter is case-sensitive, so a brand that matched nothing is
    looked up in the unfiltered listing's own Brand values. None when no
    brand reads differently there."""
    known = {_brand_key(v): v for v in parsers.facet_values(unfiltered, refs.BRAND_FACET)}
    fixed = [known.get(_brand_key(b), b) for b in brands]
    return fixed if fixed != brands else None


def _listing(data, call, parse):
    """One listing page. `call(refs)` fetches the raw page with these
    filters (`call(refs, 1)` their first page); `parse(raw)` reads it. A
    brand filter that matched nothing is tried once more the way the site
    writes the brand, on every page: a caller who pages on with the brand
    as they typed it would get page 1 and then empty pages. The site's
    spelling is read from page 1 of the unfiltered listing (a page past
    its end names no brand)."""
    brands = data.get("brand") if isinstance(data.get("brand"), list) else None
    raw = call(_refs(data, brands))
    parsed = parse(raw)
    if brands and not parsed["products"]:
        fixed = _site_brands(brands, call(_refs(data, []), 1))
        if fixed:
            brands = fixed
            parsed = parse(call(_refs(data, brands)))
    return parsed, brands


def _past_the_end(data, parsed, first_page, record=None):
    """A page past the end comes without the listing's total, and far
    past it without the category's or brand's own record: take both from
    page 1, so the answer still says what was listed and how much of it
    there is."""
    if data["page"] > 1 and not parsed["products"] and not parsed["pagination"]["total_count"]:
        first = first_page({**data, "page": 1})
        total = first["pagination"]["total_count"]
        parsed["pagination"] = {**parsed["pagination"], "total_count": total,
                                "total_pages": -(-total // PAGE_SIZE) if total else 0}
        if record:
            parsed[record] = first[record]
    return parsed


def _listed(record):
    """A category's or brand's record at the head of its listing: the count
    in it would be the filtered count, which the paging block says."""
    return {k: v for k, v in record.items() if k != "product_count"}


def _head(data, brands):
    filters = _applied(data)
    if brands is not None:
        filters["brand"] = brands
    return {"country": data["country"], "language": data["language"], "currency": refs.CURRENCIES[data["country"]],
            "sort": _SORT_NAMES.get(data["sort"], data["sort"]), "filters": filters}


def _sort_code(data):
    """The site's default order needs no sortBy."""
    return None if data["sort"] == refs.SORTS["relevance"] else data["sort"]


def _fetch_category_record(category, country, language):
    try:
        return parsers.parse_category(fetch_category(category, country=country, language=language), country, language)
    except SephoraNotFound:
        raise SephoraNotFound(f"category {category} not found")


def _category(category, country="US", language="en"):
    """A category's own record (cached). Unknown -> NotFound."""
    return cached_call("sephora.category", {"category": category, "country": country, "language": language},
                       _fetch_category_record, ttl.CATEGORIES_CACHE)


def _products_search(**data):
    country, language, page = data["country"], data["language"], data["page"]
    node = None
    if data.get("category"):
        node = (data["category"] if refs.CATEGORY_ID_RE.match(data["category"])
                else _category(data["category"], country, language)["id"])

    def call(pairs, page=page):
        return fetch_search(data["query"], page, _sort_code(data), pairs, data.get("min_price"),
                            data.get("max_price"), node, country, language)

    def parse(raw):
        return parsers.parse_search(raw, page, country, language, config.SEPHORA_SPONSORED_ROWS)

    parsed, brands = _listing(data, call, parse)
    parsed = _past_the_end(data, parsed, lambda d: products_search(**d))
    return {"query": data["query"], "category_id": node, **_head(data, brands), **parsed}


def products_search(**data):
    return cached_call("sephora.search", data, _products_search, ttl.LISTING_CACHE)


def _categories_products(**data):
    country, language, page = data["country"], data["language"], data["page"]

    def call(pairs, page=page):
        try:
            return fetch_category(data["category"], page, _sort_code(data), pairs, data.get("min_price"),
                                  data.get("max_price"), country, language)
        except SephoraNotFound:
            raise SephoraNotFound(f"category {data['category']} not found")

    def parse(raw):
        return parsers.parse_category_listing(raw, page, country, language, config.SEPHORA_SPONSORED_ROWS)

    parsed, brands = _listing(data, call, parse)
    parsed = _past_the_end(data, parsed, lambda d: categories_products(**d), "category")
    return {"category": _listed(parsed.pop("category")), **_head(data, brands), **parsed}


def categories_products(**data):
    return cached_call("sephora.category_products", data, _categories_products, ttl.LISTING_CACHE)


def _brands_products(**data):
    country, language, page = data["country"], data["language"], data["page"]
    within = None
    if data.get("category"):
        within = (_category(data["category"], country, language)["slug"]
                  if refs.CATEGORY_ID_RE.match(data["category"]) else data["category"])

    def call(pairs, page=page):
        try:
            return fetch_brand(data["brand"], page, _sort_code(data), pairs, data.get("min_price"),
                               data.get("max_price"), within, country, language)
        except SephoraNotFound:
            raise SephoraNotFound(f"brand {data['brand']} not found" + (f" (or it has no category {within})" if within else ""))

    def parse(raw):
        return parsers.parse_brand_listing(raw, page, country, language, config.SEPHORA_SPONSORED_ROWS)

    parsed, _ = _listing(data, call, parse)
    parsed = _past_the_end(data, parsed, lambda d: brands_products(**d), "brand")
    return {"brand": _listed(parsed.pop("brand")), "category": within, **_head(data, None), **parsed}


def brands_products(**data):
    return cached_call("sephora.brand_products", data, _brands_products, ttl.LISTING_CACHE)


# ---- products/reviews, products/questions --------------------------------------------

def _review_product(raw, product):
    """The reviewed product as the review service knows it: name, brand,
    link, image. None when the answer carries no record of it."""
    record = parsers.review_product(raw, product)
    if not record:
        return None
    row = parsers.parse_barcode_product(record)
    return {"id": row["id"], "name": row["name"], "brand": row["brand"]["name"], "link": row["link"],
            "image": row["image"]}


def _from_details(product):
    """The same block from the product's own record: an unknown id is a
    404 here, where the review service would answer an empty list."""
    details = _known_product(product)
    return {"id": details["id"], "name": details["name"], "brand": (details["brand"] or {}).get("name"),
            "link": details["link"], "image": details["image"]}


def _paging(page, total, size):
    return {"page": page, "items_per_page": size, "total_pages": -(-total // size) if total else 0,
            "total_count": total}


def _products_reviews(product, page, sort, rating, verified_only, exclude_incentivized, with_photos, query, language):
    asked, product = product, _product_id(product)
    ratings = sorted(int(r) for r in rating or [])
    raw = fetch_reviews(product, REVIEWS_PAGE, (page - 1) * REVIEWS_PAGE, sort, ratings, bool(verified_only),
                        bool(exclude_incentivized), bool(with_photos), query,
                        None if language == "all" else language)
    parsed = parsers.parse_reviews(raw, product)
    about, statistics = _review_product(raw, product), parsed["statistics"]
    if statistics is None and (page > 1 or ratings or verified_only or exclude_incentivized or with_photos or query):
        # the service sends a product's record only with rows of it: filters that matched nothing and a page
        # past the end come without it, which says nothing about the product. Its statistics are the ones
        # the unfiltered first page carries (zeros there mean the product has no reviews)
        first = products_reviews(product=asked, page=1, sort=sort, rating=None, verified_only=None,
                                 exclude_incentivized=None, with_photos=None, query=None, language=language)
        about, statistics = first["product"], first["statistics"]
    return {
        "product": about or _from_details(product),
        "sort": _REVIEW_SORT_NAMES.get(sort, sort),
        "filters": {"rating": ratings or None, "verified_only": verified_only, "exclude_incentivized": exclude_incentivized,
                    "with_photos": with_photos, "query": query, "language": language},
        "statistics": statistics or parsers.parse_review_statistics({}),
        "reviews": parsed["reviews"],
        "pagination": _paging(page, parsed["total"], REVIEWS_PAGE),
    }


def products_reviews(**data):
    return cached_call("sephora.reviews", data, _products_reviews, ttl.REVIEWS_CACHE)


def _products_questions(product, page, sort, query):
    product = _product_id(product)
    raw = fetch_questions(product, REVIEWS_PAGE, (page - 1) * REVIEWS_PAGE, sort, query)
    parsed = parsers.parse_questions(raw, product)
    return {
        "product": _review_product(raw, product) or _from_details(product),
        "sort": _QUESTION_SORT_NAMES.get(sort, sort),
        "query": query,
        "statistics": parsed["statistics"],
        "questions": parsed["questions"],
        "pagination": _paging(page, parsed["total"], REVIEWS_PAGE),
    }


def products_questions(**data):
    return cached_call("sephora.questions", data, _products_questions, ttl.QUESTIONS_CACHE)


# ---- products/similar ----------------------------------------------------------------

def _products_similar(product, limit, country, language):
    product = _product_id(product)
    # the site answers rows for an id it does not know: the product's own
    # record says whether it exists
    details = _product(product, country, language)
    rows = parsers.parse_similar(fetch_similar(product, limit, country, language), country, language)[:limit]
    return {
        "product": {"id": details["id"], "name": details["name"], "brand": (details["brand"] or {}).get("name"),
                    "link": details["link"]},
        "country": country,
        "language": language,
        "currency": refs.CURRENCIES[country],
        "count": len(rows),
        "products": rows,
    }


def products_similar(**data):
    return cached_call("sephora.similar", data, _products_similar, ttl.SIMILAR_CACHE)


# ---- products/barcode ----------------------------------------------------------------

def barcode_forms(barcode):
    """The ways one barcode is filed: [(kind, digits)]. A UPC-A (12
    digits) is the EAN-13 with a leading zero, and a longer code may carry
    more zeros in front."""
    core = barcode.lstrip("0") or barcode
    forms = []
    for digits in (barcode, core, core.zfill(12), core.zfill(13)):
        for kind, length in (("EAN", (8, 13)), ("UPC", (12,))):
            if len(digits) in length and (kind, digits) not in forms:
                forms.append((kind, digits))
    return forms


def _products_barcode(barcode):
    for kind, digits in barcode_forms(barcode):
        rows = parsers.parse_barcode(fetch_barcode(digits, kind))
        if rows:
            return {"barcode": barcode, "matched_as": kind.lower(), "count": len(rows), "products": rows}
    raise SephoraNotFound(f"no product with barcode {barcode}")


def products_barcode(**data):
    return cached_call("sephora.barcode", data, _products_barcode, ttl.BARCODE_CACHE)


# ---- search/suggestions --------------------------------------------------------------

def _search_suggestions(query, limit, country, language):
    raw = fetch_suggestions(query, limit, limit, min(limit, MAX_SUGGESTED_CATEGORIES), country, language)
    return {"query": query, "country": country, "language": language,
            **parsers.parse_suggestions(raw, country, language)}


def search_suggestions(**data):
    return cached_call("sephora.suggestions", data, _search_suggestions, ttl.SUGGESTIONS_CACHE)


# ---- categories/list -----------------------------------------------------------------

def _menu(country, language):
    menu = parsers.parse_menu(fetch_menu_page(country, language), country, language)
    if menu is None:
        raise SephoraUpstreamError("the page carried no menu")
    return menu


def _categories_list(category, country, language):
    if category:
        return {"country": country, "language": language, **_category(category, country, language)}
    menu = cached_call("sephora.menu", {"country": country, "language": language}, _menu, ttl.CATEGORIES_CACHE)
    return {"country": country, "language": language, "count": parsers.count_menu(menu), "categories": menu}


def categories_list(**data):
    return cached_call("sephora.categories", data, _categories_list, ttl.CATEGORIES_CACHE)


# ---- brands/list ---------------------------------------------------------------------

def _brands_list(country, language):
    brands = parsers.parse_brands(fetch_brands(country, language), country, language)
    return {"country": country, "language": language, "count": len(brands), "brands": brands}


def brands_list(**data):
    return cached_call("sephora.brands", data, _brands_list, ttl.BRANDS_CACHE)


# ---- stores --------------------------------------------------------------------------

def _stores_search(latitude, longitude, radius, country):
    stores = parsers.parse_stores(fetch_stores(latitude, longitude, radius, country))
    return {"latitude": latitude, "longitude": longitude, "radius_miles": radius, "country": country,
            "count": len(stores), "stores": stores}


def stores_search(**data):
    return cached_call("sephora.stores", data, _stores_search, ttl.STORES_CACHE)


def _page_store_id(slug):
    store_id = parsers.store_id_of_page(fetch_store_page(slug))
    if not store_id:
        raise SephoraNotFound(f"store {slug} not found")
    return store_id


def _stores_details(store):
    if store.startswith(refs.STORE_SLUG_PREFIX):
        slug = store[len(refs.STORE_SLUG_PREFIX):]
        try:
            store = cached_call("sephora.store_id", {"slug": slug}, _page_store_id, ttl.STORE_ID_CACHE)
        except SephoraNotFound:
            raise SephoraNotFound(f"store {slug} not found")
    rows = parsers.parse_stores(fetch_store(store))
    if not rows:
        raise SephoraNotFound(f"store {store} not found")
    row = rows[0]
    row.pop("distance_miles", None)
    return row


def stores_details(**data):
    return cached_call("sephora.store", data, _stores_details, ttl.STORES_CACHE)
