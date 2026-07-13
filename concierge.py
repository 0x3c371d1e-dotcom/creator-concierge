#!/usr/bin/env python3
"""
concierge.py — close the gap between a creator's audience and their store.

Most creators with an audience have the same silent bug: the videos never
mention the shop. Thousands of people who already trust them, and no link.

This reads a YouTube channel (public titles only) and a Shopify store (public
catalog only), works out which product each video should point at, and writes
the description for it.

    # what is the gap?
    python3 concierge.py gap --channel <url> --store <url>

    # write a description for one video
    python3 concierge.py describe --title "..." --store <url>

    # write them for the whole channel -> CSV to paste or push
    python3 concierge.py bulk --channel <url> --store <url> -o out.csv

Reads public data. Writes nothing to YouTube or Shopify — output is a file the
creator reviews and applies themselves. It is their channel and their voice.
"""
import argparse
import csv
import json
import re
import ssl
import subprocess
import sys
import urllib.request
from collections import Counter

UA = {"User-Agent": "Mozilla/5.0 (compatible; creator-concierge/1.0)"}

# macOS ships a Python that has no CA bundle wired up, so a plain urlopen dies
# with CERTIFICATE_VERIFY_FAILED. Use certifi when it's there, system store if not.
try:
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL_CTX = ssl.create_default_context()
STOP = set("""a an the and or but if then this that these those to of in on for with at by from as is are was were be been
being it its they them their there here what how why when who whom you your yours i me my we us our will would can could
should shall may might must do does did done have has had not no yes so very just about into over under again more most
some any all each every own same than too s t don now new get got go going one two get""".split())


# ---------------------------------------------------------------- fetch
def fetch_json(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA),
                                    timeout=25, context=SSL_CTX) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception as e:
        print(f"  ! could not read {url}: {e}", file=sys.stderr)
        return {}


def load_store(store_url):
    """Public catalog. Prices are read live, never hardcoded — they change."""
    base = store_url.rstrip("/")
    if not base.startswith("http"):
        base = "https://" + base
    data = fetch_json(f"{base}/products.json?limit=250")
    out = []
    for p in data.get("products", []):
        variants = p.get("variants") or []
        body = re.sub(r"<[^>]+>", " ", p.get("body_html") or "")
        body = re.sub(r"\s+", " ", body).strip()
        out.append({
            "title": p["title"],
            "url": f"{base}/products/{p['handle']}",
            "price": float(variants[0]["price"]) if variants else 0.0,
            "blurb": body,
            "ships": bool(variants and variants[0].get("requires_shipping")),
        })
    return base, out


def load_channel(channel_url):
    """Public video titles + ids. No transcripts, no captions — we don't need them."""
    try:
        r = subprocess.run(
            ["yt-dlp", "--no-update", "--skip-download", "--flat-playlist", "-J", channel_url],
            capture_output=True, text=True, timeout=240,
        )
        data = json.loads(r.stdout)
    except Exception as e:
        print(f"  ! yt-dlp failed: {e}", file=sys.stderr)
        return []
    return [{"id": e.get("id"), "title": e.get("title", ""),
             "url": f"https://www.youtube.com/watch?v={e.get('id')}"}
            for e in (data.get("entries") or []) if e and e.get("title")]


# ---------------------------------------------------------------- matching
def words(text):
    return [w for w in re.findall(r"[a-z']{3,}", (text or "").lower()) if w not in STOP]


def build_index(products):
    """Rank products for a video by shared vocabulary, weighted by rarity.

    Generic on purpose: a beauty channel + a skincare store works the same way.
    Rare words carry the signal — 'reading' appearing in every product tells you
    nothing; 'heartbreak' appearing in one tells you everything.
    """
    docs = {p["title"]: Counter(words(p["title"] + " " + p["blurb"])) for p in products}
    df = Counter()
    for c in docs.values():
        df.update(c.keys())
    n = max(len(docs), 1)
    return docs, df, n


def match(video_title, products, docs, df, n):
    vt = Counter(words(video_title))
    if not vt:
        return None, 0.0
    scored = []
    for p in products:
        d = docs[p["title"]]
        s = sum((1.0 / (1 + df[w])) * min(c, 3) for w, c in vt.items() if w in d)
        s *= n  # scale for readability
        scored.append((s, p))
    scored.sort(key=lambda x: -x[0])
    best, top = scored[0][1], scored[0][0]
    return (best, top) if top > 0 else (None, 0.0)


