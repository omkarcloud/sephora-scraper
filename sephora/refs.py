"""Reference resolvers, link builders and the choice tables for /sephora/*.

ONE param per input: `product` accepts a product id, a SKU id OR any
sephora.com product link; `category` a category slug, a category id OR a
/shop/ link; `brand` a brand slug, a brand id OR a /brand/ link; `store` a
store id OR a store page link. Resolvers raise ValueError with a
user-facing message (RefField turns it into a 400).

Identifier shapes (www.sephora.com, 2026-12-10):
  * product   P + digits (P449116, P97989778), the end of a product link's
              last path segment (/product/born-in-roma-P449116). The P is
              upper case: the site answers 404 for p449116, so it is
              upper-cased here. A link's ?skuId= picks the shade or size
              the page opens on; the answer carries every SKU anyway.
  * sku       6 to 8 digits (2249696): one size or shade of a product. A
              bare SKU id is looked up to its product (api.py).
  * category  the slug of a /shop/ link (moisturizing-cream-oils-mists) or
              the id the site's own data uses (cat1230034); the listing
              call takes either.
  * brand     the slug of a /brand/ link (rare-beauty-by-selena-gomez) or
              the numeric brand id (6317); the listing call takes either.
              A shorter guess (rare-beauty) is unknown to the site.
  * store     the store number as the site writes it, four characters with
              leading zeros (0058, 1876; a Sephora at Kohl's has six
              digits, 800981), or the slug of a store page
              (/happening/stores/san-francisco-powell-street), which
              api.py reads the number from.
"""
import re
from urllib.parse import quote, unquote, urlparse

SITE = "https://www.sephora.com"
HOSTS = ("sephora.com",)

PRODUCT_ID_RE = re.compile(r"^P[0-9]{3,12}$")
SKU_ID_RE = re.compile(r"^[0-9]{5,9}$")
CATEGORY_ID_RE = re.compile(r"^cat[0-9]{3,12}$")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,119}$")
BRAND_ID_RE = re.compile(r"^[0-9]{1,6}$")
STORE_ID_RE = re.compile(r"^[0-9]{1,7}$")
BARCODE_RE = re.compile(r"^[0-9]{8,14}$")

SKU_PREFIX = "sku:"             # resolve_product marks a bare SKU id with it
STORE_SLUG_PREFIX = "slug:"     # resolve_store marks a store page slug with it

_PRODUCT_HELP = ("Must be a Sephora product id (P449116), a SKU id (2249696) or a sephora.com product link "
                 "(https://www.sephora.com/product/born-in-roma-P449116).")
_CATEGORY_HELP = ("Must be a category slug (moisturizing-cream-oils-mists), a category id (cat1230034) or a "
                  "sephora.com category link (https://www.sephora.com/shop/skincare).")
_BRAND_HELP = ("Must be a brand slug (rare-beauty-by-selena-gomez), a brand id (6317) or a sephora.com brand "
               "link (https://www.sephora.com/brand/rare-beauty-by-selena-gomez).")
_STORE_HELP = ("Must be a store id (0058) or a sephora.com store link "
               "(https://www.sephora.com/happening/stores/san-francisco-powell-street).")
_BARCODE_HELP = "Must be a product barcode of 8 to 14 digits (EAN-13 3614272761421, UPC-A 12 digits)."

_LOCALE_PREFIX_RE = re.compile(r"^/ca/(?:en|fr)(?=/)", re.I)


def _site_path(value):
    """The path of a sephora.com link or of a bare site path, without the
    Canadian /ca/en or /ca/fr prefix (None when the value is neither); a
    link to another host raises ValueError."""
    if value.startswith("/") and not value.startswith("//"):
        path = unquote(value.split("?", 1)[0].split("#", 1)[0])
    elif value.startswith(("http://", "https://", "//", "www.sephora.com/", "sephora.com/")):
        url = value
        if url.startswith("//"):
            url = "https:" + url
        elif not url.startswith("http"):
            url = "https://" + url
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if not any(host == h or host.endswith("." + h) for h in HOSTS):
            raise ValueError("Must be a sephora.com link.")
        path = unquote(parsed.path or "/")
    else:
        return None
    return _LOCALE_PREFIX_RE.sub("", path)


def _segments(path):
    return [s for s in path.split("/") if s]


