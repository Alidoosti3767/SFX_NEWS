#!/usr/bin/env python3
"""
Nightly USD high/medium-impact news image -> Telegram channel + Auto Cron-job scheduler.
"""
import io
import os
import sys
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from PIL import Image, ImageDraw, ImageFont

try:
    from deep_translator import GoogleTranslator
except ImportError:
    GoogleTranslator = None

BOT_TOKEN = os.getenv("BOT_TOKEN", "8999597230:AAGA3kpPitse-28kuWWTwlPW-9yLL0zkQ2Q")
CHAT_ID = os.getenv("CHAT_ID", "@signal_sfx")
TZ_NAME = os.getenv("TZ_NAME", "Asia/Tehran")
DAY_OFFSET = int(os.getenv("DAY_OFFSET", "1"))
CF_WORKER_URL = os.getenv("CF_WORKER_URL", "").strip().rstrip("/")
CURRENCY = "USD"
IMPACTS = {"High": (214, 48, 49), "Medium": (240, 140, 30)}

HERE = os.path.dirname(os.path.abspath(__file__))
BG_PATH = os.path.join(HERE, "bg.png")
FEED_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"

FONT_CANDIDATES = [
    os.getenv("FONT_PATH", ""),
    os.path.join(HERE, "font.ttf"),
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
]
BOLD_CANDIDATES = [
    os.getenv("FONT_BOLD_PATH", ""),
    os.path.join(HERE, "font-bold.ttf"),
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
]

def load_font(cands, size):
    for p in cands:
        if p and os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()

