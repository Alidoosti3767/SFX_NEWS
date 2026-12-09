import os
import re
import time
import textwrap
import requests
from io import BytesIO
from PIL import Image, ImageDraw, ImageFont

# تنظیمات ربات و کانال
BOT_TOKEN = os.getenv("BOT_TOKEN", "YOUR_BOT_TOKEN")
CHANNEL_ID = os.getenv("CHANNEL_ID", "@Signal_sfx")

# فوتر ثابت پایین تمام پست‌ها (مطابق الگوی کانال)
FOOTER_TAGS = "\n\n🆔 @Signal_sfx\n🆔 @Hossein_sfx2"

def fix_persian_terms(text: str) -> str:
    """اصلاح خودکار غلط‌های رایج مترجم ماشینی و حذف هشتگ‌های انگلیسی اضافی در کل متن"""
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
    
    # حذف هشتگ‌های انگلیسی اضافی
    text = re.sub(r"#[A-Za-z0-9_]+", "", text)
    # پاک‌سازی فاصله‌های اضافی ایجاد شده
    text = re.sub(r" {2,}", " ", text).strip()
    return text

def smart_truncate(text: str, max_chars: int = 580) -> str:
    """برش هوشمند متن تا سقف ۵۸۰ کاراکتر دقیقاً در نقطه پایان آخرین جمله کامل بدون سه نقطه"""
    text = text.strip()
    if len(text) <= max_chars:
        return text
    
    truncated = text[:max_chars]
    # پیدا کردن آخرین نشانه پایان جمله
    last_punct = max(
        truncated.rfind("."),
        truncated.rfind("؟"),
        truncated.rfind("!"),
        truncated.rfind("۔")
    )
    if last_punct > 0:
        return truncated[:last_punct + 1].strip()
    return truncated.strip()

def format_caption(persian_body: str, english_body: str = "") -> str:
    """ساخت کپشن نهایی با اعمال اصلاحات، محدودیت طول و افزودن آیدی کانال‌ها در پایین"""
    clean_fa = smart_truncate(fix_persian_terms(persian_body), max_chars=580)
    parts = [clean_fa]
    if english_body.strip():
        clean_en = smart_truncate(english_body.strip(), max_chars=580)
        parts.append(clean_en)
    
    full_text = "\n\n".join(parts) + FOOTER_TAGS
    return full_text

def send_news_post(image_path: str, persian_text: str, english_text: str = ""):
    """ارسال تصویر همراه با کپشن و تگ‌های پایین صفحه به کانال تلگرام"""
    caption = format_caption(persian_text, english_text)
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"
    
    with open(image_path, "rb") as img_file:
        files = {"photo": img_file}
        data = {
            "chat_id": CHANNEL_ID,
            "caption": caption,
            "parse_mode": "HTML"
        }
        response = requests.post(url, files=files, data=data, timeout=30)
    return response.json()

if __name__ == "__main__":
    print("SFX News Bot initialized with footer tags: @Signal_sfx & @Hossein_sfx2")
