#!/usr/bin/env python3
"""Daily rate check for rata.md.

For every bank page referenced by the offers in index.html:
  1. open it in headless Chrome and take the visible text;
  2. skip it if the rate-related lines are the same as last time (tools/.rates-cache.json);
  3. otherwise ask Claude to read the current figures for each offer on that page,
     each with a verbatim quote from the page as evidence;
  4. accept a figure only if the quote is really on the page and contains the number,
     the value is in a sane range, and a rate moved by less than MAX_RATE_JUMP points.
     Anything else is left unchanged and listed under "needs review".

If at least MIN_CHECKED of the pages were read, the "data as of" date moves to today
(a new rate-history snapshot, or the last one moved forward when nothing changed), so
the site shows when the rates were last verified. Then run tools/build.py to regenerate
the pages. A Markdown report goes to stdout and to $GITHUB_STEP_SUMMARY.

Two ways to run it:

  With the Claude API (GitHub Action, needs ANTHROPIC_API_KEY):
      python3 tools/update_rates.py [--dry-run] [--force]

  Without the API, from a Claude Code session (the daily scheduled task):
      python3 tools/update_rates.py --extract [--force]
          saves each page's text and the products to check in tools/.extract/
          (extract.json lists the pages; pages that need reading have "needs_reading": true)
      ...the session reads those pages and writes tools/.extract/answers.json:
          {"<page url>": {"offers": [{id, found, rateMin, ..., evidence, note}, ...]}, ...}
      python3 tools/update_rates.py --apply tools/.extract/answers.json [--dry-run]
          runs the same checks on the answers and updates index.html.

--force ignores the cache and re-reads every page.
Env:   RATES_MODEL (default claude-opus-5-5), CHROME (path to a local Chrome).
"""
import asyncio
import datetime
import hashlib
import json
import os
import re
import sys

from playwright.async_api import async_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "index.html")
CACHE = os.path.join(ROOT, "tools", ".rates-cache.json")
EXTRACT_DIR = os.path.join(ROOT, "tools", ".extract")
MODEL = os.environ.get("RATES_MODEL", "claude-opus-5-5")
MAX_RATE_JUMP = 3.0      # percentage points; a bigger move waits for a human
MIN_CHECKED = 0.8        # share of pages that must be read for the date to move
FIELDS = ["rateMin", "rateMax", "aprMin", "aprMax", "minAmount", "maxAmount", "minTerm", "maxTerm"]
RATE_FIELDS = ["rateMin", "rateMax", "aprMin", "aprMax"]

SYSTEM = """You read Moldovan bank web pages and report the current loan figures for specific products.

You get the visible text of one bank page and the products rata.md lists for that page, each with an id and the figures rata.md currently shows. For each product, find it on the page and report what the page says now.

Rules:
- Report a figure only if the page states it for that product. If the page does not state it, return null for it. Never carry over a figure from rata.md's current data that you cannot see on the page.
- rateMin/rateMax: the nominal annual interest rate in percent ("rata dobânzii", "dobânda", "процентная ставка"). If one rate is given, it is rateMin and rateMax is null. For a range "de la X% până la Y%", rateMin=X, rateMax=Y. For a rate made of an index plus a margin, use the total the page states; if it gives no total, return null.
- aprMin/aprMax: the effective annual rate in percent ("DAE", "dobânda anuală efectivă", "ГПС", "эффективная ставка"). Not an example from a single worked case unless the page gives no other.
- minAmount/maxAmount in the loan currency, minTerm/maxTerm in months (convert years to months).
- evidence: copy, character for character, a short passage from the page (under 200 characters) that contains the rateMin number as it appears on the page. If rateMin is null, copy the passage that shows the product, or "" if the product is not on the page.
- found=false when the product is not on this page at all (then all figures null).
- Pages often show promotional and standard rates. Report the lowest "from" rate the page offers to an ordinary customer for that product, and say in note what it depends on (promotion end date, salary in the bank, client category). Keep note under 120 characters, in English.
"""

