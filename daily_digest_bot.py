#!/usr/bin/env python3
import io
import json
import math
import os
import random
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageDraw, ImageFilter

import bot

HERE = bot.HERE
CUSTOM_BG_PATH = os.path.join(HERE, "bg_digest.png")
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

THEMES = [
    {"id": 0, "name": "Custom Wall Street SFX", "hook": "۵ شوک بزرگ امروز بازار", "sub": "نبض طلا، فارکس و کریپتو در یک نگاه", "tag": "24H MARKET RADAR", "bg": (12, 16, 24), "glow1": (245, 185, 65, 55), "glow2": (40, 140, 220, 35), "accent": (245, 185, 65), "accent2": (56, 189, 248), "card_fill": (18, 24, 36, 200), "card_border": (245, 185, 65, 165), "title_color": (255, 222, 110), "text_color": (248, 250, 252), "sub_color": (215, 224, 240), "is_light": False, "deco": "custom"},
    {"id": 1, "name": "Wall Street Editorial", "hook": "پشت پرده ۵ خبر مهم امروز", "sub": "تحلیل جریانات اصلی وال‌استریت و بازار جهانی", "tag": "WALL STREET BRIEF", "bg": (15, 13, 11), "glow1": (218, 165, 32, 65), "glow2": (139, 90, 43, 45), "accent": (235, 185, 70), "accent2": (205, 133, 63), "card_fill": (28, 24, 20, 220), "card_border": (235, 185, 70, 140), "title_color": (250, 215, 115), "text_color": (250, 248, 245), "sub_color": (210, 198, 180), "is_light": False, "deco": "candles"},
    {"id": 2, "name": "Breaking Red Alert", "hook": "۵ زلزله خبری امروز بازارها", "sub": "مهم‌ترین هشدارهای فوری، ژئوپلیتیک و نوسانات", "tag": "BREAKING RED ALERT", "bg": (18, 8, 12), "glow1": (239, 68, 68, 70), "glow2": (249, 115, 22, 40), "accent": (248, 80, 80), "accent2": (251, 146, 60), "card_fill": (32, 14, 18, 222), "card_border": (248, 80, 80, 160), "title_color": (255, 110, 110), "text_color": (255, 250, 250), "sub_color": (235, 195, 195), "is_light": False, "deco": "radar"},
    {"id": 3, "name": "Luxury Gold Vault", "hook": "۵ تیتر طلایی امروز بازار", "sub": "آنچه معامله‌گران انس جهانی طلا و دلار باید بدانند", "tag": "GOLD & LIQUIDITY VAULT", "bg": (14, 12, 8), "glow1": (255, 200, 55, 75), "glow2": (180, 130, 20, 45), "accent": (255, 205, 65), "accent2": (253, 230, 138), "card_fill": (26, 22, 14, 224), "card_border": (255, 205, 65, 175), "title_color": (255, 215, 80), "text_color": (255, 253, 245), "sub_color": (225, 212, 175), "is_light": False, "deco": "waves"},
    {"id": 4, "name": "TradingView Pro HUD", "hook": "۵ سیگنال خبری مهم امروز", "sub": "رصد لحظه‌ای چارت‌ها، شاخص‌ها و مومنتوم بازار", "tag": "TRADING TERMINAL HUD", "bg": (10, 15, 26), "glow1": (16, 185, 129, 55), "glow2": (239, 68, 68, 45), "accent": (52, 211, 153), "accent2": (248, 113, 113), "card_fill": (17, 25, 40, 222), "card_border": (52, 211, 153, 145), "title_color": (255, 255, 255), "text_color": (241, 245, 249), "sub_color": (148, 163, 184), "is_light": False, "deco": "candles"},
    {"id": 5, "name": "Modern Fintech Newspaper", "hook": "۵ تیتر اول اقتصاد و بازار", "sub": "مرور خلاصه مهم‌ترین رویدادهای مالی ۲۴ ساعت گذشته", "tag": "THE DAILY FINTECH LEDGER", "bg": (245, 241, 232), "glow1": (217, 175, 110, 40), "glow2": (185, 28, 28, 25), "accent": (185, 28, 28), "accent2": (30, 41, 59), "card_fill": (255, 253, 248, 240), "card_border": (185, 28, 28, 130), "title_color": (17, 24, 39), "text_color": (30, 41, 59), "sub_color": (100, 116, 139), "is_light": True, "deco": "grid"},
    {"id": 6, "name": "Cyberpunk Crypto Pulse", "hook": "۵ موج بزرگ کریپتو و بازار", "sub": "نبض بیت‌کوین، آلت‌کوین‌ها و نقدینگی دیجیتال", "tag": "CYBER CRYPTO PULSE", "bg": (14, 10, 28), "glow1": (168, 85, 247, 75), "glow2": (6, 182, 212, 65), "accent": (192, 132, 252), "accent2": (34, 211, 238), "card_fill": (24, 18, 46, 220), "card_border": (192, 132, 252, 165), "title_color": (232, 121, 249), "text_color": (248, 250, 252), "sub_color": (196, 181, 253), "is_light": False, "deco": "waves"},
    {"id": 7, "name": "Geopolitical Crisis Map", "hook": "۵ نقطه داغ امروز جهان", "sub": "تحولات سیاسی، انرژی و اثر مستقیم بر بازارها", "tag": "GLOBAL GEOPOLITICS", "bg": (9, 16, 28), "glow1": (249, 115, 22, 65), "glow2": (59, 130, 246, 50), "accent": (251, 146, 60), "accent2": (96, 165, 250), "card_fill": (15, 26, 44, 222), "card_border": (251, 146, 60, 155), "title_color": (253, 186, 116), "text_color": (248, 250, 252), "sub_color": (186, 205, 230), "is_light": False, "deco": "radar"},
    {"id": 8, "name": "Dark Glass Minimalist", "hook": "۵ خبر برگزیده امروز بازار", "sub": "خلاصه سریع، دقیق و بدون حاشیه برای معامله‌گران", "tag": "SFX EXECUTIVE SUMMARY", "bg": (14, 15, 18), "glow1": (255, 255, 255, 32), "glow2": (148, 163, 184, 25), "accent": (226, 232, 240), "accent2": (245, 185, 65), "card_fill": (26, 28, 34, 225), "card_border": (255, 255, 255, 55), "title_color": (255, 255, 255), "text_color": (241, 245, 249), "sub_color": (161, 161, 170), "is_light": False, "deco": "grid"},
    {"id": 9, "name": "Smart Money Sonar Radar", "hook": "ردپای پول هوشمند در ۵ خبر", "sub": "آنچه نهنگ‌ها دیدند و معامله‌گران خرد جا ماندند", "tag": "SMART MONEY RADAR", "bg": (6, 18, 16), "glow1": (16, 185, 129, 70), "glow2": (20, 184, 166, 50), "accent": (52, 211, 153), "accent2": (45, 212, 191), "card_fill": (12, 30, 27, 222), "card_border": (52, 211, 153, 165), "title_color": (110, 231, 183), "text_color": (240, 253, 250), "sub_color": (153, 246, 228), "is_light": False, "deco": "radar"},
    {"id": 10, "name": "Bulls vs Bears Clash", "hook": "نبرد گاوها و خرس‌ها در ۵ خبر", "sub": "مهم‌ترین محرک‌های صعودی و نزولی امروز بازار", "tag": "BULLS VS BEARS SENTIMENT", "bg": (12, 14, 20), "glow1": (34, 197, 94, 65), "glow2": (239, 68, 68, 65), "accent": (74, 222, 128), "accent2": (248, 113, 113), "card_fill": (20, 24, 34, 222), "card_border": (74, 222, 128, 150), "title_color": (255, 255, 255), "text_color": (248, 250, 252), "sub_color": (203, 213, 225), "is_light": False, "deco": "candles"},
]
def strip_emojis(text: str) -> str:
    cleaned = re.sub(r"[^\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFFa-zA-Z0-9\s\.\،\:\؛\؟\!\-\(\)\/\%\«\»\+\=\&\@]", "", text)
    return re.sub(r"\s+", " ", cleaned).strip()

