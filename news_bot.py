#!/usr/bin/env python3
"""
Forex Factory Hot News / Stories scraper, translator, image renderer & Telegram publisher.
Strictly filters ONLY Red (High) and Orange (Medium) impact stories.
Compatible with pc_agent.py, actuals_bot.py, news_relay.yml, and news_watch.yml.
"""
import html as html_lib
import io
import json
import os
import re
import subprocess
import sys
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
    """Strictly detect Red (High) and Orange (Medium) impact only."""
    s = (raw_html_or_text or "").lower()
    if any(k in s for k in ("impact-red", "high impact", "icon--ff-impact-red", "ff-impact-red")):
        return "High"
    if any(k in s for k in ("impact-ora", "impact-orange", "medium impact", "icon--ff-impact-ora", "ff-impact-ora")):
        return "Medium"
    if any(k in s for k in ("impact-yel", "impact-yellow", "low impact", "impact-gra", "non-economic")):
        return "Low"
    # Fallback for simple text labels in calendar/feed
    if re.search(r"\bhigh\b", s):
        return "High"
    if re.search(r"\bmedium\b|\borange\b", s):
        return "Medium"
    return "Low"


def _fetch_with_local_browser(url: str) -> str:
    """Open installed Chrome or Edge on Windows to bypass Cloudflare without downloading browsers."""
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
                label = ch or "bundled-chromium"
                print(f"Opening {label} browser to load {url} ...")
                launch_kwargs = {
                    "headless": False if is_windows else True,
                    "args": [
                        "--disable-blink-features=AutomationControlled",
                        "--no-sandbox",
                        "--disable-dev-shm-usage",
                    ],
                }
                if ch:
                    launch_kwargs["channel"] = ch
                browser = p.chromium.launch(**launch_kwargs)
                context = browser.new_context(
                    user_agent=HEADERS["User-Agent"],
                    viewport={"width": 1280, "height": 800},
                    locale="en-US",
                )
                page = context.new_page()
                page.add_init_script(
                    "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
                )
                page.goto(url, wait_until="domcontentloaded", timeout=35000)
                try:
                    page.wait_for_selector(
                        "a[href*='/news/'], .flexposts__item, tr.calendar__row",
                        timeout=15000,
                    )
                except Exception:
                    page.wait_for_timeout(4000)
                html = page.content()
                browser.close()
                print("Page loaded successfully.")
                return html
            except Exception as e:
                last_err = e
                if browser:
                    try:
                        browser.close()
                    except Exception:
                        pass
                continue

    raise RuntimeError(f"Could not open page with local browser: {last_err}")


def fetch_html(url: str) -> str:
    """Fetch HTML directly first, falling back to local Chrome/Edge on Cloudflare block."""
    try:
        r = requests.get(url, headers=HEADERS, timeout=20)
        if r.status_code == 200 and "Just a moment..." not in r.text and "cf-browser-verification" not in r.text:
            return r.text
        print(f"Direct HTTP {r.status_code} for {url}; switching to local browser mode...")
    except Exception as e:
        print(f"Direct request failed ({e}); switching to local browser mode...")

    return _fetch_with_local_browser(url)


