#!/usr/bin/env python3
"""
Forex Factory news watcher: new red/orange stories (excluding user comments) ->
Persian translation of title & summary -> image in the SFX theme (EN + FA) ->
Market impact analysis caption -> Telegram channels.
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


def extract_snippet(box, title):
    raw_lines = [ln.strip() for ln in box.get_text("\n", strip=True).splitlines() if ln.strip()]
    clean_parts = []
    for ln in raw_lines:
        if ln == title or title in ln:
            continue
        if ln.startswith("From ") or " ago" in ln or "comment" in ln.lower() or "replies" in ln.lower():
            continue
        if len(ln) > 35:
            clean_parts.append(ln)
    snippet = " ".join(clean_parts).strip()
    return snippet[:380]


def parse_news(html, base="https://www.forexfactory.com/"):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    best = {}
    for a in soup.find_all("a", href=True):
        href = a["href"]
        # Ignore user comments and reply links completely
        if "/comment/" in href.lower() or "#comment" in href.lower():
            continue
        m = STORY_RE.search(href)
        if not m:
            continue
        text = a.get_text(" ", strip=True)
        if len(text) < 12 or "comment" in text.lower():
            continue
        sid = m.group(1)
        if sid not in best or len(text) > len(best[sid][1]):
            best[sid] = (a, text)

    items = []
    for sid, (a, title) in best.items():
        box = a
        while box.parent is not None and box.parent.name not in ("body", "html", "[document]"):
            ids = {STORY_RE.search(x["href"]).group(1)
                   for x in box.parent.find_all("a", href=True)
                   if STORY_RE.search(x["href"]) and "/comment/" not in x["href"].lower()}
            if len(ids) > 1:
                break
            box = box.parent
        src = re.search(r"From\s+([^\s|]+)", box.get_text(" ", strip=True))
        snippet = extract_snippet(box, title)
        items.append({
            "id": sid,
            "title": title,
            "snippet": snippet,
            "url": urldefrag(urljoin(base, a["href"]))[0],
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
def translate(text):
    if not text or not text.strip():
        return ""
    text = text.strip()
    key = os.getenv("ANTHROPIC_API_KEY")
    if key:
        try:
            r = requests.post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                         "content-type": "application/json"},
                json={"model": os.getenv("ANTHROPIC_MODEL", "claude-3-5-haiku-latest"),
                      "max_tokens": 450,
                      "messages": [{"role": "user", "content":
                                    "Translate this forex/financial news into natural, accurate "
                                    "Persian (Farsi) as used by Iranian traders. Keep currency pairs, tickers, "
                                    "names and numbers exactly. Output only the translation.\n\n" + text}]},
                timeout=60)
            r.raise_for_status()
            return r.json()["content"][0]["text"].strip().strip('"')
        except Exception as e:
            print("Claude translation failed:", e)

    try:
        from deep_translator import GoogleTranslator
        res = GoogleTranslator(source="en", target="fa").translate(text[:480])
        if res and res.strip():
            return res.strip()
    except Exception as e:
        print("Google Translate failed, trying fallback:", e)

    try:
        r = requests.get(
            "https://api.mymemory.translated.net/get",
            params={"q": text[:450], "langpair": "en|fa"},
            timeout=15
        ).json()
        t = r.get("responseData", {}).get("translatedText", "").strip()
        if t and "MYMEMORY WARNING" not in t.upper():
            return t
    except Exception as e:
        print("Fallback translation failed:", e)

    return ""


def analyze_market_impact(title, snippet, impact):
    t = (title + " " + (snippet or "")).lower()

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
    if any(k in t for k in ["rba", "australia", "aussie", "aud", "monetary policy board"]):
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

    if any(k in t for k in ["unchanged", "hold", "pause", "steady", "keep rates", "leave the cash rate"]):
        effect = "تثبیت نرخ بهره؛ تمرکز معامله‌گران بر لحن بیانیه و چشم‌انداز تورمی است. در صورت لحن انقباضی (هاوکیش)، ارز مربوطه تقویت می‌شود."
    elif any(k in t for k in ["rate hike", "hawkish", "higher for longer", "inflation rises", "inflation remains elevated", "hotter", "surge", "beat", "stronger", "tighten"]):
        effect = "تقویت احتمالی ارز مربوطه (نگاه انقباضی/هاوکیش) و فشار نزولی مقطعی بر طلا و دارایی‌های پرریسک."
    elif any(k in t for k in ["rate cut", "dovish", "cooling", "slowdown", "weaker", "miss", "drop", "fall", "recession", "stimulus", "ease"]):
        effect = "تضعیف احتمالی ارز مربوطه (نگاه انبساطی/داویش) و حمایت از رشد انس طلا و شاخص‌های سهام."
    elif any(k in t for k in ["war", "attack", "missile", "strike", "conflict", "tension", "sanction", "crisis", "tariff", "emergency", "geopolitical", "middle east", "iran", "israel", "russia", "ukraine", "china"]):
        effect = "افزایش ریسک‌گریزی در بازارها؛ احتمال رشد دارایی‌های امن (طلا، دلار و فرانک) و افزایش نوسانات ناگهانی."
    elif any(k in t for k in ["meeting", "talks", "speech", "testifies", "remarks", "statement", "minute", "decision", "governor", "minister"]):
        effect = "در صورت انتشار سیگنال‌های جدید درباره سیاست‌های پولی یا تجاری، باعث افزایش نوسان و تغییر جهت کوتاه‌مدت در جفت‌ارزهای مرتبط می‌شود."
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


def render_news(item, trans_full):
    W = H = 1080
    pad = 48
    maxw = W - 2 * pad
    tmp = ImageDraw.Draw(Image.new("RGBA", (10, 10)))

    f_en = bot.load_font(bot.BOLD_CANDIDATES, 36)
    f_head = bot.load_font(bot.BOLD_CANDIDATES, 26)
    f_small = bot.load_font(bot.FONT_CANDIDATES, 24)
    en_lines = wrap(tmp, item["title"], f_en, maxw)[:3]
    fs = 38
    while True:
        f_fa = bot.load_font(bot.FONT_CANDIDATES, fs)
        fa_lines = wrap(tmp, trans_full, f_fa, maxw, rtl=True) if trans_full else []
        if len(fa_lines) <= 8 or fs <= 26:
            break
        fs -= 2
    fa_lines = fa_lines[:9]
    lh_en, lh_fa = 48, int(fs * 1.45)

    top = 40
    y_head = top
    y_line1 = y_head + 56
    y_en = y_line1 + 22
    y_line2 = y_en + len(en_lines) * lh_en + 12
    y_fa = y_line2 + 22
    y_src = y_fa + len(fa_lines) * lh_fa + 10
    block_end = y_src + 40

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
        sd.line((0, yy, W, yy), fill=(0, 0, 0, int(185 * (1 - yy / fade_end) ** 1.2)))
    img = Image.alpha_composite(img, scrim)
    d = ImageDraw.Draw(img)

    def T(xy, text, font, fill="white", anchor="la", **kw):
        d.text(xy, text, font=font, fill=fill, anchor=anchor,
               stroke_width=2, stroke_fill=(0, 0, 0, 255), **kw)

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
            T((W - pad, y_fa + i * lh_fa), line, f_fa, (255, 224, 130), "ra",
              direction="rtl", language="fa")
    if item.get("source"):
        T((pad, y_src), f"Source: {item['source']}", f_small, (200, 212, 235))

    out = io.BytesIO()
    img.convert("RGB").save(out, "PNG", optimize=True)
    return out.getvalue()


def build_caption(item, trans_title, trans_snippet=""):
    impact = item.get("impact") or "Medium"
    parts = [f"{EMOJI.get(impact, '🟠')} خبر فوری فارکس ({FA_LABEL.get(impact, '')})"]
    if trans_title:
        parts.append(f"📰 {trans_title}")
    else:
        parts.append(f"📰 {item['title']}")
    if trans_snippet:
        parts.append(f"📝 خلاصه خبر: {trans_snippet}")
    elif item.get("snippet"):
        parts.append(f"📝 {item['snippet']}")
    parts.append(analyze_market_impact(item["title"], item.get("snippet", ""), impact))
    if item.get("source"):
        parts.append(f"منبع: {item['source']}")
    parts.append(item["url"])
    return "\n\n".join(parts)[:1020]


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
    clean = [{k: v for k, v in it.items() if not k.startswith("_")} for it in pending]
    with open(PENDING_PATH, "w", encoding="utf-8") as f:
        json.dump(clean, f, ensure_ascii=False)
    for it in clean:
        print(f"NEW [{it['impact']}] {it['title']}")
    set_output("new", "true" if clean else "false")
    return 0


def run_post():
    if not os.path.exists(PENDING_PATH):
        return 0
    with open(PENDING_PATH, encoding="utf-8") as f:
        pending = json.load(f)
    seen = load_seen()
    for it in pending:
        t_title = translate(it["title"])
        t_snip = translate(it.get("snippet", "")) if it.get("snippet") else ""
        img_fa = f"{t_title} — {t_snip}".strip(" —") if t_title else t_snip
        png = render_news(it, img_fa)
        bot.send_photo(png, build_caption(it, t_title, t_snip))
        seen.append(it["id"])
        save_seen(seen)
        print("Posted:", it["title"])
    return 0


def run_test():
    item = {"id": "0", "impact": "High", "source": "rba.gov.au",
            "url": "https://www.forexfactory.com/news/0",
            "title": "Statement by the Monetary Policy Board: Monetary Policy Decision",
            "snippet": "At its meeting today, the Board decided to leave the cash rate target unchanged at 4.85 per cent."}
    t_title = translate(item["title"]) or "بیانیه هیئت سیاست پولی: تصمیم سیاست پولی"
    t_snip = translate(item["snippet"]) or "هیئت مدیره در نشست امروز تصمیم گرفت نرخ بهره نقدی را بدون تغییر در سطح ۴.۸۵ درصد نگه دارد."
    with open(os.path.join(HERE, "news_preview.png"), "wb") as f:
        f.write(render_news(item, f"{t_title} — {t_snip}"))
    print("Saved news_preview.png")
    print("--- Sample Caption ---")
    print(build_caption(item, t_title, t_snip))
    return 0


if __name__ == "__main__":
    modes = {"--probe": run_probe, "--check": run_check, "--post": run_post, "--test": run_test}
    for flag, fn in modes.items():
        if flag in sys.argv:
            sys.exit(fn())
    print(__doc__)
