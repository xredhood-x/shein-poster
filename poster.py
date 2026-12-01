# -*- coding: utf-8 -*-
"""
SheinPoster - edit photos from incoming/ (adds text banner) and post them
to a Facebook Page (and Instagram) automatically.

Commands:
  python poster.py edit   -> process images from incoming/ into ready/
  python poster.py post   -> post everything in ready/ to Facebook/Instagram
  python poster.py test   -> make a sample image and show what edit does
"""
import json
import os
import sys
import shutil
from pathlib import Path
from datetime import datetime

from PIL import Image, ImageDraw, ImageFilter, ImageFont
import arabic_reshaper
from bidi.algorithm import get_display
import requests

BASE = Path(__file__).parent
INCOMING = BASE / "incoming"
READY = BASE / "ready"
POSTED = BASE / "posted"
ARCHIVE = BASE / "archive"
NEW_DIR = BASE / "shein_new"
READY_STORIES = BASE / "ready_stories"
ITEMS_FILE = BASE / "items.json"
CONFIG_PATH = BASE / "config.json"

# category keyword -> short label written under the price (like "Stainless steel")
CATEGORY_WORDS = [
    ("dress", "Dress"), ("gown", "Dress"),
    ("top", "Top"), ("tee", "Top"), ("t-shirt", "Top"), ("tshirt", "Top"),
    ("shirt", "Top"), ("blouse", "Top"), ("tank", "Top"), ("camis", "Top"),
    ("jeans", "Jeans"), ("pants", "Pants"), ("trousers", "Pants"),
    ("legging", "Leggings"), ("jogger", "Pants"),
    ("skirt", "Skirt"),
    ("jumpsuit", "Jumpsuit"), ("romper", "Jumpsuit"), ("overall", "Jumpsuit"),
    ("hoodie", "Sweater"), ("sweater", "Sweater"), ("cardigan", "Sweater"),
    ("jacket", "Jacket"), ("coat", "Jacket"), ("blazer", "Jacket"),
    ("bikini", "Swimwear"), ("swimsuit", "Swimwear"), ("swim", "Swimwear"),
    ("shoe", "Shoes"), ("sneaker", "Shoes"), ("sandal", "Shoes"),
    ("heel", "Shoes"), ("boot", "Boots"), ("slipper", "Slippers"),
    ("bag", "Bag"), ("purse", "Bag"),
    ("earring", "Earrings"), ("necklace", "Necklace"), ("bracelet", "Bracelet"),
    ("ring", "Ring"), ("jewel", "Jewelry"),
    ("pendant", "Necklace"), ("chain", "Necklace"), ("anklet", "Anklet"),
    ("wristband", "Bracelet"), ("cuff", "Bracelet"), ("bangle", "Bracelet"),
    ("brooch", "Brooch"), ("hair clip", "Hair Clip"), ("hairclip", "Hair Clip"),
    ("watch", "Watch"), ("sunglass", "Sunglasses"),
    ("pajama", "Pajamas"), ("pyjama", "Pajamas"), ("nightgown", "Nightwear"),
    ("bodysuit", "Bodysuit"), ("corset", "Corset"),
    ("scarf", "Scarf"), ("hat", "Hat"), ("cap", "Hat"),
    # Italian words (it.shein.com product names)
    ("abito", "Dress"), ("vestito", "Dress"),
    ("maglietta", "Top"), ("camicia", "Top"), ("blusa", "Top"), ("top", "Top"),
    ("gonna", "Skirt"), ("pantalone", "Pants"), ("jeans", "Jeans"),
    ("tuta", "Jumpsuit"), ("salopette", "Jumpsuit"),
    ("maglione", "Sweater"), ("cardigan", "Sweater"), ("felpa", "Sweater"),
    ("giacca", "Jacket"), ("cappotto", "Jacket"),
    ("costume", "Swimwear"), ("bikini", "Swimwear"),
    ("scarpe", "Shoes"), ("sneaker", "Shoes"), ("sandalo", "Shoes"),
    ("tacchi", "Heels"), ("stivali", "Boots"),
    ("borsa", "Bag"), ("zaino", "Bag"),
    ("orecchini", "Earrings"), ("collana", "Necklace"), ("bracciale", "Bracelet"),
    ("anello", "Ring"), ("gioiell", "Jewelry"), ("cerchi", "Earrings"),
    ("sciarp", "Scarf"), ("cappell", "Hat"),
    ("intimo", "Underwear"), ("biancheria", "Underwear"),
]


