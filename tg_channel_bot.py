#!/usr/bin/env python3
"""
Runs on GitHub Actions every 30 minutes:
- Scrapes @UtoFx via t.me/s/UtoFx preserving Telegram HTML formatting (<blockquote>, <b>, <i>, etc.)
- Cleans source @mentions, links, and replaces brand names with اس اف ایکس
- Masks bottom/detected watermark/ID on photos via EasyOCR and stamps a custom SFX logo badge
- Posts new messages to @Hossein_sfx2 with inline glass join buttons and saves state in seen_tg.json.
"""
import html
import io
import json
import os
import re
import requests
from bs4 import BeautifulSoup, NavigableString, Tag
from PIL import Image, ImageDraw

import bot

HERE = bot.HERE
SEEN_TG_PATH = os.path.join(HERE, "seen_tg.json")

SOURCE_CHANNEL = os.getenv("SOURCE_TG_CHANNEL", "UtoFx").strip().lstrip("@")
TARGET_CHAT_ID = "@Hossein_sfx2"
FOOTER_TAGS = "\n\n🆔 @Signal_sfx\n🆔 @Hossein_sfx2"
COVER_RATIO = 0.14

REPLY_MARKUP = json.dumps({
    "inline_keyboard": [
        [
            {"text": "🚀سیگنال رایگان | ترید فارکس🚀", "url": "https://t.me/Signal_sfx"},
        ],
        [
            {"text": "⚡ اخبار فوری فارکس و کریپتو (SFX)", "url": "https://t.me/Hossein_sfx2"},
        ],
    ]
}, ensure_ascii=False)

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
    # جایگزینی نام‌های برند کانال مبدا با نام فارسی اس اف ایکس
    text = raw_text.replace("یوتوکست", "اس اف ایکس")
    text = text.replace("یوتوفارکس", "اس اف ایکس")
    text = re.sub(r"\bUtoFx\b", "اس اف ایکس", text, flags=re.IGNORECASE)

    # حذف آیدی‌ها و لینک‌های کانال مبدا
    text = re.sub(r"@[A-Za-z0-9_]{3,}", "", text)
    text = re.sub(r"https?://(?:t\.me|telegram\.me)/\S+", "", text)
    return text

def element_to_tg_html(node) -> str:
    """تبدیل ساختار HTML صفحه وب تلگرام به تگ‌های استاندارد و مجاز Bot API (b, i, u, s, code, blockquote)"""
    if isinstance(node, NavigableString):
        cleaned = clean_message_text(str(node))
        return html.escape(cleaned, quote=False)

    if not isinstance(node, Tag):
        return ""

    name = node.name.lower()
    if name == "br":
        return "\n"

    if name == "i" and "emoji" in (node.get("class") or []):
        inner_txt = node.get_text()
        return html.escape(inner_txt, quote=False)

    children_html = "".join(element_to_tg_html(child) for child in node.children)

    if name in ("b", "strong"):
        return f"<b>{children_html}</b>" if children_html.strip() else children_html
    if name in ("i", "em"):
        return f"<i>{children_html}</i>" if children_html.strip() else children_html
    if name in ("u", "ins"):
        return f"<u>{children_html}</u>" if children_html.strip() else children_html
    if name in ("s", "strike", "del"):
        return f"<s>{children_html}</s>" if children_html.strip() else children_html
    if name == "code":
        return f"<code>{children_html}</code>" if children_html.strip() else children_html
    if name == "pre":
        return f"<pre>{children_html}</pre>" if children_html.strip() else children_html
    if name == "blockquote":
        inner = children_html.strip()
        return f"<blockquote>{inner}</blockquote>" if inner else ""

    return children_html

def format_message_html(text_el) -> str:
    if not text_el:
        return ""
    raw_html = element_to_tg_html(text_el)
    lines = [line.strip() for line in raw_html.splitlines()]
    cleaned_lines = []
    empty_streak = 0
    for ln in lines:
        if not ln:
            empty_streak += 1
            if empty_streak <= 1:
                cleaned_lines.append("")
        else:
            empty_streak = 0
            cleaned_lines.append(ln)
    return "\n".join(cleaned_lines).strip()

def safe_truncate_html(html_str: str, max_len: int) -> str:
    """اگر متن از سقف کاراکتر تلگرام بیشتر شد، تگ‌های HTML را برای جلوگیری از خطا ساده می‌کند"""
    if len(html_str) <= max_len:
        return html_str
    plain = BeautifulSoup(html_str, "html.parser").get_text()
    return html.escape(plain[: max_len - 3] + "...", quote=False)

_OCR_READER = None

def _get_ocr_reader():
    global _OCR_READER
    if _OCR_READER is None:
        import easyocr
        _OCR_READER = easyocr.Reader(["en"], gpu=False, verbose=False)
    return _OCR_READER

