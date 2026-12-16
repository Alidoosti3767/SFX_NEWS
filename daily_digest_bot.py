#!/usr/bin/env python3
import io
import json
import os
import re
import urllib.parse
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageDraw

import bot

HERE = bot.HERE
CUSTOM_BG_PATH = os.path.join(HERE, "bg_digest.png")
STATE_PATH = os.path.join(HERE, "digest_state.json")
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
    {"id": 0, "name": "Custom Wall Street SFX", "hook": "۵ شوک بزرگ امروز بازار", "sub": "نبض طلا، فارکس و کریپتو در یک نگاه", "accent": (245, 185, 65), "card": (16, 22, 34, 205), "border": (245, 185, 65, 180), "title": (255, 222, 110), "text": (250, 252, 255), "light": False, "prompt": ""},
    {"id": 1, "name": "Wall Street Editorial", "hook": "پشت پرده ۵ خبر مهم امروز", "sub": "تحلیل جریانات اصلی وال‌استریت و بازار جهانی", "accent": (235, 185, 70), "card": (22, 18, 15, 205), "border": (235, 185, 70, 170), "title": (255, 218, 115), "text": (255, 252, 245), "light": False, "prompt": "3D bronze bull and bear statues facing each other, dramatic warm golden rim lighting, dark luxury obsidian background, no text, no letters, vertical wallpaper"},
    {"id": 2, "name": "Breaking Red Alert", "hook": "۵ زلزله خبری امروز بازارها", "sub": "مهم‌ترین هشدارهای فوری، ژئوپلیتیک و نوسانات", "accent": (248, 80, 80), "card": (28, 12, 16, 208), "border": (248, 80, 80, 180), "title": (255, 115, 115), "text": (255, 250, 250), "light": False, "prompt": "dark emergency financial news studio background, glowing crimson red neon alert light beams and radar waves, cinematic dark atmosphere, no text, no letters"},
    {"id": 3, "name": "Luxury Gold Vault", "hook": "۵ تیتر طلایی امروز بازار", "sub": "آنچه معامله‌گران انس جهانی طلا و دلار باید بدانند", "accent": (255, 205, 65), "card": (22, 18, 12, 208), "border": (255, 205, 65, 185), "title": (255, 218, 85), "text": (255, 253, 245), "light": False, "prompt": "stack of shiny 24k gold bullion bars in a dark luxury vault with glowing golden liquidity light waves, cinematic 3D render, no text, no letters"},
    {"id": 4, "name": "TradingView Pro HUD", "hook": "۵ سیگنال خبری مهم امروز", "sub": "رصد لحظه‌ای چارت‌ها، شاخص‌ها و مومنتوم بازار", "accent": (52, 211, 153), "card": (14, 22, 36, 210), "border": (52, 211, 153, 170), "title": (255, 255, 255), "text": (241, 245, 249), "light": False, "prompt": "futuristic dark financial trading terminal screen background with glowing emerald green and neon red candlestick charts, depth of field, no text, no numbers"},
    {"id": 5, "name": "Modern Fintech Newspaper", "hook": "۵ تیتر اول اقتصاد و بازار", "sub": "مرور خلاصه مهم‌ترین رویدادهای مالی ۲۴ ساعت گذشته", "accent": (185, 28, 28), "card": (255, 253, 248, 238), "border": (185, 28, 28, 150), "title": (17, 24, 39), "text": (30, 41, 59), "light": True, "prompt": ""},
    {"id": 6, "name": "Cyberpunk Crypto Pulse", "hook": "۵ موج بزرگ کریپتو و بازار", "sub": "نبض بیت‌کوین، آلت‌کوین‌ها و نقدینگی دیجیتال", "accent": (192, 132, 252), "card": (20, 15, 40, 208), "border": (192, 132, 252, 180), "title": (232, 121, 249), "text": (248, 250, 252), "light": False, "prompt": "3D glowing neon purple and electric cyan bitcoin coin floating above digital blockchain waves, dark cyberpunk studio lighting, no text, no letters"},
    {"id": 7, "name": "Geopolitical Crisis Map", "hook": "۵ نقطه داغ امروز جهان", "sub": "تحولات سیاسی، انرژی و اثر مستقیم بر بازارها", "accent": (251, 146, 60), "card": (12, 22, 38, 210), "border": (251, 146, 60, 175), "title": (253, 186, 116), "text": (248, 250, 252), "light": False, "prompt": "dark navy futuristic 3D world map background with glowing orange and blue radar hotspot rings over Middle East and America, no text, no labels"},
    {"id": 8, "name": "Dark Glass Minimalist", "hook": "۵ خبر برگزیده امروز بازار", "sub": "خلاصه سریع، دقیق و بدون حاشیه برای معامله‌گران", "accent": (226, 232, 240), "card": (24, 26, 32, 215), "border": (255, 255, 255, 85), "title": (255, 255, 255), "text": (245, 247, 250), "light": False, "prompt": "sleek minimal dark obsidian 3D frosted glass waves with subtle silver and warm gold rim reflections, Apple keynote aesthetic, no text"},
    {"id": 9, "name": "Smart Money Sonar Radar", "hook": "ردپای پول هوشمند در ۵ خبر", "sub": "آنچه نهنگ‌ها دیدند و معامله‌گران خرد جا ماندند", "accent": (52, 211, 153), "card": (10, 26, 24, 210), "border": (52, 211, 153, 180), "title": (110, 231, 183), "text": (240, 253, 250), "light": False, "prompt": "glowing emerald green submarine sonar radar screen in dark room with concentric glowing rings and liquidity target blips, 3D render, no text"},
    {"id": 10, "name": "Bulls vs Bears Clash", "hook": "نبرد گاوها و خرس‌ها در ۵ خبر", "sub": "مهم‌ترین محرک‌های صعودی و نزولی امروز بازار", "accent": (74, 222, 128), "card": (18, 22, 32, 210), "border": (74, 222, 128, 175), "title": (255, 255, 255), "text": (248, 250, 252), "light": False, "prompt": "dramatic 3D clash between a glowing emerald green bull on the right and a fiery neon red bear on the left, dark arena smoke, no text, no letters"},
]
def get_and_advance_theme() -> dict:
    ov = os.getenv("DIGEST_THEME_ID", "").strip()
    if ov.isdigit():
        return THEMES[int(ov) % len(THEMES)]
    idx = 0
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            idx = int(json.load(f).get("next_idx", 0)) % len(THEMES)
    except Exception:
        idx = 0
    try:
        with open(STATE_PATH, "w", encoding="utf-8") as f:
            json.dump({"next_idx": (idx + 1) % len(THEMES)}, f)
    except Exception as e:
        print(f"[daily_digest] state save warning: {e}")
    return THEMES[idx]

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

