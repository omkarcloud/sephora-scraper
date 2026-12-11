"""Marshmallow request schemas for every /sephora/* route.

ONE param per input (never a sibling `url` / `id` pair):

    product    a product id (P449116), a SKU id (2249696) OR a sephora.com
               product link
    category   a category slug (moisturizing-cream-oils-mists), a category
               id (cat1230034) OR a /shop/ link
    brand      a brand slug (rare-beauty-by-selena-gomez), a brand id (6317)
               OR a /brand/ link
    store      a store id (0058) OR a store page link
    barcode    the digits of an EAN or UPC

The listing routes (products/search, categories/products, brands/products)
share `page` (60 products a page, the site's own page), `sort`, the price
bounds and every filter the site's result pages offer, each under its own
param; a filter takes the values the answer's `facets` list.

`country` is us (default) or ca: Canada has its own prices (CAD), its own
assortment and brand list, and French pages (`language=fr`).
"""
from marshmallow import ValidationError, fields, validates_schema

from schema_fields import (BaseSchema, ChoiceField, CommaListField, LimitField, PageField, PositiveInt, Price,
                           QueryField, RefField, TrueOnlyFlag)
from sephora import refs
from scraper_utils.schema import max_length as _max_length

MAX_PAGE = 500              # 60 a page: the largest listing seen is 3,253 products (55 pages); a page past the end is empty
MAX_REVIEWS_PAGE = 3000     # 100 a page; the review service refuses an offset above 300,000
MAX_SUGGESTIONS = 20        # 20 terms and 20 products answered; categories stop at 10
MAX_SIMILAR = 30
MAX_FILTER_VALUES = 20
MAX_RADIUS = 100            # miles: the site answers the same stores for any larger radius


class ProductRefField(RefField):
    resolver = staticmethod(refs.resolve_product)


class CategoryRefField(RefField):
    resolver = staticmethod(refs.resolve_category)


class BrandRefField(RefField):
    resolver = staticmethod(refs.resolve_brand)


class StoreRefField(RefField):
    resolver = staticmethod(refs.resolve_store)


class BarcodeField(RefField):
    resolver = staticmethod(refs.resolve_barcode)


class DefaultedChoice(ChoiceField):
    """A choice whose empty value means its default, as a missing one does
    (StrippedString hands back None for `?sort=`)."""

    def _deserialize(self, value, attr, data, **kwargs):
        value = super()._deserialize(value, attr, data, **kwargs)
        if value is None and isinstance(self.load_default, str):
            return self.load_default
        return value


def _country_field():
    return DefaultedChoice({"us": "US", "ca": "CA"}, load_default="US",
                           metadata={"description": "us (default) or ca: the country's own prices, products and brands"})


def _language_field():
    return DefaultedChoice(list(refs.LANGUAGES), load_default="en",
                           metadata={"description": "en (default) or fr; fr is for country=ca"})


def _check_language(data):
    if data.get("language") == "fr" and data.get("country") != "CA":
        raise ValidationError("French pages exist for country=ca only.", "language")


class _CountrySchema(BaseSchema):
    country = _country_field()
    language = _language_field()

    @validates_schema
    def _language_fits_country(self, data, **kwargs):
        _check_language(data)


# ---- listings ------------------------------------------------------------------------

_FACET_DESCRIPTIONS = {
    "age_range": "age range filter: 20s, 30s, 40s, 50s",
    "benefits": "benefits filter (hydrating, long_wearing, plumping)",
    "bristle_type": "brush bristle type filter (synthetic)",
    "color_family": "color family filter (red, pink, nude, brown)",
    "coverage": "coverage filter: sheer, light, medium, full",
    "finish": "finish filter (matte, satin, high_shine, shimmer, natural, radiant)",
    "formulation": "formulation filter (stick, liquid, cream, balm, gel, spray)",
    "fragrance_family": "fragrance family filter (floral, fresh, warmspicy, woody_earthy)",
    "fragrance_type": "fragrance type filter (fruity_florals, warm_woods, fresh_citrus_fruits)",
    "hair_concerns": "hair concern filter (dryness, frizz_hr, thinning, volumizing)",
    "hair_texture": "hair texture filter: straight, wavy, curly, coily",
    "hair_type": "hair type filter: fine, medium, thick",
    "ingredient_preferences": "ingredient preference filter (vegan, cruelty_free, paraben_free, fragrance_free)",
    "shopping_preferences": "shopping preference filter (only_at_sephora, black_owned_brands, korean_beauty)",
    "size": "size filter: mini, value, refill, gift_set",
    "skin_concerns": "skin concern filter (dryness, dullness, pores, redness)",
    "skin_type": "skin type filter: normal_sk, dry_sk, combo_sk, oily_sk, sensitive_sk",
    "sun_protection": "sun protection filter: spf_under_fifteen, spf_thirty_and_under, spf_over_thirty",
    "type": "product type filter of tool and brush listings (liner_brush, bronzer_brush)",
}


