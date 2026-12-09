#!/usr/bin/env python3
"""
Forex Factory news watcher: new red/orange stories from Hot Stories & News
(follows full story link + extracts trader-relevant summary, strictly no comments or site modals)
-> Persian translation + term fixes + smart truncation + Market impact analysis
-> SFX theme image -> Telegram (@Hossein_sfx2) with channel footer tag.
"""
import io
import json
import os
import re
import sys
from datetime import datetime
from urllib.parse import urljoin, urldefrag
from zoneinfo import ZoneInfo

import requests
from PIL import Image, ImageDraw

import bot  # reuses fonts, background path, impact colors and the Telegram sender

HERE = bot.HERE
SEEN_PATH = os.path.join(HERE, "seen.json")
PENDING_PATH = os.path.join(HERE, "pending.json")
PROFILE_DIR = os.path.join(HERE, ".sfx_chrome_profile")
NEWS_CHAT_ID = "@Hossein_sfx2"
PAGES = [
    "https://www.forexfactory.com/news/hot",
    "https://www.forexfactory.com/news",
]
MAX_PER_RUN = int(os.getenv("MAX_PER_RUN", "5"))
WANTED = ("High", "Medium")
STORY_RE = re.compile(r"/news/(\d+)(?:-[^/#?]+)?/?$")
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-US,en;q=0.9",
}
FA_LABEL = {"High": "اهمیت بالا", "Medium": "اهمیت متوسط"}
EMOJI = {"High": "🔴", "Medium": "🟠"}

# فوتر ثابت پایین تمام پست‌ها
FOOTER_TAGS = "\n\n🆔 @Signal_sfx\n🆔 @Hossein_sfx2"

BANNED_PHRASES = [
    "site moderators",
    "report will be sent",
    "healthy trading environment",
    "appropriate action will be taken",
    "rely heavily on traders like you",
    "cookie",
    "privacy policy",
    "terms of service",
    "log in",
    "sign up",
    "create account",
    "all rights reserved",
    "subscribe",
    "newsletter",
    "javascript",
]

TRADER_KEYWORDS = [
    "rate", "rates", "percent", "%", "bps", "basis points", "inflation", "cpi", "pce",
    "gdp", "growth", "employment", "unemployment", "jobs", "payroll", "nfp", "wage",
    "fed", "fomc", "ecb", "boe", "boj", "rba", "boc", "snb", "rbnz", "central bank",
    "governor", "powell", "lagarde", "bailey", "ueda", "bullock", "macklem",
    "hike", "cut", "hold", "unchanged", "tighten", "ease", "hawkish", "dovish",
    "policy", "monetary", "fiscal", "treasury", "yield", "bond", "dollar", "usd",
    "euro", "eur", "pound", "gbp", "yen", "jpy", "gold", "oil", "tariff", "sanction",
    "conflict", "war", "recession", "outlook", "forecast", "target", "decision",
]


def fix_persian_terms(text: str) -> str:
    """اصلاح خودکار غلط‌های رایج مترجم ماشینی و حذف هشتگ‌های انگلیسی اضافی در کل متن"""
    if not text:
        return ""
    replacements = {
        r"\bبسن\b": "بسنت",
        r"\bاسکات بسن\b": "اسکات بسنت",
        r"\bجروم پاول\b": "جروم پاول",
        r"\bکریستین لاگارد\b": "کریستین لاگارد",
        r"\bکازوئو اوئدا\b": "کازوئو اوئدا",
        r"\bفدرال رزرو\b": "فدرال رزرو",
    }
    for pattern, replacement in replacements.items():
        text = re.sub(pattern, replacement, text)

    text = re.sub(r"#[A-Za-z0-9_]+", "", text)
    text = re.sub(r" {2,}", " ", text).strip()
    return text


def smart_truncate(text: str, max_chars: int = 580) -> str:
    """برش هوشمند متن تا سقف ۵۸۰ کاراکتر دقیقاً در نقطه پایان آخرین جمله کامل بدون سه نقطه"""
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
        return truncated[:last_punct + 1].strip()
    return truncated.strip()


