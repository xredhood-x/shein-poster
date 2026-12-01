# -*- coding: utf-8 -*-
"""
Fetch new product photos from the Shein website automatically.

Categories: Women Clothing + Jewelry & Accessories.
Reads Shein's embedded product data (goods_id, goods_name, goods_img,
retailPrice = ORIGINAL price, salePrice = discounted price) directly from
the category pages, then downloads full-size photos into shein_new/ and
metadata into items.json.

Uses a real (visible but off-screen) Chrome window because Shein blocks
bots/headless browsers. Skips products already downloaded (seen.json).

Usage: python fetch_shein.py [number_of_photos]
"""
import asyncio
import json
import os
import re
import sys
import time
from pathlib import Path

import requests
from playwright.async_api import async_playwright

BASE = Path(__file__).parent
NEW_DIR = BASE / "shein_new"
SEEN_FILE = BASE / "seen.json"
ITEMS_FILE = BASE / "items.json"

# Categories come from config.json (key: "categories") so you can change
# them without touching the code. Fallback list below (Shein Italy).
DEFAULT_CATEGORIES = [
    "https://it.shein.com/Women-Clothing-c-2030.html",
    "https://it.shein.com/Women-Plus-Clothing-c-1888.html",
    "https://it.shein.com/Jewelry-c-1738.html",
    "https://it.shein.com/Men-c-2026.html",
    "https://it.shein.com/Beauty-Health-c-1864.html",
    "https://it.shein.com/Shoes-c-3636.html",
]


def load_categories():
    try:
        cfg = json.loads((BASE / "config.json").read_text(encoding="utf-8"))
        cats = cfg.get("categories") or []
        if cats:
            return cats
    except Exception:
        pass
    return DEFAULT_CATEGORIES

UA = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
                    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"}


def unescape(s: str) -> str:
    try:
        return s.encode("utf-8").decode("unicode_escape")
    except Exception:
        return s


