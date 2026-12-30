#!/usr/bin/env python3
import base64
import html
import io
import json
import os
import re
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup, NavigableString, Tag
from PIL import Image, ImageDraw

import bot

HERE = bot.HERE
SEEN_TG_PATH = os.path.join(HERE, "seen_tg.json")
DIGEST_FONT_PATH = os.path.join(HERE, "digest_font.ttf")
CUSTOM_BG_PATH = os.path.join(HERE, "bg_digest (2).png")
SOURCE_CHANNEL = os.getenv("SOURCE_TG_CHANNEL", "UtoFx").strip().lstrip("@")
TARGET_CHAT_ID = "@News_Sfx"
FOOTER_TAGS = "\n\n🆔 @Signal_sfx\n🆔 @News_Sfx"

CF_WORKER_URL = os.getenv("CF_WORKER_URL", "").strip().rstrip("/")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()

MIN_INTERVAL_SECONDS = (3 * 3600) - 300
MAX_ALBUM_SIZE = 10

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
    "Accept-Language": "fa-IR,fa;q=0.9,en-US;q=0.8,en;q=0.7",
}

TG_BASE = "https://t." + "me/"

PROMO_LINE_PATTERNS = [
    r"utofx", r"utotimes", r"uto\s*fx", r"یوتو\s*فاکس", r"یوتو\s*فارکس", r"یوتو\s*تایمز",
    r"t\.me/", r"telegram\.me/", r"@[a-z0-9_]{3,}",
    r"عضویت در کانال", r"لینک کانال", r"کانال تلگرام ما", r"همراه ما باشید",
    r"ثبت[\s‌]*نام", r"بونوس", r"کد معرف", r"کش[\s‌]*بک", r"بروکر"
]

SINGLE_POST_MARKUP = json.dumps({
    "inline_keyboard": [
        [{"text": "🚀سیگنال رایگان | ترید فارکس🚀", "url": f"{TG_BASE}Signal_sfx"}],
        [{"text": "🟡 (SFX) سیگنال و تحلیل لحظه‌ای انس طلا 🟡", "url": f"{TG_BASE}News_Sfx"}],
    ]
}, ensure_ascii=False)


