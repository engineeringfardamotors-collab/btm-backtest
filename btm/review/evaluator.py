"""Point-in-time review evidence and paired comparisons, using broker server time."""
from __future__ import annotations

import math
from collections import defaultdict, deque
from dataclasses import replace
from datetime import date, datetime

import numpy as np
import pandas as pd

from btm.analytics.metrics import max_drawdown
from btm.data.loaders import OHLC_COLS, in_window
from btm.data.market import Market, bar_minutes
from btm.features.context import context_features
from btm.features.recording_checks import chikou_free, path_check
from btm.indicators.atr import atr
from btm.indicators.ichimoku import from_config as ichimoku
from btm.signals.loader import Signal
from btm.signals.validator import validate


PROFILES = ('ALL_BTM', 'CORE_4_ONLY', 'CORE_4_PLUS_BASE', 'CORE_4_PLUS_M15')


def _time(value):
    stamp = pd.to_datetime(value, errors='coerce')
    return stamp if pd.notna(stamp) else None


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _json(value):
    if isinstance(value, dict):
        return {str(k): _json(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json(v) for v in value]
    if isinstance(value, np.generic):
        return _json(value.item())
    if pd.isna(value):
        return None
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.isoformat(sep=' ')
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float):
        return _number(value)
    return value


def _state_at(case, cutoff):
    if cutoff is None:
        return {}, None
    revisions = case.get('revisions')
    if revisions:
        available = [(dt, r.get('evidence_kind') == 'raw_observation', int(r.get('revision') or 0), r)
                     for r in revisions if (dt := _time(r.get('observed_at'))) is not None and dt <= cutoff]
        if available:
            dt, _, _, state = max(available, key=lambda item: item[:3])
            return state, dt
        return {}, None
    # Without revision history a state is known only at its observation time.
    # first_seen_time can describe an earlier incomplete panel.
    dt = _time(case.get('observed_at')) or _time(case.get('ready_time'))
    if dt is not None and dt <= cutoff:
        return case, dt
    return {}, None


def _condition(lhs, rhs, direction, risk, reference, *, reason=None):
    left, right = _number(lhs), _number(rhs)
    margin = None
    if left is not None and right is not None and direction in ('BUY', 'SELL'):
        margin = right - left if direction == 'SELL' else left - right
    passed = margin > 0 if margin is not None else None
    return {'status': 'UNKNOWN' if passed is None else 'PASS' if passed else 'FAIL',
            'pass': passed, 'lhs': left, 'rhs': right,
            'comparator': {'BUY': '>', 'SELL': '<'}.get(direction), 'reference_time': reference,
            'margin': margin, 'margin_r': margin / risk if margin is not None and risk else None,
            'reason': (reason or 'insufficient_history') if passed is None else None}


def _status(conditions):
    values = [cond['status'] for cond in conditions]
    if 'UNKNOWN' in values:
        return 'UNKNOWN'
    return 'FAIL' if 'FAIL' in values else 'PASS'


def matches_tf(case, market, cfg) -> bool:
    """True when the market's base bars are the bars of the case's own timeframe."""
    if market is None or market.symbol != case['symbol']:
        return False
    try:
        return bar_minutes(case.get('tf')) == bar_minutes_of(market, cfg)
    except ValueError:
        return False


def case_minutes(case) -> int:
    """Length of one bar of the case's timeframe; an unknown label keeps the M5 default."""
    try:
        return bar_minutes(case.get('tf'))
    except ValueError:
        return 5


def bar_minutes_of(market, cfg) -> int:
    """Length of one base bar of the market, in minutes."""
    return int(getattr(market, 'base_minutes', cfg.get('time.base_tf_minutes', 5)))


