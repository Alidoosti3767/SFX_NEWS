# راه‌اندازی کامل روی حساب‌های جدید GitHub و cron-job.org

این راهنما از صفر است. حدود ۳۰ تا ۴۰ دقیقه وقت می‌گیرد. در پایان یک برنامه روی گوشی اندروید دارید که با آن ساعت‌های بررسی اخبار را تعیین می‌کنید.

## چیزی که می‌سازیم

- **ربات شبانه:** هر شب ساعت ۲۲:۰۰ ایران، اخبار قرمز و نارنجی USD روز بعد را (پیش‌بینی و قبلی) در کانال می‌گذارد.
- **ربات نتیجه‌ی واقعی:** وقتی عدد واقعی خبر منتشر شد، همان قالب را با عدد واقعی در کانال می‌گذارد. دو حالت دارد:
  - **خودکار:** طبق ساعت انتشار هر خبر در تقویم.
  - **دستی:** فقط در ساعت‌هایی که خودتان در برنامه‌ی گوشی تعیین می‌کنید.
- **برنامه‌ی گوشی:** یک برنامه‌ی وب که مثل یک اپ روی صفحه‌ی اصلی گوشی نصب می‌شود.

---

## بخش A: تلگرام

اگر قبلاً ربات و کانال دارید و می‌خواهید همان‌ها را استفاده کنید، فقط توکن و آیدی کانال را بردارید و به بخش B بروید.

1. در تلگرام به **@BotFather** پیام بدهید: `/newbot`. اسم و یوزرنیم (که به `bot` ختم شود) بدهید.
2. **توکن** را (خط زیر جمله‌ی «Use this token...») کپی کنید و جای امن نگه دارید. به کسی ندهید.
3. ربات را ادمین کانال کنید: کانال ← روی اسم کانال ← مداد ← Administrators ← Add Administrator ← ربات ← اجازه‌ی **Post Messages** ← Save.
4. آیدی کانال: اگر لینک کانال `t.me/my_channel` است، آیدی `@my_channel` است. برای کانال خصوصی ابتدا آن را موقتاً عمومی کنید.

---

## بخش B: GitHub (حساب جدید)

### B1) ساخت حساب و مخزن
1. به **github.com** بروید ← Sign up ← ایمیل، رمز و یوزرنیم ← ایمیل تأیید را بزنید.
2. بالا سمت راست **+** ← **New repository**.
3. Repository name: `SFX_NEWS`. گزینه‌ی **Public** را انتخاب کنید. (برنامه‌ی گوشی و اجرای رایگان به Public نیاز دارند.)
4. **Create repository**.

### B2) آپلود فایل‌ها
1. فایل `ffbot_app.zip` را باز کنید (Extract All). داخلش این‌هاست: `bot.py`، `news_bot.py`، `actuals_bot.py`، `bg.png`، `requirements.txt`، `schedule.json`، پوشه‌ی `docs` و پوشه‌ی `.github`.
2. در صفحه‌ی مخزن روی **uploading an existing file** بزنید (یا Add file ← Upload files).
3. **همه‌ی فایل‌ها و پوشه‌ها** را با هم انتخاب کنید و روی صفحه رها کنید (پوشه‌های `docs` و `.github` هم باید باشند).
4. پایین صفحه **Commit changes** را بزنید.
5. بررسی کنید در صفحه‌ی مخزن پوشه‌های `.github` و `docs` دیده می‌شوند. اگر `.github` نبود، با **Add file ← Create new file** این سه فایل را با این اسم‌ها بسازید و محتوایشان را از پوشه‌ی استخراج‌شده کپی کنید:
   - `.github/workflows/news.yml`
   - `.github/workflows/actuals.yml`
   - `.github/workflows/news_watch.yml` (اختیاری)

### B3) ذخیره‌ی توکن و آیدی کانال (Secrets)
1. مخزن ← **Settings** ← منوی چپ پایین‌تر **Secrets and variables ← Actions**.
2. **New repository secret** ← Name: `BOT_TOKEN` ← Secret: توکن ربات تلگرام ← Add secret.
3. دوباره: Name: `CHAT_ID` ← Secret: آیدی کانال (مثل `@my_channel`) ← Add secret.

### B4) روشن کردن برنامه‌ی گوشی (GitHub Pages)
1. مخزن ← **Settings** ← منوی چپ **Pages**.
2. بخش Build and deployment: Source را **Deploy from a branch** بگذارید. Branch: **main** و پوشه: **/docs** ← **Save**.
3. ۱ تا ۲ دقیقه صبر کنید و صفحه را Refresh کنید. بالا آدرس برنامه را می‌نویسد، شبیه:
   ```
   https://YOURNAME.github.io/SFX_NEWS/
   ```
   این آدرس را یادداشت کنید.

### B5) ساخت کلید دسترسی (برای برنامه‌ی گوشی و cron-job.org)
1. عکس پروفایل (بالا سمت راست) ← **Settings** ← پایین منوی چپ **Developer settings**.
2. **Personal access tokens ← Fine-grained tokens ← Generate new token**.
3. Token name: `sfx-app`. Expiration: **No expiration**.
4. Repository access: **Only select repositories** ← `SFX_NEWS`.
5. Permissions ← **Repository permissions** ← این دو را روی **Read and write** بگذارید: **Contents** و **Actions**.
6. **Generate token**. کلید (با `github_pat_` شروع می‌شود) فقط یک بار نشان داده می‌شود. با دکمه‌ی کپی بردارید و جای امن نگه دارید.
7. **این کلید را جایی عمومی یا در عکس نفرستید.**

