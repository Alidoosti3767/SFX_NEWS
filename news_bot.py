#!/usr/bin/env python3
"""
Forex Factory news watcher: new red/orange stories -> Full news body extraction ->
Persian translation + Market impact analysis -> image in the SFX theme -> Telegram channel.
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
PAGES = ["https://www.forexfactory.com/news"]
MAX_PER_RUN = int(os.getenv("MAX_PER_RUN", "5"))
WANTED = ("High", "Medium")
STORY_RE = re.compile(r"/news/(\d+)")
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-US,en;q=0.9",
}
FA_LABEL = {"High": "اهمیت بالا", "Medium": "اهمیت متوسط"}
EMOJI = {"High": "🔴", "Medium": "🟠"}


# ------------------------------------------------------------ fetch + parse
def fetch_html(url):
    print(f"[news_bot] Opening URL: {url}", flush=True)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(
            channel="chrome",
            headless=False,
            args=["--disable-blink-features=AutomationControlled"]
        )
        page = browser.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        for _ in range(15):
            page.wait_for_timeout(1000)
            html = page.content()
            if "Just a moment" not in html[:5000] and "cf-chl" not in html[:5000]:
                break
        browser.close()
    if "Just a moment" in html[:5000] or "cf-chl" in html[:5000]:
        raise RuntimeError(f"Blocked by Cloudflare when fetching {url}")
    return html


def extract_full_body(story_url, fallback_text=""):
    """Open the individual news article page and extract the actual news body text."""
    try:
        html = fetch_html(story_url)
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")

        for sel in [
            ".news__copy",
            ".story__copy",
            "[class*='news__body']",
            "[class*='story__body']",
            "[class*='article__body']",
            ".flexBox__content",
        ]:
            el = soup.select_one(sel)
            if el:
                txt = el.get_text(" ", strip=True)
                txt = re.sub(r"\s+", " ", txt).strip()
                if len(txt) >= 35:
                    return txt[:650]

        paragraphs = []
        for p in soup.find_all("p"):
            t = re.sub(r"\s+", " ", p.get_text(" ", strip=True)).strip()
            if len(t) >= 40 and not any(
                bad in t.lower()
                for bad in ["cookie", "forex factory", "terms of service", "privacy policy", "subscribe"]
            ):
                paragraphs.append(t)
        if paragraphs:
            joined = " ".join(paragraphs[:3])
            return joined[:650]
    except Exception as e:
        print(f"[news_bot] Full body fetch fallback ({e})", flush=True)
    return fallback_text


_IMPACT_PATTERNS = {
    "High": [r"(?:impact|icon|flag)[a-z0-9_-]*?[-_](?:red|high)(?![a-z0-9])",
             r"impact\W{1,3}(?:red|high)(?![a-z0-9])", r"high impact"],
    "Medium": [r"(?:impact|icon|flag)[a-z0-9_-]*?[-_](?:orange|ora|medium)(?![a-z0-9])",
               r"impact\W{1,3}(?:orange|medium)(?![a-z0-9])", r"medium impact"],
    "Low": [r"(?:impact|icon|flag)[a-z0-9_-]*?[-_](?:yellow|yel|low)(?![a-z0-9])",
            r"impact\W{1,3}(?:yellow|low)(?![a-z0-9])", r"low impact"],
}


def classify(html):
    h = html.lower()
    for level in ("High", "Medium", "Low"):
        if any(re.search(p, h) for p in _IMPACT_PATTERNS[level]):
            return level
    return None


def parse_news(html, base="https://www.forexfactory.com/"):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    best = {}
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "/comment" in href.lower() or "#comment" in href.lower():
            continue
        m = STORY_RE.search(href)
        if not m:
            continue
        text = re.sub(r"\s+", " ", a.get_text(" ", strip=True)).strip()
        if not text or re.match(r"^\d+\s+comments?$", text, re.I):
            continue
        sid = m.group(1)
        if sid not in best or len(text) > len(best[sid][1]):
            best[sid] = (a, text)

    items = []
    for sid, (a, title) in best.items():
        if len(title) < 12:
            continue
        box = a
        while box.parent is not None and box.parent.name not in ("body", "html", "[document]"):
            ids = {STORY_RE.search(x["href"]).group(1)
                   for x in box.parent.find_all("a", href=True)
                   if STORY_RE.search(x["href"]) and "/comment" not in x["href"].lower()}
            if len(ids) > 1:
                break
            box = box.parent

        box_text = re.sub(r"\s+", " ", box.get_text(" ", strip=True)).strip()
        src = re.search(r"From\s+([^\s|]+)", box_text)

        snippet = ""
        for p in box.find_all(["p", "div", "span"]):
            st = re.sub(r"\s+", " ", p.get_text(" ", strip=True)).strip()
            if len(st) > len(title) + 25 and title in st:
                rem = st.replace(title, "", 1).strip(" |-•:")
                rem = re.sub(r"^From\s+\S+\s*\|?\s*\d+\s*(?:min|hr|day)s?\s*ago\s*(?:\|\s*\d+\s*comments?)?", "", rem, flags=re.I).strip()
                if len(rem) >= 30:
                    snippet = rem[:650]
                    break

        story_url = urldefrag(urljoin(base, a["href"]))[0]
        items.append({
            "id": sid,
            "title": title,
            "snippet": snippet,
            "body": snippet or title,
            "url": story_url,
            "source": src.group(1) if src else "",
            "impact": classify(str(box)),
            "_box": str(box)[:1200],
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
def _translate_chunk(chunk):
    chunk = chunk.strip()
    if not chunk:
        return ""
    try:
        from deep_translator import GoogleTranslator
        res = GoogleTranslator(source="en", target="fa").translate(chunk)
        if res and res.strip():
            return res.strip()
    except Exception as e:
        print("Google Translate chunk failed:", e)
    try:
        r = requests.get(
            "https://api.mymemory.translated.net/get",
            params={"q": chunk[:450], "langpair": "en|fa"},
            timeout=20,
        ).json()
        t = r.get("responseData", {}).get("translatedText", "").strip()
        if t and "MYMEMORY WARNING" not in t.upper():
            return t
    except Exception as e:
        print("MyMemory Translate chunk failed:", e)
    return ""


def translate(text):
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text:
        return ""
    key = os.getenv("ANTHROPIC_API_KEY")
    if key:
        try:
            r = requests.post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                         "content-type": "application/json"},
                json={"model": os.getenv("ANTHROPIC_MODEL", "claude-3-5-haiku-latest"),
                      "max_tokens": 600,
                      "messages": [{"role": "user", "content":
                                    "Translate this forex/financial news text into natural, accurate "
                                    "Persian (Farsi) as used by Iranian traders. Keep currency pairs, tickers, "
                                    "names and numbers exactly. Output only the translation.\n\n" + text}]},
                timeout=60)
            r.raise_for_status()
            return r.json()["content"][0]["text"].strip().strip('"')
        except Exception as e:
            print("Claude translation failed, using fallback translators:", e)

    if len(text) <= 420:
        return _translate_chunk(text)
    sentences = re.split(r"(?<=[.!?])\s+", text)
    out, cur = [], ""
    for s in sentences:
        if len(cur) + len(s) + 1 <= 420:
            cur = (cur + " " + s).strip()
        else:
            if cur:
                out.append(_translate_chunk(cur))
            cur = s[:420]
    if cur:
        out.append(_translate_chunk(cur))
    return " ".join(x for x in out if x).strip()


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
    if any(k in t for k in ["rba", "australia", "aussie", "aud", "bullock"]):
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

    if any(k in t for k in ["rate hike", "hawkish", "higher for longer", "inflation remains elevated", "inflation rises", "hotter", "surge", "beat", "stronger", "tighten", "restrictive"]):
        effect = "تقویت احتمالی ارز مربوطه (نگاه انقباضی/هاوکیش) و فشار نزولی مقطعی بر طلا و دارایی‌های پرریسک."
    elif any(k in t for k in ["rate cut", "dovish", "cooling", "slowdown", "weaker", "miss", "drop", "fall", "recession", "stimulus", "ease", "unchanged"]):
        effect = "تضعیف احتمالی یا نوسان دوطرفه ارز مربوطه (نگاه محتاطانه/انبساطی) و حمایت از انس طلا و دارایی‌های پرریسک."
    elif any(k in t for k in ["war", "attack", "missile", "strike", "conflict", "tension", "sanction", "crisis", "tariff", "emergency", "geopolitical", "middle east", "iran", "israel", "russia", "ukraine", "china"]):
        effect = "افزایش ریسک‌گریزی در بازارها؛ احتمال رشد دارایی‌های امن (طلا، دلار و فرانک) و افزایش نوسانات ناگهانی."
    elif any(k in t for k in ["meeting", "talks", "speech", "testifies", "remarks", "statement", "minute", "decision", "governor", "minister", "board"]):
        effect = "در صورت انتشار سیگنال‌های جدید درباره سیاست‌های پولی یا نرخ بهره، باعث افزایش نوسان و تغییر جهت کوتاه‌مدت در جفت‌ارزهای مرتبط می‌شود."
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

    body_en = (item.get("body") or item.get("snippet") or item["title"]).strip()
    if len(body_en) > 360:
        body_en = body_en[:357].rsplit(" ", 1)[0] + "..."

    body_fa = (trans or "").strip()
    if len(body_fa) > 420:
        body_fa = body_fa[:417].rsplit(" ", 1)[0] + "..."

    f_head = bot.load_font(bot.BOLD_CANDIDATES, 25)
    f_small = bot.load_font(bot.FONT_CANDIDATES, 22)

    en_size = 31 if len(body_en) > 180 else 36
    f_en = bot.load_font(bot.BOLD_CANDIDATES, en_size)
    en_lines = wrap(tmp, body_en, f_en, maxw)[:6]
    lh_en = int(en_size * 1.35)

    fs = 34 if len(body_fa) > 200 else 40
    while True:
        f_fa = bot.load_font(bot.FONT_CANDIDATES, fs)
        fa_lines = wrap(tmp, body_fa, f_fa, maxw, rtl=True) if body_fa else []
        if len(fa_lines) <= 7 or fs <= 24:
            break
        fs -= 2
    fa_lines = fa_lines[:7]
    lh_fa = int(fs * 1.48)

    top = 38
    y_head = top
    y_line1 = y_head + 54
    y_en = y_line1 + 20
    y_line2 = y_en + len(en_lines) * lh_en + 12
    y_fa = y_line2 + 20
    y_src = y_fa + len(fa_lines) * lh_fa + 8
    block_end = y_src + 36

    bg = Image.open(bot.BG_PATH).convert("RGB")
    s = max(W / bg.width, H / bg.height)
    bg = bg.resize((int(bg.width * s) + 1, int(bg.height * s) + 1), Image.LANCZOS)
    bg = bg.crop(((bg.width - W) // 2, (bg.height - H) // 2,
                  (bg.width - W) // 2 + W, (bg.height - H) // 2 + H))
    img = bg.convert("RGBA")

    scrim = Image.new("RGBA", img.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(scrim)
    fade_end = min(H, block_end + 120)
    for yy in range(fade_end):
        sd.line((0, yy, W, yy), fill=(0, 0, 0, int(185 * (1 - yy / fade_end) ** 1.15)))
    img = Image.alpha_composite(img, scrim)
    d = ImageDraw.Draw(img)

    def T(xy, text, font, fill="white", anchor="la", **kw):
        d.text(xy, text, font=font, fill=fill, anchor=anchor,
               stroke_width=2, stroke_fill=(0, 0, 0, 255), **kw)

    impact = item.get("impact") or "Medium"
    bot.rounded_icon(d, pad, y_head + 12, bot.IMPACTS.get(impact, bot.IMPACTS["Medium"]), size=28)
    T((pad + 40, y_head + 26), f"BREAKING NEWS  •  {impact.upper()} IMPACT", f_head, anchor="lm")
    now = datetime.now(ZoneInfo(bot.TZ_NAME))
    T((W - pad, y_head + 26), now.strftime("%H:%M  •  %b %d"), f_small, (220, 228, 245), "rm")
    d.line((pad, y_line1, W - pad, y_line1), fill=(255, 255, 255, 170), width=2)

    for i, line in enumerate(en_lines):
        T((pad, y_en + i * lh_en), line, f_en)
    if fa_lines:
        d.line((pad, y_line2, W - pad, y_line2), fill=(255, 255, 255, 100), width=1)
        for i, line in enumerate(fa_lines):
            T((W - pad, y_fa + i * lh_fa), line, f_fa, (255, 224, 130), "ra",
              direction="rtl", language="fa")
    if item.get("source"):
        T((pad, y_src), f"Source: {item['source']}", f_small, (200, 212, 235))

    out = io.BytesIO()
    img.convert("RGB").save(out, "PNG", optimize=True)
    return out.getvalue()


def build_caption(item, trans):
    impact = item.get("impact") or "Medium"
    body_en = (item.get("body") or item.get("snippet") or item["title"]).strip()
    parts = [f"{EMOJI.get(impact, '🟠')} خبر فوری فارکس ({FA_LABEL.get(impact, '')})"]
    if trans:
        parts.append(f"📰 {trans}")
    else:
        parts.append(f"📰 {body_en}")
    parts.append(analyze_market_impact(item["title"] + " " + body_en, impact))
    if item.get("source"):
        parts.append(f"منبع: {item['source']}")
    parts.append(item["url"])
    return "\n\n".join(parts)[:1000]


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
        item_copy = {k: v for k, v in it.items() if not k.startswith("_")}
        if len(item_copy.get("snippet", "")) < 40:
            full_text = extract_full_body(item_copy["url"], fallback_text=item_copy["title"])
            item_copy["body"] = full_text
        else:
            item_copy["body"] = item_copy["snippet"]
        clean.append(item_copy)

    with open(PENDING_PATH, "w", encoding="utf-8") as f:
        json.dump(clean, f, ensure_ascii=False)
    for it in clean:
        print(f"NEW [{it['impact']}] {it['body'][:120]}...")
    set_output("new", "true" if clean else "false")
    return 0


def run_post():
    if not os.path.exists(PENDING_PATH):
        return 0
    with open(PENDING_PATH, encoding="utf-8") as f:
        pending = json.load(f)
    seen = load_seen()
    for it in pending:
        body_en = (it.get("body") or it.get("snippet") or it["title"]).strip()
        trans = translate(body_en)
        png = render_news(it, trans)
        bot.send_photo(png, build_caption(it, trans))
        seen.append(it["id"])
        save_seen(seen)
        print("Posted:", body_en[:100])
    return 0


def run_test():
    body_sample = (
        "At its meeting today, the Board decided to leave the cash rate target unchanged at 4.85 per cent. "
        "Inflation remains elevated and recent data confirm that it is broadly based, reflecting high fuel "
        "and other commodity prices affected by the conflict in the Middle East passing into domestic prices."
    )
    item = {
        "id": "0",
        "impact": "High",
        "source": "rba.gov.au",
        "url": "https://www.forexfactory.com/news/0",
        "title": "Statement by the Monetary Policy Board: Monetary Policy Decision",
        "snippet": body_sample,
        "body": body_sample,
    }
    trans = translate(body_sample)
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
