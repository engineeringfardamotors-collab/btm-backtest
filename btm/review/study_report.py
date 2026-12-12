"""The numbers of a study as Persian tables, for the written report.

    py -3.12 -m btm.review.study_report --study data/out/study-nov-dec

    Writes numbers.json (what the overview dashboard is built from) and
    tables.md (the same numbers as Persian tables) into one folder, so that a
    report never carries a number that was typed by hand.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from btm.review import study_dash as dash
from btm.review.study import ROOT, publish

TF = {'M1': 'یک‌دقیقه', 'M5': 'پنج‌دقیقه', 'M15': 'پانزده‌دقیقه'}
WEEKDAYS = {'Monday': 'دوشنبه', 'Tuesday': 'سه‌شنبه', 'Wednesday': 'چهارشنبه', 'Thursday': 'پنجشنبه',
            'Friday': 'جمعه', 'Saturday': 'شنبه', 'Sunday': 'یکشنبه'}
HARVEST = {'complete': 'تأییدشده', 'review': 'نیازمند بررسی', 'running': 'در حال اجرا', 'pending': 'در انتظار'}
STAT_HEAD = ['نتیجهٔ کامل', 'نرخ برد', 'میانگین ریسک', 'مجموع ریسک', 'بیشینهٔ افت', 'ضریب سود', 'نگهداری (دقیقه)']
# The wording the dashboards use (templates/common.js); a test keeps the two equal.
LABELS = {'PASS': 'تأیید', 'FAIL': 'رد', 'UNKNOWN': 'نامعلوم', 'ACCEPTED': 'پذیرفته', 'FILTERED': 'فیلترشده',
          'MARGINAL': 'تأیید مرزی', 'UNDEFINED': 'تعریف‌نشده', 'BUY': 'خرید', 'SELL': 'فروش',
          'READY': 'آماده', 'REEVALUATED': 'دیررس · بازارزیابی‌شده', 'PENDING_LATE_POLICY': 'دیررس · سیاست تعیین نشده',
          'REJECTED_LATE': 'دیررس · ردشده',
          'ALL_BTM': 'کل آرشیو', 'CORE_4_ONLY': 'چهار شرط اصلی', 'CORE_4_PLUS_BASE': 'پایه با فیلترهای ورود',
          'CORE_4_PLUS_M15': 'پایه و تأیید پانزده‌دقیقه‌ای', 'BASE': 'حد ضرر و هدف ثابت',
          'BASE_RO_CLOSE': 'بستن پیش از رول‌اوور', 'BASE_RO_BE': 'سربه‌سر در رول‌اوور', 'CORE': 'خروج اضطراری ترکیبی',
          'FULL': 'خروج کامل (نیازمند تعریف B3)', 'TK_ONLY': 'فقط کراس معکوس', 'TP1_FULL': 'هدف اول',
          'TP2_FULL': 'هدف دوم', 'TP3_FULL': 'هدف سوم', 'TP1_FULL_RO_BE': 'هدف اول با سربه‌سر',
          'TP2_FULL_RO_BE': 'هدف دوم با سربه‌سر', 'TP3_FULL_RO_BE': 'هدف سوم با سربه‌سر',
          'COMPLETE': 'کامل', 'INCOMPLETE': 'پوشش ناقص', 'UNAVAILABLE': 'داده ناکافی',
          'core_fail': 'چهار شرط رد', 'core_unknown': 'چهار شرط نامعلوم', 'rollover': 'فیلتر رول‌اوور',
          'cluster': 'تکرار در خوشه', 'cluster_coverage_incomplete': 'پوشش خوشه ناقص',
          'cluster_leader_unverified': 'رهبر خوشه تأییدنشده', 'pending_late_policy': 'سیاست دیررس تعیین نشده',
          'rejected_late': 'رد به‌علت دیررس‌بودن', 'base_pass': 'پذیرش پایه',
          'm15_pass': 'تأیید پانزده‌دقیقه‌ای', 'm15_marginal': 'تأیید مرزی',
          'm15_fail': 'رد پانزده‌دقیقه‌ای', 'm15_unknown': 'پانزده‌دقیقه‌ای نامعلوم',
          'htf_undefined': 'تأیید تایم‌فریم بالاتر تعریف نشده', 'unconfigured_B3': 'شرط B3 تعریف نشده',
          'missing_observed_target': 'هدف مشاهده‌نشده',
          'execution_simulated': 'اجرای شبیه‌سازی‌شده', 'chart': 'فرض ورود روی خط نمودار'}
SCORES = ('0–59', '60–69', '70–79', '80–89', '90–100', 'نامعلوم')
DIGITS = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')


def fa(value, decimals=None) -> str:
    """A number as Persian text. None stays a dash: a missing value is never shown as zero."""
    if value is None:
        return '—'
    if isinstance(value, int):
        return f'{value:,}'.replace(',', '٬').translate(DIGITS)
    text = f'{value:.{decimals}f}' if decimals is not None else f'{value:g}'
    return text.replace('.', '٫').replace('-', '−').translate(DIGITS)


def pct(value) -> str:
    if value is None:
        return '—'
    hundred = round(100 * value, 1)
    return fa(int(hundred) if hundred == int(hundred) else hundred, 1) + '٪'


def tr(key) -> str:
    return LABELS.get(key, key)


def tf_label(key) -> str:
    return TF.get(key, key)


def table(head, rows) -> str:
    cell = lambda value: str(value).replace('|', '\\|').replace('\n', ' ')
    return '\n'.join(['| ' + ' | '.join(map(cell, head)) + ' |', '|' + '---|' * len(head)] +
                     ['| ' + ' | '.join(map(cell, row)) + ' |' for row in rows])


def take(counts, *keys) -> str:
    """`label n` for each key that has a count, joined for one table cell."""
    return ' · '.join(f'{tr(key)} {fa(counts[key])}' for key in keys if counts.get(key)) or '—'


def stat_cells(s) -> list:
    return [fa(s['closed']), pct(s['win_rate']), fa(s['mean_r'], 3), fa(s['total_r'], 1), fa(s['max_dd'], 1),
            fa(s['profit_factor'], 2), fa(s['avg_hold_min'], 0)]


def coverage_tables(data):
    yield 'پوشش برداشت', table(
        ['نماد', 'تایم‌فریم', 'وضعیت برداشت', 'سیگنال', 'آماده', 'ناقص', 'تیک اجرا', 'تیک بروکر', 'شکاف', 'یادداشت'],
        [[row['symbol'], tf_label(row['tf']), HARVEST.get(row['status'], row['status']), fa(row['anchors']),
          fa(row['ready']), fa(row['incomplete']), fa(row['ticks']), fa(row['broker_ticks']), fa(row['gaps']),
          row['issues'] or '—'] for row in data['coverage']])


def group_tables(data):
    yield 'سیگنال‌ها و پذیرش در چهار نما', table(
        ['نماد', 'تایم‌فریم', 'سیگنال', 'چهار شرط تأیید', 'چهار شرط رد', 'چهار شرط نامعلوم',
         *[tr(view) for view in dash.PROFILES]],
        [[g['symbol'], tf_label(g['tf']), fa(g['signals']), fa(g['core'].get('PASS', 0)), fa(g['core'].get('FAIL', 0)),
          fa(g['core'].get('UNKNOWN', 0)), *[fa(view.get('ACCEPTED', 0)) for view in g['views'].values()]]
         for g in data['groups'].values()])
    yield 'کیفیت ثبت و وضعیت ورود', table(
        ['نماد', 'تایم‌فریم', 'بدون زمان آمادگی', 'تأیید تایم‌فریم بالاتر', 'پوشش نتیجه', 'وضعیت ورود',
         'دلیل بازداشتن از نمای پایه'],
        [[g['symbol'], tf_label(g['tf']), fa(g['signals'] - g['ready']),
          take(g['confirmation'], 'PASS', 'MARGINAL', 'FAIL', 'UNKNOWN', 'UNDEFINED'),
          take(g['coverage'], 'COMPLETE', 'INCOMPLETE', 'UNAVAILABLE'),
          take(g['execution'], 'READY', 'REEVALUATED', 'PENDING_LATE_POLICY', 'REJECTED_LATE', 'UNKNOWN'),
          take(g['reasons'][dash.BASE], *sorted(g['reasons'][dash.BASE]))]
         for g in data['groups'].values()])


def result_tables(data):
    yield 'نتیجهٔ نمای پایه با سیاست «حد ضرر و هدف ثابت»، اجرای شبیه‌سازی‌شده، به تفکیک نماد و تایم‌فریم', table(
        ['نماد', 'تایم‌فریم', 'پذیرفته در نما', 'نتیجهٔ کامل', 'ناتمام یا نامعلوم', 'نرخ برد', 'میانگین ریسک',
         'مجموع ریسک', 'بیشینهٔ افت', 'ضریب سود', 'نگهداری (دقیقه)'],
        [[g['symbol'], tf_label(g['tf']), fa(s['signals']), fa(s['closed']), fa(s['unresolved']), pct(s['win_rate']),
          fa(s['mean_r'], 3), fa(s['total_r'], 1), fa(s['max_dd'], 1), fa(s['profit_factor'], 2), fa(s['avg_hold_min'], 0)]
         for g in data['groups'].values() for s in [g['stats'][dash.BASE][dash.SIMULATED]['BASE']]])
    for mode in dash.MODES:
        yield f'چهار نما در هر تایم‌فریم با سیاست «حد ضرر و هدف ثابت»، {tr(mode)}', table(
            ['تایم‌فریم', 'نما', 'پذیرفته در نما', *STAT_HEAD],
            [[tf_label(tf), tr(view), fa(s['signals']), *stat_cells(s)]
             for tf, t in data['timeframes'].items() for view, modes in t['views_stats'].items()
             for s in [modes[mode]['BASE']]])
        yield f'سیاست‌های خروج روی سیگنال‌های پذیرفته در نمای پایه، {tr(mode)}', table(
            ['تایم‌فریم', 'سیاست خروج', 'پذیرفته در نما', *STAT_HEAD],
            [[tf_label(tf), tr(policy), fa(t['signals']), *stat_cells(s)]
             for tf, t in data['timeframes'].items() for policy, s in t['exit'][mode].items()
             if s['closed'] or policy in dash.MAIN])


def paired_tables(data):
    for tf, by_mode in data['paired'].items():
        for mode, by_policy in by_mode.items():
            for policy, paired in by_policy.items():
                c, d = paired['coverage'], paired['drawdown']
                title = (f'اثر الزام تأیید پانزده‌دقیقه‌ای · تایم‌فریم {tf_label(tf)} · {tr(mode)} · {tr(policy)} · '
                         f'پایهٔ نامعلوم {fa(c["unknown_base"])} · نتیجهٔ ناتمام یا ناموجود {fa(c["missing_outcomes"])} · '
                         f'بیشینهٔ افت سرمایه: پایه {fa(d[dash.BASE], 1)}، با تأیید {fa(d["CORE_4_PLUS_M15"], 1)}')
                rows = [[tr(status), fa(g['n_signals']), fa(g['n_outcomes']), pct(g['win_rate']),
                         fa(g['mean_net_r'], 3), fa(g['total_net_r'], 1)] for status, g in paired['groups'].items()]
                yield title, table(['تأیید پانزده‌دقیقه‌ای', 'سیگنال', 'نتیجهٔ کامل', 'نرخ برد', 'میانگین ریسک',
                                    'مجموع ریسک'], rows)


def breakdown(title, order, buckets, label=str) -> str:
    """Closed simulated trades grouped by score, direction, weekday or hour, in a fixed order."""
    rows = [[label(name).translate(DIGITS), fa(b['n']), pct(b['win_rate']), fa(b['mean_r'], 3), fa(b['total_r'], 1)]
            for name, b in sorted(buckets.items(), key=lambda item: order.index(item[0]))]
    return table([title, 'نتیجهٔ کامل', 'نرخ برد', 'میانگین ریسک', 'مجموع ریسک'], rows)


def breakdown_tables(data):
    for tf, t in data['timeframes'].items():
        where = f'تایم‌فریم {tf_label(tf)} · نمای پایه · حد ضرر و هدف ثابت'
        yield f'امتیاز BTM و نتیجه · {where}', breakdown('امتیاز', list(SCORES), t['score']['BASE'])
        yield f'جهت سیگنال و نتیجه · {where}', breakdown('جهت', ['BUY', 'SELL'], t['direction']['BASE'], tr)
        yield f'روز هفته و نتیجه · {where}', breakdown('روز', list(WEEKDAYS), t['weekday']['BASE'], WEEKDAYS.get)
        yield f'ساعت سرور و نتیجه · {where}', breakdown('ساعت', list(range(24)), t['hour']['BASE'])


def sections(data) -> list:
    return [*coverage_tables(data), *group_tables(data), *result_tables(data), *paired_tables(data),
            *breakdown_tables(data)]


def document(data) -> str:
    study = data['study']
    parts = ['# جدول‌های مطالعهٔ سیگنال‌های BTM PRO', '',
             f"بازهٔ {study['start']} تا {study['until']}، زمان سرور {study['server']}. "
             'این فایل با `py -3.12 -m btm.review.study_report` ساخته شده و عدد خام هر جدول در `numbers.json` است.', '',
             'ریسک بر حسب R (فاصلهٔ ورود تا حد ضرر) است. «—» یعنی آن مقدار وجود ندارد یا حساب نشده است. '
             'سیگنال با نتیجهٔ ناتمام یا نامعلوم وارد میانگین نمی‌شود.', '']
    for title, body in sections(data):
        parts += [f'## {title}', '', body, '']
    return '\n'.join(parts)


def with_view_stats(data, groups):
    """Statistics of each view per timeframe; the overview page charts them but does not tabulate them."""
    for tf, t in data['timeframes'].items():
        rows = dash.ordered([row for key, members in groups.items() if key[1] == tf for row in members])
        t['views_stats'] = {view: {mode: {'BASE': dash.trade_stats(dash.accepted(rows, i), mode, 'BASE')}
                                         for mode in dash.MODES} for i, view in enumerate(dash.PROFILES)}
    return data


def build(args):
    study = args.study.resolve()
    header, profiles, groups = dash.load(study)
    data = with_view_stats(dash.overview(header, profiles, groups, dash.coverage_rows(dash.batch_of(study, header))),
                           groups)
    out = args.out or ROOT / 'reports' / study.name.removeprefix('study-')
    publish(out / 'numbers.json', json.dumps(data, ensure_ascii=False, indent=1) + '\n')
    publish(out / 'tables.md', document(data))
    print(f'Report tables written to {out}', flush=True)

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='action', required=True)
    run = commands.add_parser('build')
    run.add_argument('--study', type=Path, required=True)
    run.add_argument('--out', type=Path, help='Default: reports/<study name without "study-">')
    build(parser.parse_args(argv))


if __name__ == '__main__':
    main()
