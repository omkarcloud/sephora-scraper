"""Use the scraper straight from Python, no server needed.

    python main.py

Each call validates its params with the same schema the API uses (so the
defaults apply) and returns the same JSON the API does, except that a list
keeps its `pagination` block instead of next / previous links. The results
are written to output/*.json.
"""
import json
import os

from sephora import api, schemas
from schema_fields import load_query

os.makedirs("output", exist_ok=True)


def run(schema_cls, impl, **params):
    data, error = load_query(schema_cls, {k: str(v) for k, v in params.items()})
    if error:
        raise ValueError(error)
    return impl(**data)


def save(name, data):
    path = os.path.join("output", name)
    with open(path, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"saved {path}")


if __name__ == "__main__":
    # Rare Beauty's Soft Pinch Liquid Blush in full: all 21 shades with their prices, ingredients, images,
    # videos, rating, loves and Sephora's AI summary of its reviews
    save("products_details.json", run(schemas.ProductsDetailsSchema, api.products_details, product='P97989778'))

    # what Sephora's search box suggests for "lip": search terms, products and categories
    save("search_suggestions.json", run(schemas.SearchSuggestionsSchema, api.search_suggestions, query='lip'))

    # the first 60 lipsticks with price, rating, reviews and badges, plus every filter you can narrow them by
    save("products_search.json", run(schemas.ProductsSearchSchema, api.products_search, query='lipstick'))