# ---------------------------------------------------------------- writing
def describe(video_title, product, store_base, socials=None):
    """A description the creator can actually stand behind.

    Deliberately plain. It does not fake a personality it hasn't earned, does
    not oversell, and does not promise the video's reading applies to anyone.
    It says: here's what this was, here's the door if you want the real thing.
    """
    lines = []
    lines.append(video_title.strip())
    lines.append("")
    lines.append("This is a collective reading — it lands for some of you and not for others. "
                 "Take what's yours and leave the rest.")
    lines.append("")

    if product:
        price = f"${product['price']:.2f}" if product["price"] else ""
        lines.append("If this one hit home and you want it read for YOU specifically — "
                     "not for the collective — this is the one:")
        lines.append("")
        lines.append(f"   ✨ {product['title']}" + (f" · {price}" if price else ""))
        lines.append(f"   → {product['url']}")
        lines.append("")

    lines.append(f"All readings + candles: {store_base}")
    if socials:
        lines.append("")
        for k, v in socials.items():
            lines.append(f"{k}: {v}")
    lines.append("")
    lines.append("#tarot #tarotreading #pickacard")
    return "\n".join(lines)


# ---------------------------------------------------------------- commands
def cmd_gap(args):
    base, products = load_store(args.store)
    videos = load_channel(args.channel)
    if not products or not videos:
        print("Could not read one side of the gap.")
        return

    print(f"\n⬢ THE GAP")
    print(f"  {len(videos)} videos published")
    print(f"  {len(products)} products for sale")
    print("─" * 66)

    docs, df, n = build_index(products)
    hits = Counter()
    unmatched = 0
    for v in videos:
        p, s = match(v["title"], products, docs, df, n)
        if p:
            hits[p["title"]] += 1
        else:
            unmatched += 1

    print("\n  Which product each video should be pointing at:\n")
    for title, c in hits.most_common():
        price = next(p["price"] for p in products if p["title"] == title)
        bar = "█" * max(1, round(c / max(hits.values()) * 34))
        print(f"   {c:>4} videos  {bar}")
        print(f"              → {title}  (${price:.2f})\n")
    if unmatched:
        print(f"   {unmatched:>4} videos  (no clear product match)\n")

    top, topn = hits.most_common(1)[0]
    print("─" * 66)
    print(f"  {topn} of your {len(videos)} videos are about the same thing.")
    print(f"  The product for it already exists: {top}")
    print(f"  Every one of those descriptions should link to it. Most likely none do.\n")


def cmd_describe(args):
    base, products = load_store(args.store)
    docs, df, n = build_index(products)
    p, s = match(args.title, products, docs, df, n)
    print("\n" + "─" * 66)
    print(describe(args.title, p, base))
    print("─" * 66)
    if p:
        print(f"(matched → {p['title']}, score {s:.1f})\n")


def cmd_bulk(args):
    base, products = load_store(args.store)
    videos = load_channel(args.channel)
    docs, df, n = build_index(products)
    with open(args.out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["video_id", "video_url", "video_title", "matched_product", "product_url", "description"])
        for v in videos:
            p, _ = match(v["title"], products, docs, df, n)
            w.writerow([v["id"], v["url"], v["title"],
                        p["title"] if p else "", p["url"] if p else "",
                        describe(v["title"], p, base)])
    print(f"\n✅ {len(videos)} descriptions written → {args.out}")
    print("   Review them. Change anything that doesn't sound like you.")
    print("   They are yours; nothing has been posted anywhere.\n")


def main():
    ap = argparse.ArgumentParser(description="Close the gap between an audience and a store.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("gap", help="show the disconnect")
    g.add_argument("--channel", required=True)
    g.add_argument("--store", required=True)
    g.set_defaults(func=cmd_gap)

    d = sub.add_parser("describe", help="write one description")
    d.add_argument("--title", required=True)
    d.add_argument("--store", required=True)
    d.set_defaults(func=cmd_describe)

    b = sub.add_parser("bulk", help="write them all to a CSV")
    b.add_argument("--channel", required=True)
    b.add_argument("--store", required=True)
    b.add_argument("-o", "--out", default="descriptions.csv")
    b.set_defaults(func=cmd_bulk)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
