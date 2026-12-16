#!/usr/bin/env python3
"""
Runs on GitHub Actions every 30 minutes:
- Scrapes @UtoFx via t.me/s/UtoFx
- Cleans source @mentions and links
- Masks bottom watermark/ID on photos and stamps a custom SFX logo badge
- Posts new messages to @Hossein_sfx2 and saves state in seen_tg.json.
"""
import io
import json
import os
import re
import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageDraw

import bot

HERE = bot.HERE
SEEN_TG_PATH = os.path.join(HERE, "seen_tg.json")

SOURCE_CHANNEL = os.getenv("SOURCE_TG_CHANNEL", "UtoFx").strip().lstrip("@")
TARGET_CHAT_ID = "@Hossein_sfx2"
FOOTER_TAGS = "\n\n🆔 @Hossein_sfx2"
COVER_RATIO = 0.14

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept-Language": "fa-IR,fa;q=0.9,en-US;q=0.8,en;q=0.7",
}

def load_seen_tg():
    try:
        with open(SEEN_TG_PATH, encoding="utf-8") as f:
            return json.load(f).get("ids", [])
    except (FileNotFoundError, ValueError):
        return []

def save_seen_tg(ids):
    with open(SEEN_TG_PATH, "w", encoding="utf-8") as f:
        json.dump({"ids": ids[-500:]}, f, ensure_ascii=False, indent=2)

def clean_message_text(raw_text: str) -> str:
    if not raw_text:
        return ""
    text = re.sub(r"@[A-Za-z0-9_]{3,}", "", raw_text)
    text = re.sub(r"https?://(?:t\.me|telegram\.me)/\S+", "", text)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return "\n".join(lines).strip()

