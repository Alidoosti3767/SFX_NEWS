#!/usr/bin/env python3
"""
Generates a high-converting Daily Market Wrap graphic card (1080x1350 Instagram Story / Telegram Promo size)
using the latest top headlines from @UtoFx, renders it on bg.png with SFX branding,
and posts it to @Hossein_sfx2 with call-to-action inline buttons.
"""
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
SOURCE_CHANNEL = os.getenv("SOURCE_TG_CHANNEL", "UtoFx").strip().lstrip("@")
TARGET_CHAT_ID = "@Hossein_sfx2"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept-Language": "fa-IR,fa;q=0.9,en-US;q=0.8,en;q=0.7",
}

DIGEST_MARKUP = json.dumps({
    "inline_keyboard": [
        [
            {"text": "🚀سیگنال رایگان | ترید فارکس🚀", "url": "https://t.me/Signal_sfx"},
        ],
        [
            {"text": "📤 اشتراک‌گذاری کانال با دوستان تریدر", "url": "https://t.me/share/url?url=https://t.me/Hossein_sfx2&text=%D8%A7%D8%AE%D8%A8%D8%A7%D8%B1%20%D9%81%D9%88%D8%B1%DB%8C%20%D9%81%D8%A7%D8%B1%DA%A9%D8%B3%20%D9%88%20%DA%A9%D8%B1%DB%8C%D9%BE%D8%AA%D9%88%20SFX"},
        ],
    ]
}, ensure_ascii=False)

def clean_headline(raw_text: str) -> str:
    text = raw_text.replace("یوتوکست", "اس اف ایکس").replace("یوتوفارکس", "اس اف ایکس")
    text = re.sub(r"\bUtoFx\b", "اس اف ایکس", text, flags=re.IGNORECASE)
    text = re.sub(r"@[A-Za-z0-9_]{3,}", "", text)
    text = re.sub(r"https?://(?:t\.me|telegram\.me)/\S+", "", text)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return ""
    first = lines[0]
    first = re.sub(r"^[🚨🔴🟡🟢⚡📊📌🔹🔸]+\s*", "", first).strip()
    return first

def fetch_top_headlines(channel: str, limit: int = 5) -> list[str]:
    url = "https://t." + f"me/s/{channel}"
    r = requests.get(url, headers=HEADERS, timeout=30)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")

    headlines = []
    seen_titles = set()
    for msg_div in reversed(soup.select(".tgme_widget_message[data-post]")):
        for reply_block in msg_div.select(".tgme_widget_message_reply"):
            reply_block.decompose()
        text_el = msg_div.select_one(".tgme_widget_message_text")
        if not text_el:
            continue
        for br in text_el.find_all("br"):
            br.replace_with("\n")
        title = clean_headline(text_el.get_text())
        if len(title) < 22 or title in seen_titles:
            continue
        seen_titles.add(title)
        headlines.append(title)
        if len(headlines) >= limit:
            break
    return headlines

def wrap_fa(draw: ImageDraw.ImageDraw, text: str, font, max_w: int) -> list[str]:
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

