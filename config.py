"""Configuration for the Sephora Scraper. Everything can be set with an environment
variable; the defaults work out of the box.

    PORT            port the API listens on (default 8000)
    SEPHORA_PROXY   proxy URL for every request, e.g. http://user:pass@host:port
                    (default: none, requests go out from your own connection, which is
                    all Sephora needs. From a country with a Sephora site of its own,
                    such as France or Germany, Sephora sends you to that site: set a
                    US proxy here, a datacenter one is enough)
    CACHE           0 fetches anew on every call (default 1: an answer is kept in memory for
                    a while)

Everything else below is a plain constant with a working default.
"""
import os

PORT = int(os.environ.get("PORT", "8000"))

SEPHORA_PROXY = os.environ.get("SEPHORA_PROXY") or None


# ---- what the code reads off config: defaults for a direct run ----
CACHE_ENABLED = os.environ.get("CACHE", "1").lower() not in ("0", "false", "no", "off")   # answers kept in memory for a while (cache.py)
MAX_RETRIES = 3
RETRY_BACKOFF = 2
SEPHORA_EXIT = SEPHORA_PROXY      # the exit every session leaves through: your proxy, or direct
SEPHORA_PAGE_IMPERSONATE = 'edge101'
SEPHORA_SPONSORED_ROWS = False
SEPHORA_TOKEN_MAX_AGE = 3000

# ---- the site's own public values, the same for every visitor (read from its pages, 2026-12-10) ----
SEPHORA_API_KEY = "nQc7BFt78yJBvfYDKtle9APd5RrX984i"   # the site's public client key (sdnUfeAPIUserKey in every page's settings), sent as x-api-key by the product, similar-products, token and store calls
SEPHORA_REVIEWS_PASSKEY = "calXm2DyQVjcCy9agq85vmTJv5ELuuBCF2sdg4BnJzJus"   # the product page's key for its review calls (bvApi_rwdRating_desktop_read in the page's settings)
SEPHORA_QUESTIONS_PASSKEY = "cazL3EmmEkDTXVLkyJuBduSeyK74mqwEwstuHbbvmvvCk"   # the same for its questions calls (bvApi_rwdQandA_desktop_read)
SEPHORA_SIMILAR_QUERY_HASH = "6954d507584e8af83508ac813f6427242246e9cfe993d317524b776ac842aaff"   # the persisted query of the product page's "similar products" call; it changes when the site ships a new version of the query
