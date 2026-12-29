def render_text_slide(html_body: str, slide_num: int, total_slides: int, now_ir: datetime) -> bytes:
    """ساخت اسلاید گرافیکی روی پس‌زمینه جدید bg_digest (2).png با فونت وزیرمتن"""
    W, H = 1080, 1350
    pad = 62
    custom_bg = os.path.join(HERE, "bg_digest (2).png")
    bg_file = custom_bg if os.path.exists(custom_bg) else bot.BG_PATH

    bg = Image.open(bg_file).convert("RGB")
    s = max(W / bg.width, H / bg.height)
    bg = bg.resize((int(bg.width * s) + 1, int(bg.height * s) + 1), Image.LANCZOS)
    bg = bg.crop(((bg.width - W) // 2, (bg.height - H) // 2, (bg.width - W) // 2 + W, (bg.height - H) // 2 + H))
    img = bg.convert("RGBA")
    d = ImageDraw.Draw(img)

    ac = (245, 185, 65)
    slide_fonts = [DIGEST_FONT_PATH] + bot.BOLD_CANDIDATES
    f_date = bot.load_font(bot.BOLD_CANDIDATES, 21)
    f_page = bot.load_font(bot.BOLD_CANDIDATES, 24)
    f_head = bot.load_font(slide_fonts, 38)
    f_body = bot.load_font(slide_fonts, 34)
    f_foot = bot.load_font(slide_fonts, 22)

    # درج تاریخ و شماره اسلاید در بالا
    d.text((255, 132), f"{now_ir.strftime('%Y/%m/%d')}  •", font=f_date, fill=(215, 222, 235), anchor="lm")
    d.rounded_rectangle((W - pad - 115, 58, W - pad, 102), radius=21, fill=(24, 28, 36, 235), outline=(*ac, 220), width=2)
    d.text((W - pad - 57, 80), f"{slide_num} / {total_slides}", font=f_page, fill=ac, anchor="mm")

    # تیتر بخش
    d.text((W // 2, 245), f"بسته خبری بازار  •  ساعت {now_ir.strftime('%H:%M')}", font=f_head, fill=(255, 222, 110), anchor="mm", direction="rtl", language="fa")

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

    if slide_num < total_slides:
        d.text((W // 2, card_top + card_h + 48), "⬅️ برای مطالعه خبر بعدی ورق بزنید", font=f_foot, fill=ac, anchor="mm", direction="rtl", language="fa")

    # فوتر پایین مطابق با کارت ۵ خبر روزانه
    fl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(fl).rounded_rectangle((pad, H - 108, W - pad, H - 44), radius=18, fill=(20, 24, 32, 240), outline=(*ac, 180), width=1)
    img = Image.alpha_composite(img, fl)
    d = ImageDraw.Draw(img)

    d.text((W - pad - 26, H - 76), "تحلیل لحظه‌ای و سیگنال رایگان در تلگرام:", font=f_foot, fill=(235, 242, 252, 255), anchor="rm", direction="rtl", language="fa")
    d.text((pad + 26, H - 76), "@Hossein_sfx2  |  @Signal_sfx", font=f_foot, fill=ac, anchor="lm")

    out = io.BytesIO()
    img.convert("RGB").save(out, "PNG", optimize=True)
    return out.getvalue()
