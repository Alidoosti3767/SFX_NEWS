#!/usr/bin/env python3
import io
import json
import os
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageDraw

import bot

HERE = bot.HERE
CUSTOM_BG_PATH = os.path.join(HERE, "bg_digest (2).png")
DIGEST_FONT_PATH = os.path.join(HERE, "digest_font.ttf")
SOURCE_CHANNEL = os.getenv("SOURCE_TG_CHANNEL", "UtoFx").strip().lstrip("@")
TARGET_CHAT_ID = "@Hossein_sfx2"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
    "Accept-Language": "fa-IR,fa;q=0.9,en-US;q=0.8,en;q=0.7",
}

TG_BASE = "https://t." + "me/"

DIGEST_MARKUP = json.dumps({
    "inline_keyboard": [
        [{"text": "🚀سیگنال رایگان | ترید فارکس🚀", "url": f"{TG_BASE}Signal_sfx"}],
        [{"text": "📤 اشتراک‌گذاری کانال با دوستان تریدر", "url": f"{TG_BASE}share/url?url={TG_BASE}Hossein_sfx2"}],
    ]
}, ensure_ascii=False)

FIXED_THEME = {
    "hook": "۵ شوک بزرگ امروز بازار",
    "sub": "نبض طلا، فارکس و کریپتو در یک نگاه",
    "accent": (245, 185, 65),
    "card": (24, 28, 36, 218),
    "border": (245, 185, 65, 165),
    "title": (255, 222, 110),
    "text": (250, 252, 255),
}


def strip_emojis(text: str) -> str:
    cleaned = re.sub(r"[^\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFFa-zA-Z0-9\s\.\،\:\؛\؟\!\-\(\)\/\%\«\»\+\=\&\@]", "", text)
    return re.sub(r"\s+", " ", cleaned).strip()


def clean_headline(raw_text: str) -> str:
    text = raw_text.replace("یوتوکست", "اس اف ایکس").replace("یوتوفارکس", "اس اف ایکس").replace("یوتوتایمز", "اس اف ایکس")
    text = re.sub(r"\bUto\s*(?:Fx|Times)\b", "اس اف ایکس", text, flags=re.IGNORECASE)
    text = re.sub(r"@[A-Za-z0-9_]{3,}", "", text)
    text = re.sub(r"https?://(?:t\.me|telegram\.me)/\S+", "", text)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return strip_emojis(lines[0]) if lines else ""


def fetch_top_headlines(channel: str, limit: int = 5) -> list[str]:
    r = requests.get(f"{TG_BASE}s/{channel}", headers=HEADERS, timeout=30)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    headlines, seen = [], set()
    for msg_div in reversed(soup.select(".tgme_widget_message[data-post]")):
        for rep in msg_div.select(".tgme_widget_message_reply"):
            rep.decompose()
        text_el = msg_div.select_one(".tgme_widget_message_text")
        if not text_el:
            continue
        for br in text_el.find_all("br"):
            br.replace_with("\n")
        title = clean_headline(text_el.get_text())
        if len(title) >= 22 and title not in seen:
            seen.add(title)
            headlines.append(title)
            if len(headlines) >= limit:
                break
    return headlines