def load_seen_tg_data():
    try:
        with open(SEEN_TG_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except (FileNotFoundError, ValueError):
        data = {}
    return data.get("ids", []), float(data.get("last_album_ts", 0))


def save_seen_tg(ids, last_album_ts):
    with open(SEEN_TG_PATH, "w", encoding="utf-8") as f:
        json.dump(
            {
                "ids": ids[-600:],
                "last_album_ts": last_album_ts,
            },
            f,
            ensure_ascii=False,
            indent=2,
        )


def clean_brand_and_links(text: str) -> str:
    text = re.sub(r"یوتو\s*(?:کست|فارکس|فاکس|تایمز)(?:\s*\.\.\.)?", "اس اف ایکس نیوز", text, flags=re.IGNORECASE)
    text = re.sub(r"\bUto\s*(?:Fx|Times)\b", "اس اف ایکس نیوز", text, flags=re.IGNORECASE)
    text = re.sub(r"@[A-Za-z0-9_]{3,}", "", text)
    text = re.sub(r"(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me|telegram\.dog)/\S+", "", text, flags=re.IGNORECASE)
    return text


def element_to_tg_html(node) -> str:
    if isinstance(node, NavigableString):
        return html.escape(clean_brand_and_links(str(node)), quote=False)
    if not isinstance(node, Tag):
        return ""
    name = node.name.lower()
    if name == "br":
        return "\n"
    if name == "i" and "emoji" in (node.get("class") or []):
        return html.escape(node.get_text(), quote=False)

    if name == "a":
        href = (node.get("href") or "").lower()
        link_text = node.get_text(" ", strip=True)
        if any(bad in href for bad in ("t.me", "telegram.me", "utofx", "utotimes", "ref=", "aff=", "register", "signup", "bonus")):
            return ""
        cleaned_link_txt = clean_brand_and_links(link_text).strip()
        return html.escape(cleaned_link_txt, quote=False) if cleaned_link_txt else ""

    children_html = "".join(element_to_tg_html(child) for child in node.children)
    if name in ("b", "strong"):
        return f"<b>{children_html}</b>" if children_html.strip() else children_html
    if name in ("i", "em"):
        return f"<i>{children_html}</i>" if children_html.strip() else children_html
    if name in ("u", "ins"):
        return f"<u>{children_html}</u>" if children_html.strip() else children_html
    if name in ("s", "strike", "del"):
        return f"<s>{children_html}</s>" if children_html.strip() else children_html
    if name in ("code", "pre"):
        return f"<code>{children_html}</code>" if children_html.strip() else children_html
    if name == "blockquote":
        inner = children_html.strip()
        return f"<blockquote>{inner}</blockquote>" if inner else ""
    return children_html


def format_message_html(text_el) -> str:
    if not text_el:
        return ""
    raw_html = element_to_tg_html(text_el)
    lines = [line.strip() for line in raw_html.splitlines()]

    filtered_lines = []
    for ln in lines:
        plain_ln = BeautifulSoup(ln, "html.parser").get_text().strip()
        if "اس اف ایکس نیوز" in plain_ln and "🎙" in plain_ln:
            filtered_lines.append("| 🎙 اس اف ایکس نیوز")
            continue
        if plain_ln and any(re.search(pat, plain_ln, flags=re.IGNORECASE) for pat in PROMO_LINE_PATTERNS):
            continue
        filtered_lines.append(ln)

    cleaned_lines, empty_streak = [], 0
    for ln in filtered_lines:
        if not ln:
            empty_streak += 1
            if empty_streak <= 1:
                cleaned_lines.append("")
        else:
            empty_streak = 0
            cleaned_lines.append(ln)
    return "\n".join(cleaned_lines).strip()


def safe_truncate_html(html_str: str, max_len: int) -> str:
    if len(html_str) <= max_len:
        return html_str
    plain = BeautifulSoup(html_str, "html.parser").get_text()
    return html.escape(plain[: max_len - 3] + "...", quote=False)


def is_promo_or_ad_post(msg_div, raw_text: str) -> bool:
    if "🔗" in raw_text:
        return True
    promo_keywords = (
        "ثبت‌نام و فعال", "ثبت نام و فعال", "بونوس", "پشتیبانی و فعال",
        "حساب‌های قابل استفاده", "کد معرف", "لینک ثبت", "کمیسیون", "کش‌بک",
        "قطب‌نمای بازار", "قطب نمای بازار",
        "مهم‌ترین اتفاقات نیمه اول", "مهمترین اتفاقات نیمه اول",
        "مهم‌ترین اتفاقات نیمه دوم", "مهمترین اتفاقات نیمه دوم",
    )
    if any(kw in raw_text for kw in promo_keywords):
        return True

    low_text = raw_text.lower()
    data_release_keywords = (
        "پیش‌بینی", "پیش بینی", "واقعی:", "قبلی:",
        "actual:", "forecast:", "previous:",
        "نتیجه واقعی", "عدد واقعی", "میزان قبلی", "میزان پیش‌بینی", "میزان پیش بینی",
    )
    if sum(1 for kw in data_release_keywords if kw in low_text) >= 2:
        return True

    text_el = msg_div.select_one(".tgme_widget_message_text")
    if text_el:
        for a_tag in text_el.select("a[href]"):
            href = a_tag.get("href", "").lower()
            if any(bad in href for bad in ("ref=", "aff=", "register", "signup", "partner", "ib=", "bonus")):
                return True
    return False


def has_blocked_media(msg_div) -> bool:
    blocked_selectors = (
        ".tgme_widget_message_voice", ".tgme_widget_message_audio",
        ".tgme_widget_message_video_wrap", ".tgme_widget_message_video",
        ".tgme_widget_message_roundvideo_wrap", ".tgme_widget_message_roundvideo",
        "video", "audio",
    )
    return any(msg_div.select_one(sel) is not None for sel in blocked_selectors)


def score_post_importance(post: dict) -> int:
    plain = BeautifulSoup(post.get("html", ""), "html.parser").get_text(" ").lower()
    score = 0
    if post.get("photo_url"):
        score += 15
    high_impact_words = (
        "فوری", "هشدار", "طلا", "انس", "xau", "فدرال رزرو", "پاول", "نرخ بهره",
        "ترامپ", "تورم", "بیت‌کوین", "بیت کوین", "btc", "نفت", "جنگ", "حمله",
        "تحریم", "تعرفه", "رکورد", "سقوط", "جهش", "بانک مرکزی", "دلار",
    )
    for kw in high_impact_words:
        if kw in plain:
            score += 10
    if len(plain) > 180:
        score += 5
    return score


def _detect_watermarks_via_gemini(image_bytes: bytes) -> dict:
    """
    ارسال تصویر به Gemini از طریق Cloudflare Worker برای تشخیص دقیق مختصات:
    - erase_boxes: لوگوها و آدرس‌های سایت مبدأ (مثل UtoFX، uto Times، UtoTimes.com)
    - pill_box: باکس/نوار آیدی تلگرام مبدأ (مثل t.me/UtoFx)
    """
    if not CF_WORKER_URL:
        print("[tg_channel_bot] CF_WORKER_URL تنظیم نشده است.")
        return {"erase_boxes": [], "pill_box": None}

    b64_img = base64.b64encode(image_bytes).decode("utf-8")
    prompt = (
        "Detect source channel branding and watermarks in this financial news image. "
        "Do NOT select the main Persian headline text. "
        "Return a JSON object with two fields:\n"
        "1) 'erase_boxes': array of [ymin, xmin, ymax, xmax] (0-1000 scale) for source logos and website URLs "
        "(such as 'UtoFX', 'uto Times', 'UtoTimes.com', '@UtoFx' in top corners or bottom footer).\n"
        "2) 'pill_box': [ymin, xmin, ymax, xmax] (0-1000 scale) ONLY around the text inside the Telegram link badge "
        "(like 't.me/UtoFx'), or null if there is no Telegram link badge.\n"
        "Keep boxes tight and accurate."
    )

    payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt},
                    {"inline_data": {"mime_type": "image/jpeg", "data": b64_img}},
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
            "responseSchema": {
                "type": "OBJECT",
                "properties": {
                    "erase_boxes": {
                        "type": "ARRAY",
                        "items": {
                            "type": "ARRAY",
                            "items": {"type": "INTEGER"},
                        },
                    },
                    "pill_box": {
                        "type": "ARRAY",
                        "items": {"type": "INTEGER"},
                        "nullable": True,
                    },
                },
                "required": ["erase_boxes"],
            },
        },
    }

    headers = {"Content-Type": "application/json"}
    if GEMINI_API_KEY:
        headers["X-Gemini-Key"] = GEMINI_API_KEY

    try:
        r = requests.post(f"{CF_WORKER_URL}/gemini", headers=headers, json=payload, timeout=45)
        r.raise_for_status()
        data = r.json()
        raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(raw_text)
        return {
            "erase_boxes": parsed.get("erase_boxes") or [],
            "pill_box": parsed.get("pill_box"),
        }
    except Exception as e:
        print(f"[tg_channel_bot] خطا در ارتباط با Gemini از طریق Cloudflare: {e}")
        return {"erase_boxes": [], "pill_box": None}