SCHEMA = {
    "type": "object",
    "properties": {
        "offers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "found": {"type": "boolean"},
                    **{f: {"type": ["number", "null"]} for f in FIELDS},
                    "evidence": {"type": "string"},
                    "note": {"type": "string"},
                },
                "required": ["id", "found", *FIELDS, "evidence", "note"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["offers"],
    "additionalProperties": False,
}


# ───────── index.html data ─────────
def read_block(src, name):
    m = re.search(r'(<script type="application/json" id="%s">)(.*?)(</script>)' % name, src, re.S)
    if not m:
        sys.exit("update_rates.py: no %s block in index.html" % name)
    return json.loads(m.group(2)), m


def write_block(src, name, data):
    _, m = read_block(src, name)
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return src[:m.start(2)] + raw + src[m.end(2):]


# ───────── page text ─────────
async def fetch_pages(urls):
    texts = {}
    async with async_playwright() as p:
        kw = {"args": ["--no-sandbox"]}
        if os.environ.get("CHROME"):
            kw["executable_path"] = os.environ["CHROME"]
        browser = await p.chromium.launch(**kw)
        ctx = await browser.new_context(
            locale="ro-MD", viewport={"width": 1280, "height": 1600},
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/130.0 Safari/537.36 rata.md-rate-check")
        for url in urls:
            page = await ctx.new_page()
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=45000)
                try:
                    await page.wait_for_load_state("networkidle", timeout=15000)
                except Exception:
                    pass  # some bank sites keep connections open; the text is there anyway
                texts[url] = await page.evaluate("document.body ? document.body.innerText : ''")
            except Exception as err:
                texts[url] = None
                print("  could not open %s: %s" % (url, err), file=sys.stderr)
            finally:
                await page.close()
        await browser.close()
    return texts


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip().lower()


def rate_fingerprint(text):
    """Hash of the lines that carry figures, so cosmetic page changes don't trigger a re-read."""
    lines = [norm(l) for l in text.splitlines()]
    keep = [l for l in lines if re.search(r"\d", l) and re.search(r"%|mdl|lei|luni|ani|месяц|лет|год|eur|usd", l)]
    return hashlib.sha256("\n".join(keep).encode("utf-8")).hexdigest()


def number_forms(x):
    """'9.6' -> {'9.6', '9,6', '9.60', '9,60'}; '10' -> {'10', '10.0', '10,0', '10.00', '10,00'}."""
    forms = set()
    for dec in (0, 1, 2):
        s = ("%." + str(dec) + "f") % x
        if float(s) == round(x, 2):
            forms |= {s, s.replace(".", ",")}
    return forms


# ───────── Claude ─────────
def listing_for(offers):
    return [{"id": i, "product": o["product"]["ro"], "category": o["category"], "currency": o.get("currency"),
             **{f: o.get(f) for f in FIELDS}} for i, o in offers]


def ask_claude(client, url, text, offers):
    import anthropic
    listing = listing_for(offers)
    content = ("Page: %s\n\nProducts rata.md lists for this page (current figures):\n%s\n\n"
               "<page_text>\n%s\n</page_text>" % (url, json.dumps(listing, ensure_ascii=False, indent=1), text))
    try:
        resp = client.beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            system=SYSTEM,
            messages=[{"role": "user", "content": content}],
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.AuthenticationError:
        sys.exit("update_rates.py: ANTHROPIC_API_KEY is missing or invalid")
    except anthropic.RateLimitError as err:
        return None, "rate limited (%s)" % err.message
    except anthropic.APIStatusError as err:
        return None, "API error %s: %s" % (err.status_code, err.message)
    except anthropic.APIConnectionError:
        return None, "could not reach the API"
    if resp.stop_reason != "end_turn":
        return None, "stopped: %s" % resp.stop_reason
    body = next((b.text for b in resp.content if b.type == "text"), "")
    try:
        return json.loads(body)["offers"], None
    except (ValueError, KeyError):
        return None, "unreadable answer"


# ───────── checks ─────────
def check(old, new, page_text):
    """Return ({field: value} accepted, [reasons held]) for one offer."""
    page = norm(page_text)
    ev = norm(new.get("evidence"))
    held, accepted = [], {}
    if not new.get("found"):
        return {}, ["not found on the page"]
    if new.get("rateMin") is not None:
        if not ev or ev not in page:
            return {}, ["evidence quote is not on the page"]
        if not any(f in ev for f in number_forms(new["rateMin"])):
            return {}, ["evidence does not contain the rate %s" % new["rateMin"]]
    for f in FIELDS:
        v, was = new.get(f), old.get(f)
        if v is None or v == was:
            continue  # unknown on the page: keep what we have
        if f in RATE_FIELDS:
            if not (0 < v < 60):
                held.append("%s=%s out of range" % (f, v))
                continue
            if f != "rateMin" and not any(x in page for x in number_forms(v)):
                held.append("%s=%s not seen on the page" % (f, v))
                continue
            if was is not None and abs(v - was) > MAX_RATE_JUMP:
                held.append("%s %s → %s is a jump over %s points" % (f, was, v, MAX_RATE_JUMP))
                continue
        elif f.endswith("Term"):
            if not (1 <= v <= 480):
                held.append("%s=%s out of range" % (f, v))
                continue
        elif not (0 < v < 100_000_000):
            held.append("%s=%s out of range" % (f, v))
            continue
        accepted[f] = int(v) if f in ("minAmount", "maxAmount", "minTerm", "maxTerm") else round(v, 2)
    for a, b in (("rateMin", "rateMax"), ("aprMin", "aprMax"), ("minAmount", "maxAmount"), ("minTerm", "maxTerm")):
        lo, hi = accepted.get(a, old.get(a)), accepted.get(b, old.get(b))
        if lo is not None and hi is not None and lo > hi:
            held.append("%s %s > %s %s" % (a, lo, b, hi))
            accepted.pop(a, None)
            accepted.pop(b, None)
    return accepted, held


def bank_minimum(offers, bank, cat):
    rates = [o["rateMin"] for o in offers if o["bank"] == bank and o["category"] == cat and (o.get("rateMin") or 0) > 0]
    return min(rates) if rates else None


def next_history(history, before, after, today):
    """Snapshot of each bank's lowest rate. Banks whose offers did not change keep their
    previous value, so a figure collected by hand is not replaced by a recomputed one."""
    snaps = sorted(history["snapshots"], key=lambda s: s["date"])
    last = snaps[-1]
    snap = {"date": today}
    for cat in ("consumer", "mortgage"):
        vals = dict(last.get(cat, {}))
        for bank in sorted({o["bank"] for o in after}):
            b0, b1 = bank_minimum(before, bank, cat), bank_minimum(after, bank, cat)
            if b0 != b1:
                if b1 is None:
                    vals.pop(bank, None)
                else:
                    vals[bank] = b1
        snap[cat] = vals
    same = all(snap[c] == last.get(c, {}) for c in ("consumer", "mortgage"))
    if last["date"] == today:
        snaps[-1] = snap
    elif same and len(snaps) >= 2 and all(snaps[-2].get(c) == last.get(c) for c in ("consumer", "mortgage")):
        last["date"] = today  # flat stretch: move its end forward instead of adding points
    else:
        snaps.append(snap)
    return {"snapshots": snaps}


# ───────── main ─────────
def load():
    src = open(SRC, encoding="utf-8").read()
    offers, _ = read_block(src, "offers-data")
    history, _ = read_block(src, "rate-history")
    cache = json.load(open(CACHE, encoding="utf-8")) if os.path.exists(CACHE) else {}
    by_url = {}
    for i, o in enumerate(offers):
        by_url.setdefault(o["url"], []).append((i, o))
    return src, offers, history, cache, by_url


def extract(force):
    """Save page texts and what to check, for a Claude Code session to read."""
    _, _, _, cache, by_url = load()
    print("Reading %d bank pages…" % len(by_url), file=sys.stderr)
    texts = asyncio.run(fetch_pages(list(by_url)))
    pages_dir = os.path.join(EXTRACT_DIR, "pages")
    os.makedirs(pages_dir, exist_ok=True)
    for f in os.listdir(pages_dir):
        os.remove(os.path.join(pages_dir, f))
    pages = []
    for n, (url, items) in enumerate(by_url.items(), 1):
        text = texts.get(url)
        entry = {"url": url, "loaded": bool(text and len(text) >= 200)}
        if entry["loaded"]:
            name = "pages/%02d.txt" % n
            with open(os.path.join(EXTRACT_DIR, name), "w", encoding="utf-8") as f:
                f.write(text)
            fp = rate_fingerprint(text)
            entry.update(text_file=name, fingerprint=fp,
                         needs_reading=force or cache.get(url) != fp,
                         offers=listing_for(items))
        pages.append(entry)
    for f in ("answers.json",):
        if os.path.exists(os.path.join(EXTRACT_DIR, f)):
            os.remove(os.path.join(EXTRACT_DIR, f))
    meta = {"date": datetime.date.today().isoformat(), "force": force, "instructions": SYSTEM,
            "answer_schema": SCHEMA["properties"]["offers"]["items"], "pages": pages}
    with open(os.path.join(EXTRACT_DIR, "extract.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    todo = [p for p in pages if p.get("needs_reading")]
    print("Saved to %s: %d pages, %d need reading, %d did not load." % (
        EXTRACT_DIR, len(pages), len(todo), sum(not p["loaded"] for p in pages)))
    for p in todo:
        print("  %s  %s  (%d products)" % (p["text_file"], p["url"], len(p["offers"])))


def run(dry, force, answers_file=None):
    today = datetime.date.today().isoformat()
    src, offers, history, cache, by_url = load()
    before = json.loads(json.dumps(offers))

    if answers_file:
        meta = json.load(open(os.path.join(EXTRACT_DIR, "extract.json"), encoding="utf-8"))
        answers = json.load(open(answers_file, encoding="utf-8"))
        texts, fps, need = {}, {}, {}
        for p in meta["pages"]:
            if p["loaded"]:
                texts[p["url"]] = open(os.path.join(EXTRACT_DIR, p["text_file"]), encoding="utf-8").read()
                fps[p["url"]] = p["fingerprint"]
                need[p["url"]] = p["needs_reading"]
        source = "Claude Code session (extract %s)" % meta["date"]

        def get_answer(url, text, items):
            a = answers.get(url)
            if a is None:
                return None, "no answer in %s" % os.path.basename(answers_file)
            a = a.get("offers") if isinstance(a, dict) else a
            return (a, None) if isinstance(a, list) else (None, "answer is not a list of offers")
    else:
        print("Reading %d bank pages…" % len(by_url), file=sys.stderr)
        texts = asyncio.run(fetch_pages(list(by_url)))
        fps = {u: rate_fingerprint(t) for u, t in texts.items() if t}
        need = {u: force or cache.get(u) != fp for u, fp in fps.items()}
        source = "model %s" % MODEL
        client = None
        if not dry or os.environ.get("ANTHROPIC_API_KEY"):
            import anthropic
            client = anthropic.Anthropic()

        def get_answer(url, text, items):
            if client is None:
                return None, "changed, not checked (dry run without API key)"
            return ask_claude(client, url, text, items)

    changes, held, failed, unchanged, read = [], [], [], 0, 0
    for url, items in by_url.items():
        text = texts.get(url)
        if not text or len(text) < 200:
            failed.append((url, "page did not load"))
            continue
        fp = fps[url]
        if not need.get(url, True):
            unchanged += 1
            read += 1
            continue
        answer, err = get_answer(url, text, items)
        if err:
            failed.append((url, err))
            continue
        read += 1
        got = {a.get("id"): a for a in answer if isinstance(a, dict)}
        page_ok = True
        for i, o in items:
            a = got.get(i)
            if a is None:
                held.append((o, ["no answer for this product"]))
                page_ok = False
                continue
            accepted, reasons = check(o, a, text)
            if reasons:
                held.append((o, reasons + ([a["note"]] if a.get("note") else [])))
                page_ok = False
            for f, v in accepted.items():
                changes.append((o, f, o.get(f), v))
                o[f] = v
        if page_ok:
            cache[url] = fp  # only remember pages that were fully accounted for

    share = read / len(by_url)
    report = ["## Rate check %s" % today, "",
              "Pages read: %d of %d (%d unchanged since last check). Source: %s." % (read, len(by_url), unchanged, source), ""]
    if changes:
        report += ["### Updated", ""] + ["- %s — %s: %s %s → %s" % (o["bank"], o["product"]["ro"], f, a, b) for o, f, a, b in changes] + [""]
    if held:
        report += ["### Needs review (left unchanged)", ""] + ["- %s — %s: %s" % (o["bank"], o["product"]["ro"], "; ".join(r)) for o, r in held] + [""]
    if failed:
        report += ["### Not checked", ""] + ["- %s: %s" % (u, r) for u, r in failed] + [""]

    advance = share >= MIN_CHECKED
    if not advance:
        report.append("Fewer than %d%% of pages were read, so the \"data as of\" date was not moved." % (MIN_CHECKED * 100))
    text = "\n".join(report)
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text + "\n")

    if dry:
        return
    if changes or advance:
        src = write_block(src, "offers-data", offers)
        if advance:
            src = write_block(src, "rate-history", next_history(history, before, offers, today))
        with open(SRC, "w", encoding="utf-8", newline="\n") as f:
            f.write(src)
    with open(CACHE, "w", encoding="utf-8", newline="\n") as f:
        json.dump(cache, f, indent=1, sort_keys=True)
        f.write("\n")
    if not advance:
        sys.exit(1)  # fail the run so the owner hears about it


def main():
    args = sys.argv[1:]
    dry, force = "--dry-run" in args, "--force" in args
    if "--extract" in args:
        extract(force)
    elif "--apply" in args:
        k = args.index("--apply")
        if k + 1 >= len(args):
            sys.exit("usage: update_rates.py --apply tools/.extract/answers.json [--dry-run]")
        run(dry, force, answers_file=args[k + 1])
    else:
        run(dry, force)


if __name__ == "__main__":
    main()
