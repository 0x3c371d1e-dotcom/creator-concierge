#!/usr/bin/env python3
"""
store_teardown.py — point it at any Shopify store, get the bugs that cost money.

    python3 store_teardown.py https://somestore.myshopify.com
    python3 store_teardown.py https://somestore.com --json

Reads only public endpoints (products.json, storefront HTML, /policies/*, /pages/*).
No auth, no keys, nothing written to the target. Findings are ranked by what
actually loses a sale: price contradictions > trust gaps > browsability > polish.

The headline check is the one no generic SEO tool does: it cross-references the
price a shopper READS (in the description, in a homepage banner) against the price
they will actually be CHARGED, and flags every disagreement.
"""
import json
import re
import ssl
import sys
import html
import urllib.request
import urllib.error
from urllib.parse import urlparse

UA = {"User-Agent": "Mozilla/5.0 (compatible; store-teardown/1.0)"}

# macOS ships a Python with no CA bundle wired up; a plain urlopen dies with
# CERTIFICATE_VERIFY_FAILED. Left unhandled, that surfaces as a false "store is
# empty" — a tool that lies is worse than no tool. certifi when present, system store otherwise.
try:
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL_CTX = ssl.create_default_context()
MONEY = re.compile(r"\$\s?(\d{1,4}(?:[.,]\d{2})?)")

# Shopify / Dawn out-of-the-box strings a real merchant should have replaced
PLACEHOLDERS = [
    "My Store", "Welcome to our store", "Talk about your brand",
    "Share store details, promotions, or brand content",
    "Use this text to share information about your brand",
    "Example product title",
]


def get(url, as_json=False):
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=25, context=SSL_CTX) as r:
            body = r.read().decode("utf-8", "replace")
        return json.loads(body) if as_json else body
    except Exception:
        return None


def status(url):
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=20, context=SSL_CTX) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return 0


def text_of(h):
    """Visible text from an HTML blob."""
    h = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", h, flags=re.S | re.I)
    h = re.sub(r"<[^>]+>", "\n", h)
    return "\n".join(x for x in (html.unescape(l).strip() for l in h.split("\n")) if x)


class Report:
    def __init__(self):
        self.items = []

    def add(self, sev, area, what, fix):
        self.items.append({"severity": sev, "area": area, "finding": what, "fix": fix})

    def sorted(self):
        rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
        return sorted(self.items, key=lambda i: rank[i["severity"]])