def is_clean_news_text(txt):
    if not txt or len(txt.strip()) < 35:
        return False
    low = txt.lower()
    if any(b in low for b in BANNED_PHRASES):
        return False
    return True


def summarize_for_traders(full_text, fallback=""):
    """Extract the most trader-relevant, actionable summary sentences from the full article."""
    if not full_text:
        return fallback
    cleaned = re.sub(r"\s+", " ", full_text).strip()
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", cleaned) if is_clean_news_text(s)]
    if not sentences:
        return fallback or smart_truncate(cleaned, 380)

    scored = []
    for idx, s in enumerate(sentences):
        low = s.lower()
        score = 0
        if idx < 3:
            score += 3 - idx
        if re.search(r"\d+(?:\.\d+)?\s*(?:%|per\s*cent|bps|billion|million|trillion)", low):
            score += 4
        for kw in TRADER_KEYWORDS:
            if kw in low:
                score += 1
        if 45 <= len(s) <= 240:
            score += 2
        scored.append((score, idx, s))

    top = sorted(scored, key=lambda x: (-x[0], x[1]))[:3]
    top_ordered = [x[2] for x in sorted(top, key=lambda x: x[1])]
    summary = " ".join(top_ordered).strip()

    if len(summary) > 390:
        summary = smart_truncate(summary, max_chars=390)
    return summary if is_clean_news_text(summary) else (fallback or summary)


# ------------------------------------------------------------ fetch + parse
def fetch_html(url, wait_sec=35):
    print(f"[news_bot] Opening URL: {url}", flush=True)
    from playwright.sync_api import sync_playwright
    os.makedirs(PROFILE_DIR, exist_ok=True)
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=PROFILE_DIR,
            channel="chrome",
            headless=False,
            args=["--disable-blink-features=AutomationControlled"],
        )
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        html = ""
        for _ in range(wait_sec):
            page.wait_for_timeout(1000)
            html = page.content()
            if (
                "Just a moment" not in html[:5000]
                and "cf-chl" not in html[:5000]
                and "Verify you are human" not in html[:5000]
            ):
                break
        context.close()
    if (
        "Just a moment" in html[:5000]
        or "cf-chl" in html[:5000]
        or "Verify you are human" in html[:5000]
    ):
        raise RuntimeError(f"Blocked by Cloudflare when fetching {url}")
    return html


_IMPACT_PATTERNS = {
    "High": [
        r"(?:impact|icon|flag)[a-z0-9_-]*?[-_](?:red|high)(?![a-z0-9])",
        r"impact\W{1,3}(?:red|high)(?![a-z0-9])",
        r"high impact",
    ],
    "Medium": [
        r"(?:impact|icon|flag)[a-z0-9_-]*?[-_](?:orange|ora|medium)(?![a-z0-9])",
        r"impact\W{1,3}(?:orange|medium)(?![a-z0-9])",
        r"medium impact",
    ],
    "Low": [
        r"(?:impact|icon|flag)[a-z0-9_-]*?[-_](?:yellow|yel|low)(?![a-z0-9])",
        r"impact\W{1,3}(?:yellow|low)(?![a-z0-9])",
        r"low impact",
    ],
}


def classify(html):
    h = html.lower()
    for level in ("High", "Medium", "Low"):
        if any(re.search(p, h) for p in _IMPACT_PATTERNS[level]):
            return level
    return None


def _clean_soup_extract(soup):
    meta_desc = ""
    for m_sel in ["meta[property='og:description']", "meta[name='description']"]:
        m = soup.select_one(m_sel)
        if m and m.get("content"):
            cand = re.sub(r"\s+", " ", m["content"]).strip()
            if is_clean_news_text(cand):
                meta_desc = cand
                break

    for bad in soup.select(
        "[class*='comment'], [id*='comment'], [class*='reply'], [class*='forum'], "
        "[class*='modal'], [id*='modal'], [class*='report'], [id*='report'], "
        "[class*='dialog'], [role='dialog'], [aria-hidden='true'], [hidden], "
        "form, nav, footer, header, aside, script, style"
    ):
        bad.decompose()

    candidates = []
    for sel in [
        ".news__copy",
        ".news-story__copy",
        ".news-story__body",
        ".story-copy",
        ".article-body",
        "[class*='news__copy']",
        "[class*='story__copy']",
        "[class*='news-body']",
        "article",
    ]:
        for el in soup.select(sel):
            txt = re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip()
            if is_clean_news_text(txt):
                candidates.append(txt)

    if candidates:
        return max(candidates, key=len)
    if meta_desc:
        return meta_desc

    paras = []
    for p in soup.find_all("p"):
        t = re.sub(r"\s+", " ", p.get_text(" ", strip=True)).strip()
        if is_clean_news_text(t) and len(t) >= 50:
            paras.append(t)
    return " ".join(paras[:6])


