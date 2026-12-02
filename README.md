# rata.md

Comparison of loan offers from 10 Moldovan banks. Static site on GitHub Pages.

## How the site is built

- **`index.html` is the only file to edit by hand.** Offers live in the `offers-data` JSON block, rate history in `rate-history`, UI texts and FAQ in the `I18N` object.
- `tools/build.py` opens the page in headless Chrome once per language, lets the app render, and writes the result into static HTML:
  - `index.html` — Romanian page (`https://rata.md/`); only the `SEO:HEAD` block, the `data-i` texts, the offers table, the result count and the sort options are rewritten
  - `ru/index.html`, `en/index.html` — Russian and English pages
  - `sitemap.xml` (with hreflang alternates), `robots.txt`
- Each page has its own `<title>`, description, canonical, hreflang and FAQ markup, taken from `I18N` (`title`, `metaDesc`, `q1`…`a4`).
- The language is fixed by the URL. The RO/RU/EN toggle navigates between `/`, `/ru/` and `/en/`; a returning visitor who picked RU or EN is sent from `/` to their language.
- The GitHub Action `.github/workflows/build.yml` runs the script on every push that touches `index.html` or `tools/`, and commits the result.

To run locally: `pip install playwright && python -m playwright install chromium && python3 tools/build.py`
(or point it at an installed Chrome with `CHROME=/path/to/chrome`).

## Landing pages (SEO)

Besides `/`, `/ru/` and `/en/`, the build writes one page per loan category, one for the calculator
and one per bank, in each language (45 URLs in total, all in `sitemap.xml`):

| | RO | RU | EN |
|---|---|---|---|
| Consumer loans | `/credite-de-consum/` | `/ru/potrebitelskie-kredity/` | `/en/consumer-loans/` |
| Mortgages | `/credite-ipotecare/` | `/ru/ipoteka/` | `/en/mortgages/` |
| Credit cards | `/carduri-de-credit/` | `/ru/kreditnye-karty/` | `/en/credit-cards/` |
| Calculator | `/calculator-credit/` | `/ru/kreditnyj-kalkulyator/` | `/en/loan-calculator/` |
| Banks | `/banci/maib/` … | `/ru/banki/maib/` … | `/en/banks/maib/` … |

Each is the same app opened with a filter or tab (`window.RATA_PAGE`), with its own title, description,
H1, intro, guide text, FAQ (+ FAQPage and BreadcrumbList markup) and hreflang alternates. All texts are in
`tools/pages.py`, and every number in them is computed from the offers, so they follow the data. A new bank
needs a URL slug in `BANK_SLUG` there (the build stops and says so).

## Daily rate check

`tools/update_rates.py` opens each bank page, skips pages whose figures did not change since the last run
(`tools/.rates-cache.json`), and has Claude read the current figures for the changed ones, each with a
verbatim quote from the page. A figure is applied only if the quote is on the page and contains the number,
the value is in range, and a rate moved by no more than 3 points; everything else is listed under
"Needs review" and left unchanged. If at least 80% of pages were read, the "data as of" date moves to today.
Then the pages are rebuilt (`tools/build.py`) and committed.

**How it runs now: a Claude Code scheduled task on the owner's Mac** (daily, ~07:13), no API key:

```
python3 tools/update_rates.py --extract        # page texts + products to check -> tools/.extract/
# the session reads the pages marked needs_reading and writes tools/.extract/answers.json:
#   {"<page url>": {"offers": [{id, found, rateMin, rateMax, aprMin, aprMax,
#                               minAmount, maxAmount, minTerm, maxTerm, evidence, note}]}}
python3 tools/update_rates.py --apply tools/.extract/answers.json   # same checks, updates index.html
python3 tools/build.py
```

Add `--force` to `--extract` to re-read every page; add `--dry-run` to `--apply` to see the report without
writing. The reading rules for the session are in `extract.json` → `instructions`.

**Alternative: GitHub Action with the Claude API.** `.github/workflows/update-rates.yml` does the same with
`ANTHROPIC_API_KEY` (repository secret). It is manual-only for now; to run it daily, add the secret and
restore the `schedule` trigger (see the comment in the file).

## When updating data by hand

1. Edit the offers in `index.html` and add a snapshot to `rate-history` — the latest snapshot date is the "data as of" date everywhere, including `sitemap.xml`.
2. Push. The Action rebuilds the language pages and the sitemap within a couple of minutes.