def clean_raw_english(text: str) -> str:
    """Decode HTML entities like &amp; and remove extra English hashtags."""
    if not text:
        return ""
    text = html_lib.unescape(text)
    text = re.sub(r"#[A-Za-z0-9_]+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def fix_persian_terms(text: str) -> str:
    """Fix common machine-translation mistakes across the entire Persian text."""
    if not text:
        return ""
    text = html_lib.unescape(text)
    replacements = {
        r"\bبسن\b": "بسنت",
        r"\bاسکات بسن\b": "اسکات بسنت",
        r"\bفدرال رزرو\b": "فدرال‌رزرو",
        r"\bترامپ\b": "ترامپ",
        r"\bپاول\b": "پاول",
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
    text = clean_raw_english(text)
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


def _extract_source_name(box) -> str:
    """Extract source label like @MarketsCapApp or Reuters from story box."""
    for sel in (".flexposts__source", ".flexposts__caption-source", "[class*='source']", ".flexposts__domain"):
        el = box.select_one(sel)
        if el:
            txt = el.get_text(" ", strip=True)
            txt = re.sub(r"^from\s+", "", txt, flags=re.I).strip()
            if txt:
                return txt
    raw = box.get_text(" ", strip=True)
    m = re.search(r"from\s+(@?[A-Za-z0-9_.-]+)", raw, flags=re.I)
    return m.group(1) if m else ""


def _parse_news_html(html: str) -> list:
    """Strictly extract ONLY Red (High) and Orange (Medium) impact stories from Forex Factory /news."""
    soup = BeautifulSoup(html, "html.parser")
    items = []
    seen_ids = set()

    containers = soup.select(".flexposts__item, li.flexposts__story, .news__item")
    if not containers:
        containers = [a.find_parent(["li", "div", "article"]) for a in soup.select("a[href*='/news/']") if a.find_parent(["li", "div", "article"])]

    for box in containers:
        link = box.select_one("a[href*='/news/']")
        if not link:
            continue
        href = link.get("href", "").strip()
        title = clean_raw_english(link.get_text(" ", strip=True))
        if not href or not title or len(title) < 12:
            continue

        # Strict check: ONLY Red (High) or Orange (Medium) impact icon
        impact_el = box.select_one("[class*='impact']")
        if not impact_el:
            continue
        impact_html = str(impact_el)
        if "impact-red" in impact_html or "ff-impact-red" in impact_html:
            impact = "High"
        elif "impact-ora" in impact_html or "ff-impact-ora" in impact_html or "impact-orange" in impact_html:
            impact = "Medium"
        else:
            # Skip Yellow (Low) and Gray (Non-Economic) stories completely
            continue

        full_url = href if href.startswith("http") else f"https://www.forexfactory.com{href}"
        m_id = re.search(r"/news/(\d+)", href)
        item_id = m_id.group(1) if m_id else (href.split("/")[-1] or full_url)
        if item_id in seen_ids:
            continue
        seen_ids.add(item_id)

        body_el = box.select_one(".flexposts__preview, .flexposts__story-preview, p")
        summary = clean_raw_english(body_el.get_text(" ", strip=True)) if body_el else ""
        if summary == title:
            summary = ""

        source_name = _extract_source_name(box)

        items.append({
            "id": item_id,
            "title": title,
            "summary": summary,
            "source": source_name,
            "url": full_url,
            "impact": impact,
        })

    return items


def _build_news_url(target_date: str = "") -> str:
    """Build Forex Factory news URL for main page or specific YYYY-MM-DD date."""
    if not target_date:
        return NEWS_URL
    try:
        dt = datetime.strptime(target_date.strip(), "%Y-%m-%d")
        ff_day = f"{dt.strftime('%b').lower()}{dt.day}.{dt.year}"
        return f"{NEWS_URL}?day={ff_day}"
    except ValueError:
        return NEWS_URL


def fetch_hot_news(target_date: str = "") -> list:
    """Fetch ONLY Red (High) and Orange (Medium) hot stories from Forex Factory."""
    url = _build_news_url(target_date)
    html = fetch_html(url)
    return _parse_news_html(html)


def run_check(target_date: str = "", force: bool = False) -> int:
    """Find Red/Orange news stories (for today or target_date) and write them to pending_news.json."""
    items = fetch_hot_news(target_date=target_date)
    if force or target_date:
        pending = items[:10]
    else:
        seen = set(load_seen())
        pending = [it for it in items if it["id"] not in seen][:5]

    with open(PENDING_PATH, "w", encoding="utf-8") as f:
        json.dump(pending, f, ensure_ascii=False, indent=2)

    mode_label = f"date={target_date} (force)" if target_date else "latest"
    print(f"Hot news checked [{mode_label}]: {len(items)} red/orange found, {len(pending)} queued.")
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


def _build_market_analysis(text: str, impact: str) -> str:
    """Generate structured market impact analysis block matching channel format."""
    t = (text or "").lower()
    if any(k in t for k in ("iran", "war", "military", "nuclear", "kinetic", "tariff", "sanction", "israel", "russia", "china", "geopolit")):
        assets = "دلار آمریکا (USD) و طلا (XAUUSD)، بازار کریپتو و بیت‌کوین"
        scenario = "جهت و سناریو: افزایش ریسک‌گریزی در بازارها؛ احتمال رشد دارایی‌های امن (طلا، دلار و فرانک) و افزایش نوسانات ناگهانی."
    elif any(k in t for k in ("fed", "powell", "fomc", "rate", "inflation", "cpi", "pce", "treasury", "bessent", "yield")):
        assets = "دلار آمریکا (USD)، طلا (XAUUSD) و شاخص‌های سهام آمریکا"
        scenario = "جهت و سناریو: تاثیر مستقیم بر انتظارات نرخ بهره فدرال‌رزرو و بازده اوراق خزانه‌داری؛ افزایش نوسان در جفت‌ارزهای دلاری و طلا."
    elif any(k in t for k in ("oil", "opec", "crude", "energy", "gas")):
        assets = "نفت خام (WTI / Brent)، دلار کانادا (CAD) و شاخص‌های انرژی"
        scenario = "جهت و سناریو: نوسان مستقیم در قیمت نفت و ارزهای وابسته به کالا."
    elif any(k in t for k in ("ecb", "lagarde", "euro", "eurozone")):
        assets = "یورو (EURUSD) و شاخص‌های سهام اروپا"
        scenario = "جهت و سناریو: تغییر انتظارات سیاست پولی بانک مرکزی اروپا و افزایش نوسان در جفت‌ارزهای یورو."
    elif any(k in t for k in ("boj", "ueda", "yen", "japan")):
        assets = "ین ژاپن (USDJPY) و بازار آسیا"
        scenario = "جهت و سناریو: واکنش سریع در جفت‌ارزهای ین ژاپن و جریان نقدینگی آسیا."
    else:
        assets = "دلار آمریکا (USD)، طلا (XAUUSD) و شاخص‌های کلیدی بازار"
        scenario = "جهت و سناریو: افزایش حساسیت معامله‌گران به تیترهای خبری و احتمال نوسانات مقطعی در بازار."

    vol = "بالا 🔴" if impact == "High" else "متوسط تا بالا 🟠"
    return (
        "📊 تحلیل و تاثیرات احتمالی بر بازار:\n"
        f"• دارایی‌های درگیر: {assets}\n"
        f"• {scenario}\n"
        f"• میزان نوسان احتمالی: {vol}"
    )


def render_news(item: dict, translated_title: str = "") -> bytes:
    """Render 1080x1080 hot news card matching channel layout with clear bottom SFX logo."""
    W = H = 1080
    pad = 44

    bg = Image.open(bot.BG_PATH).convert("RGB")
    s = max(W / bg.width, H / bg.height)
    bg = bg.resize((int(bg.width * s) + 1, int(bg.height * s) + 1), Image.LANCZOS)
    bg = bg.crop(((bg.width - W) // 2, (bg.height - H) // 2,
                  (bg.width - W) // 2 + W, (bg.height - H) // 2 + H))
    img = bg.convert("RGBA")

    # Dark readable backdrop only in upper section so bottom SFX logo stays 100% clear
    scrim = Image.new("RGBA", img.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(scrim)
    fade_end = 740
    for yy in range(fade_end):
        alpha = int(205 * (1 - yy / fade_end) ** 1.1)
        sd.line((0, yy, W, yy), fill=(0, 0, 0, alpha))
    img = Image.alpha_composite(img, scrim)
    d = ImageDraw.Draw(img)

    f_hdr = bot.load_font(bot.BOLD_CANDIDATES, 22)
    f_time = bot.load_font(bot.FONT_CANDIDATES, 21)
    f_en = bot.load_font(bot.BOLD_CANDIDATES, 25)
    f_fa = bot.load_font(bot.BOLD_CANDIDATES, 24)
    f_src = bot.load_font(bot.FONT_CANDIDATES, 20)

    impact = item.get("impact", "High")
    badge_color = bot.IMPACTS.get(impact, bot.IMPACTS["High"])
    now = datetime.now(ZoneInfo(bot.TZ_NAME))

    # Top header bar: Red/Orange circle + BREAKING NEWS • HIGH/MEDIUM IMPACT + Time/Date
    d.ellipse((pad, 36, pad + 20, 56), fill=badge_color)
    d.text((pad + 32, 46), f"BREAKING NEWS  •  {impact.upper()} IMPACT", font=f_hdr, fill="white", anchor="lm",
           stroke_width=2, stroke_fill=(0, 0, 0, 255))
    d.text((W - pad, 46), now.strftime("%H:%M  •  %b %d"), font=f_time, fill=(225, 232, 245), anchor="rm",
           stroke_width=2, stroke_fill=(0, 0, 0, 255))
    d.line((pad, 74, W - pad, 74), fill=(255, 255, 255, 140), width=1)

    max_w = W - pad * 2
    en_raw = clean_raw_english(
        f"{item.get('title', '')} {item.get('summary', '')}".strip()
    )
    en_text = smart_truncate(en_raw, 580)
    en_lines = _wrap_text(d, en_text, f_en, max_w, rtl=False)[:8]

    y = 92
    for line in en_lines:
        d.text((pad, y), line, font=f_en, fill="white", anchor="lt",
               stroke_width=2, stroke_fill=(0, 0, 0, 255))
        y += 33

    fa_raw = translated_title or translate(en_text)
    fa_text = smart_truncate(fix_persian_terms(fa_raw), 580)
    if fa_text:
        y += 14
        d.line((pad, y, W - pad, y), fill=(255, 255, 255, 110), width=1)
        y += 16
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
            y += 35

    src_name = item.get("source", "").strip()
    if src_name:
        y += 8
        d.text((pad, y), f"Source: {src_name}", font=f_src, fill=(210, 220, 235), anchor="lt",
               stroke_width=2, stroke_fill=(0, 0, 0, 255))

    out = io.BytesIO()
    img.convert("RGB").save(out, "PNG", optimize=True)
    return out.getvalue()


def build_caption(item: dict, translated_title: str = "") -> str:
    """Build Telegram caption matching the exact channel style with market analysis & footer tags."""
    impact = item.get("impact", "High")
    if impact == "High":
        header = "🔴 خبر فوری فارکس (اهمیت بالا)"
    else:
        header = "🟠 خبر فوری فارکس (اهمیت متوسط)"

    en_raw = clean_raw_english(f"{item.get('title', '')} {item.get('summary', '')}".strip())
    en_text = smart_truncate(en_raw, 580)

    fa_raw = translated_title or translate(en_text)
    fa_text = smart_truncate(fix_persian_terms(fa_raw), 580)

    analysis = _build_market_analysis(en_raw, impact)

    parts = [header]
    if fa_text:
        parts.append(f"📰 {fa_text}")
    parts.append(analysis)

    src_name = item.get("source", "").strip()
    if src_name:
        parts.append(f"منبع: {src_name}")

    url = item.get("url", "").strip()
    if url:
        parts.append(url)

    caption = "\n\n".join(parts) + FOOTER_TAGS
    return caption[:1024]


if __name__ == "__main__":
    if "--check" in sys.argv:
        sys.exit(run_check())
    print("SFX News Bot ready (Red/Orange filter + Channel template + Footer tags).")
