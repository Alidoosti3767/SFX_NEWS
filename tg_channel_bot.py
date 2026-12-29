#!/usr/bin/env python3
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
TARGET_CHAT_ID = "@Hossein_sfx2"
FOOTER_TAGS = "\n\n🆔 @Signal_sfx\n🆔 @Hossein_sfx2"

MIN_INTERVAL_SECONDS = 0
MAX_ALBUM_SIZE = 10

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
    "Accept-Language": "fa-IR,fa;q=0.9,en-US;q=0.8,en;q=0.7",
}

TG_BASE = "https://t." + "me/"
_OCR_READER = None

PROMO_LINE_PATTERNS = [
    r"utofx", r"utotimes", r"uto\s*fx", r"یوتو\s*فاکس", r"یوتو\s*فارکس", r"یوتو\s*تایمز", r"یوتوکست",
    r"t\.me/", r"telegram\.me/", r"@[a-z0-9_]{3,}",
    r"عضویت در کانال", r"لینک کانال", r"کانال تلگرام ما", r"همراه ما باشید",
    r"ثبت[\s‌]*نام", r"بونوس", r"کد معرف", r"کش[\s‌]*بک", r"بروکر"
]

SINGLE_POST_MARKUP = json.dumps({
    "inline_keyboard": [
        [{"text": "🚀سیگنال رایگان | ترید فارکس🚀", "url": f"{TG_BASE}Signal_sfx"}],
        [{"text": "🟡 (SFX) سیگنال و تحلیل لحظه‌ای انس طلا 🟡", "url": f"{TG_BASE}Hossein_sfx2"}],
    ]
}, ensure_ascii=False)

def _get_ocr_reader():
    global _OCR_READER
    if _OCR_READER is None:
        import easyocr
        _OCR_READER = easyocr.Reader(["en"], gpu=False, verbose=False)
    return _OCR_READER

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
    text = re.sub(r"یوتو\s*(?:کست|فارکس|فاکس|تایمز)", "اس اف ایکس", text, flags=re.IGNORECASE)
    text = re.sub(r"\bUto\s*(?:Fx|Times)\b", "اس اف ایکس", text, flags=re.IGNORECASE)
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
        "قطب‌نمای بازار", "قطب نمای بازار", "مهم‌ترین اتفاقات نیمه اول", "مهمترین اتفاقات نیمه اول",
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
    """امتیازدهی هوشمند برای انتخاب ۱ خبر مهم از بین اخبار ۳ ساعت اخیر"""
    plain = BeautifulSoup(post.get("html", ""), "html.parser").get_text(" ").lower()
    score = 0

    # اخبار دارای تصویر اختصاصی جذابیت بیشتری برای تک‌پست دارند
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

    # اگر متن تحلیل کامل‌تری داشته باشد امتیاز بیشتری می‌گیرد
    if len(plain) > 180:
        score += 5
    return score

