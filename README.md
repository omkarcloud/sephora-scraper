# 🚀 Sephora Scraper

Sephora Scraper is a **free and open-source** scraper that gets you **unlimited** detailed Sephora data for free.

## ✨ What Can I Get?

- 💄 **Full details of 10,000+ products** — every shade and size with its price and sale price, ingredients, how to use, images, videos, rating, loves and Sephora's AI review summary
- ⭐ **5.4M+ reviews and every Q&A** — rating, title, text, photos, verified purchase, the reviewer's skin type, skin tone and age range, and every answer to every question
- 🔍 **All 373 brands and 219 categories** — 25+ filters (skin type, finish, ingredients, price, rating, on sale, new), 6 sort orders, and the product behind any barcode
- 📍 **Every Sephora store near any point** — address, phone, opening and holiday hours, pickup, curbside and same-day delivery, in the US and Canada

## 💄 Example: A Full Sephora Product

```json
{
  "id": "P97989778",
  "name": "Soft Pinch Liquid Blush",
  "brand": { "id": "6317", "name": "Rare Beauty by Selena Gomez" },
  "link": "https://www.sephora.com/product/rare-beauty-by-selena-gomez-soft-pinch-liquid-blush-P97989778",
  "category": { "id": "cat60016", "name": "Blush" },
  "summary": "A weightless liquid blush that delivers high-impact color with just one dot. Blends seamlessly for a pinch-perfect flush that lasts up to 12 hours.",
  "pricing": { "price": 25.0, "currency": "USD", "is_on_sale": false, "lowest_price": 16.0, "highest_price": 25.0 },
  "rating": 4.54,
  "review_count": 12650,
  "loves_count": 3250661,
  "sku_count": 21,
  "skus": [
    {
      "id": "2911741",
      "variation_value": "Adore",
      "variation_description": "bright pink",
      "size": "0.25 oz/7.5 mL",
      "pricing": { "price": 25.0, "currency": "USD" },
      "highlights": [{ "name": "Vegan", "description": "Product does not contain any animal or animal-derived ingredients." }],
      "is_out_of_stock": false
    }
  ],
  "ingredients": "Hydrogenated Polyisobutene, Hydrogenated Poly(C6-14 Olefin), Mica, Octyldodecanol…",
  "review_summary": "Reviews often mention noticeable pigmentation and smooth blendability, with many also showing clear preference for it…",
  "review_sentiments": [{ "sentiment": "satisfaction", "type": "pros", "review_count": 5840 }]
}
```

*Trimmed for readability.*

## 🚀 Unlimited Free Sephora Data — Get It in 60 Seconds

1️⃣ Clone and install:
```bash
git clone https://github.com/omkarcloud/sephora-scraper
cd sephora-scraper
python -m pip install -r requirements.txt
```

2️⃣ Start the API:
```bash
python run.py
```

Sephora sits behind Akamai, but the scraper calls the same JSON endpoints Sephora's own pages call, over plain HTTP. Your own connection is all it needs: no proxy, no browser.

In a country with a Sephora site of its own, such as France or Germany, Sephora sends you to that site. There, set `SEPHORA_PROXY=http://user:pass@host:port` to a US proxy; a datacenter one is enough.

3️⃣ Get your first data:
```bash
curl "http://localhost:8000/products/details?product=P97989778"
```

```json
{
  "id": "P97989778",
  "name": "Soft Pinch Liquid Blush",
  "brand": { "id": "6317", "name": "Rare Beauty by Selena Gomez" },
  "link": "https://www.sephora.com/product/rare-beauty-by-selena-gomez-soft-pinch-liquid-blush-P97989778",
  "pricing": { "price": 25.0, "currency": "USD", "lowest_price": 16.0, "highest_price": 25.0 },
  "rating": 4.54,
  "review_count": 12650,
  "loves_count": 3250647,
  "variation_type": "Color",
  "sku_count": 21,
  "skus": [
    { "id": "2911741", "variation_value": "Adore", "variation_description": "bright pink", "size": "0.25 oz/7.5 mL", "is_out_of_stock": false }
  ],
  "review_summary": "Reviews often mention noticeable pigmentation and smooth blendability, with many also showing clear preference for it…"
}
```

