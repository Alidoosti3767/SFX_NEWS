#!/usr/bin/env python3
"""
Forex Factory Hot News / Breaking Stories -> Translate & Post to Telegram Channels.
Compatible with actuals_bot.py, pc_agent.py, news_relay.yml, and news_watch.yml.
"""
import io
import json
import os
import re
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageDraw

import bot

HERE = bot.HERE
SEEN_PATH = os.path.join(HERE, "seen_news.json")
PENDING_PATH = os.path.join(HERE, "pending_news.json")
NEWS_URL = "https://www.forexfactory.com/news"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

FOOTER_TAGS = "\n\n🆔 @Signal_sfx\n🆔 @Hossein_sfx2"


def set_output(name, value):
    gh_out = os.getenv("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a", encoding="utf-8") as f:
            f.write(f"{name}={value}\n")


def classify(raw_html: str):
    s = raw_html.lower()
    if "high" in s or "red" in s:
        return "High"
    if "medium" in s or "ora" in s or "orange" in s:
        return "Medium"
    if "low" in s or "yel" in s or "yellow" in s:
        return "Low"
    return None


def fetch_html(url: str) -> str:
    r = requests.get(url, headers=HEADERS, timeout=30)
    r.raise_for_status()
    return r.text


def load_seen():
    try:
        with open(SEEN_PATH, encoding="utf-8") as f:
            return json.load(f).get("ids", [])
    except Exception:
        return []


def save_seen(ids):
    with open(SEEN_PATH, "w", encoding="utf-8") as f:
        json.dump({"ids": list(ids)[-800:]}, f, ensure_ascii=False)


def fix_persian_terms(text: str) -> str:
    """اصلاح خودکار غلط‌های رایج مترجم ماشینی و حذف هشتگ‌های انگلیسی اضافی در کل متن"""
    replacements = {
        r"\bبسن\b": "بسنت",
        r"\bاسکات بسن\b": "اسکات بسنت",
        r"\bپاول\b": "پاول",
        r"\bلاگارد\b": "لاگارد",
        r"\bاوئدا\b": "اوئدا",
    }
    for pattern, replacement in replacements.items():
        text = re.sub(pattern, replacement, text)

    text = re.sub(r"#[A-Za-z0-9_]+", "", text)
    text = re.sub(r" {2,}", " ", text).strip()
    return text


def smart_truncate(text: str, max_chars: int = 580) -> str:
    """برش هوشمند متن تا سقف ۵۸۰ کاراکتر دقیقاً در نقطه پایان آخرین جمله کامل بدون سه نقطه"""
    text = text.strip()
    if len(text) <= max_chars:
        return text

    truncated = text[:max_chars]
    last_punct = max(
        truncated.rfind("."),
        truncated.rfind("؟"),
        truncated.rfind("!"),
        truncated.rfind("۔"),
    )
    if last_punct > 0:
        return truncated[: last_punct + 1].strip()
    return truncated.strip()


def translate(text: str) -> str:
    """ترجمه متن خبر انگلیسی به فارسی و اعمال اصلاحات اصطلاحات"""
    text = (text or "").strip()
    if not text:
        return ""
    res = ""
    try:
        from deep_translator import GoogleTranslator
        res = GoogleTranslator(source="auto", target="fa").translate(text[:4500]) or ""
    except Exception:
        res = ""

    if not res:
        try:
            r = requests.get(
                "https://api.mymemory.translated.net/get",
                params={"q": text[:450], "langpair": "en|fa"},
                timeout=15,
            ).json()
            t = r.get("responseData", {}).get("translatedText", "").strip()
            if t and "MYMEMORY WARNING" not in t.upper():
                res = t
        except Exception:
            res = ""

    return fix_persian_terms(res) if res else ""


def parse_news_page(html: str):
    soup = BeautifulSoup(html, "html.parser")
    items = []
    for row in soup.select(".flexposts__item, .news__item, tr.flexposts__row, li.flexposts__item"):
        link_el = row.select_one("a[href*='/news/']")
        if not link_el:
            continue
        href = link_el.get("href", "").strip()
        title = link_el.get_text(" ", strip=True)
        if not title:
            continue
        imp = classify(str(row))
        if imp not in ("High", "Medium"):
            continue
        full_url = href if href.startswith("http") else f"https://www.forexfactory.com{href}"
        news_id = href.split("/")[-1] or title
        items.append({
            "id": news_id,
            "title": title,
            "impact": imp,
            "url": full_url,
        })
    return items