def extract_full_body(story_url, fallback_text=""):
    """Open the Forex Factory story page, follow (full story) if present, and build a trader summary."""
    try:
        from bs4 import BeautifulSoup
        html = fetch_html(story_url, wait_sec=15)
        soup = BeautifulSoup(html, "html.parser")

        full_link = None
        for a in soup.find_all("a", href=True):
            atxt = a.get_text(" ", strip=True).lower()
            href = a["href"].strip()
            if "full story" in atxt and href.startswith("http") and "forexfactory.com" not in href.lower():
                full_link = href
                break

        raw_article = _clean_soup_extract(soup)

        if full_link:
            try:
                print(f"[news_bot] Following full story link: {full_link}", flush=True)
                ext_html = fetch_html(full_link, wait_sec=12)
                ext_soup = BeautifulSoup(ext_html, "html.parser")
                ext_text = _clean_soup_extract(ext_soup)
                if len(ext_text) > len(raw_article) and is_clean_news_text(ext_text):
                    raw_article = ext_text
            except Exception as ext_ex:
                print(f"[news_bot] External full story fetch skipped ({ext_ex})")

        summary = summarize_for_traders(raw_article, fallback=fallback_text)
        return summary if is_clean_news_text(summary) else fallback_text
    except Exception as ex:
        print(f"[news_bot] Could not fetch full story body ({ex}), using snippet.")
        return fallback_text


def parse_news(html, base="https://www.forexfactory.com/"):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    best = {}
    for a in soup.find_all("a", href=True):
        href_clean = urldefrag(a["href"])[0]
        if "/comment" in href_clean or "comment" in href_clean.lower():
            continue
        if a.find_parent(attrs={"class": re.compile(r"comment|reply|forum|modal|report", re.I)}):
            continue
        m = STORY_RE.search(href_clean)
        if not m:
            continue
        text = a.get_text(" ", strip=True)
        if len(text) < 12 or re.match(r"^\d+\s*comment", text, re.I) or not is_clean_news_text(text + " " * 25):
            continue
        sid = m.group(1)
        if sid not in best or len(text) > len(best[sid][1]):
            best[sid] = (a, text, href_clean)

    items = []
    for sid, (a, title, href_clean) in best.items():
        box = a
        while box.parent is not None and box.parent.name not in ("body", "html", "[document]"):
            ids = set()
            for x in box.parent.find_all("a", href=True):
                xh = urldefrag(x["href"])[0]
                if "/comment" in xh:
                    continue
                xm = STORY_RE.search(xh)
                if xm:
                    ids.add(xm.group(1))
            if len(ids) > 1:
                break
            box = box.parent

        box_clone = BeautifulSoup(str(box), "html.parser")
        for c in box_clone.select("[class*='comment'], [class*='reply'], [class*='modal'], [class*='report']"):
            c.decompose()

        raw_txt = box_clone.get_text(" ", strip=True)
        src = re.search(r"From\s+([^\s|]+)", raw_txt)

        snippet = ""
        for p in box_clone.find_all(["p", "div", "span"]):
            pt = p.get_text(" ", strip=True)
            if (
                len(pt) > 55
                and title not in pt
                and "From " not in pt[:15]
                and "comment" not in pt.lower()
                and is_clean_news_text(pt)
            ):
                snippet = pt
                break

        items.append({
            "id": sid,
            "headline": title,
            "title": snippet if len(snippet) >= 40 else title,
            "url": urljoin(base, href_clean),
            "source": src.group(1) if src else "",
            "impact": classify(str(box_clone)),
            "_box": str(box_clone)[:1200],
        })
    return items