def load_items():
    if ITEMS_FILE.exists():
        try:
            return json.loads(ITEMS_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def price_label_for(title: str, config) -> str:
    t = (title or "").lower()
    for kw, label in CATEGORY_WORDS:
        if kw in t:
            return label
    return config.get("price_label_default", "Shein Find")


def price_tnd(meta: dict, config):
    """Price tag value = local price (EUR on it.shein.com) x rate.
    Uses the ORIGINAL price when available (config: use_original_price)."""
    p = meta.get("price_local")
    if config.get("use_original_price", True) and meta.get("price_original_local"):
        p = meta["price_original_local"]
    if p is None:
        p = meta.get("price_usd")
    if p is None:
        return None
    rate = config.get("price_rate", config.get("usd_to_tnd", 4.5))
    tnd = p * rate
    if config.get("price_round", True):
        tnd = round(tnd)
    return int(tnd) if float(tnd).is_integer() else round(tnd, 1)


def draw_price_box(img: Image.Image, price, label, config):
    """Tan price tag like: 20 dt / Stainless steel.
    Corner is set in config: price_box_corner = top_left / top_right /
    bottom_left / bottom_right."""
    d = ImageDraw.Draw(img, "RGBA")
    W, H = img.size
    margin = int(W * config.get("price_box_margin_percent", 4) / 100)
    corner = (config.get("price_box_corner", "top_left") or "top_left").lower()

    price_font = ImageFont.truetype(config.get("font_path") or "arialbd.ttf",
                                    int(W * config.get("price_font_size_percent", 7) / 100))
    label_font = ImageFont.truetype(config.get("font_path") or "arialbd.ttf",
                                    int(W * config.get("price_label_font_size_percent", 5) / 100))

    price_txt = f"{price} dt"
    box_color = tuple(int(config.get("price_box_color", "#E8C687").lstrip("#")[i:i+2], 16) for i in (0, 2, 4))
    text_color = tuple(int(config.get("price_text_color", "#1A1A1A").lstrip("#")[i:i+2], 16) for i in (0, 2, 4))

    pb = d.textbbox((0, 0), price_txt, font=price_font)
    lb = d.textbbox((0, 0), label, font=label_font)
    pw, ph = pb[2] - pb[0], pb[3] - pb[1]
    lw, lh = lb[2] - lb[0], lb[3] - lb[1]
    pad_x = int(W * 0.035)
    pad_y = int(W * 0.02)
    gap = int(W * 0.012)
    bw = max(pw, lw) + 2 * pad_x
    bh = ph + lh + gap + 2 * pad_y

    bx = margin if "right" not in corner else W - margin - bw
    by = margin if "top" in corner else H - margin - bh

    d.rounded_rectangle([bx, by, bx + bw, by + bh], radius=int(W * 0.02), fill=box_color)
    d.text((bx + (bw - pw) // 2 - pb[0], by + pad_y - pb[1]), price_txt, font=price_font, fill=text_color)
    d.text((bx + (bw - lw) // 2 - lb[0], by + pad_y + ph + gap - lb[1]), label, font=label_font, fill=text_color)
    return img

STORY_W, STORY_H = 1080, 1920

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


def load_config():
    with open(CONFIG_PATH, encoding="utf-8") as f:
        cfg = json.load(f)
    # secrets can come from environment variables (used on GitHub Actions)
    if os.environ.get("FB_PAGE_TOKEN"):
        cfg["facebook_page_token"] = os.environ["FB_PAGE_TOKEN"]
    if os.environ.get("IG_USER_ID"):
        cfg["instagram_user_id"] = os.environ["IG_USER_ID"]
    return cfg


def ensure_dirs():
    for d in (INCOMING, READY, POSTED, ARCHIVE, NEW_DIR, READY_STORIES):
        d.mkdir(exist_ok=True)


def prepare_text(text):
    """Handle Arabic (reshape + RTL) if needed, keep line breaks."""
    lines = []
    for line in text.split("\n"):
        if any("\u0600" <= ch <= "\u06FF" for ch in line):
            line = get_display(arabic_reshaper.reshape(line))
        lines.append(line)
    return lines


def get_font(config, img_height):
    size = max(int(img_height * config.get("font_size_percent", 5) / 100), 12)
    font_path = config.get("font_path") or "arialbd.ttf"
    try:
        return ImageFont.truetype(font_path, size)
    except Exception:
        print(f"  ! Font not found: {font_path} -> using Arial Bold")
        return ImageFont.truetype("arialbd.ttf", size)


def edit_image(path: Path, config, items=None) -> Path:
    img = Image.open(path).convert("RGB")

    # Resize to a sane size for Facebook/Instagram
    max_size = config.get("max_image_size", 1080)
    img.thumbnail((max_size, max_size), Image.LANCZOS)
    W, H = img.size

    lines = prepare_text(config.get("text_on_photo", ""))
    font = get_font(config, H)

    banner_h = max(int(H * config.get("banner_height_percent", 16) / 100), 40)
    line_h = int(banner_h / max(len(lines), 1))

    # Semi-transparent banner at the bottom
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    opacity = int(255 * config.get("banner_opacity", 55) / 100)
    banner_rgb = tuple(int(config.get("banner_color", "#000000").lstrip("#")[i:i+2], 16) for i in (0, 2, 4))
    od.rectangle([0, H - banner_h, W, H], fill=banner_rgb + (opacity,))

    text_color = tuple(int(config.get("text_color", "#FFFFFF").lstrip("#")[i:i+2], 16) for i in (0, 2, 4))
    d = ImageDraw.Draw(overlay)
    for i, line in enumerate(lines):
        bbox = d.textbbox((0, 0), line, font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        x = (W - tw) // 2 - bbox[0]
        y = H - banner_h + i * line_h + (line_h - th) // 2 - bbox[1]
        d.text((x, y), line, font=font, fill=text_color)

    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")

    # price tag (from Shein metadata, if available)
    meta = (items or {}).get(path.name) or (items or {}).get(path.stem)
    if meta:
        tnd = price_tnd(meta, config)
        if tnd is not None:
            img = draw_price_box(img, tnd, price_label_for(meta.get("title", ""), config), config)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = READY / f"{stamp}_{path.stem}.jpg"
    img.save(out, "JPEG", quality=90)
    print(f"  + edited: {path.name} -> {out.name}")

    # archive the untouched original
    shutil.move(str(path), ARCHIVE / path.name)
    return out


def cmd_edit(config):
    items = load_items()
    files = [p for p in INCOMING.iterdir() if p.suffix.lower() in IMAGE_EXTS]
    if not files:
        print("No images found in incoming/. Save Shein photos there first.")
        return
    print(f"Found {len(files)} image(s) to edit...")
    for p in sorted(files):
        try:
            edit_image(p, config, items)
        except Exception as e:
            print(f"  ! FAILED on {p.name}: {e}")
    print(f"Done. Edited photos are in: {READY}")


def post_facebook(config, img_path: Path, caption: str):
    if not config.get("post_to_facebook", True):
        return None  # Facebook posting disabled in config
    page_id = config.get("facebook_page_id", "")
    token = config.get("facebook_page_token", "")
    if not page_id or not token:
        print("  - Facebook not configured yet (page id / token). Skipping FB.")
        return None
    url = f"https://graph.facebook.com/v21.0/{page_id}/photos"
    with open(img_path, "rb") as f:
        r = requests.post(url, data={"caption": caption, "access_token": token},
                          files={"source": f}, timeout=60)
    data = r.json()
    if "id" in data:
        print(f"  + posted to Facebook (photo id {data['id']})")
        return data["id"]
    print(f"  ! Facebook error: {data}")
    return None


def post_instagram(config, img_path: Path, caption: str, fb_photo_id=None):
    if not config.get("post_to_instagram", True):
        return  # Instagram posting disabled in config
    ig_user = config.get("instagram_user_id", "")
    token = config.get("facebook_page_token", "")
    if not ig_user or not token:
        print("  - Instagram not configured yet. Skipping IG.")
        return
    if not fb_photo_id:
        print("  - IG needs the Facebook photo first (to get a public URL). Skipping IG.")
        return
    # get a public URL of the just-posted FB photo
    r = requests.get(
        f"https://graph.facebook.com/v21.0/{fb_photo_id}",
        params={"fields": "images", "access_token": token}, timeout=60)
    images = r.json().get("images", [])
    if not images:
        print("  ! Could not get public image URL for Instagram")
        return
    image_url = images[0].get("source")

    # create IG media container
    r = requests.post(
        f"https://graph.facebook.com/v21.0/{ig_user}/media",
        data={"image_url": image_url, "caption": caption, "access_token": token},
        timeout=60)
    data = r.json()
    if "id" not in data:
        print(f"  ! Instagram error (container): {data}")
        return
    # publish
    r = requests.post(
        f"https://graph.facebook.com/v21.0/{ig_user}/media_publish",
        data={"creation_id": data["id"], "access_token": token}, timeout=60)
    data = r.json()
    if "id" in data:
        print("  + posted to Instagram")
    else:
        print(f"  ! Instagram error (publish): {data}")


def edit_story(path: Path, config, items=None) -> Path:
    """Make a 1080x1920 Instagram story from a product photo:
    blurred background + photo centered + optional text + price tag."""
    img = Image.open(path).convert("RGB")
    W, H = img.size

    # background: the photo zoomed to cover 1080x1920, blurred + darkened
    bg = img.copy()
    scale = max(STORY_W / W, STORY_H / H)
    bg = bg.resize((int(W * scale) + 1, int(H * scale) + 1), Image.LANCZOS)
    bw, bh = bg.size
    bg = bg.crop(((bw - STORY_W) // 2, (bh - STORY_H) // 2,
                  (bw - STORY_W) // 2 + STORY_W, (bh - STORY_H) // 2 + STORY_H))
    bg = bg.filter(ImageFilter.GaussianBlur(30))
    bg = Image.blend(bg, Image.new("RGB", (STORY_W, STORY_H), (0, 0, 0)), 0.25)

    # product photo on top, fitted with some margin
    margin = 90
    avail_w, avail_h = STORY_W - 2 * margin, STORY_H - 2 * margin - 260
    scale = min(avail_w / W, avail_h / H)
    fw, fh = int(W * scale), int(H * scale)
    fg = img.resize((fw, fh), Image.LANCZOS)
    canvas = bg.copy()
    canvas.paste(fg, ((STORY_W - fw) // 2, margin + (avail_h - fh) // 2))

    # optional text pills near the bottom (skipped when story_text is empty)
    story_text = (config.get("story_text", "") or "").strip()
    if story_text:
        lines = prepare_text(story_text)
        font = ImageFont.truetype(config.get("font_path") or "arialbd.ttf", config.get("story_font_size", 64))
        d = ImageDraw.Draw(canvas)
        banner_rgb = tuple(int(config.get("banner_color", "#000000").lstrip("#")[i:i+2], 16) for i in (0, 2, 4))
        opacity = int(255 * config.get("banner_opacity", 55) / 100)
        text_color = tuple(int(config.get("text_color", "#FFFFFF").lstrip("#")[i:i+2], 16) for i in (0, 2, 4))

        y = STORY_H - 200 - len(lines) * (config.get("story_font_size", 64) + 20)
        for line in lines:
            bbox = d.textbbox((0, 0), line, font=font)
            tw = bbox[2] - bbox[0]
            d.rounded_rectangle([(STORY_W - tw) // 2 - 40, y - 14,
                                 (STORY_W + tw) // 2 + 40, y + bbox[3] - bbox[1] + 26],
                                radius=22, fill=banner_rgb + (opacity,))
            d.text(((STORY_W - tw) // 2 - bbox[0], y - bbox[1]), line, font=font, fill=text_color)
            y += config.get("story_font_size", 64) + 30

    # price tag (from Shein metadata, if available)
    meta = (items or {}).get(path.name) or (items or {}).get(path.stem)
    if meta:
        tnd = price_tnd(meta, config)
        if tnd is not None:
            canvas = draw_price_box(canvas, tnd, price_label_for(meta.get("title", ""), config), config)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = READY_STORIES / f"story_{stamp}_{path.stem[:60]}.jpg"
    canvas.save(out, "JPEG", quality=90)
    print(f"  + story made: {path.name} -> {out.name}")
    shutil.move(str(path), ARCHIVE / path.name)
    return out


def cmd_story(config):
    items = load_items()
    files = [p for p in NEW_DIR.iterdir() if p.suffix.lower() in IMAGE_EXTS]
    files += [p for p in INCOMING.iterdir() if p.suffix.lower() in IMAGE_EXTS]
    if not files:
        print("No photos. Run fetch_shein.py first (or drop photos in incoming/).")
        return
    print(f"Making {len(files)} Instagram story photo(s)...")
    for p in sorted(files):
        try:
            edit_story(p, config, items)
        except Exception as e:
            print(f"  ! FAILED on {p.name}: {e}")
    print(f"Done. Stories are in: {READY_STORIES}")


def upload_public(img_path: Path) -> str | None:
    """Upload to a public file host so Instagram can reach the image.
    Instagram's API cannot read local files."""
    # Try catbox.moe first (returns a direct image URL, no expiry)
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
    # Fallback: tmpfiles.org (kept ~1 hour)
    try:
        r = requests.post("https://tmpfiles.org/api/v1/upload",
                          files={"file": (img_path.name, open(img_path, "rb"))}, timeout=120)
        url = r.json().get("data", {}).get("url")
        if url:
            return url.replace("tmpfiles.org/", "tmpfiles.org/dl/")
    except Exception as e:
        print(f"  ! upload host error: {e}")
    return None


def post_instagram_story(config, img_path: Path):
    ig_user = config.get("instagram_user_id", "")
    token = config.get("facebook_page_token", "") or config.get("instagram_token", "")
    if not ig_user or not token:
        print("  - Instagram not configured yet (user id / token). Skipping.")
        return False
    public_url = upload_public(img_path)
    if not public_url:
        print("  ! could not upload image to a public host")
        return False
    r = requests.post(f"https://graph.facebook.com/v21.0/{ig_user}/media",
                      data={"image_url": public_url, "media_type": "STORIES",
                            "access_token": token}, timeout=120)
    data = r.json()
    if "id" not in data:
        print(f"  ! Instagram error (container): {data}")
        return False
    r = requests.post(f"https://graph.facebook.com/v21.0/{ig_user}/media_publish",
                      data={"creation_id": data["id"], "access_token": token}, timeout=120)
    data = r.json()
    if "id" in data:
        print(f"  + story posted to Instagram (id {data['id']})")
        return True
    print(f"  ! Instagram error (publish): {data}")
    return False


def cmd_post_stories(config):
    files = [p for p in READY_STORIES.iterdir() if p.suffix.lower() in IMAGE_EXTS]
    if not files:
        print("No stories ready. Run the story step first.")
        return
    print(f"Posting {len(files)} story/stories to Instagram...")
    for p in sorted(files):
        try:
            if post_instagram_story(config, p):
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                shutil.move(str(p), POSTED / f"{stamp}_{p.name}")
        except Exception as e:
            print(f"  ! FAILED on {p.name}: {e}")
    print("Done.")


def cmd_post(config):
    files = [p for p in READY.iterdir() if p.suffix.lower() in IMAGE_EXTS]
    if not files:
        print("Nothing to post. Run 'edit' first, or drop photos in incoming/.")
        return
    caption = config.get("post_caption", "")
    targets = []
    if config.get("post_to_instagram", True):
        targets.append("Instagram")
    if config.get("post_to_facebook", True):
        targets.append("Facebook")
    print(f"Posting {len(files)} image(s) to: {', '.join(targets) or 'nothing (both disabled in config)'}...")
    for p in sorted(files):
        try:
            fb_id = post_facebook(config, p, caption) if targets else None
            if config.get("post_to_instagram", True):
                post_instagram(config, p, caption, fb_id)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            shutil.move(str(p), POSTED / f"{stamp}_{p.name}")
        except Exception as e:
            print(f"  ! FAILED on {p.name}: {e}")
    print("Done. Posted photos were moved to: posted/")


def cmd_test(config):
    """Create a fake Shein-style product photo and run the edit on it."""
    ensure_dirs()
    img = Image.new("RGB", (900, 1200), (245, 240, 238))
    d = ImageDraw.Draw(img)
    d.rectangle([150, 150, 750, 950], outline=(200, 200, 200), width=3)
    d.text((380, 520), "PRODUCT PHOTO", fill=(150, 150, 150))
    p = INCOMING / "_test_sample.jpg"
    img.save(p, "JPEG", quality=90)
    print("Created test image in incoming/, now editing it:")
    edit_image(p, config)
    print(f"Check the result in: {READY}")


if __name__ == "__main__":
    cfg = load_config()
    ensure_dirs()
    cmd = (sys.argv[1] if len(sys.argv) > 1 else "").lower()
    if cmd == "edit":
        cmd_edit(cfg)
    elif cmd == "post":
        cmd_post(cfg)
    elif cmd == "story":
        cmd_story(cfg)
    elif cmd == "poststories":
        cmd_post_stories(cfg)
    elif cmd == "test":
        cmd_test(cfg)
    else:
        print(__doc__)