def run_check():
    html = fetch_html(NEWS_URL)
    items = parse_news_page(html)
    seen = set(load_seen())
    pending = [it for it in items if it["id"] not in seen]
    with open(PENDING_PATH, "w", encoding="utf-8") as f:
        json.dump(pending, f, ensure_ascii=False)
    set_output("new", "true" if pending else "false")
    return pending


def _wrap_lines(draw, text, font, max_w, rtl=False):
    words = text.split()
    lines, cur = [], ""
    kw = {"direction": "rtl", "language": "fa"} if rtl else {}
    for w in words:
        cand = f"{cur} {w}".strip()
        if draw.textlength(cand, font=font, **kw) <= max_w:
            cur = cand
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def render_news(item: dict, trans_text: str = "") -> bytes:
    W = H = 1080
    pad = 50
    bg = Image.open(bot.BG_PATH).convert("RGB")
    s = max(W / bg.width, H / bg.height)
    bg = bg.resize((int(bg.width * s) + 1, int(bg.height * s) + 1), Image.LANCZOS)
    bg = bg.crop(((bg.width - W) // 2, (bg.height - H) // 2,
                  (bg.width - W) // 2 + W, (bg.height - H) // 2 + H))
    img = bg.convert("RGBA")

    scrim = Image.new("RGBA", img.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(scrim)
    fade_end = 760
    for yy in range(fade_end):
        a = int(190 * (1 - yy / fade_end) ** 1.15)
        sd.line((0, yy, W, yy), fill=(0, 0, 0, a))
    img = Image.alpha_composite(img, scrim)
    d = ImageDraw.Draw(img)

    f_head = bot.load_font(bot.BOLD_CANDIDATES, 26)
    f_en = bot.load_font(bot.BOLD_CANDIDATES, 28)
    f_fa = bot.load_font(bot.FONT_CANDIDATES, 28)

    now = datetime.now(ZoneInfo(bot.TZ_NAME))
    imp = item.get("impact", "High")
    imp_color = bot.IMPACTS.get(imp, bot.IMPACTS["High"])
    bot.rounded_icon(d, pad, 46, imp_color, size=28)
    d.text((pad + 40, 58), f"BREAKING NEWS  •  {now.strftime('%H:%M')} ({bot.TZ_NAME})",
           font=f_head, fill=(225, 232, 245), anchor="lm",
           stroke_width=2, stroke_fill=(0, 0, 0, 255))
    d.line((pad, 92, W - pad, 92), fill=(255, 255, 255, 160), width=2)

    max_w = W - 2 * pad
    en_clean = smart_truncate(item.get("title", ""), max_chars=580)
    en_lines = _wrap_lines(d, en_clean, f_en, max_w, rtl=False)[:8]

    y = 120
    for line in en_lines:
        d.text((pad, y), line, font=f_en, fill="white", anchor="lt",
               stroke_width=2, stroke_fill=(0, 0, 0, 255))
        y += 38

    if trans_text:
        y += 18
        d.line((pad, y, W - pad, y), fill=(255, 255, 255, 100), width=1)
        y += 18
        fa_clean = smart_truncate(fix_persian_terms(trans_text), max_chars=580)
        fa_lines = _wrap_lines(d, fa_clean, f_fa, max_w, rtl=True)[:9]
        for line in fa_lines:
            d.text((W - pad, y), line, font=f_fa, fill=(255, 224, 130), anchor="rt",
                   direction="rtl", language="fa",
                   stroke_width=2, stroke_fill=(0, 0, 0, 255))
            y += 42

    out = io.BytesIO()
    img.convert("RGB").save(out, "PNG", optimize=True)
    return out.getvalue()


def build_caption(item: dict, trans_text: str = "") -> str:
    en = smart_truncate(item.get("title", ""), max_chars=580)
    fa = smart_truncate(fix_persian_terms(trans_text), max_chars=580) if trans_text else ""
    parts = [f"🚨 {fa}" if fa else f"🚨 {en}"]
    if fa:
        parts.append(en)
    return "\n\n".join(parts) + FOOTER_TAGS


if __name__ == "__main__":
    print("SFX News Bot ready.")