def fetch_items():
    items, seen_ids = [], set()
    for url in PAGES:
        for it in parse_news(fetch_html(url), base=url):
            if it["id"] not in seen_ids:
                seen_ids.add(it["id"])
                items.append(it)
    return items


# ------------------------------------------------------------ state
def load_seen():
    try:
        with open(SEEN_PATH, encoding="utf-8") as f:
            return json.load(f).get("ids", [])
    except (FileNotFoundError, ValueError):
        return []


def save_seen(ids):
    with open(SEEN_PATH, "w", encoding="utf-8") as f:
        json.dump({"ids": ids[-500:]}, f)


def set_output(key, value):
    path = os.getenv("GITHUB_OUTPUT")
    if path:
        with open(path, "a") as f:
            f.write(f"{key}={value}\n")
    print(f"[output] {key}={value}")


# ------------------------------------------------------------ translate & market impact
def translate(text):
    if not text:
        return ""
    raw_trans = ""
    key = os.getenv("ANTHROPIC_API_KEY")
    if key:
        try:
            r = requests.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                },
                json={
                    "model": os.getenv("ANTHROPIC_MODEL", "claude-3-5-haiku-latest"),
                    "max_tokens": 500,
                    "messages": [{
                        "role": "user",
                        "content": (
                            "Translate this forex/financial news summary into natural, accurate "
                            "Persian (Farsi) as used by Iranian traders. Keep currency pairs, tickers, "
                            "names and numbers exactly. Output only the translation.\n\n" + text
                        ),
                    }],
                },
                timeout=60,
            )
            r.raise_for_status()
            raw_trans = r.json()["content"][0]["text"].strip().strip('"')
        except Exception as e:
            print("Claude translation failed:", e)

    if not raw_trans:
        try:
            r = requests.get(
                "https://translate.googleapis.com/translate_a/single",
                params={
                    "client": "gtx",
                    "sl": "en",
                    "tl": "fa",
                    "dt": "t",
                    "q": text[:900],
                },
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124.0"},
                timeout=15,
            )
            r.raise_for_status()
            data = r.json()
            if data and isinstance(data[0], list):
                raw_trans = "".join(part[0] for part in data[0] if part and part[0]).strip()
        except Exception as e:
            print("Google GTX translation failed:", e)

    if not raw_trans:
        try:
            r = requests.get(
                "https://api.mymemory.translated.net/get",
                params={"q": text[:480], "langpair": "en|fa"},
                timeout=15,
            ).json()
            t = r.get("responseData", {}).get("translatedText", "").strip()
            if t and "MYMEMORY WARNING" not in t.upper():
                raw_trans = t
        except Exception as e:
            print("MyMemory translation failed:", e)

    return smart_truncate(fix_persian_terms(raw_trans), max_chars=580)


