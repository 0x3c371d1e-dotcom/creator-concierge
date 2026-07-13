# creator-concierge

**You have an audience. You have a store. Nothing connects them.**

This is the most common, most expensive, and most invisible bug in the creator economy — and almost nobody who has it knows they have it.

A creator posts for years. Builds real trust. Tens of thousands of people who show up every week because they believe her. And in the description of every single video: nothing. No link. The store exists, it's good, and the audience has never been told it's there.

The store isn't underperforming because it's ugly. **It's empty because nobody is being sent to it.**

`creator-concierge` finds that gap and closes it.

---

## What it does

**1. Shows you the gap.**

```bash
python3 concierge.py gap \
  --channel https://www.youtube.com/@yourhandle \
  --store   https://yourstore.myshopify.com
```

It reads your public video titles and your public product catalog, works out which product each video *should* be pointing at, and shows you the pile-up:

```
    60 videos  ██████████████████████████████████
               → What's Blocking Love + How To Clear It  ($77.77)

    50 videos  ████████████████████████████
               → Personal Reading  ($77.77)

    48 videos  ███████████████████████████
               → Return To Sender Candle  ($22.22)
──────────────────────────────────────────────────────────
  60 of your 451 videos are about the same thing.
  The product for it already exists.
  Every one of those descriptions should link to it. Most likely none do.
```

**2. Writes the descriptions.**

```bash
python3 concierge.py bulk --channel <url> --store <url> -o descriptions.csv
```

One row per video: the matched product, the link, and a ready-to-paste description. You review the CSV, change anything that doesn't sound like you, and paste. **Nothing is posted anywhere.** It's your channel and your voice — the tool doesn't get to touch either.

**3. Audits the store itself.**

```bash
python3 store_teardown.py https://yourstore.myshopify.com
```

Ranked by what actually loses a sale. The headline check is one no SEO tool does: it cross-references the price a shopper **reads** — in a description, in a homepage banner — against the price they'll actually be **charged**, and flags every disagreement. Those are silent refund requests.

It also catches the Shopify service-seller trap: a coaching call or a reading flagged as a *physical product*, so checkout demands a mailing address (and sometimes a delivery fee) from someone buying a Zoom session.

---

## How the matching works

Shared vocabulary between a video title and a product, weighted by rarity. Words that appear in every product (`reading`) carry almost no signal; a word that appears in one (`heartbreak`) carries nearly all of it. Classic inverse-document-frequency, ~40 lines, no model call, no API key, runs offline.

It's deliberately generic. A skincare channel and a skincare store work exactly the same way. Nothing in here knows or cares what niche you're in.

## What it does *not* do

- **It does not read your transcripts.** Public titles and your own catalog. That's all it needs, so that's all it takes.
- **It does not post.** Not to YouTube, not to Shopify. It writes a file. You decide.
- **It does not write in your voice.** It writes plainly and leaves room for yours. A tool that impersonated you would be a worse tool.

Those aren't limitations. They're the design.

---

## Install

```bash
git clone https://github.com/0x3c371d1e-dotcom/creator-concierge
cd creator-concierge
pip install yt-dlp certifi     # yt-dlp for the channel read; certifi for macOS TLS
```

Python 3.9+. No API keys. No account. Nothing phones home.

## License

MIT. Take it, fork it, sell it, whatever helps.

---

*Built because someone with 32,900 subscribers was ending every video with "comment butterflies" instead of "here's where you can book me," and had been doing it for 451 videos.*