def fetch_ai_background(theme: dict, seed: int):
    if not theme["prompt"]:
        return None
    enc = urllib.parse.quote(theme["prompt"])
    url = "https://image.pollinations." + f"ai/prompt/{enc}?width=1080&height=1350&nologo=true&seed={seed}"
    try:
        r = requests.get(url, headers=HEADERS, timeout=50)
        if r.status_code == 200 and len(r.content) > 15000:
            return Image.open(io.BytesIO(r.content)).convert("RGBA")
    except Exception as e:
        print(f"[daily_digest] AI bg fallback: {e}")
    return None
def render_card(headlines: list[str], now_ir: datetime) -> tuple[bytes, dict]:
    W, H, pad = 1080, 1350, 56
    theme = get_and_advance_theme()
    is_custom = (theme["id"] == 0 and os.path.exists(CUSTOM_BG_PATH))

    if is_custom:
        bg = Image.open(CUSTOM_BG_PATH).convert("RGB")
        s = max(W / bg.width, H / bg.height)
        bg = bg.resize((int(bg.width * s) + 1, int(bg.height * s) + 1), Image.LANCZOS)
        base = bg.crop(((bg.width - W) // 2, (bg.height - H) // 2, (bg.width - W) // 2 + W, (bg.height - H) // 2 + H)).convert("RGBA")
    elif theme["light"]:
        base = Image.new("RGBA", (W, H), (245, 241, 232, 255))
    else:
        ai_bg = fetch_ai_background(theme, now_ir.timetuple().tm_yday + theme["id"])
        if ai_bg is not None:
            base = ai_bg.resize((W, H), Image.LANCZOS)
        else:
            base = Image.new("RGBA", (W, H), (14, 18, 28, 255))

    # سایه ملایم فقط در بالا برای خوانایی تیتر (تا تصویر سه‌بعدی وسط و پایین کاملاً دیده شود)
    if not theme["light"]:
        shade = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        sd = ImageDraw.Draw(shade)
        for y in range(int(H * 0.34)):
            sd.line((0, y, W, y), fill=(8, 12, 20, int(185 * (1 - y / (H * 0.34)) ** 1.1)))
        base = Image.alpha_composite(base, shade)

    d = ImageDraw.Draw(base)
    f_sfx = bot.load_font(bot.BOLD_CANDIDATES, 26)
    f_title = bot.load_font(bot.BOLD_CANDIDATES, 48)
    f_sub = bot.load_font(bot.FONT_CANDIDATES, 23)
    f_num = bot.load_font(bot.BOLD_CANDIDATES, 24)
    f_item = bot.load_font(bot.BOLD_CANDIDATES, 26)
    f_foot = bot.load_font(bot.BOLD_CANDIDATES, 22)

    ac = theme["accent"]
    # نشان SFX در مرکز بالا (دقیقاً مشابه ۱۰ مدل)
    d.rounded_rectangle((W // 2 - 68, 38, W // 2 + 68, 82), radius=21, fill=(16, 20, 30, 230) if not theme["light"] else (255, 255, 255, 245), outline=(*ac, 220), width=2)
    d.text((W // 2, 60), "SFX", font=f_sfx, fill=ac, anchor="mm")

    d.text((W // 2, 132), theme["hook"], font=f_title, fill=theme["title"], anchor="mm", direction="rtl", language="fa", stroke_width=2 if not theme["light"] else 0, stroke_fill=(0, 0, 0, 200))
    d.text((W // 2, 190), f"{theme['sub']}  •  {now_ir.strftime('%Y/%m/%d')}", font=f_sub, fill=(235, 240, 248) if not theme["light"] else (90, 100, 115), anchor="mm", direction="rtl", language="fa")

    cur_y = 330 if not is_custom else 245
    bottom_limit = 965 if is_custom else (H - 125)
    max_w = W - 2 * pad - 96
    lh = 36 if is_custom else 40

    for idx, hl in enumerate(headlines, start=1):
        wrapped = wrap_fa(d, hl, f_item, max_w)[: (2 if is_custom else 3)]
        ch = (28 if is_custom else 34) + len(wrapped) * lh
        if cur_y + ch > bottom_limit:
            break
        cl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(cl).rounded_rectangle((pad, cur_y, W - pad, cur_y + ch), radius=16, fill=theme["card"], outline=theme["border"], width=1)
        base = Image.alpha_composite(base, cl)
        d = ImageDraw.Draw(base)

        bx, by = W - pad - 34, cur_y + ch // 2
        d.ellipse((bx - 19, by - 19, bx + 19, by + 19), fill=(*ac, 255))
        d.text((bx, by), f"0{idx}", font=f_num, fill=(255, 255, 255) if theme["light"] else (12, 16, 24), anchor="mm")

        ty = cur_y + (13 if is_custom else 16)
        for line in wrapped:
            d.text((bx - 30, ty), line, font=f_item, fill=theme["text"], anchor="ra", direction="rtl", language="fa")
            ty += lh
        cur_y += ch + (11 if is_custom else 15)

    fl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(fl).rounded_rectangle((pad, H - 102, W - pad, H - 42), radius=16, fill=(14, 18, 28, 235) if not theme["light"] else (30, 41, 59, 245), outline=(*ac, 200), width=1)
    base = Image.alpha_composite(base, fl)
    d = ImageDraw.Draw(base)

    cy_f = H - 72
    d.text((W - pad - 24, cy_f), "تحلیل لحظه‌ای و سیگنال رایگان در تلگرام:", font=f_foot, fill=(235, 242, 252, 255), anchor="rm", direction="rtl", language="fa")
    d.text((pad + 24, cy_f), "@Hossein_sfx2  |  @Signal_sfx", font=f_foot, fill=ac if not theme["light"] else (250, 204, 21), anchor="lm")

    out = io.BytesIO()
    base.convert("RGB").save(out, "PNG", optimize=True)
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
name: Daily Market Wrap Card (SFX Promo)

on:
  workflow_dispatch:

permissions:
  contents: write

jobs:
  daily-wrap:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout repo
        uses: actions/checkout@v4

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.11'

      - name: Install dependencies
        run: pip install requests beautifulsoup4 Pillow

      - name: Generate and post Daily Wrap card
        env:
          BOT_TOKEN: ${{ secrets.BOT_TOKEN }}
        run: python daily_digest_bot.py

      - name: Save rotation state
        run: |
          git config user.name "github-actions[bot]"
          git config user.email "41898282+github-actions[bot]@https://github.com"
          git add digest_state.json
          git diff --staged --quiet || git commit -m "chore: advance daily digest theme"
          git push