def apply_sfx_logo_and_mask(image_bytes: bytes) -> bytes:
    """
    1. اسکن کل تصویر با هوش مصنوعی (OCR) در هر ابعادی برای یافتن و حذف خودکار:
       UtoFx, t.me/UtoFx, UtoTimes.com
    2. محو کردن لوگوی UtoFX در گوشه بالا سمت چپ و درج لوگوی SFX با عرض پویا
    """
    import numpy as np
    from PIL import ImageFilter

    img = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
    W, H = img.size

    # --- 1. اسکن کل تصویر با OCR برای پیدا کردن مختصات دقیق نوشته‌های UtoFx / UtoTimes ---
    try:
        reader = _get_ocr_reader()
        np_img = np.array(img.convert("RGB"))
        detections = reader.readtext(np_img)

        target_keywords = ("utofx", "utotimes", "t.me/", "tme/")
        for bbox, detected_text, conf in detections:
            clean_det = detected_text.lower().replace(" ", "")
            if any(kw in clean_det for kw in target_keywords):
                xs = [pt[0] for pt in bbox]
                ys = [pt[1] for pt in bbox]
                pad_x = max(14, int((max(xs) - min(xs)) * 0.18))
                pad_y = max(8, int((max(ys) - min(ys)) * 0.35))

                x1 = max(0, int(min(xs)) - pad_x)
                y1 = max(0, int(min(ys)) - pad_y)
                x2 = min(W, int(max(xs)) + pad_x)
                y2 = min(H, int(max(ys)) + pad_y)

                sample_points = []
                for sx in range(x1, x2, max(1, (x2 - x1) // 8)):
                    if y1 - 4 >= 0:
                        sample_points.append(img.getpixel((sx, y1 - 4))[:3])
                    if y2 + 4 < H:
                        sample_points.append(img.getpixel((sx, y2 + 4))[:3])

                if sample_points:
                    avg_r = int(sum(p[0] for p in sample_points) / len(sample_points))
                    avg_g = int(sum(p[1] for p in sample_points) / len(sample_points))
                    avg_b = int(sum(p[2] for p in sample_points) / len(sample_points))
                else:
                    avg_r, avg_g, avg_b = (18, 30, 52)

                d_mask = ImageDraw.Draw(img)
                d_mask.rounded_rectangle((x1, y1, x2, y2), radius=6, fill=(avg_r, avg_g, avg_b, 255))
                blur_region = img.crop((max(0, x1 - 3), max(0, y1 - 3), min(W, x2 + 3), min(H, y2 + 3)))
                blur_region = blur_region.filter(ImageFilter.GaussianBlur(radius=1.5))
                img.paste(blur_region, (max(0, x1 - 3), max(0, y1 - 3)))
    except Exception as ocr_err:
        print(f"[tg_channel_bot] OCR scan warning: {ocr_err}")

    # --- 2. محاسبه دقیق ابعاد لوگو و فونت‌ها بر اساس عرض واقعی متن ---
    margin = max(14, int(W * 0.022))
    badge_h = max(36, int(H * 0.062))
    circle_pad = max(4, badge_h // 10)
    c_size = badge_h - 2 * circle_pad

    font_size = max(16, int(badge_h * 0.54))
    f_logo = bot.load_font(bot.BOLD_CANDIDATES, font_size)
    f_sub = bot.load_font(bot.FONT_CANDIDATES, max(11, int(badge_h * 0.28)))

    tmp_d = ImageDraw.Draw(img)
    sfx_w = tmp_d.textlength("SFX", font=f_logo)
    sub_w = tmp_d.textlength("@Hossein_sfx2", font=f_sub)

    gap_icon_sfx = max(10, badge_h // 4)
    gap_sfx_sep = max(9, badge_h // 4)
    gap_sep_sub = max(9, badge_h // 4)
    right_pad = max(14, badge_h // 3)

    badge_w = int(circle_pad + c_size + gap_icon_sfx + sfx_w + gap_sfx_sep + 2 + gap_sep_sub + sub_w + right_pad)

    # --- 3. محو کردن لوگوی UtoFX در گوشه بالا سمت چپ ---
    logo_box_w = max(int(W * 0.28), badge_w + margin * 2)
    logo_box_h = max(int(H * 0.14), badge_h + margin * 2)
    tl_crop = img.crop((0, 0, logo_box_w, logo_box_h)).filter(ImageFilter.GaussianBlur(radius=18))
    img.paste(tl_crop, (0, 0))

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for y in range(int(logo_box_h * 1.15)):
        alpha_y = max(0.0, 1.0 - (y / (logo_box_h * 1.15)))
        for x in range(int(logo_box_w * 1.15)):
            alpha_x = max(0.0, 1.0 - (x / (logo_box_w * 1.15)))
            alpha = int(215 * (alpha_x * alpha_y) ** 0.85)
            if alpha > 0:
                od.point((x, y), fill=(12, 17, 28, alpha))
    img = Image.alpha_composite(img, overlay)
    d = ImageDraw.Draw(img)

    # --- 4. رسم کپسول لوگو با عرض محاسبه‌شده دقیق ---
    bx1, by1 = margin, margin
    bx2, by2 = bx1 + badge_w, by1 + badge_h
    radius = badge_h // 2

    d.rounded_rectangle(
        (bx1, by1, bx2, by2),
        radius=radius,
        fill=(18, 24, 38, 245),
        outline=(245, 185, 65, 255),
        width=max(2, badge_h // 18),
    )

    cx1, cy1 = bx1 + circle_pad, by1 + circle_pad
    d.ellipse((cx1, cy1, cx1 + c_size, cy1 + c_size), fill=(245, 185, 65, 255))

    bar_w = max(2, c_size // 7)
    mid_x = cx1 + c_size // 2
    mid_y = cy1 + c_size // 2
    d.rectangle((mid_x - bar_w * 2, mid_y, mid_x - bar_w, mid_y + c_size // 5), fill=(15, 20, 32, 255))
    d.rectangle((mid_x - bar_w // 2, mid_y - c_size // 6, mid_x + bar_w // 2, mid_y + c_size // 5), fill=(15, 20, 32, 255))
    d.rectangle((mid_x + bar_w, mid_y - c_size // 3, mid_x + bar_w * 2, mid_y + c_size // 5), fill=(15, 20, 32, 255))

    text_y = by1 + badge_h // 2
    text_x = cx1 + c_size + gap_icon_sfx
    d.text((text_x, text_y), "SFX", font=f_logo, fill=(255, 255, 255, 255), anchor="lm")

    sep_x = int(text_x + sfx_w + gap_sfx_sep)
    d.line((sep_x, by1 + circle_pad * 2, sep_x, by2 - circle_pad * 2), fill=(245, 185, 65, 180), width=1)

    sub_x = sep_x + 2 + gap_sep_sub
    d.text((sub_x, text_y), "@Hossein_sfx2", font=f_sub, fill=(220, 228, 245, 245), anchor="lm")

    out = io.BytesIO()
    img.convert("RGB").save(out, "PNG", optimize=True)
    return out.getvalue()

def fetch_channel_posts(channel: str):
    url = "https://t." + f"me/s/{channel}"
    r = requests.get(url, headers=HEADERS, timeout=30)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")

    posts = []
    # انتخاب دقیق خودِ حباب‌های پیام (نه لایه‌های بیرونی که ممکن است چند پیام را با هم ترکیب کنند)
    for msg_div in soup.select(".tgme_widget_message[data-post]"):
        post_id = msg_div.get("data-post", "").strip()
        if not post_id:
            continue

        # حذف بخش ریپلای از داخل این پیام تا عکس یا متنِ پیام ریپلای‌شده اشتباهی خوانده نشود
        for reply_block in msg_div.select(".tgme_widget_message_reply"):
            reply_block.decompose()

        # استخراج متن با حفظ فرمت‌بندی HTML (Blockquote, Bold, Italic)
        text_el = msg_div.select_one(".tgme_widget_message_text")
        formatted_html = format_message_html(text_el)

        # استخراج عکس متعلق به همین پیام (فقط اولین عکس مستقیمِ خود همین پیام)
        photo_url = None
        photo_el = msg_div.select_one("a.tgme_widget_message_photo_wrap")
        if photo_el and photo_el.get("style"):
            m = re.search(r"url\(['\"]?(https?://[^'\")]+)['\"]?\)", photo_el["style"])
            if m:
                photo_url = m.group(1)

        if not formatted_html and not photo_url:
            continue

        posts.append({
            "id": post_id,
            "html": formatted_html,
            "photo_url": photo_url,
        })
    return posts

def send_text_message(html_body: str):
    base_url = "https://api." + "telegram.org/bot"
    r = requests.post(
        f"{base_url}{bot.BOT_TOKEN}/sendMessage",
        data={
            "chat_id": TARGET_CHAT_ID,
            "text": html_body,
            "parse_mode": "HTML",
            "reply_markup": REPLY_MARKUP,
            "disable_web_page_preview": True,
        },
        timeout=30,
    )
    r.raise_for_status()

def send_rebranded_photo(photo_url: str, caption_html: str):
    raw_img = requests.get(photo_url, headers=HEADERS, timeout=30).content
    branded_png = apply_sfx_logo_and_mask(raw_img)
    base_url = "https://api." + "telegram.org/bot"
    r = requests.post(
        f"{base_url}{bot.BOT_TOKEN}/sendPhoto",
        data={
            "chat_id": TARGET_CHAT_ID,
            "caption": caption_html,
            "parse_mode": "HTML",
            "reply_markup": REPLY_MARKUP,
        },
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
        body_html = p["html"]
        footer_escaped = html.escape(FOOTER_TAGS, quote=False)
        if p["photo_url"]:
            max_len = 1024 - len(footer_escaped)
            caption = (safe_truncate_html(body_html, max_len) + footer_escaped) if body_html else footer_escaped.strip()
            send_rebranded_photo(p["photo_url"], caption)
        else:
            if not body_html:
                continue
            max_len = 4096 - len(footer_escaped)
            msg = safe_truncate_html(body_html, max_len) + footer_escaped
            send_text_message(msg)

        seen.append(p["id"])
        save_seen_tg(seen)
        sent_count += 1
        print(f"[tg_channel_bot] با فرمت HTML و لوگوی SFX ارسال شد: {p['id']}")

    return sent_count

if __name__ == "__main__":
    check_and_forward()