All 13 endpoints are now live at `http://localhost:8000`.

## 📚 Endpoints

13 endpoints cover everything you need.

| Endpoint | Path | Returns |
|---|---|---|
| Product Details | `/products/details` | A full product: every shade and size, price, ingredients, rating |
| Search Suggestions | `/search/suggestions` | What Sephora's search box suggests: terms, products and categories |
| Search Products | `/products/search` | Products with 25+ filters and 6 sort orders, 60 per page |
| Product Reviews | `/products/reviews` | Every review with photos, the reviewer's skin type and star breakdown |
| Product Questions | `/products/questions` | Every shopper question with all of its answers |
| Similar Products | `/products/similar` | The products Sephora shows as similar, with their price ranges |
| Product by Barcode | `/products/barcode` | The product and exact shade behind any UPC or EAN |
| Brand Products / Brands | `/brands/products`, `/brands/list` | Every brand, and any brand's products with its bio and FAQ |
| Category Products / Categories | `/categories/products`, `/categories/list` | The whole category menu, and any category's products with filters |
| Search Stores / Store Details | `/stores/search`, `/stores/details` | Stores near any point with hours, phone and services |

Products, listings, suggestions, brands and categories take `country`: `us` by default, or `ca` for Canada's own prices and products, in English or French (`language=fr`).

## 🔍 Exploring Parameters

The same API is published on RapidAPI, and its playground is the easiest place to try parameters and see raw responses. Once a request looks right, run it locally for **unlimited free** data.

1. [Subscribe to the free plan](https://rapidapi.com/OmkarCloud/api/best-sephora-scraper-free-1000-calls/pricing) — 1,000 calls/month, no credit card.
2. [Try the endpoints in the playground](https://rapidapi.com/OmkarCloud/api/best-sephora-scraper-free-1000-calls/playground) — every param is pre-filled, so you see real data in one click.
3. Copy the generated code and replace `https://best-sephora-scraper-free-1000-calls.p.rapidapi.com` with `http://localhost:8000`. It will now run against your local API.

```python
import requests

# generated by the playground, host swapped for the local API
response = requests.get(
    "http://localhost:8000/products/details",
    params={"product": "P97989778"},
)
print(response.json())
```

## 💬 Have Questions? We Have Answers.

You're a developer — we know how hard completing a project can be. So we offer full support: just message us and we'll reply ✅ with a solution within 1 working day.

[![Message Us on WhatsApp about Sephora Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/whatsapp-us.png)](https://www.omkar.cloud/l/sephora-scraper-github-whatsapp)

[![Ask Us by Email about Sephora Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/ask-on-email.png)](mailto:happy.to.help@omkar.cloud?subject=Help%20with%20Sephora%20Scraper%20API&body=I%20need%20help%20using%20the%20Sephora%20Scraper%20API.)

## ⚡ Popular Scrapers by Omkar Cloud

- [**Google Maps Scraper (3,100+ GitHub Stars)**](https://github.com/omkarcloud/google-maps-scraper) — type "dentists in New York", get every business as a ready-to-call lead list: phones, emails, websites & reviews. Up to 100K free leads/month.
- [**G2 Scraper**](https://www.omkar.cloud/tools/g2-scraper) — G2 product details, ratings & AI-found contacts
- [**Website Email Contact Scraper**](https://www.omkar.cloud/tools/website-email-contact-scraper) — emails, phones & socials from any website
- [**AliExpress Scraper**](https://www.omkar.cloud/tools/aliexpress-scraper-api) — live product details, SKU variants, stock & shipping
- [**Booking Scraper**](https://www.omkar.cloud/tools/booking-scraper) — Booking.com hotels: prices, ratings, rooms & amenities
- [**Etsy Scraper**](https://www.omkar.cloud/tools/etsy-scraper) — Etsy products: prices, discounts, shops & variations

## ⭐ Love It? [Star It ⭐!](https://github.com/omkarcloud/sephora-scraper)

Star the repo ⭐ and become my star hero!

It's just 1 click, but it means the world to me.

[![Star us on GitHub](https://raw.githubusercontent.com/omkarcloud/google-maps-scraper/master/screenshots/star-us.png)](https://github.com/omkarcloud/sephora-scraper)
