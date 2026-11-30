# -*- coding: utf-8 -*-
"""
Daily cloud runner (GitHub Actions):
1. Fetch new Shein products (with original prices) from the configured categories.
2. Make stories (black price tag, TND rate).
3. Post up to MAX_POSTS stories, one every STORY_INTERVAL seconds.
Usage: python run_daily.py [fetch_count] [max_posts] [interval_seconds]
"""
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import poster
import fetch_shein

BASE = Path(__file__).parent


def stories_in_queue():
    return sorted(p for p in poster.READY_STORIES.iterdir() if p.suffix.lower() in poster.IMAGE_EXTS)


def main():
    fetch_count = int(sys.argv[1]) if len(sys.argv) > 1 else 55
    max_posts = int(sys.argv[2]) if len(sys.argv) > 2 else 50
    interval = int(sys.argv[3]) if len(sys.argv) > 3 else 300

    poster.ensure_dirs()
    print(f"=== run_daily start {datetime.now().isoformat()} ===", flush=True)

    # 1) fetch
    seen = fetch_shein.load_seen()
    items = fetch_shein.load_items()
    got = 0
    try:
        got = fetch_shein.asyncio.run(fetch_shein.run_fetch(fetch_count, seen, items))
        fetch_shein.save(seen, items)
    except Exception as e:
        print(f"! fetch failed: {e}", flush=True)
    print(f"fetched {got} new products", flush=True)

    # 2) make stories
    cfg = poster.load_config()
    poster.cmd_story(cfg)
    queue = stories_in_queue()
    print(f"stories ready: {len(queue)}", flush=True)

    # 3) post, one every `interval` seconds, up to max_posts
    posted = 0
    for i, p in enumerate(queue):
        if posted >= max_posts:
            break
        try:
            ok = poster.post_instagram_story(cfg, p)
            if ok:
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                shutil.move(str(p), poster.POSTED / f"{stamp}_{p.name}")
                posted += 1
                print(f"posted {posted}/{max_posts}: {p.name[:50]}", flush=True)
        except Exception as e:
            print(f"! post error: {e}", flush=True)
        if posted < max_posts and i < len(queue) - 1:
            time.sleep(interval)

    print(f"=== done: posted {posted} stories ===", flush=True)


if __name__ == "__main__":
    main()