def resolve_product(value):
    """Product id, SKU id or product link -> "P449116", or "sku:2249696"
    for a bare SKU id (api.py looks its product up)."""
    value = (value or "").strip()
    path = _site_path(value)
    if path is not None:
        parts = _segments(path)
        if len(parts) >= 2 and parts[0].lower() == "product":
            match = re.search(r"(?:^|-)([Pp][0-9]{3,12})$", parts[1])
            if match:
                return match.group(1).upper()
        raise ValueError(_PRODUCT_HELP)
    if PRODUCT_ID_RE.match(value.upper()):
        return value.upper()
    if SKU_ID_RE.match(value):
        return SKU_PREFIX + value
    match = re.search(r"-([Pp][0-9]{3,12})$", value)       # a product slug: born-in-roma-P449116
    if match and SLUG_RE.match(value.lower()):
        return match.group(1).upper()
    raise ValueError(_PRODUCT_HELP)


def resolve_category(value):
    """Category slug, category id or /shop/ link -> the slug or the id."""
    value = (value or "").strip()
    path = _site_path(value)
    if path is not None:
        parts = _segments(path)
        if len(parts) >= 2 and parts[0].lower() == "shop":
            value = parts[1]
        else:
            raise ValueError(_CATEGORY_HELP)
    value = value.lower()
    if CATEGORY_ID_RE.match(value) or SLUG_RE.match(value):
        return value
    raise ValueError(_CATEGORY_HELP)


def resolve_brand(value):
    """Brand slug, brand id or /brand/ link -> the slug or the id. A brand
    link that goes on into a category (/brand/<brand>/<category>) answers
    the brand; the category is the route's own `category` param."""
    value = (value or "").strip()
    path = _site_path(value)
    if path is not None:
        parts = _segments(path)
        if len(parts) >= 2 and parts[0].lower() == "brand":
            value = parts[1]
        else:
            raise ValueError(_BRAND_HELP)
    value = value.lower()
    if BRAND_ID_RE.match(value) or SLUG_RE.match(value):
        return value
    raise ValueError(_BRAND_HELP)


def resolve_store(value):
    """Store id or store page link -> the id as the site writes it (four
    characters, leading zeros), or "slug:<slug>" for a store page, which
    api.py reads the id from."""
    value = (value or "").strip()
    path = _site_path(value)
    if path is not None:
        parts = _segments(path)
        if len(parts) >= 3 and parts[0].lower() == "happening" and parts[1].lower() == "stores":
            slug = parts[2].lower()
            if SLUG_RE.match(slug) and slug != "sephora-near-me":
                return STORE_SLUG_PREFIX + slug
        raise ValueError(_STORE_HELP)
    if STORE_ID_RE.match(value):
        return value.zfill(4)
    slug = value.lower()
    if SLUG_RE.match(slug) and "-" in slug:
        return STORE_SLUG_PREFIX + slug
    raise ValueError(_STORE_HELP)


def resolve_barcode(value):
    """A barcode as printed, spaces and dashes allowed -> its digits."""
    digits = re.sub(r"[\s-]", "", value or "")
    if BARCODE_RE.match(digits):
        return digits
    raise ValueError(_BARCODE_HELP)


# ---- links -------------------------------------------------------------------

def site_prefix(country="US", language="en"):
    """The path prefix of a country's pages: none for the US, /ca/en or
    /ca/fr for Canada."""
    if (country or "US").upper() == "CA":
        return "/ca/fr" if (language or "en").lower() == "fr" else "/ca/en"
    return ""


def absolute_link(href, country="US", language="en"):
    """A path the site returns ("/product/x-P1?skuId=2", "/shop/skincare")
    or an absolute URL -> an absolute link on the country's pages. None for
    None, '' and a link into the site's internal hosts."""
    if not href or not isinstance(href, str):
        return None
    href = href.strip()
    if not href:
        return None
    if href.startswith("//"):
        return "https:" + href
    if href.startswith(("http://", "https://")):
        return None if ".internal." in href else href
    path = "/" + href.lstrip("/")
    prefix = site_prefix(country, language)
    if prefix and not path.lower().startswith("/ca/"):
        path = prefix + path
    return SITE + quote(path, safe="/:?&=%#+,;@()!*'~$-._[]")


def product_link(product_id, sku_id=None, country="US", language="en"):
    if not product_id:
        return None
    link = f"{SITE}{site_prefix(country, language)}/product/{product_id}"
    return f"{link}?skuId={sku_id}" if sku_id else link


def category_link(slug, country="US", language="en"):
    return f"{SITE}{site_prefix(country, language)}/shop/{slug}" if slug else None


def brand_link(slug, country="US", language="en"):
    return f"{SITE}{site_prefix(country, language)}/brand/{slug}" if slug else None


def store_link(slug):
    return f"{SITE}/happening/stores/{slug}" if slug else None