def wrap_fa(draw, text: str, font, max_w: int) -> list[str]:
    lines, cur = [], ""
    for w in text.split():
        cand = (cur + " " + w).strip()
        if draw.textlength(cand, font=font, direction="rtl", language="fa") <= max_w:
            cur = cand
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def render_card(headlines: list[str], now_ir: datetime) -> bytes:
    W, H, pad = 1080, 1350, 62
    theme = FIXED_THEME

    if os.path.exists(CUSTOM_BG_PATH):
        bg = Image.open(CUSTOM_BG_PATH).convert("RGB")
        s = max(W / bg.width, H / bg.height)
        bg = bg.resize((int(bg.width * s) + 1, int(bg.height * s) + 1), Image.LANCZOS)
        base = bg.crop(((bg.width - W) // 2, (bg.height - H) // 2, (bg.width - W) // 2 + W, (bg.height - H) // 2 + H)).convert("RGBA")
    else:
        base = Image.new("RGBA", (W, H), (14, 18, 28, 255))

    d = ImageDraw.Draw(base)
    digest_fonts = [DIGEST_FONT_PATH] + bot.BOLD_CANDIDATES

    f_date = bot.load_font(bot.BOLD_CANDIDATES, 21)
    f_title = bot.load_font(digest_fonts, 56)
    f_sub = bot.load_font(digest_fonts, 27)
    f_num = bot.load_font(bot.BOLD_CANDIDATES, 28)
    f_item = bot.load_font(digest_fonts, 27)
    f_foot = bot.load_font(digest_fonts, 22)

    ac = theme["accent"]

    # درج تاریخ دقیق در کنار لوگوی بالای تصویر
    d.text((255, 132), f"{now_ir.strftime('%Y/%m/%d')}  •", font=f_date, fill=(215, 222, 235), anchor="lm")

    # تیتر اصلی و زیرتیتر
    d.text((W // 2, 245), theme["hook"], font=f_title, fill=theme["title"], anchor="mm", direction="rtl", language="fa", stroke_width=2, stroke_fill=(0, 0, 0, 210))
    d.text((W // 2, 312), theme["sub"], font=f_sub, fill=(240, 244, 250), anchor="mm", direction="rtl", language="fa")

    # کادرهای ۵ خبر مهم
    cur_y = 372
    bottom_limit = 1195
    max_w = W - 2 * pad - 115
    lh = 44

    for idx, hl in enumerate(headlines, start=1):
        wrapped = wrap_fa(d, hl, f_item, max_w)[:2]
        ch = 38 + len(wrapped) * lh
        if cur_y + ch > bottom_limit:
            break

        cl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(cl).rounded_rectangle((pad, cur_y, W - pad, cur_y + ch), radius=20, fill=theme["card"], outline=theme["border"], width=2)
        base = Image.alpha_composite(base, cl)
        d = ImageDraw.Draw(base)

        # دایره شماره طلایی سمت راست کادر
        bx, by = W - pad - 44, cur_y + ch // 2
        d.ellipse((bx - 24, by - 24, bx + 24, by + 24), fill=(24, 28, 36, 255), outline=(*ac, 255), width=2)
        d.text((bx, by), f"0{idx}", font=f_num, fill=ac, anchor="mm")

        # متن خبر داخل کادر
        total_txt_h = len(wrapped) * lh
        ty = cur_y + (ch - total_txt_h) // 2 + 4
        for line in wrapped:
            d.text((bx - 42, ty), line, font=f_item, fill=theme["text"], anchor="ra", direction="rtl", language="fa")
            ty += lh

        cur_y += ch + 16

    # فوتر پایین
    fl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(fl).rounded_rectangle((pad, H - 108, W - pad, H - 44), radius=18, fill=(20, 24, 32, 240), outline=(*ac, 180), width=1)
    base = Image.alpha_composite(base, fl)
    d = ImageDraw.Draw(base)

    cy_f = H - 76
    d.text((W - pad - 26, cy_f), "تحلیل لحظه‌ای و سیگنال رایگان در تلگرام:", font=f_foot, fill=(235, 242, 252, 255), anchor="rm", direction="rtl", language="fa")
    d.text((pad + 26, cy_f), "@Hossein_sfx2  |  @Signal_sfx", font=f_foot, fill=ac, anchor="lm")

    out = io.BytesIO()
    base.convert("RGB").save(out, "PNG", optimize=True)
    return out.getvalue()


def send_daily_digest():
    headlines = fetch_top_headlines(SOURCE_CHANNEL, limit=5)
    if not headlines:
        print("[daily_digest] تیتر کافی یافت نشد.")
        return

    now_ir = datetime.now(ZoneInfo(bot.TZ_NAME))
    card_png = render_card(headlines, now_ir)
    bullets = "\n".join(f"🔸 {h}" for h in headlines)
    caption = (
        f"📊 <b>{FIXED_THEME['hook']} | SFX</b>\n\n"
        f"{bullets}\n\n"
        f"📤 <i>این خلاصه را برای دوستان تریدرت بفرست تا از نوسانات فردا جا نمانند!</i>\n\n"
        f"🆔 @Signal_sfx\n"
        f"🆔 @Hossein_sfx2"
    )

    api_base = "https://api." + "telegram.org/bot"
    r = requests.post(
        f"{api_base}{bot.BOT_TOKEN}/sendPhoto",
        data={"chat_id": TARGET_CHAT_ID, "caption": caption[:1024], "parse_mode": "HTML", "reply_markup": DIGEST_MARKUP},
        files={"photo": ("daily_wrap.png", card_png, "image/png")},
        timeout=60,
    )
    r.raise_for_status()
    print("[daily_digest] با قالب ثابت و فونت وزیرمتن منتشر شد.")


if __name__ == "__main__":
    send_daily_digest()