def _facet_field(name):
    return CommaListField(upper=False, max_items=MAX_FILTER_VALUES,
                          metadata={"description": _FACET_DESCRIPTIONS[name] + "; comma-separated, values as the "
                                                   "answer's facets list them"})


def _listing_fields():
    fields = {
        "page": PageField(max_page=MAX_PAGE, metadata={"description": "page number, from 1; 60 products a page"}),
        "sort": DefaultedChoice(dict(refs.SORTS), load_default=refs.SORTS["relevance"],
                                metadata={"description": "relevance (default), best_selling, top_rated, "
                                                         "price_low_to_high, price_high_to_low or new"}),
        "min_price": Price(metadata={"description": "lowest price, in the country's currency"}),
        "max_price": Price(metadata={"description": "highest price, in the country's currency"}),
        "brand": CommaListField(upper=False, max_items=MAX_FILTER_VALUES,
                                metadata={"description": "brand name as a product row writes it (MAC Cosmetics); "
                                                         "several comma-separated"}),
        "min_rating": PositiveInt(max_value=4, metadata={"description": "only products rated this many stars or "
                                                                        "more: 1, 2, 3 or 4"}),
        "on_sale": TrueOnlyFlag(metadata={"description": "true: only products on sale"}),
        "new": TrueOnlyFlag(metadata={"description": "true: only new products"}),
    }
    fields.update({name: _facet_field(name) for name in sorted(refs.FACETS)})
    fields.update({"country": _country_field(), "language": _language_field()})
    return fields


class _ListingSchema(BaseSchema.from_dict(_listing_fields(), name="_ListingFields")):
    @validates_schema
    def _check(self, data, **kwargs):
        _check_language(data)
        low, high = data.get("min_price"), data.get("max_price")
        if low is not None and high is not None and low > high:
            raise ValidationError("min_price is above max_price.", "min_price")


class ProductsSearchSchema(_ListingSchema):
    query = QueryField(metadata={"description": "search keywords"})
    category = CategoryRefField(required=False, load_default=None,
                                metadata={"description": "search inside this category: a category id (cat140006, "
                                                         "from the answer's categories), a slug or a /shop/ link"})


class CategoriesProductsSchema(_ListingSchema):
    category = CategoryRefField(metadata={"description": "category slug (moisturizing-cream-oils-mists), category "
                                                         "id (cat1230034) or a sephora.com /shop/ link"})


class BrandsProductsSchema(_ListingSchema):
    brand = BrandRefField(metadata={"description": "brand slug (rare-beauty-by-selena-gomez), brand id (6317) or a "
                                                   "sephora.com /brand/ link"})
    category = CategoryRefField(required=False, load_default=None,
                                metadata={"description": "only the brand's products of this category: a slug "
                                                         "(makeup-cosmetics, from the answer's categories), a "
                                                         "category id or a /shop/ link"})


# ---- products ------------------------------------------------------------------------

class ProductsDetailsSchema(_CountrySchema):
    product = ProductRefField(metadata={"description": "product id (P449116), SKU id (2249696) or a sephora.com "
                                                       "product link"})


