# -*- coding: utf-8 -*-
"""
Cloud poster (GitHub Actions): posts images from stock/ to the Instagram
story, one every INTERVAL seconds, up to MAX_POSTS per run.
Writes the list of posted files to stock_posted.log so the workflow
can remove them from the repo afterwards.
"""
import os
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

import requests

BASE = Path(__file__).parent
STOCK = BASE / "stock"
POSTED_LOG = BASE / "stock_posted.log"


def post_instagram_story(img_path: Path, cfg) -> bool:
    return True  # replaced below


def raw_github_url(img_path: Path) -> str:
    """The image is already in the repo - GitHub serves it publicly."""
    repo = os.environ.get("GITHUB_REPOSITORY", "xredhood-x/shein-poster")
    branch = os.environ.get("GITHUB_REF_NAME", "main") or "main"
    return f"https://raw.githubusercontent.com/{repo}/{branch}/stock/{img_path.name}"


def upload_public(img_path: Path):
    try:
        r = requests.post("https://catbox.moe/user/api.php",
                          data={"reqtype": "fileupload"},
                          files={"fileToUpload": (img_path.name, open(img_path, "rb"))},
                          timeout=180)
        url = r.text.strip()
        if url.startswith("http"):
            return url
    except Exception:
        pass
    try:
        r = requests.post("https://tmpfiles.org/api/v1/upload",
                          files={"file": (img_path.name, open(img_path, "rb"))}, timeout=120)
        url = r.json().get("data", {}).get("url")
        if url:
            return url.replace("tmpfiles.org/", "tmpfiles.org/dl/")
    except Exception:
        pass
    return None


def post_story(img_path: Path, cfg) -> bool:
    ig_user = cfg.get("instagram_user_id", "")
    token = cfg.get("facebook_page_token", "")
    if not ig_user or not token:
        print("! Instagram not configured (check secrets)", flush=True)
        return False
    # first try: the image is already public in this repo
    public_url = raw_github_url(img_path)
    ok = False
    try:
        r = requests.get(public_url, timeout=60)
        ok = r.status_code == 200 and r.headers.get("content-type", "").startswith("image/")
    except Exception:
        ok = False
    if not ok:
        public_url = upload_public(img_path)
    if not public_url:
        print("! could not get a public URL", flush=True)
        return False
    r = requests.post(f"https://graph.facebook.com/v21.0/{ig_user}/media",
                      data={"image_url": public_url, "media_type": "STORIES",
                            "access_token": token}, timeout=180)
    data = r.json()
    if "id" not in data:
        print(f"! IG container error: {data}", flush=True)
        return False
    r = requests.post(f"https://graph.facebook.com/v21.0/{ig_user}/media_publish",
                      data={"creation_id": data["id"], "access_token": token}, timeout=180)
    data = r.json()
    if "id" not in data:
        print(f"! IG publish error: {data}", flush=True)
        return False
    print(f"+ story posted (id {data['id']})", flush=True)
    return True


def main():
    max_posts = int(sys.argv[1]) if len(sys.argv) > 1 else 50
    interval = int(sys.argv[2]) if len(sys.argv) > 2 else 300

    cfg = {
        "instagram_user_id": os.environ.get("IG_USER_ID", ""),
        "facebook_page_token": os.environ.get("FB_PAGE_TOKEN", ""),
    }
    files = sorted(p for p in STOCK.glob("*.jpg"))
    print(f"=== post_stock start {datetime.now().isoformat()} | stock: {len(files)} ===", flush=True)
    if not files:
        print("stock is empty - nothing to post. Run REFILL on the PC.", flush=True)
        return

    posted = []
    for i, p in enumerate(files):
        if len(posted) >= max_posts:
            break
        try:
            if post_story(p, cfg):
                posted.append(p.name)
        except Exception as e:
            print(f"! error on {p.name}: {e}", flush=True)
        if len(posted) < max_posts and i < len(files) - 1:
            time.sleep(interval)

    with open(POSTED_LOG, "a", encoding="utf-8") as f:
        f.write("\n".join(posted) + "\n")
    print(f"=== done: posted {len(posted)}/{max_posts}, stock left: {len(files) - len(posted)} ===", flush=True)


if __name__ == "__main__":
    main()
