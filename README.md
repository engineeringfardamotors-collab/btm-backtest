# BTM Ichimoku backtest

Research backtester for BTM_PRO signals on MT5 (spec: architecture specification, Sections 0-14).

## Quick start

    pip install -r requirements.txt
    # 1) price data: run mql5/DataExporter.mq5 in MT5 and copy MQL5/Files/btm/* to data/raw,
    #    or pull read-only from a running terminal (needs Python <=3.12):
    py -3.12 -m btm.data.mt5_pull --symbols US100.st,DowJones.st --from 2026-11-20 --to 2026-12-12
    # 2) signal history: see "Harvesting BTM signals" below
    python -m btm.cli run --signals <signals.csv | harvest_*.csv>
    python -m pytest -q tests

## Harvesting BTM signals (no indicator source needed)

BTM PRO draws entry/SL/TP only for the latest signal (vendor-confirmed), so history is
replayed instead of read:

1. Use a local visual M5 test with optimization disabled and `btm/SignalHarvester` selected. Install the purchased `BTM_PRO.ex5` in `MQL5/Indicators`. The EA requests BTM with `iCustom` and attaches the handle to its chart. Its Level 4 inputs default to the values in the saved chart template.
2. For a smoke test, select US100.st from 2026.12.10 to 2026.12.12 and use a fresh file tag. Check the journal for `BTM_PRO attached` or the load/attachment error code. The final summary reports calculated bars, panel visibility, levels and the number of records.
3. Inspect `Terminal/Common/Files/btm/harvest_<symbol>_M5_<tag>.csv`. Validate the December 11 reference signal against the chart before collecting a longer history. Then pass the CSV to `python -m btm.cli run --signals <file>`.


Outputs land in data/out: report.html, main_table, filtered_table, strategy_comparison,
conditional, signals, simulations, events (CSV + Parquet) and results.sqlite. Every run
records the config hash and data range.

## برداشت گروهی سیگنال‌های ePlanet در ویندوز

فرمان زیر از نسخهٔ آرشیوی ثبت‌کننده روی ترمینال نصب‌شده استفاده می‌کند. پایتون ۳٫۱۲، وابستگی‌های پروژه و ورود قبلی به حساب همین بروکر لازم است. فرمان `prepare` فقط پوشهٔ جدید صف می‌سازد. ابتدا آزمون مرجع ۱۱ دسامبر را آماده و اجرا کنید:

```console
py -3.12 -m btm.harvest_batch prepare --batch data/out/harvest-pilot-dec11 --pilot
py -3.12 -m btm.harvest_batch run --batch data/out/harvest-pilot-dec11
```

اگر ترمینال ePlanet باز باشد، صف منتظر خروج عادی آن می‌ماند. پس از آزادشدن ترمینال، هر کار آن را با تنظیمات مستقل تستر بصری باز می‌کند. اگر زبانهٔ زنده، ربات یا کاری روی حساب فعال است، زمان آزاد دیگری را برای برداشت انتخاب کنید. هیچ رمز عبوری به صف داده نمی‌شود. برای اجرای مرجع، فایل اصلی اجرای دستی در `Common/Files/btm` باید موجود باشد؛ مسیر جایگزین با `--reference` قابل تعیین است. نتیجهٔ مرجع باید `complete` و شامل هشت سیگنال برابر با اجرای دستی باشد.

پس از تطبیق آزمون مرجع، دستورهای دورهٔ اصلی برای هفت جفت‌ارز، طلا، دو نفت و داوجونز در سه تایم‌فریم چنین‌اند:

```console
py -3.12 -m btm.harvest_batch prepare --batch data/out/harvest-nov-dec --start 2026-11-01 --until 2026-12-12
py -3.12 -m btm.harvest_batch run --batch data/out/harvest-nov-dec
py -3.12 -m btm.harvest_batch status --batch data/out/harvest-nov-dec
```

`--until` حد بالای انحصاری به ساعت سرور است. در مجموعهٔ فعلی، آخرین کندل‌های موجود مربوط به جمعه ۱۱ دسامبرند. تستر تاریخ روزانه می‌پذیرد؛ در صورت استفاده از برش ساعتی، نمایه فقط مشاهدات قبل از برش را صادر می‌کند. برای مقایسهٔ پوشش اجرای کامل، فایل‌های مرجع یک‌دقیقه‌ای باید تا پایان بازهٔ تستر را پوشش دهند. مسیر قیمت‌ها با `--prices` و محل نصب و داده‌ها با `--terminal`، `--data` و `--common` قابل تنظیم است.