def slug_of(href, marker):
    """The path segment after /<marker>/ in a site link or path
    ("/shop/face-creams" with "shop" -> "face-creams"); None when the link
    has no such segment."""
    if not href or not isinstance(href, str):
        return None
    parts = _segments(_LOCALE_PREFIX_RE.sub("", urlparse(href).path or ""))
    for i, part in enumerate(parts[:-1]):
        if part.lower() == marker:
            return parts[i + 1]
    return None


# ---- countries ----------------------------------------------------------------

# www.sephora.com serves two countries: the US (en) and Canada (en, fr).
# A country's prices, assortment and brand list are its own (2026-12-10:
# 373 brands in the US, 268 in Canada).
COUNTRIES = ("US", "CA")
LANGUAGES = ("en", "fr")
CURRENCIES = {"US": "USD", "CA": "CAD"}


def locale(country="US", language="en"):
    """The site's locale tag: en-US, en-CA or fr-CA."""
    country = (country or "US").upper()
    if country == "CA":
        return "fr-CA" if (language or "en").lower() == "fr" else "en-CA"
    return "en-US"


# ---- choice tables ------------------------------------------------------------

# public sort name -> the site's sort code (the codes of its own sort menu,
# read from its scripts; each one answered in that order on 2026-12-10)
SORTS = {
    "relevance": "RELEVANCY",
    "best_selling": "BEST_SELLING",
    "top_rated": "TOP_RATED",
    "price_low_to_high": "PRICE_LOW_TO_HIGH",
    "price_high_to_low": "PRICE_HIGH_TO_LOW",
    "new": "NEW",
}

# public review sort -> the review service's sort expression (the product
# page's own sort menu)
REVIEW_SORTS = {
    "newest": "SubmissionTime:desc",
    "oldest": "SubmissionTime:asc",
    "most_helpful": "TotalPositiveFeedbackCount:desc",
    "highest_rating": "Rating:desc",
    "lowest_rating": "Rating:asc",
}

QUESTION_SORTS = {
    "newest": "SubmissionTime:desc",
    "oldest": "SubmissionTime:asc",
    "most_answered": "TotalAnswerCount:desc",
    "recently_answered": "LastApprovedAnswerSubmissionTime:desc",
}

# public filter param -> the facet key the site's listing calls take as
# ref=filters[<key>]=<value>. Every key came back in a listing's own
# `refinements` on 2026-12-10 (search, category and brand listings, US and
# Canada). Brand, Rating, isNew and on_sale have params of their own.
FACETS = {
    "age_range": "ageRange",
    "benefits": "benefits",
    "bristle_type": "bristleType",
    "color_family": "colorFamily",
    "coverage": "coverage",
    "finish": "finish",
    "formulation": "formulation",
    "fragrance_family": "fragranceFamily",
    "fragrance_type": "fragranceType",
    "hair_concerns": "hairConcerns",
    "hair_texture": "hairTexture",
    "hair_type": "hairType",
    "ingredient_preferences": "ingredientPreferences",
    "shopping_preferences": "shoppingPreferences",
    "size": "sizeRefinement",
    "skin_concerns": "skinConcerns",
    "skin_type": "skinType",
    "sun_protection": "sunProtections",
    "type": "cosmeticType",
}
BRAND_FACET = "Brand"
RATING_FACET = "Rating"
NEW_FACET = "isNew"
SALE_FACET = "on_sale"
FACET_PARAMS = {key: name for name, key in FACETS.items()}
FACET_PARAMS.update({BRAND_FACET: "brand", RATING_FACET: "min_rating", NEW_FACET: "new", SALE_FACET: "on_sale"})

_CAMEL_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


def snake(name):
    """A key of the site's data -> snake_case: skinType -> skin_type,
    IncentivizedReview -> incentivized_review. None for None and ''."""
    if not isinstance(name, str) or not name:
        return None
    return _CAMEL_RE.sub("_", name).lower()


def facet_token(value):
    """A filter value as this API shows it -> the site's token:
    long_wearing -> longWearing. A value already written the site's way
    (longWearing, 20s) passes as it is."""
    value = (value or "").strip()
    if "_" not in value:
        return value
    head, *rest = [p for p in value.split("_") if p]
    return head + "".join(p[:1].upper() + p[1:] for p in rest)


def facet_value(token):
    """A filter token of the site -> the value this API shows and takes:
    longWearing -> long_wearing, oilySk -> oily_sk, 20s -> 20s. A token
    that would not come back the same through facet_token() is shown as
    the site writes it."""
    if not isinstance(token, str) or not token:
        return None
    value = snake(token)
    return value if facet_token(value) == token else token
