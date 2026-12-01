# -*- coding: utf-8 -*-
"""
Daily cloud runner (GitHub Actions):
1. TRY to fetch new products from it.shein.com directly on the runner
   (works when Shein doesn't block datacenter IPs).
2. If fetch failed (0 products), fall back to the stock/ folder
   (refilled by the PC's REFILL task). Posted stock files are logged to
   stock_posted.log and removed from the repo by the workflow.
3. Post up to MAX_POSTS stories, one every INTERVAL seconds.
Usage: python run_daily.py [fetch_count] [max_posts] [interval_seconds]
"""
import os
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import poster
import fetch_shein
import post_stock

BASE = Path(__file__).parent
STOCK = BASE / "stock"
POSTED_LOG = BASE / "stock_posted.log"


def post_one(img_path: Path, cfg) -> bool:
    """On the runner: use post_stock.post_story (raw.githubusercontent URL
    first - the reliable method there)."""
    return post_stock.post_story(img_path, cfg)


def main():
    fetch_count = int(sys.argv[1]) if len(sys.argv) > 1 else 55
    max_posts = int(sys.argv[2]) if len(sys.argv) > 2 else 50
    interval = int(sys.argv[3]) if len(sys.argv) > 3 else 300

    poster.ensure_dirs()
    cfg = poster.load_config()
    print(f"=== run_daily start {datetime.now().isoformat()} ===", flush=True)

    # 1) try fetching fresh products on the runner (no PC needed when it works)
    fresh_count = 0
    try:
        seen = fetch_shein.load_seen()
        items = fetch_shein.load_items()
        fresh_count = fetch_shein.asyncio.run(fetch_shein.run_fetch(fetch_count, seen, items))
        fetch_shein.save(seen, items)
    except Exception as e:
        print(f"! runner fetch failed: {e}", flush=True)
    print(f"runner fetch: {fresh_count} new products", flush=True)

    posted_names = []
    if fresh_count > 0:
        # fresh stories made on the runner
        poster.cmd_story(cfg)
        queue = sorted(p for p in poster.READY_STORIES.iterdir()
                       if p.suffix.lower() in poster.IMAGE_EXTS)
        print(f"fresh stories ready: {len(queue)}", flush=True)
        for i, p in enumerate(queue):
            if len(posted_names) >= max_posts:
                break
            try:
                if post_one(p, cfg):
                    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                    shutil.move(str(p), poster.POSTED / f"{stamp}_{p.name}")
                    posted_names.append(p.name)
                    print(f"posted {len(posted_names)}/{max_posts} (fresh): {p.name[:50]}", flush=True)
            except Exception as e:
                print(f"! post error: {e}", flush=True)
            if len(posted_names) < max_posts and i < len(queue) - 1:
                time.sleep(interval)
    else:
        # fallback: post from the stock folder (refilled by the PC)
        stock = sorted(STOCK.glob("*.jpg"))
        print(f"stock fallback: {len(stock)} images available", flush=True)
        if not stock:
            print("STOCK EMPTY and fetch failed - run REFILL on the PC!", flush=True)
            return
        for i, p in enumerate(stock):
            if len(posted_names) >= max_posts:
                break
            try:
                if post_one(p, cfg):
                    posted_names.append(p.name)
                    print(f"posted {len(posted_names)}/{max_posts} (stock): {p.name[:50]}", flush=True)
            except Exception as e:
                print(f"! post error: {e}", flush=True)
            if len(posted_names) < max_posts and i < len(stock) - 1:
                time.sleep(interval)
        # log posted stock files; the workflow removes them from the repo
        if posted_names:
            with open(POSTED_LOG, "a", encoding="utf-8") as f:
                f.write("\n".join(posted_names) + "\n")

    print(f"=== done: posted {len(posted_names)}/{max_posts} stories ===", flush=True)


if __name__ == "__main__":
    main()