def analyze_market_impact(text, impact):
    t = text.lower()

    assets = []
    if any(k in t for k in ["fed", "fomc", "powell", "us ", "u.s.", "usd", "dollar", "treasury", "american", "wall street", "white house", "trump", "biden", "non-farm", "nfp", "cpi", "pce"]):
        assets.append("دلار آمریکا (USD) و طلا (XAUUSD)")
    if any(k in t for k in ["ecb", "lagarde", "euro", "eur", "eurozone", "germany", "german", "france"]):
        assets.append("یورو (EUR)")
    if any(k in t for k in ["boe", "bailey", "uk ", "u.k.", "gbp", "pound", "britain", "british", "sterling"]):
        assets.append("پوند انگلیس (GBP)")
    if any(k in t for k in ["boj", "ueda", "japan", "japanese", "yen", "jpy", "tokyo", "katayama"]):
        assets.append("ین ژاپن (JPY)")
    if any(k in t for k in ["gold", "bullion", "xau", "precious metal"]):
        if "دلار آمریکا (USD) و طلا (XAUUSD)" not in assets:
            assets.append("انس جهانی طلا (XAUUSD)")
    if any(k in t for k in ["oil", "opec", "crude", "brent", "wti", "energy", "gas", "fuel"]):
        assets.append("نفت جهانی (WTI / Brent) و دلار کانادا (CAD)")
    if any(k in t for k in ["rba", "australia", "aussie", "aud", "bullock", "cash rate"]):
        assets.append("دلار استرالیا (AUD)")
    if any(k in t for k in ["boc", "canada", "canadian", "cad", "macklem"]):
        assets.append("دلار کانادا (CAD)")
    if any(k in t for k in ["snb", "swiss", "switzerland", "chf"]):
        assets.append("فرانک سوئیس (CHF)")
    if any(k in t for k in ["bitcoin", "btc", "crypto", "ethereum", "sec"]):
        assets.append("بازار کریپتو و بیت‌کوین")
    if any(k in t for k in ["s&p", "nasdaq", "dow", "stock", "equities", "tech"]):
        assets.append("شاخص‌های بورس آمریکا")

    asset_str = "، ".join(dict.fromkeys(assets)) if assets else "جفت‌ارزهای اصلی بازار فارکس و طلا"

    if any(k in t for k in ["rate hike", "hawkish", "higher for longer", "inflation rises", "inflation remains elevated", "hotter", "surge", "beat", "stronger", "tighten"]):
        effect = "تقویت احتمالی ارز مربوطه (نگاه انقباضی/هاوکیش) و فشار نزولی مقطعی بر طلا و دارایی‌های پرریسک."
    elif any(k in t for k in ["rate cut", "dovish", "cooling", "slowdown", "weaker", "miss", "drop", "fall", "recession", "stimulus", "ease", "unchanged", "hold"]):
        effect = "حفظ سیاست فعلی یا تمایل به تثبیت نرخ بهره؛ نوسان دوطرفه در ارز مربوطه و حساسیت بالا به لحن تورمی بیانیه."
    elif any(k in t for k in ["war", "attack", "missile", "strike", "conflict", "tension", "sanction", "crisis", "tariff", "emergency", "geopolitical", "middle east", "iran", "israel", "russia", "ukraine", "china"]):
        effect = "افزایش ریسک‌گریزی در بازارها؛ احتمال رشد دارایی‌های امن (طلا، دلار و فرانک) و افزایش نوسانات ناگهانی."
    elif any(k in t for k in ["meeting", "talks", "speech", "testifies", "remarks", "statement", "minute", "decision", "governor", "minister", "board"]):
        effect = "در صورت انتشار سیگنال‌های جدید درباره سیاست‌های پولی یا تورم، باعث افزایش نوسان و تغییر جهت کوتاه‌مدت در جفت‌ارزهای مرتبط می‌شود."
    elif any(k in t for k in ["gdp", "employment", "jobs", "unemployment", "payroll", "retail sales", "pmi", "manufacturing", "services"]):
        effect = "شاخص کلیدی سلامت اقتصادی؛ انحراف داده از پیش‌بینی‌ها مستقیماً جهت حرکت ارز مربوطه و طلا را تعیین می‌کند."
    else:
        effect = "این خبر با توجه به درجه اهمیت بالا، پتانسیل ایجاد نوسانات لحظه‌ای و تغییر مومنتوم در بازارهای مرتبط را دارد."

    vol = "شدید و لحظه‌ای 🔴" if impact == "High" else "متوسط تا بالا 🟠"
    return (
        f"📊 تحلیل و تاثیرات احتمالی بر بازار:\n"
        f"• دارایی‌های درگیر: {asset_str}\n"
        f"• جهت و سناریو: {effect}\n"
        f"• میزان نوسان احتمالی: {vol}"
    )