# ---------------------------------------------------------------- data
def fetch_events(day):
    """Return USD High/Medium events for the given date (in TZ_NAME)."""
    tz = ZoneInfo(TZ_NAME)
    data = None
    urls = [f"{CF_WORKER_URL}?feed=1", FEED_URL] if CF_WORKER_URL else [FEED_URL]

    for attempt in range(4):
        target = urls[attempt % len(urls)]
        try:
            r = requests.get(target, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
            if r.status_code == 200:
                data = r.json()
                break
            else:
                print(f"Attempt {attempt + 1} returned status {r.status_code}")
        except Exception as e:
            print(f"Fetch attempt {attempt + 1} failed: {e}")
        time.sleep(5 * (attempt + 1))

    if data is None:
        raise RuntimeError("Could not fetch calendar feed (rate limited or blocked)")

    out = []
    for e in data:
        if e.get("country") != CURRENCY or e.get("impact") not in IMPACTS:
            continue
        dt = datetime.fromisoformat(e["date"]).astimezone(tz)
        if dt.date() != day:
            continue
        out.append({
            "dt": dt,
            "title": e.get("title", ""),
            "impact": e["impact"],
            "forecast": e.get("forecast") or "",
            "previous": e.get("previous") or "",
        })
    out.sort(key=lambda x: x["dt"])
    return out

def sample_events(day):
    tz = ZoneInfo(TZ_NAME)
    mk = lambda h, m: datetime(day.year, day.month, day.day, h, m, tzinfo=tz)
    return [
        {"dt": mk(14, 30), "title": "Core PCE Price Index m/m", "impact": "High", "forecast": "0.2%", "previous": "0.3%"},
        {"dt": mk(14, 30), "title": "FOMC Economic Projections", "impact": "High", "forecast": "", "previous": ""},
        {"dt": mk(16, 0), "title": "ISM Services PMI", "impact": "Medium", "forecast": "54.6", "previous": "54.5"},
        {"dt": mk(16, 0), "title": "Fed Chair Powell Speaks", "impact": "High", "forecast": "", "previous": ""},
    ]

# ---------------------------------------------------------------- meanings
MEANINGS = {
    "fomc economic projections": "پیش‌بینی‌های اقتصادی فدرال‌رزرو",
    "core pce price index m/m": "شاخص تورم PCE؛ معیار اصلی تورم فدرال‌رزرو",
    "pce price index y/y": "شاخص قیمت مخارج مصرفی (تورم سالانه)",
    "non-farm employment change": "تغییر اشتغال غیرکشاورزی (NFP)",
    "adp non-farm employment change": "تغییر اشتغال بخش خصوصی (ADP)",
    "unemployment rate": "نرخ بیکاری آمریکا",
    "average hourly earnings m/m": "رشد دستمزد ساعتی",
    "cpi m/m": "شاخص قیمت مصرف‌کننده (تورم ماهانه)",
    "cpi y/y": "شاخص قیمت مصرف‌کننده (تورم سالانه)",
    "core cpi m/m": "تورم پایه (بدون غذا و انرژی)",
    "ppi m/m": "شاخص قیمت تولیدکننده",
    "core ppi m/m": "شاخص قیمت تولیدکننده (بدون غذا و انرژی)",
    "federal funds rate": "اعلام نرخ بهره فدرال‌رزرو",
    "fomc statement": "بیانیه سیاست پولی فدرال‌رزرو",
    "fomc meeting minutes": "صورتجلسه نشست فدرال‌رزرو",
    "fomc press conference": "کنفرانس خبری رئیس فدرال‌رزرو",
    "ism services pmi": "شاخص مدیران خرید بخش خدمات",
    "ism manufacturing pmi": "شاخص مدیران خرید بخش تولید",
    "unemployment claims": "آمار هفتگی درخواست بیمه بیکاری",
    "retail sales m/m": "فروش خرده‌فروشی (قدرت خرید مردم)",
    "core retail sales m/m": "فروش خرده‌فروشی (بدون خودرو)",
    "advance gdp q/q": "رشد اقتصادی (GDP) – برآورد اولیه",
    "prelim gdp q/q": "رشد اقتصادی (GDP) – برآورد دوم",
    "final gdp q/q": "رشد اقتصادی (GDP) – برآورد نهایی",
    "jolts job openings": "تعداد فرصت‌های شغلی خالی",
    "prelim uom consumer sentiment": "شاخص اعتماد مصرف‌کننده (میشیگان)",
    "prelim uom inflation expectations": "انتظارات تورمی مصرف‌کنندگان (میشیگان)",
    "revised uom inflation expectations": "انتظارات تورمی مصرف‌کنندگان (میشیگان) – نهایی",
    "revised uom consumer sentiment": "اعتماد مصرف‌کننده (میشیگان) – نهایی",
    "cb consumer confidence": "شاخص اعتماد مصرف‌کننده (کنفرانس‌بورد)",
    "durable goods orders m/m": "سفارش کالاهای بادوام",
    "core durable goods orders m/m": "سفارش کالاهای بادوام (بدون حمل‌ونقل)",
    "crude oil inventories": "ذخایر نفت خام آمریکا",
    "building permits": "تعداد پروانه‌های ساخت مسکن",
    "housing starts": "تعداد شروع ساخت‌وساز مسکن",
    "existing home sales": "فروش مسکن موجود",
    "new home sales": "فروش مسکن نوساز",
    "trade balance": "تراز تجاری آمریکا",
    "empire state manufacturing index": "شاخص تولید منطقه نیویورک",
    "philly fed manufacturing index": "شاخص تولید منطقه فیلادلفیا",
}
KEYWORD_MEANINGS = [
    ("fed chair", "سخنرانی رئیس فدرال‌رزرو؛ احتمال نوسان شدید"),
    ("fomc member", "سخنرانی عضو فدرال‌رزرو"),
    ("president", "سخنرانی رئیس‌جمهور آمریکا"),
    ("speaks", "سخنرانی؛ احتمال نوسان بازار"),
    ("gdp", "رشد اقتصادی (GDP)"),
    ("pmi", "شاخص مدیران خرید"),
    ("cpi", "شاخص قیمت مصرف‌کننده (تورم)"),
    ("claims", "آمار درخواست بیمه بیکاری"),
]

_TRANSLATION_CACHE = {}

def _auto_translate_event(title: str) -> str:
    clean_title = title.strip()
    if not clean_title:
        return ""
    if clean_title in _TRANSLATION_CACHE:
        return _TRANSLATION_CACHE[clean_title]

    prep = (clean_title
            .replace(" m/m", " (ماهانه)")
            .replace(" q/q", " (فصلی)")
            .replace(" y/y", " (سالانه)"))

    translated = ""
    if GoogleTranslator is not None:
        try:
            res = GoogleTranslator(source="en", target="fa").translate(prep)
            if res and res.strip():
                translated = res.strip()
        except Exception as e:
            print(f"GoogleTranslator failed for '{title}': {e}")

    if not translated:
        try:
            r = requests.get(
                "https://api.mymemory.translated.net/get",
                params={"q": prep[:450], "langpair": "en|fa"},
                timeout=12,
            ).json()
            res = r.get("responseData", {}).get("translatedText", "").strip()
            if res and "MYMEMORY WARNING" not in res.upper():
                translated = res
        except Exception as e:
            print(f"MyMemory fallback failed for '{title}': {e}")

    if translated:
        translated = translated.replace("فدرال رزرو", "فدرال‌رزرو")
        _TRANSLATION_CACHE[clean_title] = translated
    return translated

def meaning_for(title):
    t = title.strip().lower()
    if t in MEANINGS:
        return MEANINGS[t]
    for key, text in KEYWORD_MEANINGS:
        if key in t:
            return text
    return _auto_translate_event(title)

# ---------------------------------------------------------------- render
def rounded_icon(draw, x, y, color, size=26):
    draw.rounded_rectangle((x, y, x + size, y + size - 4), radius=5, fill=color)
    draw.rectangle((x + 3, y - 3, x + 12, y + 2), fill=color)

def render(events, day):
    W = H = 1080
    pad = 40
    head_h, row_h = 50, 84

    bg = Image.open(BG_PATH).convert("RGB")
    s = max(W / bg.width, H / bg.height)
    bg = bg.resize((int(bg.width * s) + 1, int(bg.height * s) + 1), Image.LANCZOS)
    bg = bg.crop(((bg.width - W) // 2, (bg.height - H) // 2,
                  (bg.width - W) // 2 + W, (bg.height - H) // 2 + H))
    img = bg.convert("RGBA")

    left, right = pad, W - pad
    top = 40
    n = max(len(events), 1)
    block_h = 56 + head_h + row_h * n

    scrim = Image.new("RGBA", img.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(scrim)
    fade_end = min(H, top + block_h + 80)
    for yy in range(fade_end):
        a = int(150 * (1 - yy / fade_end) ** 1.3)
        sd.line((0, yy, W, yy), fill=(0, 0, 0, a))
    img = Image.alpha_composite(img, scrim)
    d = ImageDraw.Draw(img)

    f_title = load_font(BOLD_CANDIDATES, 32)
    f_head = load_font(FONT_CANDIDATES, 21)
    f_row = load_font(FONT_CANDIDATES, 25)
    f_rowb = load_font(BOLD_CANDIDATES, 25)
    f_event = load_font(BOLD_CANDIDATES, 23)

    def T(xy, text, font, fill="white", anchor="lm"):
        d.text(xy, text, font=font, fill=fill, anchor=anchor,
               stroke_width=2, stroke_fill=(0, 0, 0, 255))

    title = f"{day.strftime('%a')}: {day.strftime('%b')} {day.day}"
    T((left, top + 24), title, f_title)
    T((right, top + 24), f"USD  •  High / Medium  •  {TZ_NAME}", f_head, (225, 232, 245), "rm")

    cx = {"time": left, "cur": left + 120, "imp": left + 270,
          "event": left + 370, "fc": right - 170, "prev": right - 30}
    hy = top + 56 + head_h // 2
    d.line((left, top + 56, right, top + 56), fill=(255, 255, 255, 170), width=2)
    for key, label, anc in [("time", "Time", "lm"), ("cur", "Currency", "lm"), ("imp", "Impact", "lm"),
                            ("event", "Event", "lm"), ("fc", "Forecast", "rm"), ("prev", "Previous", "rm")]:
        T((cx[key], hy), label, f_head, (200, 212, 235), anc)
    d.line((left, top + 56 + head_h, right, top + 56 + head_h), fill=(255, 255, 255, 170), width=2)

    y0 = top + 56 + head_h
    if not events:
        T(((left + right) // 2, y0 + row_h // 2), "No high/medium impact USD news", f_row, "white", "mm")
    for i, e in enumerate(events):
        y = y0 + i * row_h
        cy = y + row_h // 2
        if i:
            d.line((left, y, right, y), fill=(255, 255, 255, 70), width=1)
        T((cx["time"], cy), e["dt"].strftime("%H:%M"), f_rowb)
        T((cx["cur"], cy), CURRENCY, f_row)
        rounded_icon(d, cx["imp"] + 6, cy - 12, IMPACTS[e["impact"]])
        title_txt = e["title"]
        max_w = cx["fc"] - 90 - cx["event"]
        efs = 23
        f_event = load_font(BOLD_CANDIDATES, efs)
        while d.textlength(title_txt, font=f_event) > max_w and efs > 15:
            efs -= 1
            f_event = load_font(BOLD_CANDIDATES, efs)
        mean = meaning_for(e["title"])
        if mean:
            T((cx["event"], cy - 14), title_txt, f_event)
            fs = 20
            while fs > 13:
                fm = load_font(FONT_CANDIDATES, fs)
                if d.textlength(mean, font=fm, direction="rtl", language="fa") <= max_w:
                    break
                fs -= 1
            d.text((cx["event"], cy + 18), mean, font=fm, fill=(255, 224, 130),
                   anchor="lm", direction="rtl", language="fa",
                   stroke_width=2, stroke_fill=(0, 0, 0, 255))
        else:
            T((cx["event"], cy), title_txt, f_event)
        T((cx["fc"], cy), e["forecast"], f_row, "white", "rm")
        T((cx["prev"], cy), e["previous"], f_row, "white", "rm")

    out = io.BytesIO()
    img.convert("RGB").save(out, "PNG", optimize=True)
    return out.getvalue()

# ---------------------------------------------------------------- telegram & cron-job
def send_photo(png, caption):
    r = requests.post(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto",
        data={"chat_id": CHAT_ID, "caption": caption},
        files={"photo": ("news.png", png, "image/png")},
        timeout=60,
    )
    r.raise_for_status()

def sync_cronjob_schedule(events, day):
    """تنظیم خودکار cron-job.org برای اجرای دقیق ۳۰ و ۵۵ ثانیه بعد از هر خبر فردا"""
    api_key = os.getenv("CRONJOB_API_KEY", "").strip()
    job_id = os.getenv("CRONJOB_ID", "").strip()
    if not api_key or not job_id:
        print("CRONJOB_API_KEY or CRONJOB_ID not set; skipping cron-job sync.")
        return

    hours = sorted({e["dt"].hour for e in events})
    minutes = sorted({e["dt"].minute for e in events})

    if not hours:
        payload = {"job": {"enabled": False}}
    else:
        payload = {
            "job": {
                "enabled": True,
                "schedule": {
                    "timezone": TZ_NAME,
                    "expiresAt": 0,
                    "hours": hours,
                    "mdays": [day.day],
                    "minutes": minutes,
                    "months": [day.month],
                    "wdays": [-1],
                    "seconds": [30, 55],
                },
            }
        }

    try:
        r = requests.patch(
            f"https://api.cron-job.org/jobs/{job_id}",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=20,
        )
        r.raise_for_status()
        print(f"Cron-job synced for {day}: hours={hours}, mins={minutes}, secs=[30, 55]")
    except Exception as ex:
        print("Failed to update cron-job:", ex)

def main():
    tz = ZoneInfo(TZ_NAME)
    if "--date" in sys.argv:
        y, m, d_ = map(int, sys.argv[sys.argv.index("--date") + 1].split("-"))
        day = datetime(y, m, d_).date()
    else:
        day = (datetime.now(tz) + timedelta(days=DAY_OFFSET)).date()

    if "--test" in sys.argv:
        events = sample_events(day)
    else:
        events = fetch_events(day)
        print(f"Events found on {day} ({TZ_NAME}):")
        for e in events:
            print(f"  {e['dt']:%H:%M}  {e['impact']:<6}  {e['title']}  "
                  f"forecast={e['forecast'] or '-'}  previous={e['previous'] or '-'}")
        sync_cronjob_schedule(events, day)
        if not events:
            print(f"No USD high/medium news on {day}; nothing posted.")
            return

    png = render(events, day)
    if "--test" in sys.argv or "--dry" in sys.argv:
        with open(os.path.join(HERE, "out.png"), "wb") as f:
            f.write(png)
        print("Saved out.png")
        return

    caption = f"📅 USD high/medium impact news – {day.strftime('%A, %b %d')}"
    send_photo(png, caption)
    print("Posted.")

if __name__ == "__main__":
    main()
