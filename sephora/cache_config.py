"""Cache TTL per /sephora/* surface (cache.py, keyed on the validated
params).
"""
from datetime import timedelta

# products/search, categories/products, brands/products: prices and the
# sale flag move with promotions (days), the order of a listing through
# the day
LISTING_CACHE = timedelta(hours=1)
# the product record behind products/details (and the existence check of
# reviews, questions and similar): price and stock of every SKU
PRODUCT_CACHE = timedelta(hours=1)
# a SKU id's product: a SKU never moves to another product
SKU_CACHE = timedelta(days=7)
# products/reviews and products/questions pages: a popular product gains
# a few reviews a day
REVIEWS_CACHE = timedelta(hours=6)
QUESTIONS_CACHE = timedelta(hours=12)
# products/similar: the recommendation set follows the catalog
SIMILAR_CACHE = timedelta(hours=12)
# products/barcode: a barcode belongs to one product for good
BARCODE_CACHE = timedelta(days=7)
# search/suggestions: the suggestion index follows the catalog and trends
SUGGESTIONS_CACHE = timedelta(hours=6)
# categories/list: the menu and a category's own record move with
# merchandising changes; the menu is read from a whole page (~700 KB)
CATEGORIES_CACHE = timedelta(hours=24)
# brands/list: a brand is added or dropped a few times a month
BRANDS_CACHE = timedelta(hours=24)
# stores/search, stores/details: opening hours change with the season's
# special hours
STORES_CACHE = timedelta(hours=6)
# a store page's store id: never changes
STORE_ID_CACHE = timedelta(days=30)