def apply_sfx_logo_and_mask(image_bytes: bytes) -> bytes:
    img = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
    W, H = img.size

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)

    solid_h = max(48, int(H * COVER_RATIO))
    fade_h = max(40, int(H * 0.12))
    start_fade = max(0, H - solid_h - fade_h)

    for y in range(start_fade, H):
        if y < H - solid_h:
            progress = (y - start_fade) / max(1, fade_h)
            alpha = int(248 * (progress ** 1.3))
        else:
            alpha = 248
        od.line((0, y, W, y), fill=(10, 14, 23, alpha))

    img = Image.alpha_composite(img, overlay)
    d = ImageDraw.Draw(img)

    badge_h = max(36, int(solid_h * 0.68))
    badge_w = max(175, int(badge_h * 4.5))
    bx1 = (W - badge_w) // 2
    by1 = H - solid_h + (solid_h - badge_h) // 2
    bx2 = bx1 + badge_w
    by2 = by1 + badge_h
    radius = badge_h // 2

    d.rounded_rectangle(
        (bx1, by1, bx2, by2),
        radius=radius,
        fill=(18, 24, 38, 245),
        outline=(245, 185, 65, 255),
        width=max(2, badge_h // 18),
    )

    circle_pad = max(4, badge_h // 10)
    c_size = badge_h - 2 * circle_pad
    cx1 = bx1 + circle_pad
    cy1 = by1 + circle_pad
    d.ellipse((cx1, cy1, cx1 + c_size, cy1 + c_size), fill=(245, 185, 65, 255))

    bar_w = max(2, c_size // 7)
    mid_x = cx1 + c_size // 2
    mid_y = cy1 + c_size // 2
    d.rectangle((mid_x - bar_w * 2, mid_y, mid_x - bar_w, mid_y + c_size // 5), fill=(15, 20, 32, 255))
    d.rectangle((mid_x - bar_w // 2, mid_y - c_size // 6, mid_x + bar_w // 2, mid_y + c_size // 5), fill=(15, 20, 32, 255))
    d.rectangle((mid_x + bar_w, mid_y - c_size // 3, mid_x + bar_w * 2, mid_y + c_size // 5), fill=(15, 20, 32, 255))

    font_size = max(18, int(badge_h * 0.56))
    f_logo = bot.load_font(bot.BOLD_CANDIDATES, font_size)
    text_x = cx1 + c_size + max(12, badge_h // 4)
    text_y = by1 + badge_h // 2
    d.text(
        (text_x, text_y),
        "SFX",
        font=f_logo,
        fill=(255, 255, 255, 255),
        anchor="lm",
        stroke_width=1,
        stroke_fill=(0, 0, 0, 255),
    )

    sfx_w = d.textlength("SFX", font=f_logo)
    sep_x = int(text_x + sfx_w + max(8, badge_h // 5))
    if sep_x + 40 < bx2 - circle_pad:
        d.line(
            (sep_x, by1 + circle_pad * 2, sep_x, by2 - circle_pad * 2),
            fill=(245, 185, 65, 160),
            width=1,
        )
        f_sub = bot.load_font(bot.FONT_CANDIDATES, max(11, int(badge_h * 0.28)))
        d.text(
            (sep_x + max(7, badge_h // 6), text_y),
            "@Hossein_sfx2",
            font=f_sub,
            fill=(220, 228, 245, 240),
            anchor="lm",
        )

    out = io.BytesIO()
    img.convert("RGB").save(out, "PNG", optimize=True)
    return out.getvalue()

def fetch_channel_posts(channel: str):
    url = "https://t." + f"me/s/{channel}"
    r = requests.get(url, headers=HEADERS, timeout=30)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")

    posts = []
    for wrap in soup.select(".tgme_widget_message_wrap"):
        msg_div = wrap.select_one(".tgme_widget_message")
        if not msg_div or not msg_div.get("data-post"):
            continue
        post_id = msg_div["data-post"]

        text_el = wrap.select_one(".tgme_widget_message_text")
        raw_text = ""
        if text_el:
            for br in text_el.find_all("br"):
                br.replace_with("\n")
            raw_text = text_el.get_text()

        photo_url = None
        photo_el = wrap.select_one(".tgme_widget_message_photo_wrap")
        if photo_el and photo_el.get("style"):
            m = re.search(r"url\(['\"]?(https?://[^'\")]+)['\"]?\)", photo_el["style"])
            if m:
                photo_url = m.group(1)

        if not raw_text.strip() and not photo_url:
            continue

        posts.append({
            "id": post_id,
            "text": clean_message_text(raw_text),
            "photo_url": photo_url,
        })
    return posts

def send_text_message(text: str):
    base_url = "https://api." + "telegram.org/bot"
    r = requests.post(
        f"{base_url}{bot.BOT_TOKEN}/sendMessage",
        data={
            "chat_id": TARGET_CHAT_ID,
            "text": text[:4096],
            "disable_web_page_preview": True,
        },
        timeout=30,
    )
    r.raise_for_status()

def send_rebranded_photo(photo_url: str, caption: str):
    raw_img = requests.get(photo_url, headers=HEADERS, timeout=30).content
    branded_png = apply_sfx_logo_and_mask(raw_img)
    base_url = "https://api." + "telegram.org/bot"
    r = requests.post(
        f"{base_url}{bot.BOT_TOKEN}/sendPhoto",
        data={"chat_id": TARGET_CHAT_ID, "caption": caption[:1024]},
        files={"photo": ("news.png", branded_png, "image/png")},
        timeout=60,
    )
    r.raise_for_status()

def check_and_forward():
    posts = fetch_channel_posts(SOURCE_CHANNEL)
    if not posts:
        print(f"[tg_channel_bot] پیامی در کانال @{SOURCE_CHANNEL} یافت نشد.")
        return 0

    seen = load_seen_tg()
    if not os.path.exists(SEEN_TG_PATH):
        save_seen_tg([p["id"] for p in posts])
        print(f"[tg_channel_bot] اولین اجرا: {len(posts)} پیام قدیمی ثبت شد (ارسال نشد).")
        return 0

    seen_set = set(seen)
    new_posts = [p for p in posts if p["id"] not in seen_set]
    if not new_posts:
        print(f"[tg_channel_bot] پیام جدیدی در @{SOURCE_CHANNEL} منتشر نشده است.")
        return 0

    sent_count = 0
    for p in new_posts:
        body = p["text"]
        if p["photo_url"]:
            max_len = 1024 - len(FOOTER_TAGS)
            caption = (body[:max_len] + FOOTER_TAGS) if body else FOOTER_TAGS.strip()
            send_rebranded_photo(p["photo_url"], caption)
        else:
            if not body:
                continue
            max_len = 4096 - len(FOOTER_TAGS)
            msg = body[:max_len] + FOOTER_TAGS
            send_text_message(msg)

        seen.append(p["id"])
        save_seen_tg(seen)
        sent_count += 1
        print(f"[tg_channel_bot] با لوگوی SFX ارسال شد: {p['id']}")

    return sent_count

if __name__ == "__main__":
    check_and_forward()
