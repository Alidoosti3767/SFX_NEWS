#!/usr/bin/env python3
"""
Forex Factory Hot News / Stories scraper, translator, image renderer & Telegram publisher.
Compatible with pc_agent.py, actuals_bot.py, news_relay.yml, and news_watch.yml.
"""
import io
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageDraw

import bot

HERE = os.path.dirname(os.path.abspath(__file__))
PENDING_PATH = os.path.join(HERE, "pending_news.json")
SEEN_PATH = os.path.join(HERE, "seen_news.json")

NEWS_URL = "https://www.forexfactory.com/news"
NEWS_FEED_URL = "https://nfs.faireconomy.media/ff_news_thisweek.xml"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Upgrade-Insecure-Requests": "1",
}

FOOTER_TAGS = "\n\n🆔 @Signal_sfx\n🆔 @Hossein_sfx2"


def set_output(name: str, value: str):
    """Write key=value to GITHUB_OUTPUT when running in GitHub Actions."""
    out_file = os.getenv("GITHUB_OUTPUT")
    if out_file:
        try:
            with open(out_file, "a", encoding="utf-8") as f:
                f.write(f"{name}={value}\n")
        except Exception as e:
            print("Failed to write GITHUB_OUTPUT:", e)


def classify(raw_html_or_text: str) -> str:
    """Detect High / Medium / Low impact from HTML classes, icons, or text."""
    s = (raw_html_or_text or "").lower()
    if any(k in s for k in ("impact-red", "high", "red")):
        return "High"
    if any(k in s for k in ("impact-ora", "impact-orange", "medium", "orange", "ora")):
        return "Medium"
    if any(k in s for k in ("impact-yel", "impact-yellow", "low", "yellow", "yel")):
        return "Low"
    return "Low"