هر تلاش یک زیرپوشه با تنظیمات تستر و ژورنال اصلی دارد. `coverage.csv` نتیجهٔ بررسی هر کار و `signals.json` سیگنال‌های یکتای اجراهای تأییدشده را نگه می‌دارد. در هر اجرای موفق شمار مشاهدات آماده و ناقص جداست. وضعیت `review` یعنی شواهد برای پذیرش خودکار کافی نبوده‌اند؛ علت دقیق در `queue.json` و `coverage.csv` ثبت می‌شود. فایل‌های ورودی اصلی و تمام تلاش‌های قبلی حفظ می‌شوند.

در برداشت گروهی از ثبت‌کنندهٔ سریع `btm\SignalHarvesterFast.ex5` استفاده می‌شود. این نسخه آبجکت‌های چارت را فقط در ابتدای هر کندل تازه می‌خواند، نه در هر تیک؛ اندیکاتور سیگنال را فقط با بسته‌شدن کندل عوض می‌کند. فایل قدیمی `harvest_*.csv` هم نوشته نمی‌شود، چون ژورنال اصلی همهٔ اطلاعات را دارد. اجرای مرجعِ یک‌روزه به‌طور پیش‌فرض از ثبت‌کنندهٔ اصلی استفاده می‌کند؛ با `--expert fast` می‌توان همان مرجع را با نسخهٔ سریع هم گرفت و دو خروجی را مقایسه کرد. داوجونز (`DowJones.st`) در فهرست نمادها هست؛ در مجموع ۱۱ نماد و ۳۳ ترکیب.

صف طولانی با اولین مورد مشکوک متوقف نمی‌شود: آن کار با وضعیت `review` کنار می‌رود و کار بعدی شروع می‌شود. اگر چند مورد پشت‌سرهم نیاز به بررسی داشته باشند، صف متوقف می‌شود؛ این تعداد با `--max-review` تنظیم می‌شود (پیش‌فرض ۳). برای بازه‌های بلندتر از یک ماه، تاریخچهٔ تیک را پیش از برداشت با `py -3.12 tools/warm_tick_history.py` روی ترمینال دانلود کنید؛ ترمینل آن را تنبل دریافت می‌کند و درخواست ماهِ دانلودنشده رد می‌شود. سقف هر درخواست کندل ۱۰۰٬۰۰۰ است، پس در دریافت قیمت از بخش‌های کوتاه‌تر از ۴۵ روز استفاده کنید.

با `Ctrl+C` صف متوقف می‌شود و اجرای فعال می‌تواند در تستر تمام شود. پس از آن `resume --batch ...` همان تلاش را بررسی می‌کند. بعد از بررسی و رفع علت `review`، دستور `resume --batch ... --retry` فقط کارهای ناتمام را با برچسب تازه اجرا می‌کند. اگر فایل ژورنال پیشرفت نکند، صف پس از ۳۰ دقیقه پیام می‌دهد و متوقف می‌شود؛ این زمان با `--idle-minutes` تنظیم می‌شود.

اعتبارسنجی هر اجرا شمار تیک تستر را با تاریخچهٔ تیک بروکر مقایسه می‌کند. پکیج `MetaTrader5` اگر ترمینالی باز نباشد یکی باز می‌کند و باز نگه می‌دارد؛ صف فقط ترمینالی را می‌بندد که خودش برای این مقایسه باز کرده است و ترمینال بازِ کاربر را دست نمی‌زند.

### بسته‌بندی ژورنال‌ها برای مخزن

ژورنال خام یک اجرای یک‌ماهه چند مگابایت متن است و گیت انتهای سطرهای آن را بازنویسی می‌کند. این فرمان هر ژورنالِ بایگانی‌شده را به یک نسخهٔ `gzip` دقیق تبدیل می‌کند و فایل خام را پس از خواندن و مقایسه حذف می‌کند. همهٔ خواننده‌ها هر دو شکل را می‌پذیرند و صف نام فایل خام را در `queue.json` نگه می‌دارد. اجرای دوباره فقط کار ناتمام را انجام می‌دهد.

```console
py -3.12 -m btm.harvest_batch pack --batch data/out/harvest-nov-dec
py -3.12 -m btm.harvest_batch verify --batch data/out/harvest-nov-dec
```

`verify` هر ژورنال را می‌خواند و با هش `sha256` که هنگام برداشت ثبت شده مقایسه می‌کند. آن را پس از هر `clone` یا `pull` روی سیستم تازه اجرا کنید؛ خروجی غیرصفر یعنی آرشیو سالم نیست.