def clean_headline(raw_text: str) -> str:
    text = raw_text.replace("یوتوکست", "اس اف ایکس").replace("یوتوفارکس", "اس اف ایکس")
    text = re.sub(r"\bUtoFx\b", "اس اف ایکس", text, flags=re.IGNORECASE)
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
            br.replace_with(chr(10))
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

def draw_decorations(img: Image.Image, theme: dict) -> Image.Image:
    W, H = img.size
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dd = ImageDraw.Draw(layer)
    deco, ac1, ac2 = theme["deco"], theme["accent"], theme["accent2"]
    if deco == "candles":
        rng = random.Random(theme["id"] * 99)
        y_mid = int(H * 0.56)
        for i in range(28):
            cx = 30 + i * 38
            col = (*ac1, 45) if rng.random() > 0.45 else (*ac2, 42)
            bh = rng.randint(35, 140)
            y_mid = max(int(H * 0.30), min(int(H * 0.82), y_mid + rng.randint(-28, 28)))
            dd.line((cx, y_mid - bh // 2 - 30, cx, y_mid + bh // 2 + 30), fill=col, width=2)
            dd.rounded_rectangle((cx - 8, y_mid - bh // 2, cx + 8, y_mid + bh // 2), radius=3, fill=col)
    elif deco == "radar":
        cx, cy = W // 2, int(H * 0.48)
        for r in range(140, 760, 130):
            dd.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(*ac1, 34), width=2)
    elif deco == "waves":
        for wi in range(4):
            pts = [(x, int(H * (0.35 + wi * 0.14) + math.sin(x * 0.008 + wi) * (55 + wi * 18))) for x in range(0, W + 20, 20)]
            dd.line(pts, fill=(*(ac1 if wi % 2 == 0 else ac2), 45), width=3)
    elif deco == "grid":
        lc = (0, 0, 0, 14) if theme["is_light"] else (255, 255, 255, 14)
        for x in range(0, W, 60):
            dd.line((x, 0, x, H), fill=lc, width=1)
        for y in range(0, H, 60):
            dd.line((0, y, W, y), fill=lc, width=1)
    return Image.alpha_composite(img, layer)
def select_theme(now_ir: datetime) -> dict:
    ov = os.getenv("DIGEST_THEME_ID", "").strip()
    if ov.isdigit():
        return THEMES[int(ov) % len(THEMES)]
    return THEMES[now_ir.timetuple().tm_yday % len(THEMES)]

def render_card(headlines: list[str], now_ir: datetime) -> tuple[bytes, dict]:
    W, H, pad = 1080, 1350, 58
    theme = select_theme(now_ir)
    is_custom = (theme["id"] == 0 and os.path.exists(CUSTOM_BG_PATH))
    base = Image.new("RGBA", (W, H), (*theme["bg"], 255))

    if is_custom:
        bg = Image.open(CUSTOM_BG_PATH).convert("RGB")
        s = max(W / bg.width, H / bg.height)
        bg = bg.resize((int(bg.width * s) + 1, int(bg.height * s) + 1), Image.LANCZOS)
        base = bg.crop(((bg.width - W) // 2, (bg.height - H) // 2, (bg.width - W) // 2 + W, (bg.height - H) // 2 + H)).convert("RGBA")
        shade = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        sd = ImageDraw.Draw(shade)
        for y in range(int(H * 0.42)):
            sd.line((0, y, W, y), fill=(8, 12, 20, int(175 * (1 - y / (H * 0.42)) ** 1.1)))
        base = Image.alpha_composite(base, shade)
    elif os.path.exists(bot.BG_PATH) and not theme["is_light"]:
        try:
            bg = Image.open(bot.BG_PATH).convert("RGB")
            s = max(W / bg.width, H / bg.height)
            bg = bg.resize((int(bg.width * s) + 1, int(bg.height * s) + 1), Image.LANCZOS)
            bg = bg.crop(((bg.width - W) // 2, (bg.height - H) // 2, (bg.width - W) // 2 + W, (bg.height - H) // 2 + H)).convert("RGBA")
            bg.putalpha(34)
            base = Image.alpha_composite(base, bg)
        except Exception:
            pass

    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((W - 540, -240, W + 260, 480), fill=theme["glow1"])
    gd.ellipse((-260, H - 540, 460, H + 240), fill=theme["glow2"])
    img = Image.alpha_composite(base, glow.filter(ImageFilter.GaussianBlur(radius=95)))
    if not is_custom:
        img = draw_decorations(img, theme)

    d = ImageDraw.Draw(img)
    d.rounded_rectangle((24, 24, W - 24, H - 24), radius=26, outline=(0, 0, 0, 28) if theme["is_light"] else (255, 255, 255, 28), width=1)

    f_logo = bot.load_font(bot.BOLD_CANDIDATES, 28)
    f_tag = bot.load_font(bot.BOLD_CANDIDATES, 20)
    f_title = bot.load_font(bot.BOLD_CANDIDATES, 48)
    f_sub = bot.load_font(bot.FONT_CANDIDATES, 24)
    f_num = bot.load_font(bot.BOLD_CANDIDATES, 24)
    f_item = bot.load_font(bot.BOLD_CANDIDATES, 26)
    f_foot = bot.load_font(bot.BOLD_CANDIDATES, 22)

    ac = theme["accent"]
    px1 = (W - 540) // 2
    d.rounded_rectangle((px1, 46, px1 + 540, 90), radius=22, fill=(20, 24, 34, 220) if not theme["is_light"] else (255, 255, 255, 240), outline=(*ac, 200), width=1)
    d.text((W // 2, 68), f"{now_ir.strftime('%Y/%m/%d')}  •  {theme['tag']}", font=f_tag, fill=ac, anchor="mm")
    d.text((W // 2, 146), theme["hook"], font=f_title, fill=theme["title_color"], anchor="mm", direction="rtl", language="fa", stroke_width=2 if not theme["is_light"] else 0, stroke_fill=(0, 0, 0, 180))
    d.text((W // 2, 206), theme["sub"], font=f_sub, fill=theme["sub_color"], anchor="mm", direction="rtl", language="fa")

    cur_y = 252 if is_custom else 264
    bottom_limit = 965 if is_custom else (H - 135)
    max_w = W - 2 * pad - 96
    lh = 36 if is_custom else 40

    for idx, hl in enumerate(headlines, start=1):
        wrapped = wrap_fa(d, hl, f_item, max_w)[: (2 if is_custom else 3)]
        ch = (28 if is_custom else 36) + len(wrapped) * lh
        if cur_y + ch > bottom_limit:
            break
        cl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(cl).rounded_rectangle((pad, cur_y, W - pad, cur_y + ch), radius=16, fill=theme["card_fill"], outline=theme["card_border"], width=1)
        img = Image.alpha_composite(img, cl)
        d = ImageDraw.Draw(img)

        bx, by = W - pad - 34, cur_y + ch // 2
        d.ellipse((bx - 19, by - 19, bx + 19, by + 19), fill=(*ac, 255))
        d.text((bx, by), f"0{idx}", font=f_num, fill=(255, 255, 255) if theme["is_light"] else (12, 16, 24), anchor="mm")

        ty = cur_y + (13 if is_custom else 17)
        for line in wrapped:
            d.text((bx - 30, ty), line, font=f_item, fill=theme["text_color"], anchor="ra", direction="rtl", language="fa")
            ty += lh
        cur_y += ch + (11 if is_custom else 16)

    if not is_custom:
        ly = H - 156
        d.rounded_rectangle((W // 2 - 64, ly - 22, W // 2 + 64, ly + 22), radius=12, fill=(*ac, 255))
        d.text((W // 2, ly), "SFX", font=f_logo, fill=(255, 255, 255) if theme["is_light"] else (12, 16, 24), anchor="mm")

    fl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(fl).rounded_rectangle((pad, H - 106, W - pad, H - 44), radius=16, fill=(18, 24, 36, 235) if not theme["is_light"] else (30, 41, 59, 245), outline=(*ac, 190), width=1)
    img = Image.alpha_composite(img, fl)
    d = ImageDraw.Draw(img)

    cy_f = H - 75
    d.text((W - pad - 24, cy_f), "تحلیل لحظه‌ای و سیگنال رایگان در تلگرام:", font=f_foot, fill=(235, 242, 252, 255), anchor="rm", direction="rtl", language="fa")
    d.text((pad + 24, cy_f), "@Hossein_sfx2  |  @Signal_sfx", font=f_foot, fill=ac if not theme["is_light"] else (250, 204, 21), anchor="lm")

    out = io.BytesIO()
    img.convert("RGB").save(out, "PNG", optimize=True)
    return out.getvalue(), theme

def send_daily_digest():
    headlines = fetch_top_headlines(SOURCE_CHANNEL, limit=5)
    if not headlines:
        print("[daily_digest] تیتر کافی یافت نشد.")
        return
    now_ir = datetime.now(ZoneInfo(bot.TZ_NAME))
    card_png, used = render_card(headlines, now_ir)
    nl = chr(10)
    bullets = nl.join(f"🔸 {h}" for h in headlines)
    caption = f"📊 <b>{used['hook']} | SFX</b>{nl}{nl}{bullets}{nl}{nl}📤 <i>این خلاصه را برای دوستان تریدرت بفرست تا از نوسانات فردا جا نمانند!</i>{nl}{nl}🆔 @Signal_sfx{nl}🆔 @Hossein_sfx2"

    api_base = "https://api." + "telegram.org/bot"
    r = requests.post(
        f"{api_base}{bot.BOT_TOKEN}/sendPhoto",
        data={"chat_id": TARGET_CHAT_ID, "caption": caption[:1024], "parse_mode": "HTML", "reply_markup": DIGEST_MARKUP},
        files={"photo": ("daily_wrap.png", card_png, "image/png")},
        timeout=60,
    )
    r.raise_for_status()
    print(f"[daily_digest] منتشر شد: قالب #{used['id']} ({used['name']})")

if __name__ == "__main__":
    send_daily_digest()