def _draw_sfx_badge(img: Image.Image, target_cx: int, target_cy: int, min_w: int = 0, min_h: int = 0) -> Image.Image:
    W, H = img.size
    badge_h = max(30, min(44, int(H * 0.044)))
    circle_pad = max(3, badge_h // 10)
    c_size = badge_h - 2 * circle_pad

    f_logo = bot.load_font(bot.BOLD_CANDIDATES, max(14, int(badge_h * 0.50)))
    f_sub = bot.load_font(bot.FONT_CANDIDATES, max(10, int(badge_h * 0.28)))

    d = ImageDraw.Draw(img)
    sfx_w = d.textlength("SFX", font=f_logo)
    sub_w = d.textlength("@News_Sfx", font=f_sub)
    gap = max(7, badge_h // 5)
    calc_w = int(circle_pad + c_size + gap + sfx_w + gap + 2 + gap + sub_w + gap * 1.4)
    badge_w = min(int(W * 0.30), max(calc_w, min_w))

    margin = max(12, int(W * 0.018))
    bx1 = max(margin, min(W - margin - badge_w, target_cx - badge_w // 2))
    by1 = max(margin, min(H - margin - badge_h, target_cy - badge_h // 2))
    bx2, by2 = bx1 + badge_w, by1 + badge_h

    d.rounded_rectangle(
        (bx1, by1, bx2, by2),
        radius=badge_h // 2,
        fill=(16, 22, 34, 248),
        outline=(245, 185, 65, 255),
        width=2,
    )

    cx1, cy1 = bx1 + circle_pad, by1 + circle_pad
    d.ellipse((cx1, cy1, cx1 + c_size, cy1 + c_size), fill=(245, 185, 65, 255))

    bar_w = max(2, c_size // 7)
    mid_x, mid_y = cx1 + c_size // 2, cy1 + c_size // 2
    d.rectangle((mid_x - bar_w * 2, mid_y, mid_x - bar_w, mid_y + c_size // 5), fill=(15, 20, 32, 255))
    d.rectangle((mid_x - bar_w // 2, mid_y - c_size // 6, mid_x + bar_w // 2, mid_y + c_size // 5), fill=(15, 20, 32, 255))
    d.rectangle((mid_x + bar_w, mid_y - c_size // 3, mid_x + bar_w * 2, mid_y + c_size // 5), fill=(15, 20, 32, 255))

    text_y = by1 + badge_h // 2
    text_x = cx1 + c_size + gap
    d.text((text_x, text_y), "SFX", font=f_logo, fill=(255, 255, 255, 255), anchor="lm")

    sep_x = int(text_x + sfx_w + gap)
    d.line((sep_x, by1 + circle_pad * 2, sep_x, by2 - circle_pad * 2), fill=(245, 185, 65, 180), width=1)
    d.text((sep_x + 2 + gap, text_y), "@News_Sfx", font=f_sub, fill=(220, 228, 245, 250), anchor="lm")
    return img


def _replace_text_inside_pill(bgr_np, text_box: tuple[int, int, int, int], new_text: str = "t.me/News_Sfx"):
    """
    نمونه‌برداری از رنگ زمینه کادر آیدی (زرد یا هر رنگ دیگری)،
    پاک کردن آیدی مبدأ داخل کادر و نوشتن t.me/News_Sfx با رنگ متضاد داخل همان کادر.
    """
    import cv2
    import numpy as np

    H, W = bgr_np.shape[:2]
    x1, y1, x2, y2 = text_box

    sample_strips = []
    for sy1, sy2 in [(max(0, y1 - 7), max(0, y1 - 2)), (min(H, y2 + 2), min(H, y2 + 7))]:
        if sy2 > sy1 and x2 > x1:
            sample_strips.append(bgr_np[sy1:sy2, x1:x2].reshape(-1, 3))

    if sample_strips:
        samples = np.vstack(sample_strips)
        bg_bgr = np.median(samples, axis=0).astype(np.uint8)
    else:
        bg_bgr = np.array([35, 200, 245], dtype=np.uint8)

    search_x1 = max(0, x1 - int(W * 0.06))
    search_y1 = max(0, y1 - 18)
    search_x2 = min(W, x2 + int(W * 0.06))
    search_y2 = min(H, y2 + 18)

    roi = bgr_np[search_y1:search_y2, search_x1:search_x2].astype(np.int16)
    diff = np.linalg.norm(roi - bg_bgr.astype(np.int16), axis=2)
    same_color_mask = (diff < 42).astype(np.uint8) * 255

    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (25, 15))
    closed_mask = cv2.morphologyEx(same_color_mask, cv2.MORPH_CLOSE, kernel)

    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(closed_mask)
    best_box = None
    best_area = 0
    for lbl in range(1, num_labels):
        lx, ly, lw, lh, area = stats[lbl]
        if lw >= (x2 - x1) * 0.7 and area > best_area:
            best_area = area
            best_box = (search_x1 + lx, search_y1 + ly, search_x1 + lx + lw, search_y1 + ly + lh)

    if best_box is not None:
        px1, py1, px2, py2 = best_box
        fill_x1, fill_y1, fill_x2, fill_y2 = px1 + 2, py1 + 2, px2 - 2, py2 - 2
    else:
        fill_x1 = max(0, x1 - 12)
        fill_y1 = max(0, y1 - 6)
        fill_x2 = min(W, x2 + 12)
        fill_y2 = min(H, y2 + 6)

    cv2.rectangle(bgr_np, (fill_x1, fill_y1), (fill_x2, fill_y2), bg_bgr.tolist(), -1)

    luminance = 0.114 * bg_bgr[0] + 0.587 * bg_bgr[1] + 0.299 * bg_bgr[2]
    text_color = (18, 22, 30, 255) if luminance > 135 else (255, 255, 255, 255)

    pil_img = Image.fromarray(cv2.cvtColor(bgr_np, cv2.COLOR_BGR2RGB)).convert("RGBA")
    draw = ImageDraw.Draw(pil_img)

    box_w = max(40, (fill_x2 - fill_x1) - 16)
    box_h = max(18, fill_y2 - fill_y1)
    font_size = max(14, min(32, int(box_h * 0.62)))
    font = bot.load_font(bot.BOLD_CANDIDATES, font_size)
    while draw.textlength(new_text, font=font) > box_w and font_size > 11:
        font_size -= 1
        font = bot.load_font(bot.BOLD_CANDIDATES, font_size)

    cx = (fill_x1 + fill_x2) // 2 + 4
    cy = (fill_y1 + fill_y2) // 2
    draw.text((cx, cy), new_text, font=font, fill=text_color, anchor="mm")
    return pil_img


def apply_sfx_logo_and_mask(image_bytes: bytes) -> bytes:
    """تشخیص مختصات دقیق لوگوها با Gemini (از طریق Cloudflare) و بازسازی تمیز با OpenCV/Pillow"""
    import cv2
    import numpy as np

    pil_rgb = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    W, H = pil_rgb.size
    bgr_np = cv2.cvtColor(np.array(pil_rgb), cv2.COLOR_RGB2BGR)

    # فشرده‌سازی سبک برای ارسال سریع به جمنای
    jpg_buf = io.BytesIO()
    pil_rgb.save(jpg_buf, format="JPEG", quality=85)
    detected = _detect_watermarks_via_gemini(jpg_buf.getvalue())

    inpaint_mask = np.zeros((H, W), dtype=np.uint8)
    top_corner_boxes = []

    def norm_to_px(box):
        if not box or len(box) != 4:
            return None
        ymin, xmin, ymax, xmax = box
        x1 = max(0, int((xmin / 1000.0) * W))
        y1 = max(0, int((ymin / 1000.0) * H))
        x2 = min(W, int((xmax / 1000.0) * W))
        y2 = min(H, int((ymax / 1000.0) * H))
        return (x1, y1, x2, y2) if (x2 > x1 and y2 > y1) else None

    for raw_box in detected.get("erase_boxes", []):
        px_box = norm_to_px(raw_box)
        if not px_box:
            continue
        x1, y1, x2, y2 = px_box
        pad_x = max(12, int((x2 - x1) * 0.14))
        pad_y = max(10, int((y2 - y1) * 0.18))
        mx1, my1 = max(0, x1 - pad_x), max(0, y1 - pad_y)
        mx2, my2 = min(W, x2 + pad_x), min(H, y2 + pad_y)
        cv2.rectangle(inpaint_mask, (mx1, my1), (mx2, my2), 255, -1)
        if my2 < H * 0.25:
            top_corner_boxes.append((mx1, my1, mx2, my2))

    # ۱. پاک کردن لوگوها و آدرس‌های شناسایی‌شده با inpaint
    if np.any(inpaint_mask):
        bgr_np = cv2.inpaint(bgr_np, inpaint_mask, inpaintRadius=8, flags=cv2.INPAINT_TELEA)

    # ۲. جایگذاری آیدی شما داخل کادر (در صورت وجود کادر) یا قرار دادن نشان SFX در گوشه بالا
    pill_px = norm_to_px(detected.get("pill_box"))
    if pill_px is not None:
        img = _replace_text_inside_pill(bgr_np, pill_px, new_text="t.me/News_Sfx")
    else:
        img = Image.fromarray(cv2.cvtColor(bgr_np, cv2.COLOR_BGR2RGB)).convert("RGBA")
        if top_corner_boxes:
            ux1, uy1, ux2, uy2 = top_corner_boxes[0]
            img = _draw_sfx_badge(img, (ux1 + ux2) // 2, (uy1 + uy2) // 2, ux2 - ux1, uy2 - uy1)
        else:
            img = _draw_sfx_badge(img, int(W * 0.16), int(H * 0.05), 0, 0)

    out = io.BytesIO()
    img.convert("RGB").save(out, "PNG", optimize=True)
    return out.getvalue()


def extract_clean_slide_title(html_body: str) -> str:
    plain = BeautifulSoup(html_body, "html.parser").get_text("\n")
    for ln in plain.splitlines():
        cleaned_ln = re.sub(
            r"[^\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFFa-zA-Z0-9\s\.\،\:\؛\؟\!\-\(\)\/\%\«\»]",
            "",
            ln,
        )
        cleaned_ln = re.sub(r"\s+", " ", cleaned_ln).strip()
        if len(cleaned_ln) >= 6:
            return cleaned_ln
    return "خبر فوری بازارهای مالی"


def render_text_slide(html_body: str, slide_num: int, total_slides: int, now_ir: datetime, is_featured: bool = False) -> bytes:
    W, H = 1080, 1350
    pad = 62
    bg_file = CUSTOM_BG_PATH if os.path.exists(CUSTOM_BG_PATH) else bot.BG_PATH

    bg = Image.open(bg_file).convert("RGB")
    s = max(W / bg.width, H / bg.height)
    bg = bg.resize((int(bg.width * s) + 1, int(bg.height * s) + 1), Image.LANCZOS)
    bg = bg.crop(((bg.width - W) // 2, (bg.height - H) // 2, (bg.width - W) // 2 + W, (bg.height - H) // 2 + H))
    img = bg.convert("RGBA")
    d = ImageDraw.Draw(img)

    ac = (245, 185, 65)
    slide_fonts = [DIGEST_FONT_PATH] + bot.BOLD_CANDIDATES
    f_page = bot.load_font(bot.BOLD_CANDIDATES, 24)
    f_head = bot.load_font(slide_fonts, 36)
    f_body = bot.load_font(slide_fonts, 34)
    f_foot = bot.load_font(slide_fonts, 22)

    if is_featured:
        d.rounded_rectangle((W - pad - 155, 58, W - pad, 102), radius=21, fill=(24, 28, 36, 235), outline=(*ac, 220), width=2)
        d.text((W - pad - 77, 80), "BREAKING", font=f_page, fill=ac, anchor="mm")
        header_txt = f"خبر مهم بازار  •  {now_ir.strftime('%Y/%m/%d')}  •  ساعت {now_ir.strftime('%H:%M')}"
    else:
        d.rounded_rectangle((W - pad - 115, 58, W - pad, 102), radius=21, fill=(24, 28, 36, 235), outline=(*ac, 220), width=2)
        d.text((W - pad - 57, 80), f"{slide_num} / {total_slides}", font=f_page, fill=ac, anchor="mm")
        header_txt = f"بسته خبری بازار  •  {now_ir.strftime('%Y/%m/%d')}  •  ساعت {now_ir.strftime('%H:%M')}"

    d.text((W // 2, 245), header_txt, font=f_head, fill=(255, 222, 110), anchor="mm", direction="rtl", language="fa")

    first_line = extract_clean_slide_title(html_body)

    max_w = W - 2 * pad - 80
    lines, cur = [], ""
    for w in first_line.split():
        cand = (cur + " " + w).strip()
        if d.textlength(cand, font=f_body, direction="rtl", language="fa") <= max_w:
            cur = cand
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    lines = lines[:7]

    lh = 56
    card_top = 330
    card_h = 110 + len(lines) * lh
    cl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(cl).rounded_rectangle((pad, card_top, W - pad, card_top + card_h), radius=22, fill=(24, 28, 36, 220), outline=(*ac, 180), width=2)
    img = Image.alpha_composite(img, cl)
    d = ImageDraw.Draw(img)

    ty = card_top + 55
    for line in lines:
        d.text((W // 2, ty), line, font=f_body, fill=(250, 252, 255), anchor="ma", direction="rtl", language="fa")
        ty += lh

    if not is_featured and slide_num < total_slides:
        d.text((W // 2, card_top + card_h + 48), "⬅️ برای مطالعه خبر بعدی ورق بزنید", font=f_foot, fill=ac, anchor="mm", direction="rtl", language="fa")

    fl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(fl).rounded_rectangle((pad, H - 108, W - pad, H - 44), radius=18, fill=(20, 24, 32, 240), outline=(*ac, 180), width=1)
    img = Image.alpha_composite(img, fl)
    d = ImageDraw.Draw(img)

    d.text((W - pad - 26, H - 76), "تحلیل لحظه‌ای و سیگنال رایگان در تلگرام:", font=f_foot, fill=(235, 242, 252, 255), anchor="rm", direction="rtl", language="fa")
    d.text((pad + 26, H - 76), "@News_Sfx  |  @Signal_sfx", font=f_foot, fill=ac, anchor="lm")

    out = io.BytesIO()
    img.convert("RGB").save(out, "PNG", optimize=True)
    return out.getvalue()


def build_post_image(post: dict, slide_num: int, total_slides: int, now_ir: datetime, is_featured: bool = False) -> bytes:
    if post["photo_url"]:
        try:
            raw_img = requests.get(post["photo_url"], headers=HEADERS, timeout=30).content
            return apply_sfx_logo_and_mask(raw_img)
        except Exception as e:
            print(f"[tg_channel_bot] خطا در عکس {post['id']}، ساخت اسلاید متنی: {e}")
    return render_text_slide(post["html"], slide_num, total_slides, now_ir, is_featured=is_featured)


def fetch_channel_posts(channel: str):
    r = requests.get(f"{TG_BASE}s/{channel}", headers=HEADERS, timeout=30)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    posts = []
    for msg_div in soup.select(".tgme_widget_message[data-post]"):
        post_id = msg_div.get("data-post", "").strip()
        if not post_id:
            continue

        for reply_block in msg_div.select(".tgme_widget_message_reply, .tgme_widget_message_forwarded_from"):
            reply_block.decompose()

        if has_blocked_media(msg_div):
            posts.append({"id": post_id, "skip": True, "reason": "media"})
            continue

        text_el = msg_div.select_one(".tgme_widget_message_text")
        raw_plain = text_el.get_text(" ") if text_el else ""

        if is_promo_or_ad_post(msg_div, raw_plain):
            posts.append({"id": post_id, "skip": True, "reason": "promo"})
            continue

        formatted_html = format_message_html(text_el)
        photo_url = None
        for p_el in msg_div.select(".tgme_widget_message_photo_wrap"):
            st = p_el.get("style", "")
            m = re.search(r"url\(['\"]?(https?://[^'\")]+)['\"]?\)", st)
            if m:
                photo_url = m.group(1)
                break

        if not formatted_html and not photo_url:
            continue
        posts.append({"id": post_id, "html": formatted_html, "photo_url": photo_url, "skip": False})
    return posts


def send_single_post(png_bytes: bytes, caption_html: str):
    api_base = "https://api." + "telegram.org/bot"
    r = requests.post(
        f"{api_base}{bot.BOT_TOKEN}/sendPhoto",
        data={"chat_id": TARGET_CHAT_ID, "caption": caption_html, "parse_mode": "HTML", "reply_markup": SINGLE_POST_MARKUP},
        files={"photo": ("news.png", png_bytes, "image/png")},
        timeout=60,
    )
    r.raise_for_status()


def send_album_posts(slides: list[dict]):
    api_base = "https://api." + "telegram.org/bot"
    media = []
    files = {}

    for idx, sl in enumerate(slides):
        file_key = f"slide_{idx}"
        files[file_key] = (f"slide_{idx}.png", sl["png"], "image/png")
        media.append({
            "type": "photo",
            "media": f"attach://{file_key}",
            "caption": sl["caption"],
            "parse_mode": "HTML",
        })

    r = requests.post(
        f"{api_base}{bot.BOT_TOKEN}/sendMediaGroup",
        data={
            "chat_id": TARGET_CHAT_ID,
            "media": json.dumps(media, ensure_ascii=False),
        },
        files=files,
        timeout=90,
    )
    r.raise_for_status()


def check_and_forward():
    posts = fetch_channel_posts(SOURCE_CHANNEL)
    if not posts:
        return 0

    seen, last_album_ts = load_seen_tg_data()
    if not os.path.exists(SEEN_TG_PATH):
        save_seen_tg([p["id"] for p in posts], time.time())
        print("[tg_channel_bot] اجرای اول: پست‌های قبلی ثبت شدند.")
        return 0

    elapsed = time.time() - last_album_ts
    if last_album_ts > 0 and elapsed < MIN_INTERVAL_SECONDS:
        rem_mins = int((MIN_INTERVAL_SECONDS - elapsed) / 60)
        print(f"[tg_channel_bot] هنوز زمان نوبت بعدی نرسیده است (حدود {rem_mins} دقیقه باقی‌مانده).")
        return 0

    seen_set = set(seen)
    new_posts = [p for p in posts if p["id"] not in seen_set]
    if not new_posts:
        print("[tg_channel_bot] در ۳ ساعت گذشته خبر جدیدی منتشر نشده است.")
        return 0

    valid_posts = []
    for p in new_posts:
        if p.get("skip"):
            seen.append(p["id"])
            print(f"[tg_channel_bot] رد شد ({p.get('reason')}): {p['id']}")
            continue
        if not p["html"] and not p["photo_url"]:
            seen.append(p["id"])
            continue
        valid_posts.append(p)

    if not valid_posts:
        save_seen_tg(seen, last_album_ts)
        return 0

    now_ir = datetime.now(ZoneInfo(bot.TZ_NAME))
    footer_escaped = html.escape(FOOTER_TAGS, quote=False)

    featured_post = max(valid_posts, key=score_post_importance)
    remaining_posts = [p for p in valid_posts if p["id"] != featured_post["id"]][-MAX_ALBUM_SIZE:]

    try:
        feat_png = build_post_image(featured_post, 1, 1, now_ir, is_featured=True)
        feat_body = featured_post["html"] or "📊 خبر مهم بازارهای مالی"
        feat_caption = safe_truncate_html(feat_body, 1024 - len(footer_escaped)) + footer_escaped
        send_single_post(feat_png, feat_caption)
        print(f"[tg_channel_bot] ۱ خبر مهم به صورت تک‌پست دکمه‌دار منتشر شد: {featured_post['id']}")

        if remaining_posts:
            total_slides = len(remaining_posts)
            slides = []
            for idx, p in enumerate(remaining_posts, start=1):
                png_bytes = build_post_image(p, idx, total_slides, now_ir, is_featured=False)
                if idx == 1 and total_slides > 1:
                    header = f"🗂 <b>بسته خبری ۳ ساعته بازار ({total_slides} خبر)</b>  |  اسلاید ۱ از {total_slides}\n\n"
                elif total_slides > 1:
                    header = f"📌 <b>خبر {idx} از {total_slides}</b>\n\n"
                else:
                    header = ""

                body_html = p["html"] or "📊 تصویر خبری بازار"
                max_len = 1024 - len(header) - len(footer_escaped)
                caption = header + safe_truncate_html(body_html, max_len) + footer_escaped
                slides.append({"id": p["id"], "png": png_bytes, "caption": caption})

            if len(slides) == 1:
                send_single_post(slides[0]["png"], slides[0]["caption"])
                print("[tg_channel_bot] ۱ خبر باقی‌مانده نیز منتشر شد.")
            else:
                send_album_posts(slides)
                print(f"[tg_channel_bot] بقیه اخبار در قالب آلبوم {len(slides)} اسلایدی منتشر شدند!")

        for p in valid_posts:
            if p["id"] not in seen:
                seen.append(p["id"])
        save_seen_tg(seen, time.time())
        return 1 + len(remaining_posts)

    except Exception as e:
        print(f"[tg_channel_bot] خطا در ارسال پست‌ها: {e}")
        return 0


if __name__ == "__main__":
    check_and_forward()