def load_cfg():
    try:
        return json.loads((BASE / "config.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


def parse_products(html: str):
    """Extract products from Shein's embedded JSON in the page HTML."""
    products = {}
    for m in re.finditer(r'"goods_id"\s*:\s*"?(\d+)"?', html):
        gid = m.group(1)
        if gid in products:
            continue
        window = html[m.end(): m.end() + 4000]
        im = re.search(r'"goods_img"\s*:\s*"([^"]+?)"', window)
        if not im:
            continue
        img_url = "https:" + im.group(1) if im.group(1).startswith("//") else im.group(1)
        nm = re.search(r'"goods_name"\s*:\s*"([^"]+?)"', window)
        # prices: "amount" = local currency (EUR on it.shein.com),
        # "usdAmount" = dollars. We filter and price in the LOCAL currency.
        def price_from(block_name):
            b = re.search(r'"' + block_name + r'"\s*:\s*\{([^}]*)\}', window)
            if not b:
                return None, None
            inner = b.group(1)
            m_loc = re.search(r'"amount"\s*:\s*"?([0-9.]+)', inner)
            m_usd = re.search(r'"usdAmount"\s*:\s*"?([0-9.]+)', inner)
            try:
                loc = float(m_loc.group(1)) if m_loc else None
                usd = float(m_usd.group(1)) if m_usd else None
                return loc, usd
            except ValueError:
                return None, None
        retail_loc, retail_usd = price_from("retailPrice")
        sale_loc, sale_usd = price_from("salePrice")
        sale = sale_loc if sale_loc is not None else sale_usd
        retail = retail_loc if retail_loc is not None else retail_usd
        if sale is None:
            continue
        if not sale or sale <= 0.5:
            continue
        if sale <= 0.5:
            continue
        # original price = retail; if none, fall back to sale price
        original = retail if (retail and retail >= sale) else None
        products[gid] = {
            "goods_id": gid,
            "img": img_url,
            "sale": sale,
            "original": original,
            "title": unescape(nm.group(1)) if nm else "",
        }
    return list(products.values())


# how patiently to wait for Shein's anti-bot challenge.
# PC (residential IP): challenges clear -> wait long.
# Cloud runners: Shein never clears -> give up fast (set CHALLENGE_TRIES=2).
CHALLENGE_TRIES = int(os.environ.get("CHALLENGE_TRIES", "16"))


async def clear_challenge(page, tries=None):
    """Wait for Shein's anti-bot challenge to clear; click 'I am human' if asked."""
    tries = tries or CHALLENGE_TRIES
    for _ in range(tries):
        await page.wait_for_timeout(5000)
        if "risk/challenge" not in page.url:
            return True
        # try to click the checkbox if the challenge shows one
        for fr in page.frames:
            if fr == page.main_frame:
                continue
            try:
                lbl = await fr.locator("text=I am human").count()
                if lbl:
                    await fr.locator("text=I am human").first.click(timeout=3000)
            except Exception:
                pass
    return "risk/challenge" not in page.url


def load_seen():
    if SEEN_FILE.exists():
        return set(json.loads(SEEN_FILE.read_text()))
    return set()


def load_items():
    if ITEMS_FILE.exists():
        return json.loads(ITEMS_FILE.read_text(encoding="utf-8"))
    return {}


def save(seen, items):
    SEEN_FILE.write_text(json.dumps(sorted(seen)[-8000:]))
    ITEMS_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")


def hi_res(url: str) -> str:
    return re.sub(r"_thumbnail_\d+x[^.]*\.", ".", url)


async def run_fetch(limit, seen, items):
    got = 0
    all_products = []
    captured = {}  # goods_id -> product (from API responses)

    async def on_response(response):
        try:
            ct = response.headers.get("content-type", "")
            if "json" in ct:
                text = await response.text()
                for p in parse_products(text):
                    captured[p["goods_id"]] = p
        except Exception:
            pass
    categories = load_categories()
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=False, channel="chrome", args=["--window-position=3000,3000"])
        ctx = await browser.new_context(
            user_agent=UA["User-Agent"],
            viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, locale="en-US")
        page = await ctx.new_page()
        page.on("response", lambda r: captured and None or asyncio.ensure_future(on_response(r)))

        for cat in categories:
            try:
                await page.goto(cat, timeout=60000, wait_until="domcontentloaded")
                ok = await clear_challenge(page)
                if not ok:
                    # one patient retry before giving up on this category
                    await page.goto(cat, timeout=60000, wait_until="domcontentloaded")
                    ok = await clear_challenge(page, tries=12)
                if not ok:
                    print(f"  ! blocked on {cat} (try again in a few minutes)")
                    continue
                # scroll deep to collect many candidates (most are filtered out
                # later by the 1-14 EUR price range, so we need a lot)
                for _ in range(25):
                    await page.mouse.wheel(0, 1600)
                    await page.wait_for_timeout(1200)
                html = await page.content()
                found = parse_products(html)
                print(f"  {cat.rsplit('/', 1)[-1]}: {len(found)} products (original prices included)")
                all_products.extend(found)
            except Exception as e:
                print(f"  ! error on {cat}: {e}")

        await browser.close()

    all_products.extend(captured.values())

    # dedupe by goods_id, skip already seen, apply price range filter
    cfg = load_cfg()
    pmin = float(cfg.get("price_min", 1))
    pmax = float(cfg.get("price_max", 14))
    uniq = list({p["goods_id"]: p for p in all_products}.values())
    in_range = [p for p in uniq if pmin <= p["sale"] <= pmax]
    print(f"Total unique: {len(uniq)}, in price range {pmin}-{pmax}: {len(in_range)}")
    fresh = [p for p in in_range if hi_res(p["img"]) not in seen]
    print(f"New (not downloaded before): {len(fresh)}")

    NEW_DIR.mkdir(exist_ok=True)
    for c in fresh:
        if got >= limit:
            break
        full = hi_res(c["img"])
        try:
            r = requests.get(full, timeout=30, headers=UA)
            ct = r.headers.get("content-type", "")
            if r.status_code != 200 or "image" not in ct:
                continue
            name = re.sub(r"[^a-zA-Z0-9]", "_", full.split("/")[-1])[:80]
            out = NEW_DIR / f"{int(time.time())}_{got}_{name}.jpg"
            out.write_bytes(r.content)
            items[out.name] = {
                "price_raw": f"{c['sale']:.2f} EUR",
                "price_local": c["sale"],
                "price_original_local": c["original"],
                "price_usd": (c.get("sale_usd") if "sale_usd" in c else None),
                "title": c["title"],
            }
            seen.add(full)
            got += 1
            if c["original"]:
                tag = f"EUR {c['sale']:.2f} (original EUR {c['original']:.2f})"
            else:
                tag = f"EUR {c['sale']:.2f} (no original shown)"
            print(f"  + {tag}: {c['title'][:50]}")
        except Exception:
            continue
    return got


def main():
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    seen = load_seen()
    items = load_items()
    print("Opening Shein in a Chrome window (it may appear briefly)...")
    n = asyncio.run(run_fetch(limit, seen, items))
    save(seen, items)
    print(f"Downloaded {n} new full-size photo(s) to: {NEW_DIR}")


if __name__ == "__main__":
    main()