## مطالعهٔ کل برداشت و داشبوردهای فارسی

مطالعه همهٔ سیگنال‌های اجراهای تأییدشدهٔ یک صف را روی تایم‌فریم خودشان ارزیابی می‌کند: برش بسته‌شدن کندل سیگنال و برش لحظهٔ تصمیم، چهار شرط ایچیموکو، تأیید تایم‌فریم بالاتر و نتیجهٔ ۴۸ ساعته برای همهٔ سیاست‌های خروج در دو مدل قیمت. فرمان‌ها از ریشهٔ پروژه اجرا می‌شوند:

```console
py -3.12 -m btm.review.study build --batch data/out/harvest-nov-dec
py -3.12 -m btm.review.study status --study data/out/study-nov-dec
py -3.12 -m btm.review.study_dash build --study data/out/study-nov-dec
```

- **دامنه:** سیگنالی وارد مطالعه می‌شود که کندلش در بازهٔ `[start, until)` صف باز و بسته شده باشد. دیتای پیش از شروع فقط برای گرم‌شدن اندیکاتور است.
- **حافظه:** نتیجهٔ هر نماد و تایم‌فریم در `data/out/study-nov-dec/groups` نگه داشته می‌شود و تا زمانی که ژورنال، پوشهٔ قیمت‌ها و تنظیمات تغییر نکرده دوباره استفاده می‌شود؛ پس می‌توان هم‌زمان با برداشت اجرا کرد و در پایان فقط ترکیب‌های تازه محاسبه می‌شوند. اثرانگشت از محتوای فایل‌ها ساخته می‌شود، نه مسیر آن‌ها، و روی سیستم دیگر هم معتبر می‌ماند.
- **پروفایل‌ها:** چهار نما (`ALL_BTM`، `CORE_4_ONLY`، `CORE_4_PLUS_BASE`، `CORE_4_PLUS_M15`) روی سیگنال‌های هر تایم‌فریم جدا اعمال می‌شوند تا قاعدهٔ خوشه سیگنال‌های یک اندازهٔ نمودار را با هم مقایسه کند. گروه‌های همبستگی فقط نمادهای برداشت‌شده را در بر می‌گیرند.
- **پنجرهٔ رول‌اوور:** نمادی که شکاف روزانهٔ تکرارشونده در کندل‌های یک‌دقیقه‌اش دارد، پنجره را از همان شکاف می‌گیرد (طلا، دو نفت و داوجونز). بقیه پنجرهٔ پیش‌فرض تنظیمات را دارند.
- **تأیید تایم‌فریم بالاتر:** کندل بستهٔ پانزده‌دقیقه‌ای نسبت به لحظهٔ تصمیم است. برای سیگنال‌های پانزده‌دقیقه‌ای تایم‌فریم بالاتری تعریف نشده و نمای `CORE_4_PLUS_M15` برای آن‌ها «نامعلوم» است.

داشبورد دو صفحه دارد: نمای کلان (`index.html`) و کاوشگر هر نماد. هر صفحه یک فایل `html` مستقل با همهٔ داده درون خودش است و بدون سرور در مرورگر باز می‌شود. خروجی پیش‌فرض `data/out/dashboards/nov-dec` است؛ با `--out` مسیر و با `--page overview` یا `--page EURUSD.st` فقط یک صفحه ساخته می‌شود. داشبوردها در مخزن نیستند و از روی مطالعه در چند ثانیه دوباره ساخته می‌شوند.

نمای کلان پوشش برداشت، آمار هر نماد و تایم‌فریم، ریسک تجمعی، مقایسهٔ سیاست‌های خروج، اثر الزام تأیید پانزده‌دقیقه‌ای، جدول امتیاز و جهت و ساعت و روز هفته و جدول کیفیت ثبت را دارد. کاوشگر هر نماد فهرست سیگنال‌ها با فیلتر، برش لحظهٔ تصمیم روی نمودار شمعی، جدول شرایط، سطوح، حکم پروفایل‌ها، نمودار نتیجه با اسلایدر زمان و رویدادهای مسیر قیمت و آمار نتیجه را نشان می‌دهد. نمودار جاوااسکریپت با همان تابع پایتون که تصاویر بستهٔ بازبین را می‌کشد مقایسه شده و خروجی یکی است.

جدول‌های عددی گزارش مکتوب از همین مطالعه ساخته می‌شوند تا عددی دستی وارد گزارش نشود:

```console
py -3.12 -m btm.review.study_report build --study data/out/study-nov-dec
```

خروجی `reports/nov-dec/tables.md` (جدول‌های فارسی) و `numbers.json` (همان داده‌ای که نمای کلان از آن ساخته می‌شود) است.

پوشهٔ مطالعه، صف و قیمت‌ها با نام در چیدمان مخزن پیدا می‌شوند؛ مسیر مطلقِ ثبت‌شده روی سیستم برداشت فقط راهنماست. پس همین فرمان‌ها بعد از `clone` روی سیستم دیگر هم بدون بازمحاسبه کار می‌کنند.

`python -m pytest -q tests` آزمون‌های این بخش را هم اجرا می‌کند: `tests/test_study.py` برای مطالعه و صفحه‌ها و `tests/test_harvest_batch.py` برای صف، بسته‌بندی و اعتبارسنجی.

## Continuing on another machine

The project is versioned in the private repository
`https://github.com/engineeringfardamotors-collab/btm-backtest`. On the new machine:

```console
git clone https://github.com/engineeringfardamotors-collab/btm-backtest.git
py -3.12 -m pip install -r requirements.txt MetaTrader5
py -3.12 -m pytest -q tests
py -3.12 -m btm.harvest_batch verify --batch data/out/harvest-nov-dec
py -3.12 -m btm.review.study_dash build --study data/out/study-nov-dec
```

The last two lines need no terminal: they check that the packed journals survived the clone and
rebuild the Persian dashboards from the committed study.

Read `HANDOFF.md` first: it lists what is not in the repository (the ePlanet terminal with a
logged-in account, and the purchased `BTM_PRO.ex5` indicator), where the work stands, and the
rules that must not be broken. Commit and push at the end of every working session.

## Signal CSV format

    id,symbol,direction,arrow_time,label_time,score,entry,sl,tp1,tp2,...

arrow_time is the open time of the bar where the arrow / entry line start (server time).
Missing TPs are filled as entry +/- n*R up to btm.n_tp_max.

## بازبینی تاریخی روی چارت متاتریدر

فایل `mql5/BTMHistoricalReviewer.ex5` را در `MQL5/Experts/btm` و پوشهٔ کامل
`data/out/btm-review-dec11` را در `Terminal/Common/Files/btm/review` بگذارید. در
`Navigator` روی `Expert Advisors` گزینهٔ `Refresh` را بزنید. بازبین را روی چارت عادی
`US100.st` یا `USDJPY.st` اجرا کنید و `InpBundle=btm-review-dec11` را وارد کنید.
بازبین به اندیکاتور خریداری‌شده یا اجازهٔ معامله نیاز ندارد.

1. سطر سیگنال را انتخاب کنید و `Go to signal bar` را بزنید. روی تایم‌فریم‌های دیگر، جای
   تاریخی سیگنال ثابت است. `Open M5` چارت پنج‌دقیقه‌ای را به همان زمان می‌برد.
2. `Replay signal` پنجرهٔ مستقل را باز می‌کند. `Signal` برش کلوز کندل و `Decision`
   برش آمادگی برای اقدام را نمایش می‌دهد. فقط کندل‌های بسته تا همان زمان در فریم وجود
   دارند. سمت راست برش، ابر پیشرو از داده‌های معلوم همان زمان رسم می‌شود. متاتریدر برای
   ترسیم روی نماد سفارشی به یک میله نیاز دارد. نماد داخلی بازپخش فقط یک میلهٔ مصنوعی ثابت
   از سال ۲۰۰۰ دارد. اطلاعات بازار در این پنجره از فریم پایتون می‌آید.
3. `Show outcome` را بزنید و حالت `chart` یا `execution_simulated` و سیاست خروج را
   انتخاب کنید. `Hide outcome` به برش کور برمی‌گردد. روی چارت عادی همچنان تاریخچهٔ بازار
   قابل مشاهده است.
4. `Filter` بین کل آرشیو، چهار شرط اصلی، پروفایل پایه، پروفایل پایه همراه M15 و وضعیت
   M15 می‌چرخد. `Status` و `Included/Excluded` فهرست را محدود می‌کنند. `All symbols`،
   `Side` و تاریخ‌ها دامنهٔ فهرست را عوض می‌کنند. `Reset` همهٔ وضعیت‌ها را برای نماد
   جاری برمی‌گرداند. `Lines` میان سطح‌های سیگنال انتخابی و سطح‌های همهٔ موارد قابل نمایش
   تغییر می‌کند. نشان `REF` یعنی فایل قدیمی جای فلش اصلی را نگه نداشته است.