def audit(base):
    base = base.rstrip("/")
    if not base.startswith("http"):
        base = "https://" + base
    host = urlparse(base).netloc
    r = Report()

    # ---------------- catalog ----------------
    data = get(f"{base}/products.json?limit=250", as_json=True) or {}
    products = data.get("products", [])
    if not products:
        r.add("CRITICAL", "catalog", "No products readable at /products.json",
              "Store may be password-protected or empty. Nothing else can be checked.")
        return r, [], ""

    vendors, one_img, no_type, no_sku, thin, pasted = set(), [], [], [], [], []

    for p in products:
        variants = p.get("variants") or []
        price = float(variants[0].get("price", 0)) if variants else 0.0
        body = p.get("body_html") or ""
        plain = text_of(body)
        title = p["title"]
        vendors.add(p.get("vendor") or "")

        # THE money bug: a price written in the copy that contradicts the real price
        for m in MONEY.finditer(plain):
            quoted = float(m.group(1).replace(",", ""))
            if price and quoted > 1 and abs(quoted - price) > 0.01:
                r.add("CRITICAL", "pricing",
                      f'"{title}" is sold at ${price:.2f} but its own description says ${quoted:.2f}',
                      f"The shopper reads ${quoted:.2f} and gets charged ${price:.2f}. That is a refund "
                      f"request, a chargeback, and a customer who never comes back. "
                      f"Pick one number; make the copy and the price tag agree.")
                break

        if len(p.get("images") or []) < 2:
            one_img.append(title)
        if not (p.get("product_type") or "").strip():
            no_type.append(title)
        if not (variants[0].get("sku") if variants else None):
            no_sku.append(title)
        if len(plain) < 200:
            thin.append(title)
        if re.search(r'class="(p\d+|s\d+|Apple-)', body):
            pasted.append(title)

    real_vendors = {v for v in vendors if v.strip()}
    ph_vendors = [p["title"] for p in products
                  if (p.get("vendor") or "").strip().lower() in ("my store", "your store")]
    if ph_vendors:
        r.add("HIGH", "trust",
              f'Vendor is still Shopify\'s placeholder "My Store" on: {", ".join(ph_vendors)}',
              "That string is what search engines and Shop app read as the brand name. Set the real brand.")
    if len(real_vendors) > 1:
        r.add("MEDIUM", "consistency",
              f"Brand/vendor name is not identical across products: {sorted(real_vendors)!r}",
              "Note the trailing-space variants — they count as different brands. One exact string everywhere.")

    # ---------------- storefront ----------------
    home = get(base) or ""
    title_tag = re.findall(r"<title>(.*?)</title>", home, re.S)
    title_txt = html.unescape(title_tag[0]).strip() if title_tag else ""
    meta = re.findall(r'<meta name="description" content="(.*?)"', home, re.I)
    meta_txt = html.unescape(meta[0]) if meta else ""
    og = re.findall(r'<meta property="og:image" content="(.*?)"', home, re.I)
    theme = re.findall(r'"schema_name":"(.*?)"', home)
    theme_name = theme[0] if theme else "the theme"

    # A homepage banner promising a price the catalog does not actually offer
    catalog_prices = {round(float(v["price"]), 2)
                      for p in products for v in (p.get("variants") or [])}
    body_only = re.sub(r"<(header|footer|nav)[^>]*>.*?</\1>", " ", home, flags=re.S | re.I)
    for line in text_of(body_only).split("\n"):
        m = MONEY.search(line)
        if not m:
            continue
        q = round(float(m.group(1).replace(",", "")), 2)
        if q > 1 and q not in catalog_prices:
            r.add("CRITICAL", "pricing",
                  f'Homepage advertises "{line.strip()[:70]}" — but no product in the catalog costs ${q:.2f}',
                  "The shopper clicks the promise, lands on a different price, and leaves. "
                  "Either create the product at that price or correct the banner.")
            break

    if title_txt:
        parts = [x.strip() for x in re.split(r"[–|—-]", title_txt) if x.strip()]
        if len(parts) > 1 and len(set(parts)) == 1:
            r.add("MEDIUM", "seo", f'Page title is just the brand name twice: "{title_txt}"',
                  'Wastes the entire search headline. Use "<Brand> — <what you actually sell>" '
                  "so the store can rank for the product, not only for a name nobody is searching yet.")
    if len(meta_txt) < 70:
        r.add("HIGH", "seo",
              f'Meta description is only {len(meta_txt)} characters: "{meta_txt}"',
              "This is the sentence Google prints under the link. 140-160 chars naming the actual "
              "services is the difference between being found and being invisible.")
    if og and og[0].startswith("http://"):
        r.add("MEDIUM", "trust", "og:image is served over http:// instead of https://",
              "Link previews can silently fail when the store is shared to social apps and messengers — "
              "which is exactly where the traffic comes from.")

    for ph in PLACEHOLDERS:
        if ph.lower() in text_of(home).lower():
            r.add("MEDIUM", "trust", f'Untouched {theme_name} default text still on the site: "{ph}"',
                  "Reads as an abandoned template. Replace with the brand's own voice.")

    if not re.findall(r'href="https?://(?:www\.)?(?:instagram|tiktok|twitter|x|youtube|facebook|pinterest)\.com/[^"]+"',
                      home, re.I):
        r.add("HIGH", "conversion", "No social links anywhere on the storefront",
              "If the audience lives on Instagram/TikTok, the store must link back to it. It is the "
              "proof that the shop belongs to a real person those people already follow and trust.")

    if not re.search(r"judge\.me|loox\.|yotpo|stamped\.io|okendo|product-reviews", home, re.I):
        r.add("HIGH", "conversion", "No reviews or testimonials anywhere",
              "For a personal / practitioner brand, social proof is the single biggest conversion lever. "
              "Judge.me and Loox both have free tiers. Past happy customers are the whole sales pitch.")

    if host.endswith(".myshopify.com"):
        r.add("HIGH", "trust", f"Store still runs on the default {host} subdomain — no custom domain",
              "A cold buyer reads 'myshopify.com' as 'not a real business yet'. A domain is roughly "
              "$12-15/yr and is the cheapest trust upgrade that exists.")

    # ---------------- collections ----------------
    cols = get(f"{base}/collections.json?limit=250", as_json=True) or {}
    ncol = len([c for c in cols.get("collections", []) if c.get("handle") != "all"])
    if ncol == 0 and len(products) > 4:
        r.add("HIGH", "conversion",
              f"All {len(products)} products sit in one undifferentiated /collections/all — no real collections",
              "There is no way to browse. Split into true collections (e.g. things that ship vs. sessions "
              "that get booked) so each gets its own landing page that can rank and be linked directly.")

    # ---------------- pages & policies ----------------
    for page, why in [
        ("/pages/about",
         "For a personal or practitioner business the story of who is behind it IS the product. "
         "This is the highest-leverage missing page on the store."),
        ("/pages/faq",
         "Every question answered here is a question no longer answered one-at-a-time in DMs — "
         "and a buyer who no longer has to ask before paying."),
    ]:
        if status(base + page) == 404:
            r.add("HIGH", "conversion", f"No {page} page — returns 404", why)

    # A service flagged as shippable makes Shopify demand a mailing address — and
    # sometimes a delivery fee — from someone buying a video call. Silent killer.
    SERVICE = r"reading|session|consult|call|ritual|cleanse|coaching|booking|tarot|chart|zoom"
    PHYSICAL = r"candle|oil|kit|bundle|jar|crystal|herb|spray|soap|incense|charm|mug|shirt|print"
    mislabeled = [
        p["title"] for p in products
        if re.search(SERVICE, p["title"], re.I)
        and not re.search(PHYSICAL, p["title"], re.I)
        and any(v.get("requires_shipping") for v in (p.get("variants") or []))
    ]
    if mislabeled:
        r.add("CRITICAL", "checkout",
              f'{len(mislabeled)} service products are flagged "requires shipping": {", ".join(mislabeled[:4])}'
              + (" …" if len(mislabeled) > 4 else ""),
              "Shopify will demand a mailing address — and may add a delivery charge — from someone "
              "buying a live session. That is friction at the exact moment they are handing over a card. "
              "Uncheck 'This is a physical product' on every service.")

    ships_physical = any(
        (v.get("requires_shipping") for p in products for v in (p.get("variants") or []))
    )
    for pol in ["refund-policy", "shipping-policy", "privacy-policy", "terms-of-service"]:
        h = get(f"{base}/policies/{pol}")
        if not h:
            continue
        m = re.search(r"<main.*?</main>", h, re.S | re.I)
        body = text_of(m.group(0)) if m else ""
        content = "\n".join(body.split("\n")[1:]).strip()  # drop the heading line
        if len(content) < 60:
            sev = "CRITICAL" if (pol == "shipping-policy" and ships_physical) else "HIGH"
            r.add(sev, "trust",
                  f'/policies/{pol} is effectively blank — the entire page reads: "{content[:60]}"',
                  "A blank policy page is worse than no page: it is the last thing a hesitant buyer checks "
                  "before typing in a card number. If anything physical ships, the cost and the timeline "
                  "must be stated in writing.")

    # ---------------- catalog polish ----------------
    if one_img:
        r.add("MEDIUM", "conversion", f"{len(one_img)} of {len(products)} products have only a single image",
              "Add a second and a third: what the buyer actually receives, and it in real use.")
    if thin:
        r.add("MEDIUM", "conversion", f"Descriptions under 200 chars: {', '.join(thin[:5])}",
              "Every product page must answer three things: what do I get, how is it delivered to me, "
              "and how long does it take.")
    if len(no_type) == len(products):
        r.add("MEDIUM", "seo", "Not one product has a product_type set",
              "Blocks automated collections, filtering, and rich results in search.")
    if pasted:
        r.add("LOW", "polish",
              f'{len(pasted)} descriptions carry pasted-from-Pages/Word markup (class="p1"/"s1")',
              "Renders inconsistently across phones and browsers. Retype in Shopify's editor, "
              "or paste as plain text first.")
    if len(no_sku) == len(products):
        r.add("LOW", "ops", "Not one product has a SKU",
              "Makes inventory and bookkeeping painful later. Cheap to add now, expensive to backfill.")

    return r, products, home


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    url = sys.argv[1]
    rep, products, _ = audit(url)
    findings = rep.sorted()

    if "--json" in sys.argv:
        print(json.dumps({"store": url, "products": len(products), "findings": findings}, indent=2))
        return

    counts = {}
    for f in findings:
        counts[f["severity"]] = counts.get(f["severity"], 0) + 1

    print(f"\n\033[1m⬢ STORE TEARDOWN — {url}\033[0m")
    print(f"  {len(products)} products · {len(findings)} findings · "
          + " · ".join(f"{v} {k}" for k, v in counts.items()))
    print("─" * 78)
    colors = {"CRITICAL": "\033[91m", "HIGH": "\033[93m", "MEDIUM": "\033[96m", "LOW": "\033[90m"}
    for i, f in enumerate(findings, 1):
        print(f"\n{colors[f['severity']]}{i:2}. [{f['severity']}] {f['area']}\033[0m")
        print(f"    {f['finding']}")
        print(f"    \033[92m→\033[0m {f['fix']}")
    print()


if __name__ == "__main__":
    main()