def _m5_buckets(bars, base, minutes, last_open):
    """Validate every constituent, including the expected prefix of the final bucket."""
    keys = bars.index.floor(f'{minutes}min')
    groups = bars.groupby(keys)
    frame = groups.agg({'open': 'first', 'high': 'max', 'low': 'min', 'close': 'last'})
    expected = pd.Series(minutes // base, index=frame.index)
    current = last_open.floor(f'{minutes}min')
    if current in expected.index:
        expected.at[current] = (last_open.minute - current.minute) // base + 1
    grid = bars.index == bars.index.floor(f'{base}min')
    complete = np.isfinite(bars).all(axis=1) & grid & ~bars.index.duplicated(keep=False)
    frame.loc[~(groups.size().eq(expected) & complete.groupby(keys).all())] = np.nan
    return frame


def _htf_frames(market, bar_open, cfg):
    base = bar_minutes_of(market, cfg)
    minutes = cfg.get('recording.mtf.tf_minutes', 15)
    empty = pd.DataFrame(columns=OHLC_COLS, index=pd.DatetimeIndex([]), dtype=float)
    if market is None or bar_open is None:
        return empty, empty, None
    if minutes <= base:
        # The confirmation timeframe is not higher than the signal's own chart.
        return empty, empty, 'undefined'
    current = bar_open.floor(f'{minutes}min')
    end = bar_open + pd.Timedelta(minutes=base)
    latest_closed = end.floor(f'{minutes}min') - pd.Timedelta(minutes=minutes)
    native = market.native_m15 if minutes == 15 else None
    if native is not None:
        closed = native.loc[:latest_closed, OHLC_COLS].copy()
        # If M5 proves this instrument traded, a missing native candle is a hole.
        # Preserve its ordinal without inventing candles over market closures.
        history_end = latest_closed + pd.Timedelta(minutes=minutes-base)
        traded = market.m5.loc[:history_end].index.floor(f'{minutes}min').unique()
        closed = closed.reindex(closed.index.union(traded))
        # Treat malformed native candles as missing without shifting the ordinal index.
        valid = np.isfinite(closed).all(axis=1) & (closed.index == closed.index.floor(f'{minutes}min'))
        closed.loc[~valid] = np.nan
        prefix = _m5_buckets(market.m5.loc[current:bar_open, OHLC_COLS], base, minutes, bar_open)
        forming = pd.concat([closed.loc[closed.index < current], prefix])
        return closed, forming, 'native_m15'
    rebuilt = _m5_buckets(market.m5.loc[:bar_open, OHLC_COLS], base, minutes, bar_open)
    return rebuilt.loc[:latest_closed], rebuilt, 'm5_bars'


def _enrich(frame, cfg):
    frame = frame.join(ichimoku(frame, cfg))
    frame['atr'] = atr(frame, cfg.get('atr.period', 14)) if len(frame) else np.nan
    return frame


def _mtf_row(frame, direction, risk, cfg, source):
    target = frame.index[-1] if len(frame) else None
    row = frame.iloc[-1] if len(frame) else {}
    displacement = cfg['ichimoku']['displacement']
    reference = frame.index[-1-displacement] if len(frame) > displacement else None
    reason = 'insufficient_or_incomplete_htf_history' if len(frame) else 'missing_bar'
    cloud = 'cloud_bottom' if direction == 'SELL' else 'cloud_top'
    c1 = _condition(row.get('close'), row.get(cloud), direction, risk, reference, reason=reason)
    c2 = _condition(row.get('tenkan'), row.get('kijun'), direction, risk, target, reason=reason)
    status = _status([c1, c2])
    if status == 'PASS':
        price_threshold = cfg.get('recording.mtf.marginal_price')
        if any((p['margin_r'] is not None and p['margin_r'] < cfg.get('recording.mtf.marginal_r', 0.1))
               or (price_threshold is not None and p['margin'] < price_threshold) for p in (c1, c2)):
            status = 'MARGINAL'
    return {'bar_time': target, 'source': source, 'status': status, 'C1': c1, 'C2': c2}


def _context(sig, market, closed, source, cfg):
    if sig is None:
        return {'status': 'UNKNOWN', 'm15_source': source}
    # Previous context code accepts shorter windows and compares NaN operands as
    # false. Only hand it a contiguous suffix of complete, observed HTF bars.
    invalid = np.flatnonzero(~np.isfinite(closed[OHLC_COLS]).all(axis=1))
    suffix = closed.iloc[invalid[-1]+1:] if len(invalid) else closed
    values = context_features(sig, replace(market, m15=suffix), cfg)
    window = cfg.get('context.m15_trend_bars', 16)
    if len(suffix) < window:
        for name in ('m15_trend_extent_atr', 'm15_trend_extent_r', 'm15_bars_since_new_extreme', 'm15_range_hours'):
            values[name] = None
    if len(suffix) < 2 or not np.isfinite(suffix.kijun.iloc[-2:]).all():
        values['m15_kijun_flat_bars'] = None
    if suffix.empty or not _number(suffix.atr.iloc[-1]):
        values['m15_range_hours'] = None
    travel = None
    if len(suffix) >= window:
        travel = sig.sign * (suffix.close.iloc[-1] - suffix.open.iloc[-window])
    bar = market.m5.loc[sig.signal_time]
    gap = _number(abs(bar.tenkan - bar.kijun))
    if not np.isfinite([bar.atr, bar.kijun]).all():
        values['signal_candle_origin'] = None
    return {**values, 'm15_source': source, 'm15_bar_open': closed.index[-1] if len(closed) else None,
            'm15_trend_travel': travel, 'tk_gap': gap, 'tk_gap_r': gap / sig.R if gap is not None and sig.R else None}


def _rollover(symbol, when, cfg, session_windows=None):
    start, end = cfg.rollover_window(symbol, session_windows)
    hit = in_window(when.time(), start, end) if when is not None else None
    return {'status': 'UNKNOWN' if hit is None else 'FAIL' if hit else 'PASS',
            'in_window': hit, 'window': f'{start:%H:%M}-{end:%H:%M}', 'as_of': when}



def _auxiliary(sig, market, cfg, pos, risk, tp1):
    lookback = cfg.get('recording.path.lookback_bars', 48)
    checks = {}
    for name in ('major', 'normal'):
        order = cfg.get(f'recording.path.{name}_order', 3 if name == 'major' else 1)
        if name == 'normal' and not cfg.get('review.path_normal_configured', False):
            checks['path_normal'] = {'status': 'NOT_CONFIGURED', 'pass': None}
            continue
        error = None
        if sig is None or not risk or tp1 is None:
            error = 'missing_observed_levels_or_invalid_risk'
        elif (tp1 - sig.entry) * sig.sign <= 0:
            error = 'invalid_tp1'
        elif pos < lookback + order or not np.isfinite(market.m5.iloc[pos-lookback-order:pos+1][['low','high']]).all().all():
            error = 'insufficient_pivot_history'
        if error:
            checks[f'path_{name}'] = {'status': 'UNKNOWN', 'reason': error, 'pass': None}
        else:
            data = path_check(sig, market, getattr(market, f'piv_{name}'), lookback)
            checks[f'path_{name}'] = {**data, 'status': 'PASS' if data['pass'] else 'FAIL'}
    D, k = cfg['ichimoku']['displacement'], cfg.get('recording.chikou_free.k', 5)
    if sig is None or pos < D + k:
        data = {'status': 'UNKNOWN', 'reason': 'insufficient_history', 'pass': None}
    else:
        win = market.m5.iloc[pos-D-k:min(pos, pos-D+k)+1]
        if not np.isfinite(win[['high','low']]).all().all():
            data = {'status': 'UNKNOWN', 'reason': 'incomplete_bar', 'pass': None}
        else:
            data = chikou_free(sig, market, D, k)
            data['status'] = 'PASS' if data['pass'] else 'FAIL'
            if not risk:
                data['clearance_r'] = None
    return {**checks, 'chikou_free': data}


def snapshot(case: dict, market: Market | None, cfg, at='signal_bar', *, late_policy=None) -> dict:
    """Build a JSON-safe snapshot from the latest full observation available at cutoff.

    A retrospective chart can identify a direction for a candle reconstruction.
    Its later panel, levels and spread are never backdated. Spread is in price units.
    """
    if at not in ('signal_bar', 'decision'):
        raise ValueError('at must be signal_bar or decision')
    late_policy = late_policy or cfg.get('review.late_policy')
    if late_policy not in (None, 'reject_late', 'reevaluate_at_ready_time'):
        raise ValueError('invalid late_policy')
    # One bar of the case's own timeframe; the market holds that timeframe's base bars.
    base = bar_minutes_of(market, cfg)
    delta = pd.Timedelta(minutes=base)
    opened = _time(case.get('signal_bar_open'))
    closed = opened + delta if opened is not None else None
    ready = _time(case.get('ready_time'))
    decision = max(ready, closed) if ready is not None and closed is not None else None
    cutoff = closed if at == 'signal_bar' else decision
    state, observed = _state_at(case, cutoff)
    source = state.get('source', case.get('source'))
    evidence_kind = state.get('evidence_kind', case.get('evidence_kind'))
    retrospective = source == 'retrospective_chart' or evidence_kind == 'object_dump'
    direction = state.get('direction', case.get('direction') if retrospective and at == 'signal_bar' else None)
    score = _number(state.get('score'))
    entry, sl = _number(state.get('entry')), _number(state.get('sl'))
    sign = {'BUY': 1, 'SELL': -1}.get(direction)
    distance = (entry - sl) * sign if sign and entry is not None and sl is not None else None
    risk = distance if distance is not None and distance > 0 else None
    risk_reason = 'missing_observed_levels_or_direction' if distance is None else 'invalid_stop' if risk is None else None
    tps = {str(k): v for k, price in (state.get('tps') or {}).items() if (v := _number(price)) is not None}
    tp1 = tps.get('1')
    visible_decision = decision if cutoff is not None and decision is not None and decision <= cutoff else None
    execution = 'UNKNOWN'
    if visible_decision is not None and risk and score is not None:
        execution = 'READY' if decision == closed else {
            None: 'PENDING_LATE_POLICY', 'reject_late': 'REJECTED_LATE',
            'reevaluate_at_ready_time': 'REEVALUATED'}[late_policy]
    # The market must hold the bars of the case's own timeframe; an M5 market
    # must not silently stand in for an M1 or M15 signal.
    tf_ok = matches_tf(case, market, cfg)
    bar_open = cutoff.floor(f'{base}min') - delta if cutoff is not None and tf_ok else None
    available = (market is not None and market.symbol == case['symbol'] and bar_open is not None
                 and bar_open in market.m5.index)
    if available:
        available = bool(np.isfinite(market.m5.loc[bar_open, OHLC_COLS]).all())
    sig = None
    pos = None
    conditions = {f'C{i}': _condition(None, None, direction, risk, None, reason='missing_bar_or_direction') for i in range(1, 5)}
    indicators = {}
    if available and sign:
        # NaN R preserves the absolute comparisons of the existing engine. No synthetic levels.
        sig = Signal(case['id'], case['symbol'], direction, bar_open,
                     entry if entry is not None else np.nan, sl if sl is not None and risk else np.nan,
                     [tp1] if tp1 is not None else [], score=score)
        checked = validate(sig, market, cfg['ichimoku']['displacement'])
        pos = checked['signal_pos']
        for name, cond in checked['conditions'].items():
            ref = checked['chikou_ref_time'] if name in ('C1', 'C3') else bar_open
            conditions[name] = _condition(cond['lhs'], cond['rhs'], direction, risk, ref)
        indicators = {k: checked[k] for k in ('tenkan','kijun','span_a_cur','span_b_cur','span_a_raw','span_b_raw','chikou_ref_time')}
    spread = _number(state.get('spread'))
    spread_time, spread_source = observed, source if spread is not None else None
    if spread is None or spread < 0:
        spread, spread_time, spread_source = None, None, None
    opposite = state.get('opposite_m15') or case.get('opposite_m15') or {}
    opposite_time = _time(opposite.get('observed_at'))
    opposite_known = (opposite_time is not None and cutoff is not None and opposite_time <= cutoff
                      and opposite.get('direction') in ('BUY', 'SELL') and sign
                      and opposite['direction'] != direction and opposite.get('source'))
    matched_market = market if tf_ok else None
    closed_htf, forming_htf, htf_source = _htf_frames(matched_market, bar_open, cfg)
    closed_htf = _enrich(closed_htf, cfg)
    forming_source = 'native_m15+m5_prefix' if htf_source == 'native_m15' else htf_source
    # An absent M5 prefix cannot stand in for a forming bar.
    if bar_open is None or forming_htf.empty or forming_htf.index[-1] != bar_open.floor(f"{cfg.get('recording.mtf.tf_minutes', 15)}min"):
        forming_htf = forming_htf.iloc[:0]
    first_seen = _time(case.get('first_seen_time'))
    return _json({'schema_version': 1, 'case_id': case['id'], 'symbol': case['symbol'], 'tf': case.get('tf'),
                  'at': at, 'as_of': cutoff, 'signal_bar_open': opened, 'label_time': state.get('label_time'),
                  'first_seen_time': first_seen if first_seen is not None and cutoff is not None and first_seen <= cutoff else None,
                  'ready_time': ready if visible_decision is not None else None, 'decision_time': visible_decision,
                  'bar_open': bar_open if available else None,
                  'direction': direction, 'score': score, 'source': source,
                  'evidence_kind': evidence_kind, 'execution_status': execution,
                  'timing_reason': 'retrospective_bar_reconstruction' if retrospective and at == 'signal_bar' else
                                   'readiness_unverified' if visible_decision is None else 'observed_ready_time',
                  'levels': {'entry': entry, 'sl': sl, 'tps': tps, 'lines': [line for line in (state.get('levels') or []) if line.get('source', 'observed') == 'observed'],
                             'observed_at': observed, 'risk': risk, 'risk_reason': risk_reason}, 'indicators': indicators,
                  'conditions': conditions, 'core_status': _status(conditions.values()),
                  'mtf': {'tf_minutes': cfg.get('recording.mtf.tf_minutes', 15), 'base_minutes': base,
                          'defined': htf_source != 'undefined',
                          'last_closed': _mtf_row(closed_htf, direction, risk, cfg, htf_source),
                          'forming': _mtf_row(_enrich(forming_htf, cfg), direction, risk, cfg, forming_source)},
                  'context': _context(sig, market, closed_htf, htf_source, cfg),
                  'rollover': _rollover(case['symbol'], cutoff, cfg),
                  **_auxiliary(sig, market, cfg, pos, risk, tp1),
                  'spread': {'price': spread, 'observed_at': spread_time, 'source': spread_source,
                             'pct_of_risk': 100 * spread / risk if spread is not None and risk else None},
                  'opposite_m15': {**opposite, 'status': 'OBSERVED'} if opposite_known else {'status': 'UNKNOWN', 'observed_at': None, 'source': None}})


def _covered(intervals, start, end):
    """Require a continuous union of verified closed intervals over [start, end]."""
    cursor = start
    for left, right in sorted((a, b) for l, r in intervals if (a := _time(l)) is not None and (b := _time(r)) is not None):
        if right < cursor:
            continue
        if left > cursor:
            break
        if right >= end:
            return True
        cursor = right
    return False


def apply_profiles(cases, snapshots, cfg, *, coverage=None, session_windows=None):
    """Apply all four views to one snapshot per id; coverage is certified signal data.

    coverage maps symbol to inclusive (start, end) server-time intervals. Its scope
    must match the case archive (same feed/replay, all signals for those intervals).
    Missing or uncertain earlier eligible cases cannot certify a cluster leader.
    """
    coverage = coverage or {}
    result = {}
    groups = cfg.symbols.get('correlation_groups') or {}
    window = pd.Timedelta(minutes=cfg.get('filters.cluster.window_minutes', 60))
    leaders, uncertain = {}, {}
    recent = defaultdict(deque)
    ordered = sorted(cases, key=lambda c: (_time(snapshots.get(c['id'], {}).get('as_of')) or pd.Timestamp.max, c['id']))
    for case in ordered:
        cid, symbol = case['id'], case['symbol']
        if cid in result:
            raise ValueError(f'duplicate case id {cid}')
        snap = snapshots.get(cid, {})
        if snap.get('case_id', cid) != cid:
            raise ValueError(f'snapshot id mismatch for {cid}')
        core = snap.get('core_status', 'UNKNOWN')
        when = _time(snap.get('decision_time'))
        execution = snap.get('execution_status', 'UNKNOWN')
        timing = snap.get('timing_reason')
        def verdict(status, reason, leader=None):
            return {'status': status, 'reason': reason, 'cluster_leader_id': leader, 'timing_reason': timing}
        core_view = {'PASS': verdict('ACCEPTED', 'core_pass'), 'FAIL': verdict('REJECTED', 'core_fail')}.get(core, verdict('UNKNOWN', 'core_unknown'))
        base = core_view
        direction = snap.get('direction')
        group = cfg.correlation_group(symbol)
        key = (group or symbol, direction)
        members = groups[group] if group else [symbol]
        observed_time = _time(snap.get('as_of'))
        ro = _json(_rollover(symbol, observed_time, cfg, session_windows))
        covered = (observed_time is not None and direction in ('BUY', 'SELL') and
                   all(_covered(coverage.get(s, ()), observed_time - window, observed_time) for s in members))
        peers = recent[key]
        if observed_time is not None:
            while peers and peers[0][0] < observed_time - window:
                peers.popleft()
        cluster = {'status': 'UNKNOWN' if not covered else 'FAIL' if peers else 'PASS',
                   'group': group or symbol, 'members': list(members), 'coverage_verified': bool(covered),
                   'observed_peer_ids': [sid for _, sid in peers] if observed_time is not None else []}
        if observed_time is not None and direction in ('BUY', 'SELL') and not (
                snap.get('timing_reason') == 'retrospective_bar_reconstruction'):
            peers.append((observed_time, cid))
        if core != 'FAIL':
            if execution == 'REJECTED_LATE':
                base = verdict('REJECTED', 'rejected_late')
            elif when is None or execution not in ('READY', 'REEVALUATED'):
                base = verdict('UNKNOWN', execution.lower())
            elif cfg.get('filters.rollover.enabled', True) and ro['in_window']:
                base = verdict('FILTERED', 'rollover')
            elif core == 'PASS' and cfg.get('filters.cluster.enabled', True):
                leader = leaders.get(key)
                active = leader is not None and when - leader[0] <= window
                possible = uncertain.get(key)
                if not covered:
                    base = verdict('UNKNOWN', 'cluster_coverage_incomplete')
                elif active:
                    base = verdict('FILTERED', 'cluster', leader[1])
                elif possible is not None and when - possible <= window:
                    base = verdict('UNKNOWN', 'cluster_leader_unverified')
                else:
                    leaders[key] = (when, cid)
                    base = verdict('ACCEPTED', 'base_pass', cid)
        if when is not None and base['status'] == 'UNKNOWN':
            for d in ([direction] if direction in ('BUY', 'SELL') else ['BUY', 'SELL']):
                uncertain[group or symbol, d] = when
        higher = base
        if base['status'] == 'ACCEPTED':
            mtf = snap.get('mtf', {})
            if not mtf.get('defined', True):
                higher = verdict('UNKNOWN', 'htf_undefined', base['cluster_leader_id'])
            else:
                status = mtf.get('last_closed', {}).get('status', 'UNKNOWN')
                outcome = {'PASS': 'ACCEPTED', 'MARGINAL': 'ACCEPTED', 'FAIL': 'REJECTED'}.get(status, 'UNKNOWN')
                higher = verdict(outcome, 'm15_' + status.lower(), base['cluster_leader_id'])
        result[cid] = dict(zip(PROFILES, [verdict('ACCEPTED', 'archived'), core_view,
                                         {**base, 'cluster': cluster, 'rollover': ro},
                                         {**higher, 'cluster': cluster, 'rollover': ro}]))
    return result


def compare_m15(cases, profiles, outcomes, *, min_n=30):
    """Compare paired BASE-eligible cases under one preselected net-R scenario.

    Supply one outcome per case id (finite net R, or None). Scope cases to one
    symbol/date universe and cost/entry/exit model before calling. Passing both
    views through the same outcome mapping makes their common trades identical.
    Drawdown uses cumulative net R in decision order (id breaks ties).
    """
    samples = {name: [] for name in ('PASS', 'FAIL', 'UNKNOWN')}
    base_values = []
    base_unknown = 0
    seen = set()
    def chronological(case):
        ready, opened = _time(case.get('ready_time')), _time(case.get('signal_bar_open'))
        closed = opened + pd.Timedelta(minutes=case_minutes(case)) if opened is not None else None
        return (max([t for t in (ready, closed) if t is not None], default=pd.Timestamp.max), case['id'])
    for case in sorted(cases, key=chronological):
        cid = case['id']
        if cid in seen:
            raise ValueError(f'duplicate case id {cid}')
        seen.add(cid)
        view = profiles.get(cid, {})
        base_status = view.get(PROFILES[2], {}).get('status', 'UNKNOWN')
        if base_status != 'ACCEPTED':
            base_unknown += base_status == 'UNKNOWN'
            continue
        status = view.get(PROFILES[3], {}).get('status', 'UNKNOWN')
        group = {'ACCEPTED': 'PASS', 'REJECTED': 'FAIL', 'UNKNOWN': 'UNKNOWN'}[status]
        raw = outcomes.get(cid)
        if raw is not None and not isinstance(raw, (float, int, np.number)):
            raise ValueError('outcomes must contain one numeric net R or None per case')
        value = _number(raw)
        samples[group].append((cid, value))
        if value is not None:
            base_values.append(value)

    def summary(items):
        values = [v for _, v in items if v is not None]
        n = len(values)
        return {'ids': [cid for cid, _ in items], 'n_signals': len(items), 'n_outcomes': n,
                'win_rate': sum(v > 0 for v in values) / n if n else None,
                'mean_net_r': sum(values) / n if n else None, 'total_net_r': sum(values) if n else None,
                'low_sample': n < min_n}

    def impact(predicate):
        items = [(cid, v) for cid, v in samples['FAIL'] if v is not None and predicate(v)]
        return {'count': len(items), 'sum_net_r': sum(v for _, v in items), 'ids': [cid for cid, _ in items]}

    groups = {name: summary(items) for name, items in samples.items()}
    retained = [v for _, v in samples['PASS'] if v is not None]
    missing = sum(g['n_signals'] - g['n_outcomes'] for g in groups.values())
    return {'schema_version': 1, 'groups': groups, 'removed_losses': impact(lambda r: r < 0),
            'missed_profits': impact(lambda r: r > 0), 'breakevens': impact(lambda r: r == 0),
            'drawdown': {PROFILES[2]: max_drawdown(np.asarray(base_values)) if base_values else None,
                         PROFILES[3]: max_drawdown(np.asarray(retained)) if retained else None},
            'coverage': {'unknown_base': base_unknown, 'unknown_m15': len(samples['UNKNOWN']),
                         'missing_outcomes': missing,
                         'incomplete': bool(base_unknown or missing or samples['UNKNOWN'])},
            'low_sample': len(base_values) < min_n}

