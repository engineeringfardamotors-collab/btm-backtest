# ادامهٔ پروژه روی سیستم شرکت

## وضعیت نسخهٔ ذخیره‌شده

- بازهٔ مطالعه از ۱ نوامبر ۲۰۲۶ تا ابتدای ۱۲ دسامبر ۲۰۲۶ به وقت سرور `ePlanet-MT5` است. آخرین روز معاملاتی در بازه ۱۱ دسامبر است.
- فایل‌های قیمت هر ۱۱ نماد در تایم‌فریم‌های `M1`، `M5` و `M15` در `data/raw/eplanet-2026-11-01_to_2026-12-12` ذخیره شده‌اند. نمادها هفت جفت‌ارز اصلی، طلا، نفت آمریکا، نفت برنت و داوجونز هستند.
- برداشت هر ۳۳ ترکیب کامل است. تعداد تیک‌های هر اجرا با تاریخچهٔ بروکر تطبیق دارد و فهرست برداشت ۱۴٬۳۱۸ سیگنال یکتا دارد. جزئیات در `data/out/harvest-nov-dec/coverage.csv` و `queue.json` است. ژورنال‌ها به‌صورت `jsonl.gz` همراه با هش محتوای اصلی، تنظیمات تستر و فهرست سیگنال‌ها ذخیره شده‌اند.
- آخرین مطالعهٔ منتشرشده در `data/out/study-nov-dec/study.json` و `profiles.json` مشخص است. نتیجه‌های محاسبه‌شده در `groups/` محفوظ‌اند. ممکن است صف از مطالعه جلوتر باشد. `study build` موارد جدید یا فاقد حافظهٔ معتبر را محاسبه می‌کند.
- پیش‌نمایش مرورگر، تصاویر بازبینی و مقایسهٔ نمودار جاوااسکریپت و پایتون در `data/out/dashboards/test/` هستند. این فایل‌ها نمونه‌اند و پوشش نهایی ۳۳ ترکیب را نشان نمی‌دهند.
- دو برداشت آزمایشی ۱۱ دسامبر در `data/out/harvest-pilot-dec11` و `data/out/harvest-pilot-fast-dec11` هستند. تصمیم‌های پژوهشی باز در `OPEN_QUESTIONS.md` ثبت شده‌اند. مطالعهٔ شش‌ماهه به فاز بعد موکول شده و دادهٔ یک‌دقیقه‌ای آزمایشی آن ناقص است.

## باز کردن نتایج و ادامهٔ محاسبه

اگر مخزن روی سیستم شرکت وجود دارد، از شاخهٔ `main` دستور `git pull --ff-only` را بزنید. برای دریافت بار اول از `git clone https://github.com/engineeringfardamotors-collab/btm-backtest.git` استفاده کنید. دستورهای زیر از ریشهٔ مخزن اجرا می‌شوند و اجرای متاتریدر لازم ندارند.

```console
py -3.12 -m pip install -r requirements.txt
py -3.12 -m btm.harvest_batch verify --batch data/out/harvest-nov-dec
py -3.12 -m btm.review.study status --study data/out/study-nov-dec
py -3.12 -m btm.review.study_dash build --study data/out/study-nov-dec --prices data/raw/eplanet-2026-11-01_to_2026-12-12
```

نمای کلان را از `data/out/dashboards/nov-dec/index.html` باز کنید. کاوشگر هر نماد یک فایل مستقل در همان پوشه است. برای اضافه‌کردن برداشت‌های تأییدشده به مطالعه و تولید جدول‌های گزارش، این فرمان‌ها را اجرا کنید.

```console
py -3.12 -m btm.review.study build --batch data/out/harvest-nov-dec --prices data/raw/eplanet-2026-11-01_to_2026-12-12
py -3.12 -m btm.review.study_dash build --study data/out/study-nov-dec --prices data/raw/eplanet-2026-11-01_to_2026-12-12
py -3.12 -m btm.review.study_report build --study data/out/study-nov-dec
```

جدول‌های گزارش و دادهٔ عددی آن در `reports/nov-dec/tables.md` و `reports/nov-dec/numbers.json` ساخته می‌شوند. گزارش تحلیلی و تصاویر نهایی پس از تکمیل مطالعه تهیه می‌شوند.

## انتقال برداشت‌های ناتمام به سیستم شرکت

اگر برداشت روی لپ‌تاپ ادامه دارد، همان‌جا بگذارید تمام شود و آخرین تغییرات مخزن را بگیرید. برای اجرای باقی صف روی سیستم شرکت، ابتدا اجرای لپ‌تاپ را متوقف کنید تا دو سیستم جداگانه ادامهٔ یک صف را اجرا نکنند. سپس:

1. به حساب `ePlanet-MT5` روی ترمینال شرکت وارد شوید و `py -3.12 -m pip install MetaTrader5` را اجرا کنید. نسخهٔ خریداری‌شده و همسان `BTM_PRO.ex5` را در `MQL5/Indicators` بگذارید. آن فایل و اطلاعات ورود حساب در مخزن وجود ندارند.
2. فایل `mql5/SignalHarvesterFast.ex5` را با همین نام و `mql5/SignalHarvester.ex5` را با نام `SignalHarvesterArchive.ex5` در `MQL5/Experts/btm` نصب کنید. صف هش فایل‌های نصب‌شده را با مقادیر زمان برداشت تطبیق می‌دهد.
3. در `data/out/harvest-nov-dec/queue.json` فقط مسیرهای `terminal` (فایل `terminal64.exe`)، `data` (پوشهٔ دادهٔ همان ترمینال)، `common` (پوشهٔ مشترک `Terminal/Common/Files/btm`) و `prices` (مسیر مطلق پوشهٔ قیمت‌های داخل مخزن) را با مسیرهای سیستم شرکت جایگزین کنید. اگر اجرای فعال لپ‌تاپ واقعاً به سیستم شرکت منتقل نشده، وضعیت همان کار را از `running` به `pending` برگردانید و سابقهٔ تلاش آن را حفظ کنید. وضعیت `complete` و هش‌ها باید از ضبط اصلی باقی بمانند.
4. ابتدا وضعیت را بخوانید و سپس با `resume` صف را ادامه دهید. بعد از پایان برداشت، `pack` و `verify` را اجرا کنید و مطالعه و داشبوردها را دوباره بسازید.

```console
py -3.12 -m btm.harvest_batch status --batch data/out/harvest-nov-dec
py -3.12 -m btm.harvest_batch resume --batch data/out/harvest-nov-dec
py -3.12 -m btm.harvest_batch pack --batch data/out/harvest-nov-dec
py -3.12 -m btm.harvest_batch verify --batch data/out/harvest-nov-dec
```

## قواعد بازبینی

قیمت بروکر مبنای محاسبه است و تصاویر برای تطبیق‌اند. در هر لحظهٔ تصمیم فقط داده‌های در دسترس تا همان لحظه به کار می‌روند. بازبین و ثبت‌کننده سفارش نمی‌فرستند. شمارهٔ حساب، رمز عبور و کلید خصوصی نباید وارد مخزن شوند.