# ------------------------------------------------------------ render
def wrap(d, text, font, max_w, rtl=False):
    kw = {"direction": "rtl", "language": "fa"} if rtl else {}
    lines, cur = [], ""
    for w in text.split():
        t = (cur + " " + w).strip()
        if d.textlength(t, font=font, **kw) <= max_w:
            cur = t
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def render_news(item, trans):
    W = H = 1080
    pad = 44
    maxw = W - 2 * pad
    tmp = ImageDraw.Draw(Image.new("RGBA", (10, 10)))

    body_en = smart_truncate(item.get("body") or item["title"], max_chars=580)
    fs_en = 32
    while True:
        f_en = bot.load_font(bot.BOLD_CANDIDATES, fs_en)
        en_lines = wrap(tmp, body_en, f_en, maxw)
        if len(en_lines) <= 6 or fs_en <= 22:
            break
        fs_en -= 2
    en_lines = en_lines[:6]

    f_head = bot.load_font(bot.BOLD_CANDIDATES, 26)
    f_small = bot.load_font(bot.FONT_CANDIDATES, 22)

    clean_trans = smart_truncate(fix_persian_terms(trans), max_chars=580) if trans else ""
    fs = 34
    while True:
        f_fa = bot.load_font(bot.FONT_CANDIDATES, fs)
        fa_lines = wrap(tmp, clean_trans, f_fa, maxw, rtl=True) if clean_trans else []
        if len(fa_lines) <= 7 or fs <= 22:
            break
        fs -= 2
    fa_lines = fa_lines[:7]
    lh_en, lh_fa = int(fs_en * 1.38), int(fs * 1.48)

    top = 38
    y_head = top
    y_line1 = y_head + 56
    y_en = y_line1 + 20
    y_line2 = y_en + len(en_lines) * lh_en + 12
    y_fa = y_line2 + 20
    y_src = y_fa + len(fa_lines) * lh_fa + 10
    block_end = y_src + 36

    bg = Image.open(bot.BG_PATH).convert("RGB")
    s = max(W / bg.width, H / bg.height)
    bg = bg.resize((int(bg.width * s) + 1, int(bg.height * s) + 1), Image.LANCZOS)
    bg = bg.crop((
        (bg.width - W) // 2,
        (bg.height - H) // 2,
        (bg.width - W) // 2 + W,
        (bg.height - H) // 2 + H,
    ))
    img = bg.convert("RGBA")

    scrim = Image.new("RGBA", img.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(scrim)
    fade_end = min(H, block_end + 110)
    for yy in range(fade_end):
        sd.line((0, yy, W, yy), fill=(0, 0, 0, int(185 * (1 - yy / fade_end) ** 1.15)))
    img = Image.alpha_composite(img, scrim)
    d = ImageDraw.Draw(img)

    def T(xy, text, font, fill="white", anchor="la", **kw):
        d.text(
            xy, text, font=font, fill=fill, anchor=anchor,
            stroke_width=2, stroke_fill=(0, 0, 0, 255), **kw
        )

    impact = item.get("impact") or "Medium"
    bot.rounded_icon(d, pad, y_head + 14, bot.IMPACTS.get(impact, bot.IMPACTS["Medium"]), size=30)
    T((pad + 44, y_head + 28), f"BREAKING NEWS  •  {impact.upper()} IMPACT", f_head, anchor="lm")
    now = datetime.now(ZoneInfo(bot.TZ_NAME))
    T((W - pad, y_head + 28), now.strftime("%H:%M  •  %b %d"), f_small, (220, 228, 245), "rm")
    d.line((pad, y_line1, W - pad, y_line1), fill=(255, 255, 255, 170), width=2)

    for i, line in enumerate(en_lines):
        T((pad, y_en + i * lh_en), line, f_en)
    if fa_lines:
        d.line((pad, y_line2, W - pad, y_line2), fill=(255, 255, 255, 110), width=1)
        for i, line in enumerate(fa_lines):
            T(
                (W - pad, y_fa + i * lh_fa), line, f_fa, (255, 224, 130), "ra",
                direction="rtl", language="fa"
            )
    if item.get("source"):
        T((pad, y_src), f"Source: {item['source']}", f_small, (200, 212, 235))

    out = io.BytesIO()
    img.convert("RGB").save(out, "PNG", optimize=True)
    return out.getvalue()


def build_caption(item, trans):
    impact = item.get("impact") or "Medium"
    body_en = smart_truncate(item.get("body") or item["title"], max_chars=580)
    clean_fa = smart_truncate(fix_persian_terms(trans), max_chars=580) if trans else ""

    parts = [f"{EMOJI.get(impact, '🟠')} خبر فوری فارکس ({FA_LABEL.get(impact, '')})"]
    if clean_fa:
        parts.append(f"📰 {clean_fa}")
    else:
        parts.append(f"📰 {body_en}")
    parts.append(analyze_market_impact(body_en + " " + item.get("headline", ""), impact))
    if item.get("source"):
        parts.append(f"منبع: {item['source']}")
    parts.append(item["url"])

    body_caption = "\n\n".join(parts)
    max_body = 1024 - len(FOOTER_TAGS)
    if len(body_caption) > max_body:
        body_caption = smart_truncate(body_caption, max_chars=max_body)
    return body_caption + FOOTER_TAGS


def send_to_news_channel(png, caption):
    prev_chat = bot.CHAT_ID
    try:
        bot.CHAT_ID = NEWS_CHAT_ID
        bot.send_photo(png, caption)
    finally:
        bot.CHAT_ID = prev_chat


# ------------------------------------------------------------ modes
def run_probe():
    items = fetch_items()
    counts = {}
    for it in items:
        counts[it["impact"]] = counts.get(it["impact"], 0) + 1
    print(f"Stories parsed: {len(items)}   by impact: {counts}")
    for it in items[:12]:
        print(f"  [{it['impact'] or '-':6}] {it['id']}  {it['title'][:90]}  (from {it['source'] or '?'})")
    if not items:
        print("WARNING: no stories found.")
        return 1
    return 0


def run_check():
    items = fetch_items()
    if not items:
        print("WARNING: no stories parsed (blocked or layout changed).")
        return 1
    wanted = [it for it in items if it["impact"] in WANTED]
    print(f"Parsed {len(items)} stories, {len(wanted)} red/orange.")
    test_latest = os.getenv("TEST_LATEST", "").lower() == "true"

    seen = set(load_seen())
    pending = [it for it in wanted if it["id"] not in seen]
    if test_latest and not pending:
        pending = wanted[:1]

    pending = list(reversed(pending[:MAX_PER_RUN]))
    clean = []
    for it in pending:
        d = {k: v for k, v in it.items() if not k.startswith("_")}
        d["body"] = extract_full_body(d["url"], d["title"])
        d["title"] = d["body"]
        clean.append(d)

    with open(PENDING_PATH, "w", encoding="utf-8") as f:
        json.dump(clean, f, ensure_ascii=False)
    for it in clean:
        print(f"NEW [{it['impact']}] {it['title'][:100]}")
    set_output("new", "true" if clean else "false")
    return 0


def run_post():
    if not os.path.exists(PENDING_PATH):
        return 0
    with open(PENDING_PATH, encoding="utf-8") as f:
        pending = json.load(f)
    seen = load_seen()
    for it in pending:
        text_to_translate = it.get("body") or it["title"]
        trans = translate(text_to_translate)
        png = render_news(it, trans)
        send_to_news_channel(png, build_caption(it, trans))
        seen.append(it["id"])
        save_seen(seen)
        print("Posted to", NEWS_CHAT_ID, ":", text_to_translate[:80])
    return 0


def run_test():
    item = {
        "id": "0",
        "impact": "High",
        "source": "rba.gov.au",
        "url": "https://www.forexfactory.com/news/1441140",
        "headline": "Statement by the Monetary Policy Board: Monetary Policy Decision",
        "title": "At its meeting today, the Board decided to leave the cash rate target unchanged at 4.85 per cent. Inflation remains elevated and recent data confirm that it is broadly based, reflecting high fuel and other commodity prices affected by the conflict in the Middle East passing into domestic prices.",
        "body": "At its meeting today, the Board decided to leave the cash rate target unchanged at 4.85 per cent. Inflation remains elevated and recent data confirm that it is broadly based, reflecting high fuel and other commodity prices affected by the conflict in the Middle East passing into domestic prices.",
    }
    trans = translate(item["body"])
    with open(os.path.join(HERE, "news_preview.png"), "wb") as f:
        f.write(render_news(item, trans))
    print("Saved news_preview.png")
    print("--- Sample Caption ---")
    print(build_caption(item, trans))
    return 0


if __name__ == "__main__":
    modes = {"--probe": run_probe, "--check": run_check, "--post": run_post, "--test": run_test}
    for flag, fn in modes.items():
        if flag in sys.argv:
            sys.exit(fn())
    print(__doc__)