def _fetch_with_local_browser(url: str) -> str:
    """Bypass Cloudflare 403 using installed Chrome/Edge on Windows with visible window & strict timeouts."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        subprocess.run([sys.executable, "-m", "pip", "install", "playwright"], check=False)
        from playwright.sync_api import sync_playwright

    is_windows = os.name == "nt"
    channels = ["chrome", "msedge", None] if is_windows else [None, "chrome"]
    last_err = None

    with sync_playwright() as p:
        for ch in channels:
            browser = None
            try:
                label = ch or "chromium"
                print(f"Opening {label} browser...", flush=True)
                launch_kwargs = {
                    "headless": not is_windows,
                    "timeout": 20000,
                    "args": [
                        "--disable-blink-features=AutomationControlled",
                        "--no-sandbox",
                        "--disable-dev-shm-usage",
                        "--window-position=100,100",
                        "--window-size=1100,720",
                    ],
                }
                if ch:
                    launch_kwargs["channel"] = ch

                browser = p.chromium.launch(**launch_kwargs)
                context = browser.new_context(
                    viewport={"width": 1080, "height": 680},
                    locale="en-US",
                )
                page = context.new_page()
                page.add_init_script(
                    "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
                )
                print(f"Loading {url} ...", flush=True)
                page.goto(url, wait_until="domcontentloaded", timeout=30000)

                for _ in range(15):
                    html = page.content()
                    if (
                        "Just a moment..." not in html
                        and "cf-browser-verification" not in html
                        and ("/news/" in html or "calendar__row" in html)
                    ):
                        break
                    page.wait_for_timeout(1000)

                html = page.content()
                print("Page loaded successfully.", flush=True)
                browser.close()
                return html
            except Exception as e:
                last_err = e
                print(f"Browser ({ch or 'chromium'}) error: {e}", flush=True)
                if browser:
                    try:
                        browser.close()
                    except Exception:
                        pass

    raise RuntimeError(f"Could not open page with local browser: {last_err}")


def fetch_html(url: str) -> str:
    """Fetch HTML with requests first, falling back to local Chrome/Edge on 403/Cloudflare block."""
    try:
        r = requests.get(url, headers=HEADERS, timeout=20)
        if (
            r.status_code == 200
            and "Just a moment..." not in r.text
            and "cf-browser-verification" not in r.text
        ):
            return r.text
        print(f"Direct HTTP {r.status_code} for {url}; switching to local browser mode...", flush=True)
    except Exception as e:
        print(f"Direct request failed ({e}); switching to local browser mode...", flush=True)

    return _fetch_with_local_browser(url)


def fix_persian_terms(text: str) -> str:
    """Fix common machine-translation mistakes and remove extra English hashtags."""
    if not text:
        return ""
    replacements = {
        r"\bبسن\b": "بسنت",
        r"\bاسکات بسن\b": "اسکات بسنت",
        r"\bجروم پاول\b": "جروم پاول",
        r"\bکریستین لاگارد\b": "کریستین لاگارد",
        r"\bکازوئو اوئدا\b": "کازوئو اوئدا",
        r"\bفدرال رزرو\b": "فدرال‌رزرو",
    }
    for pattern, replacement in replacements.items():
        text = re.sub(pattern, replacement, text)

    text = re.sub(r"#[A-Za-z0-9_]+", "", text)
    text = re.sub(r" {2,}", " ", text).strip()
    return text


def smart_truncate(text: str, max_chars: int = 580) -> str:
    """Truncate cleanly at the last full sentence boundary up to max_chars without ellipsis."""
    text = (text or "").strip()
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
    """Translate English text to Persian and apply custom Forex terminology fixes."""
    text = (text or "").strip()
    if not text:
        return ""

    translated = ""
    try:
        from deep_translator import GoogleTranslator
        translated = GoogleTranslator(source="en", target="fa").translate(text[:1500]) or ""
    except Exception:
        pass

    if not translated:
        try:
            r = requests.get(
                "https://api.mymemory.translated.net/get",
                params={"q": text[:450], "langpair": "en|fa"},
                timeout=15,
            ).json()
            cand = r.get("responseData", {}).get("translatedText", "").strip()
            if cand and "MYMEMORY WARNING" not in cand.upper():
                translated = cand
        except Exception:
            pass

    return fix_persian_terms(translated)


def load_seen() -> list:
    try:
        with open(SEEN_PATH, encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else data.get("ids", [])
    except (FileNotFoundError, ValueError):
        return []


def save_seen(ids: list):
    with open(SEEN_PATH, "w", encoding="utf-8") as f:
        json.dump(ids[-1000:], f, ensure_ascii=False, indent=2)


def _parse_news_html(html: str) -> list:
    """Extract High/Medium impact stories from Forex Factory /news HTML."""
    soup = BeautifulSoup(html, "html.parser")
    items = []
    seen_ids = set()

    containers = soup.select(".flexposts__item, li.flexposts__story, article, .news__item")
    if not containers:
        containers = [a.parent for a in soup.select("a[href*='/news/']") if a.parent]

    for box in containers:
        link = box.select_one("a[href*='/news/']")
        if not link:
            continue
        href = link.get("href", "").strip()
        title = link.get_text(" ", strip=True)
        if not href or not title or len(title) < 12:
            continue

        full_url = href if href.startswith("http") else f"https://www.forexfactory.com{href}"
        item_id = href.split("/")[-1] or full_url
        if item_id in seen_ids:
            continue
        seen_ids.add(item_id)

        impact_el = box.select_one("[class*='impact']")
        impact = classify(str(impact_el) if impact_el else str(box))
        if impact not in ("High", "Medium"):
            continue

        body_el = box.select_one(".flexposts__preview, .flexposts__caption, p")
        summary = body_el.get_text(" ", strip=True) if body_el else ""
        if summary == title:
            summary = ""

        items.append({
            "id": item_id,
            "title": title,
            "summary": summary,
            "url": full_url,
            "impact": impact,
        })

    return items


def _fetch_news_rss() -> list:
    """Fallback XML feed for Forex Factory news if HTML scraping is unavailable."""
    r = requests.get(NEWS_FEED_URL, headers=HEADERS, timeout=25)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "xml")
    items = []
    for it in soup.find_all("item"):
        title = it.title.get_text(strip=True) if it.title else ""
        link = it.link.get_text(strip=True) if it.link else ""
        desc = BeautifulSoup(it.description.get_text() if it.description else "", "html.parser").get_text(" ", strip=True)
        impact_tag = it.find("impact")
        impact = classify(impact_tag.get_text(strip=True) if impact_tag else "High")
        if not title or impact not in ("High", "Medium"):
            continue
        item_id = link.split("/")[-1] if link else title[:60]
        items.append({
            "id": item_id,
            "title": title,
            "summary": desc,
            "url": link,
            "impact": impact,
        })
    return items


def fetch_hot_news() -> list:
    """Fetch red/orange hot stories from Forex Factory."""
    html = fetch_html(NEWS_URL)
    items = _parse_news_html(html)
    if items:
        return items
    try:
        return _fetch_news_rss()
    except Exception:
        return []


def run_check() -> int:
    """Find new High/Medium news stories and write them to pending_news.json."""
    items = fetch_hot_news()
    seen = set(load_seen())
    pending = [it for it in items if it["id"] not in seen][:5]

    with open(PENDING_PATH, "w", encoding="utf-8") as f:
        json.dump(pending, f, ensure_ascii=False, indent=2)

    print(f"Hot news checked: {len(items)} red/orange found, {len(pending)} new.", flush=True)
    set_output("new", "true" if pending else "false")
    return 0


def _wrap_text(draw, text: str, font, max_width: int, rtl: bool = False) -> list:
    words = text.split()
    lines, cur = [], ""
    kw = {"direction": "rtl", "language": "fa"} if rtl else {}
    for w in words:
        cand = f"{cur} {w}".strip()
        if draw.textlength(cand, font=font, **kw) <= max_width:
            cur = cand
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def render_news(item: dict, translated_title: str = "") -> bytes:
    """Render a 1080x1080 hot news card keeping the bottom SFX logo clear."""
    W = H = 1080
    pad = 52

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
        alpha = int(195 * (1 - yy / fade_end) ** 1.15)
        sd.line((0, yy, W, yy), fill=(0, 0, 0, alpha))
    img = Image.alpha_composite(img, scrim)
    d = ImageDraw.Draw(img)

    f_badge = bot.load_font(bot.BOLD_CANDIDATES, 24)
    f_en = bot.load_font(bot.BOLD_CANDIDATES, 30)
    f_fa = bot.load_font(bot.FONT_CANDIDATES, 28)

    impact = item.get("impact", "High")
    badge_color = bot.IMPACTS.get(impact, bot.IMPACTS["High"])
    now = datetime.now(ZoneInfo(bot.TZ_NAME))

    d.rounded_rectangle((pad, 44, pad + 210, 88), radius=10, fill=badge_color)
    d.text((pad + 105, 66), f"HOT NEWS • {impact.upper()}", font=f_badge, fill="white", anchor="mm")
    d.text((W - pad, 66), now.strftime("%Y-%m-%d  •  %H:%M"), font=f_badge, fill=(220, 230, 245), anchor="rm")

    max_w = W - pad * 2
    en_title = smart_truncate(item.get("title", ""), 580)
    en_lines = _wrap_text(d, en_title, f_en, max_w, rtl=False)[:8]

    y = 125
    for line in en_lines:
        d.text((pad, y), line, font=f_en, fill="white", anchor="lt", stroke_width=2, stroke_fill=(0, 0, 0, 255))
        y += 40

    fa_text = smart_truncate(fix_persian_terms(translated_title or translate(en_title)), 580)
    if fa_text:
        y += 18
        d.line((pad, y, W - pad, y), fill=(255, 255, 255, 110), width=2)
        y += 22
        fa_lines = _wrap_text(d, fa_text, f_fa, max_w, rtl=True)[:9]
        for line in fa_lines:
            d.text(
                (W - pad, y),
                line,
                font=f_fa,
                fill=(255, 224, 130),
                anchor="rt",
                direction="rtl",
                language="fa",
                stroke_width=2,
                stroke_fill=(0, 0, 0, 255),
            )
            y += 42

    out = io.BytesIO()
    img.convert("RGB").save(out, "PNG", optimize=True)
    return out.getvalue()


def build_caption(item: dict, translated_title: str = "") -> str:
    """Build Telegram caption with cleaned Persian/English text (<=580 chars) and channel footer tags."""
    en_title = smart_truncate(item.get("title", ""), 580)
    en_sum = smart_truncate(item.get("summary", ""), 580)
    en_block = f"{en_title}\n{en_sum}".strip() if en_sum else en_title
    en_block = smart_truncate(en_block, 580)

    fa_raw = translated_title or translate(en_block)
    fa_block = smart_truncate(fix_persian_terms(fa_raw), 580)

    icon = "🔴" if item.get("impact") == "High" else "🟠"
    parts = [f"{icon} {fa_block}" if fa_block else icon, en_block]
    body = "\n\n".join(p for p in parts if p)
    return body + FOOTER_TAGS


if __name__ == "__main__":
    if "--check" in sys.argv:
        sys.exit(run_check())
    print("SFX News Bot ready.")