def render_daily_wrap_card(headlines: list[str]) -> bytes:
    W, H = 1080, 1350
    pad = 56
    max_text_w = W - 2 * pad - 54

    bg = Image.open(bot.BG_PATH).convert("RGB")
    s = max(W / bg.width, H / bg.height)
    bg = bg.resize((int(bg.width * s) + 1, int(bg.height * s) + 1), Image.LANCZOS)
    bg = bg.crop(((bg.width - W) // 2, (bg.height - H) // 2,
                  (bg.width - W) // 2 + W, (bg.height - H) // 2 + H))
    img = bg.convert("RGBA")

    # لایه تیره گرادیان برای خوانایی کامل در استوری اینستاگرام و تلگرام
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for y in range(H):
        ratio = y / H
        alpha = int(175 + 65 * (1 - abs(ratio - 0.45)))
        od.line((0, y, W, y), fill=(10, 14, 24, min(242, alpha)))
    img = Image.alpha_composite(img, overlay)
    d = ImageDraw.Draw(img)

    f_brand = bot.load_font(bot.BOLD_CANDIDATES, 32)
    f_title = bot.load_font(bot.BOLD_CANDIDATES, 42)
    f_sub = bot.load_font(bot.FONT_CANDIDATES, 24)
    f_item = bot.load_font(bot.BOLD_CANDIDATES, 29)
    f_footer = bot.load_font(bot.BOLD_CANDIDATES, 25)

    # هدر بالا (نشان SFX و تاریخ)
    now_ir = datetime.now(ZoneInfo(bot.TZ_NAME))
    d.rounded_rectangle((pad, 48, pad + 120, 102), radius=27, fill=(245, 185, 65, 255))
    d.text((pad + 60, 75), "SFX", font=f_brand, fill=(14, 19, 30, 255), anchor="mm")
    d.text((W - pad, 75), now_ir.strftime("%Y/%m/%d  •  DAILY WRAP"), font=f_sub, fill=(215, 224, 240, 255), anchor="rm")

    # تیتر اصلی کارت
    d.text((W - pad, 155), "خلاصه داغ‌ترین اخبار امروز بازار", font=f_title, fill=(255, 215, 95, 255), anchor="ra", direction="rtl", language="fa")
    d.text((W - pad, 218), "مهم‌ترین تیترهای فارکس، انس طلا و کریپتو در ۲۴ ساعت گذشته", font=f_sub, fill=(210, 220, 238, 245), anchor="ra", direction="rtl", language="fa")
    d.line((pad, 268, W - pad, 268), fill=(245, 185, 65, 190), width=2)

    # رندر لیست تیترها داخل کارت‌های شیشه‌ای
    cur_y = 300
    for idx, hl in enumerate(headlines, start=1):
        wrapped = wrap_fa(d, hl, f_item, max_text_w)[:2]
        card_h = 46 + len(wrapped) * 44
        if cur_y + card_h > H - 150:
            break

        card_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        cd = ImageDraw.Draw(card_layer)
        cd.rounded_rectangle(
            (pad, cur_y, W - pad, cur_y + card_h),
            radius=16,
            fill=(20, 28, 44, 215),
            outline=(245, 185, 65, 130),
            width=1,
        )
        img = Image.alpha_composite(img, card_layer)
        d = ImageDraw.Draw(img)

        # شماره طلایی سمت راست کارت
        badge_r = 20
        bx = W - pad - 34
        by = cur_y + card_h // 2
        d.ellipse((bx - badge_r, by - badge_r, bx + badge_r, by + badge_r), fill=(245, 185, 65, 255))
        d.text((bx, by), str(idx), font=f_footer, fill=(14, 19, 30, 255), anchor="mm")

        text_right = bx - 34
        ty = cur_y + 20
        for line in wrapped:
            d.text((text_right, ty), line, font=f_item, fill=(255, 255, 255, 255), anchor="ra", direction="rtl", language="fa")
            ty += 44

        cur_y += card_h + 22

    # فوتر دعوت به عضویت در پایین تصویر (مناسب استوری و فوروارد)
    d.rounded_rectangle(
        (pad, H - 115, W - pad, H - 45),
        radius=18,
        fill=(245, 185, 65, 255),
    )
    d.text(
        (W // 2, H - 80),
        "تحلیل لحظه‌ای و سیگنال رایگان در تلگرام:  @Hossein_sfx2  |  @Signal_sfx",
        font=f_footer,
        fill=(14, 19, 30, 255),
        anchor="mm",
        direction="rtl",
        language="fa",
    )

    out = io.BytesIO()
    img.convert("RGB").save(out, "PNG", optimize=True)
    return out.getvalue()

def send_daily_digest():
    headlines = fetch_top_headlines(SOURCE_CHANNEL, limit=5)
    if not headlines:
        print("[daily_digest] تیتر کافی برای ساخت خلاصه روزانه یافت نشد.")
        return

    card_png = render_daily_wrap_card(headlines)
    bullets = "\n".join(f"🔸 {h}" for h in headlines)
    caption = (
        "📊 <b>جمع‌بندی داغ‌ترین اخبار امروز بازارهای مالی (SFX)</b>\n\n"
        f"{bullets}\n\n"
        "📤 <i>این خلاصه را برای دوستان تریدرت بفرست تا از نوسانات فردا جا نمانند!</i>\n\n"
        "🆔 @Signal_sfx\n"
        "🆔 @Hossein_sfx2"
    )

    base_url = "https://api." + "telegram.org/bot"
    r = requests.post(
        f"{base_url}{bot.BOT_TOKEN}/sendPhoto",
        data={
            "chat_id": TARGET_CHAT_ID,
            "caption": caption[:1024],
            "parse_mode": "HTML",
            "reply_markup": DIGEST_MARKUP,
        },
        files={"photo": ("daily_wrap.png", card_png, "image/png")},
        timeout=60,
    )
    r.raise_for_status()
    print("[daily_digest] کارت خلاصه روزانه با موفقیت منتشر شد.")

if __name__ == "__main__":
    send_daily_digest()