### بازتولید بستهٔ نمونه

از ریشهٔ پروژه با یک نام خروجی تازه اجرا کنید. `--select` فقط محدودهٔ مرور را مشخص
می‌کند. رهبر خوشه با تمام ورودی‌ها بررسی می‌شود. برای دیدن همهٔ موارد، `--select`
را حذف کنید.

```text
python -m btm.review.bundle data/raw/harvest_US100.st_M5_check1_unique.csv reference/review_inputs/objects_USDJPY.st_M5.csv --server ePlanet-MT5 --out data/out/btm-review-dec11-new --select US100.st "2026-12-11 10:55" --select US100.st "2026-12-11 06:45" --select USDJPY.st "2026-12-11 05:25"
```

در بسته، `archive.json` دادهٔ خام، دو فایل `*_snapshot.json` برش‌های تصمیم، و
`outcome.json` نتیجهٔ جداگانه‌اند. فایل `coverage.json` منشأ و محدودیت داده را اعلام
می‌کند. مقایسهٔ جفت‌شدهٔ M15 در `comparison.json` ثبت می‌شود و آمار مربوط به دامنهٔ
ساخت همان بسته است. فیلتر چارت فهرست را تغییر می‌دهد. برای مقایسهٔ آماری یک نماد یا
بازهٔ دیگر، بسته را با دامنهٔ مدنظر دوباره صادر کنید. برای تأیید هم‌خوشگی می‌توان
`--coverage` را با یک فایل JSON از بازه‌های پیوسته و تأییدشدهٔ جریان سیگنال اعضای
خوشه به کار برد. بدون آن، پوشش ناقص به‌صراحت `UNKNOWN` می‌ماند.

### ضبط تازه و محدودیت نمونه

نسخهٔ جدید `SignalHarvester.ex5` علاوه بر CSV سازگار با بک‌تست قبلی، فایل‌های
`observations_*.jsonl` را در `Common/Files/btm` می‌نویسد. در تستر بصری محلی روی
`M5`، بهینه‌سازی را خاموش کنید و برای هر اجرا یک `InpFileTag` تازه بدهید. می‌توانید
زمان شروع و پایان درخواستی را هم در `InpRequestedFrom` و `InpRequestedTo` ثبت کنید.
برای مشاهدهٔ زنده، فعال کردن `InpAllowLiveCapture` صریح است. فایل JSONL ورودی مستقیم
بستهٔ بازبین است و تغییرات، داده‌های ناقص و پوشش را حفظ می‌کند.

در بستهٔ نمونه، زمان انتشار USDJPY از آبجکت‌های گذشته‌نگر قابل اثبات نیست. برش
کندل، رد C2 و C3 را نشان می‌دهد و اجرای قابل اقدام نامعلوم می‌ماند. در نمونهٔ
US100 ساعت ۱۰:۵۵، زمان، امتیاز و سطوح بازپخش موجودند. موقعیت دقیق فلش و امتداد خط
در ثبت قدیمی موجود نیست. پروفایل‌های دارای هم‌خوشگی برای موارد فاقد پوشش تأییدشده
نامعلوم‌اند. سیاست دیررس تا تعیین `review.late_policy` اجرا تولید نمی‌کند. `FULL`
در بازبین با وضعیت ناموجود مشخص می‌شود تا تعریف B3 تأیید شود. خروجی نمونه برای
نتیجه‌گیری آماری دربارهٔ M15 کافی نیست.

### شواهد آزمون

- `python -m pytest -q` مجموعهٔ پروژه و آزمون‌های آرشیو، ارزیاب، شبیه‌ساز و ثبات تصویر
  پس از تغییر کندل‌های آینده را اجرا می‌کند.
- `data/out/review-verification` تصاویر و گزارش آزمون روی نسخهٔ جداگانهٔ متاتریدر
  را دارد. بستهٔ آزمون رابط، نسخهٔ آزمایشی همین سه پرونده و سیاست BASE بود.
- `reference/review_ichimoku_parity.csv` قیاس خروجی بومی ایچیموکو با پایتون را دارد.
  برای بازاجرا، فایل‌های خام M5 دو نماد را در `Common/Files/btm/parity` و
  `mql5/ReviewParity.ex5` را در `MQL5/Scripts` بگذارید و اسکریپت را در ترمینال
  آزمایشی اجرا کنید. نتیجه در همان پوشهٔ مشترک با نام `native.csv` نوشته می‌شود.