def _draw_sfx_badge(img: Image.Image, target_cx: int, target_cy: int, min_w: int = 0, min_h: int = 0) -> Image.Image:
    W, H = img.size
    badge_h = max(34, int(H * 0.052), min_h + 8)
    circle_pad = max(4, badge_h // 10)
    c_size = badge_h - 2 * circle_pad

    f_logo = bot.load_font(bot.BOLD_CANDIDATES, max(15, int(badge_h * 0.54)))
    f_sub = bot.load_font(bot.FONT_CANDIDATES, max(11, int(badge_h * 0.28)))

    d = ImageDraw.Draw(img)
    sfx_w = d.textlength("SFX", font=f_logo)
    sub_w = d.textlength("@Hossein_sfx2", font=f_sub)
    gap_icon_sfx, gap_sfx_sep, gap_sep_sub, right_pad = max(10, badge_h // 4), max(9, badge_h // 4), max(9, badge_h // 4), max(14, badge_h // 3)
    calc_w = int(circle_pad + c_size + gap_icon_sfx + sfx_w + gap_sfx_sep + 2 + gap_sep_sub + sub_w + right_pad)
    badge_w = max(calc_w, min_w + 14)

    margin = max(12, int(W * 0.02))
    bx1 = max(margin, min(W - margin - badge_w, target_cx - badge_w // 2))
    by1 = max(margin, min(H - margin - badge_h, target_cy - badge_h // 2))
    bx2, by2 = bx1 + badge_w, by1 + badge_h

    d.rounded_rectangle((bx1, by1, bx2, by2), radius=badge_h // 2, fill=(16, 22, 34, 252), outline=(245, 185, 65, 255), width=max(2, badge_h // 18))

    cx1, cy1 = bx1 + circle_pad, by1 + circle_pad
    d.ellipse((cx1, cy1, cx1 + c_size, cy1 + c_size), fill=(245, 185, 65, 255))

    bar_w = max(2, c_size // 7)
    mid_x, mid_y = cx1 + c_size // 2, cy1 + c_size // 2
    d.rectangle((mid_x - bar_w * 2, mid_y, mid_x - bar_w, mid_y + c_size // 5), fill=(15, 20, 32, 255))
    d.rectangle((mid_x - bar_w // 2, mid_y - c_size // 6, mid_x + bar_w // 2, mid_y + c_size // 5), fill=(15, 20, 32, 255))
    d.rectangle((mid_x + bar_w, mid_y - c_size // 3, mid_x + bar_w * 2, mid_y + c_size // 5), fill=(15, 20, 32, 255))

    text_y = by1 + badge_h // 2
    text_x = cx1 + c_size + gap_icon_sfx
    d.text((text_x, text_y), "SFX", font=f_logo, fill=(255, 255, 255, 255), anchor="lm")

    sep_x = int(text_x + sfx_w + gap_sfx_sep)
    d.line((sep_x, by1 + circle_pad * 2, sep_x, by2 - circle_pad * 2), fill=(245, 185, 65, 180), width=1)
    d.text((sep_x + 2 + gap_sep_sub, text_y), "@Hossein_sfx2", font=f_sub, fill=(220, 228, 245, 250), anchor="lm")
    return img

def apply_sfx_logo_and_mask(image_bytes: bytes) -> bytes:
    import cv2
    import numpy as np

    pil_rgb = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    W, H = pil_rgb.size
    rgb_np = np.array(pil_rgb)
    bgr_np = cv2.cvtColor(rgb_np, cv2.COLOR_RGB2BGR)

    inpaint_mask = np.zeros((H, W), dtype=np.uint8)
    badge_cx, badge_cy = None, None
    badge_min_w, badge_min_h = 0, 0

    r_ch = rgb_np[:, :, 0].astype(np.int16)
    g_ch = rgb_np[:, :, 1].astype(np.int16)
    b_ch = rgb_np[:, :, 2].astype(np.int16)
    yellow_badge = (r_ch > 190) & (g_ch > 150) & (b_ch < 100) & ((r_ch - b_ch) > 105)

    if np.any(yellow_badge):
        num_labels, _, stats, _ = cv2.connectedComponentsWithStats(yellow_badge.astype(np.uint8))
        for lbl in range(1, num_labels):
            bw = int(stats[lbl, cv2.CC_STAT_WIDTH])
            bh = int(stats[lbl, cv2.CC_STAT_HEIGHT])
            bx = int(stats[lbl, cv2.CC_STAT_LEFT])
            by = int(stats[lbl, cv2.CC_STAT_TOP])
            if 60 <= bw <= int(W * 0.45) and 16 <= bh <= int(H * 0.12) and (bw / max(bh, 1)) >= 2.2:
                crop = rgb_np[max(0, by - 5):min(H, by + bh + 5), max(0, bx - 5):min(W, bx + bw + 5)]
                try:
                    reader = _get_ocr_reader()
                    res = " ".join(t.lower() for _, t, _ in reader.readtext(crop))
                    if any(k in res for k in ("t.me", "tme", "uto", "fx", "http")):
                        badge_cx = bx + bw // 2
                        badge_cy = by + bh // 2
                        badge_min_w, badge_min_h = bw, bh
                        cv2.rectangle(inpaint_mask, (max(0, bx - 4), max(0, by - 4)), (min(W, bx + bw + 4), min(H, by + bh + 4)), 255, -1)
                        break
                except Exception:
                    pass

    BRAND_PATTERNS = ("uto", "utofx", "utotimes", "t.me", "tme/", "times.com", "fx.com", "@uto")
    try:
        reader = _get_ocr_reader()
        detections = reader.readtext(rgb_np, text_threshold=0.45, low_text=0.3)
        for bbox, detected_text, conf in detections:
            clean_det = re.sub(r"[^a-z0-9@./]", "", detected_text.lower())
            if any(pat in clean_det for pat in BRAND_PATTERNS):
                xs = [pt[0] for pt in bbox]
                ys = [pt[1] for pt in bbox]
                pad_x = max(14, int((max(xs) - min(xs)) * 0.18))
                pad_y = max(8, int((max(ys) - min(ys)) * 0.25))
                x1 = max(0, int(min(xs)) - pad_x)
                y1 = max(0, int(min(ys)) - pad_y)
                x2 = min(W, int(max(xs)) + pad_x)
                y2 = min(H, int(max(ys)) + pad_y)

                if badge_cx is None and ("t.me" in clean_det or "tme/" in clean_det):
                    badge_cx = (x1 + x2) // 2
                    badge_cy = (y1 + y2) // 2
                    badge_min_w = x2 - x1
                    badge_min_h = y2 - y1

                cv2.rectangle(inpaint_mask, (x1, y1), (x2, y2), 255, -1)
    except Exception as e:
        print(f"[tg_channel_bot] OCR scan warning: {e}")

    if np.any(inpaint_mask):
        cleaned_bgr = cv2.inpaint(bgr_np, inpaint_mask, inpaintRadius=7, flags=cv2.INPAINT_TELEA)
        cleaned_rgb = cv2.cvtColor(cleaned_bgr, cv2.COLOR_BGR2RGB)
        img = Image.fromarray(cleaned_rgb).convert("RGBA")
    else:
        img = pil_rgb.convert("RGBA")

    if badge_cx is not None and badge_cy is not None:
        img = _draw_sfx_badge(img, badge_cx, badge_cy, badge_min_w, badge_min_h)
    else:
        img = _draw_sfx_badge(img, int(W * 0.16), int(H * 0.055), 0, 0)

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
    """ساخت اسلاید گرافیکی روی پس‌زمینه جدید bg_digest (2).png با فونت وزیرمتن"""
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
    d.text((pad + 26, H - 76), "@Hossein_sfx2  |  @Signal_sfx", font=f_foot, fill=ac, anchor="lm")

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

    # ۱. انتخاب ۱ خبر مهم از بین کل خبرهای جمع‌شده برای ارسال با ۲ دکمه شیشه‌ای
    featured_post = max(valid_posts, key=score_post_importance)
    remaining_posts = [p for p in valid_posts if p["id"] != featured_post["id"]][-MAX_ALBUM_SIZE:]

    try:
        # ارسال خبر مهم به صورت تک‌پست با ۲ دکمه شیشه‌ای
        feat_png = build_post_image(featured_post, 1, 1, now_ir, is_featured=True)
        feat_body = featured_post["html"] or "📊 خبر مهم بازارهای مالی"
        feat_caption = safe_truncate_html(feat_body, 1024 - len(footer_escaped)) + footer_escaped
        send_single_post(feat_png, feat_caption)
        print(f"[tg_channel_bot] ۱ خبر مهم به صورت تک‌پست دکمه‌دار منتشر شد: {featured_post['id']}")

        # ۲. ارسال بقیه خبرها (بدون خبر مهم) در قالب آلبوم ورق‌خوردنی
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