class ProductsReviewsSchema(BaseSchema):
    product = ProductRefField(metadata={"description": "product id (P449116), SKU id or a sephora.com product link"})
    page = PageField(max_page=MAX_REVIEWS_PAGE, metadata={"description": "page number, from 1; 100 reviews a page"})
    sort = DefaultedChoice(dict(refs.REVIEW_SORTS), load_default=refs.REVIEW_SORTS["newest"],
                           metadata={"description": "newest (default), oldest, most_helpful, highest_rating or "
                                                    "lowest_rating"})
    rating = CommaListField(allowed=["1", "2", "3", "4", "5"], max_items=5,
                            metadata={"description": "only reviews with these star ratings, comma-separated (1,2)"})
    verified_only = TrueOnlyFlag(metadata={"description": "true: only reviews of verified purchases"})
    exclude_incentivized = TrueOnlyFlag(metadata={"description": "true: leave out reviews of a free sample"})
    with_photos = TrueOnlyFlag(metadata={"description": "true: only reviews with photos"})
    query = QueryField(required=False, load_default=None, max_length=100, validate=_max_length(100),
                       metadata={"description": "only reviews that mention these words"})
    language = DefaultedChoice(["en", "fr", "all"], load_default="en",
                               metadata={"description": "reviews written in: en (default), fr or all"})


class ProductsQuestionsSchema(BaseSchema):
    product = ProductRefField(metadata={"description": "product id (P449116), SKU id or a sephora.com product link"})
    page = PageField(max_page=MAX_REVIEWS_PAGE, metadata={"description": "page number, from 1; 100 questions a page"})
    sort = DefaultedChoice(dict(refs.QUESTION_SORTS), load_default=refs.QUESTION_SORTS["newest"],
                           metadata={"description": "newest (default), oldest, most_answered or recently_answered"})
    query = QueryField(required=False, load_default=None, max_length=100, validate=_max_length(100),
                       metadata={"description": "only questions that mention these words"})


class ProductsSimilarSchema(_CountrySchema):
    product = ProductRefField(metadata={"description": "product id (P449116), SKU id or a sephora.com product link"})
    limit = LimitField(default=6, max_size=MAX_SIMILAR, metadata={"description": "products to return, up to 30"})


class ProductsBarcodeSchema(BaseSchema):
    barcode = BarcodeField(metadata={"description": "the product's barcode: an EAN-13 (3614272761421) or a UPC "
                                                    "(810175611600)"})


class SearchSuggestionsSchema(_CountrySchema):
    query = QueryField(max_length=100, metadata={"description": "the start of a search text"})
    limit = LimitField(default=10, max_size=MAX_SUGGESTIONS,
                       metadata={"description": "search terms and products to return, up to 20 each"})


# ---- categories / brands -------------------------------------------------------------

class CategoriesListSchema(_CountrySchema):
    category = CategoryRefField(required=False, load_default=None,
                                metadata={"description": "a category slug, id or link: answers that category with "
                                                         "its subcategories and their product counts; without "
                                                         "it, the site's whole menu"})


class BrandsListSchema(_CountrySchema):
    pass


# ---- stores --------------------------------------------------------------------------

class CoordinateField(fields.Float):
    """A latitude or longitude in degrees, required, within its range."""

    def __init__(self, limit, **kwargs):
        super().__init__(required=True, **kwargs)
        self.limit = limit

    def _deserialize(self, value, attr, data, **kwargs):
        if isinstance(value, str) and not value.strip():
            raise ValidationError("Missing data for required field.")
        value = super()._deserialize(value, attr, data, **kwargs)
        if value != value or not (-self.limit <= value <= self.limit):
            raise ValidationError(f"Must be between -{self.limit} and {self.limit}.")
        return value


class StoresSearchSchema(BaseSchema):
    latitude = CoordinateField(90, metadata={"description": "latitude of the point to search around (37.7749)"})
    longitude = CoordinateField(180, metadata={"description": "longitude of the point to search around (-122.4194)"})
    radius = PositiveInt(max_value=MAX_RADIUS, load_default=25,
                         metadata={"description": "miles around the point, up to 100 (default 25)"})
    country = _country_field()


class StoresDetailsSchema(BaseSchema):
    store = StoreRefField(metadata={"description": "store id (0058) or a sephora.com store link "
                                                   "(/happening/stores/san-francisco-powell-street)"})