---

## بخش C: cron-job.org (حساب جدید)

cron-job.org فقط «ساعت» است و در ساعت‌های تعیین‌شده ربات را در GitHub روشن می‌کند.

1. به **cron-job.org** بروید ← Sign up ← ایمیل تأیید را بزنید.
2. بالا سمت راست اسم حساب ← **Settings** ← منطقه‌ی زمانی را **Asia/Tehran** بگذارید.
3. **Cronjobs ← CREATE CRONJOB** و دو job بسازید. تنظیمات مشترک هر دو:
   - تب **Advanced:** Request method: `POST`، Request body: `{"ref":"main"}`
   - Headers (با دکمه‌ی ADD چهار تا بسازید):
     | Key | Value |
     |---|---|
     | `Authorization` | `Bearer ` + یک فاصله + کلید GitHub |
     | `Accept` | `application/vnd.github+json` |
     | `Content-Type` | `application/json` |
     | `User-Agent` | `cron-job.org` |
   - Time zone: `Asia/Tehran`

   **job اول: اخبار شبانه**
   - Title: `SFX nightly`
   - URL (اسم کاربری خودتان را بگذارید):
     ```
     https://api.github.com/repos/YOURNAME/SFX_NEWS/actions/workflows/news.yml/dispatches
     ```
   - Execution schedule: **Every day at** ← ساعت **22** و دقیقه **00**.

   **job دوم: نتیجه‌ی واقعی**
   - Title: `SFX actuals`
   - URL:
     ```
     https://api.github.com/repos/YOURNAME/SFX_NEWS/actions/workflows/actuals.yml/dispatches
     ```
   - Execution schedule: **Custom** و در خانه‌ی Crontab expression بنویسید:
     ```
     0 0,5,10,15,20 * * *
     ```
     یعنی هر ۵ ساعت یک بار، همه‌ی روزهای هفته. هر اجرا حدود ۵ ساعت و نیم باز می‌ماند و اجراها پشت سر هم می‌آیند، پس تمام شبانه‌روز پوشش داده می‌شود. اگر در حالت خودکار آن روز خبری نباشد، اجرا همان لحظه تمام می‌شود.

4. برای هر job **CREATE** و بعد **TEST RUN** بزنید. وضعیت **204** یعنی موفق. اگر ۴۰۱ یا ۴۰۴ آمد، کلید یا آدرس یا دسترسی‌های کلید را چک کنید.

---

## بخش D: نصب برنامه روی گوشی اندروید

1. در **Chrome** گوشی، آدرس برنامه را (بخش B4) باز کنید.
2. منوی سه‌نقطه‌ی Chrome ← **Add to Home screen** (یا **Install app**) ← Install.
3. آیکن SFX روی صفحه‌ی اصلی گوشی می‌آید. با زدن آن، برنامه تمام‌صفحه باز می‌شود.
4. در برنامه، بخش **۱. اتصال به GitHub:** نام کاربری و نام مخزن خودکار پر می‌شود. کلید را (بخش B5) در خانه‌ی توکن Paste کنید ← **ذخیره و تست اتصال**. باید «اتصال برقرار شد ✓» بیاید.
5. بخش **۲. حالت:**
   - **خودکار:** ربات خودش ساعت انتشار هر خبر را از تقویم می‌داند.
   - **دستی:** در بخش ۳ ساعت‌های دلخواه (به وقت ایران) را اضافه کنید، مثلاً 17:05 و 18:40. بعد انتخاب کنید تا چند دقیقه بعد از هر ساعت منتظر انتشار بماند.
6. **ذخیره تنظیمات** را بزنید. ربات ظرف حدود یک دقیقه تنظیمات جدید را اعمال می‌کند، حتی اگر در حال اجرا باشد.
7. دکمه‌ی **همین الان بررسی کن و بفرست** هر لحظه نتیجه‌ی منتشرشده را می‌خواند و اگر هنوز نفرستاده، در کانال می‌گذارد.
8. بخش **آخرین اجراها** نشان می‌دهد ربات‌ها موفق بودند یا خطا دادند.

---

## تست اولیه (قبل از استفاده‌ی واقعی)

1. GitHub ← تب **Actions** ← **Actual results** ← **Run workflow** ← تیک **probe** و در **test_day** یک روز گذشته‌ی کاری بنویسید (مثل `2026-12-03`) ← Run workflow. لاگ مرحله‌ی «Probe the data» باید ردیف خبرها با عدد واقعی را نشان بدهد.
2. دوباره Run workflow با تیک **test_latest** و همان `test_day`: آخرین نتیجه‌ی واقعی آن روز در کانال می‌آید.

## عیب‌یابی

- **برنامه می‌گوید «دسترسی توکن کافی نیست»:** در GitHub، توکن را ویرایش کنید و **Contents** و **Actions** را روی Read and write بگذارید.
- **در Actions خطای `Blocked` یا `403`:** فارکس فکتوری جلوی سرورهای GitHub را گرفته. باید راه دیگری پیدا کنیم.
- **`chat not found` در لاگ:** ربات ادمین کانال نیست یا آیدی کانال اشتباه است.
- **کلید لو رفت:** GitHub ← Developer settings ← Fine-grained tokens ← کلید ← **Regenerate token**، و کلید جدید را در برنامه و در هدر `Authorization` هر دو job جایگزین کنید.
