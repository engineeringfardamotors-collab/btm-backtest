"""Version 1 review outcomes. Times are broker-server ISO timestamps.

chart (also exposed as indicator) uses observed levels on the retrospective
Bid path. execution_simulated requires the entry evidence in a decision
snapshot. A missing observation never removes the case or becomes zero R.
"""
from __future__ import annotations

import pandas as pd

from btm.exits.policies import rule_arrays
from btm.review.evaluator import _json, _number, _state_at, _time
from btm.signals.loader import Signal
from btm.sim.engine import simulate
from btm.sim.events import scan_events
from btm.sim.intrabar import price_path


def _empty(reason, hypothetical):
    return dict(status='UNAVAILABLE', reason=reason, hypothetical=hypothetical,
                entry_time=None, entry_price=None, exit_time=None, exit_price=None,
                exit_reason=None, result_r=None, remaining=None, ambiguous=None,
                result_r_bounds=None, mfe_r=None, mae_r=None)


def _levels(values):
    targets = {}
    for key, raw in (values.get('tps') or {}).items():
        number = str(key).upper().removeprefix('TP')
        price = _number(raw)
        if number.isdigit() and int(number) > 0 and price is not None and price > 0:
            targets[int(number)] = price
    return dict(sorted(targets.items()))


def _signal(case, state, opened):
    entry, sl = _number(state.get('entry')), _number(state.get('sl'))
    direction = state.get('direction')
    if direction not in ('BUY', 'SELL') or entry is None or sl is None:
        return None
    if min(entry, sl) <= 0 or (entry - sl) * (1 if direction == 'BUY' else -1) <= 0:
        return None
    return Signal(case['id'], case['symbol'], direction, opened, entry, sl)


def _policy(sig, market, cfg, name, codes, mode, path, targets, start, **kwargs):
    hypothetical = mode == 'indicator'
    if 'B3' in codes and not cfg.get('review.b3_confirmed', False):
        return _empty('unconfigured_B3', hypothetical)
    final = next((int(c[2:]) for c in codes if c.startswith('TP') and c[2:].isdigit()),
                 None if 'TK_ONLY' in codes else cfg.get('sim.final_tp', 3))
    needs_tp1 = bool(set(codes) & {'A1', 'A3', 'A4', 'B1', 'B2', 'B3', 'B4', 'B5', 'B6'})
    if (final is not None and final not in targets) or (needs_tp1 and 1 not in targets):
        return _empty('missing_observed_target', hypothetical)
    previous = sig.entry
    for k, price in targets.items():
        if final is not None and k > final:
            break
        if (price - previous) * sig.sign <= 0:
            return _empty('invalid_observed_target_order', hypothetical)
        previous = price
    selected = cfg.get('sim.intrabar_rule', 'pessimistic')
    def run(order):
        return simulate(sig, market, cfg, codes, mode, name, path=path, start=start,
                        numbered_tps=targets, intrabar_rule=order, censor=True, **kwargs)
    r = run(selected)
    complete = r.remaining == 0
    row = dict(status='CLOSED' if complete else 'INCOMPLETE', hypothetical=hypothetical,
               reason=None if complete else r.exit_reason, entry_time=r.entry_time, entry_price=r.entry_price,
               exit_time=r.exit_time, exit_price=r.exit_price, exit_reason=r.exit_reason,
               result_r=r.result_r if complete else None, remaining=r.remaining, ambiguous=r.ambiguous,
               mfe_r=r.mfe_r, mae_r=r.mae_r, partials=r.partials, log=r.log,
               tp_times=r.tp_times, exit_time_precision=r.exit_time_precision, result_r_bounds=None,
               r_reference={'entry':sig.entry, 'sl':sig.sl, 'risk_price':sig.R},
               entry_source='chart_level' if hypothetical else None)
    if r.ambiguous:
        # All surviving intrabar routes share one post-bar state: same TP hits,
        # remaining size and stop. Follow it once and collect every terminal fork.
        survivor = run('continue')
        if survivor.remaining == 0:
            exits = [*survivor.possible_exit_rs, survivor.result_r]
            row['result_r_bounds'] = {'lower':min(exits), 'upper':max(exits)}
    return row


def outcome(case: dict, market, cfg, snapshot: dict) -> dict:
    """Return post-decision evidence and configured policies, including incomplete cases."""
    unavailable = lambda reason, hypothetical: {s: _empty(reason, hypothetical) for s in cfg.strategies}
    chart = unavailable('missing_market_or_signal_bar', True)
    execution = unavailable('missing_market_or_signal_bar', False)
    result = dict(schema_version=1, case_id=case['id'], events={},
                  market_path={'touches': [], 'status':'UNAVAILABLE', 'basis':'retrospective_bid'},
                  excursions=dict(mfe_r=None, mae_r=None, horizon='chart_BASE', status='UNAVAILABLE'),
                  coverage={'status':'UNAVAILABLE'},
                  policies={'chart':chart, 'indicator':chart, 'execution_simulated':execution})
    opened = _time(case.get('signal_bar_open'))
    if (market is None or case.get('symbol') != market.symbol or opened not in market.m5.index
            or str(case.get('tf', 'M5')).upper() not in ('M5','5','PERIOD_M5')):
        return _json(result)
    delta = pd.Timedelta(minutes=cfg.get('time.base_tf_minutes', 5))
    closed = opened + delta
    path = price_path(market, cfg, opened)
    result['coverage'] = path.coverage
    result['market_path']['status'] = path.coverage['status']
    ready = _time(case.get('ready_time'))
    state, observed = _state_at(case, ready)
    basis = 'initial_ready' if state else 'retrospective_snapshot'
    state = state or case
    targets = _levels(state)
    sig = _signal(case, state, opened)
    result['market_path'].update(level_source=basis, levels_observed_at=observed,
                                 entry=_number(state.get('entry')), sl=_number(state.get('sl')), tps=targets)
    sign = {'BUY':1, 'SELL':-1}.get(state.get('direction'))
    if sign:
        pending = {f'TP{k}': price for k, price in targets.items()}
        sl = _number(state.get('sl'))
        if sl is not None and sl > 0:
            pending['SL'] = sl
        stopped = False
        for bar in path.bars:
            for q in bar.quotes:
                stop_now = 'SL' in pending and (q.low <= sl if sign > 0 else q.high >= sl)
                for role, level in list(pending.items()):
                    upper = (sign > 0) == (role != 'SL')
                    if not (q.high >= level if upper else q.low <= level):
                        continue
                    if role == 'SL':
                        relation = 'baseline_sl'
                    elif sl is None or sl <= 0:
                        relation = 'unknown_sl'
                    elif stopped or (stop_now and (q.open-sl)*sign <= 0):
                        relation = 'after_sl'
                    elif stop_now and (q.open-level)*sign < 0:
                        relation = 'same_interval_unknown'
                    else:
                        relation = 'before_sl'
                    result['market_path']['touches'].append(dict(role=role, time=q.time, price=level,
                        precision=q.precision, sl_order=relation, before_sl={
                            'before_sl':True, 'after_sl':False}.get(relation)))
                    del pending[role]
                stopped |= stop_now
                if not pending:
                    break
            if not pending:
                break
    if sign and path.bars:
        # Line-less historical arrows can still establish a reverse cross or
        # an adverse Kijun close. Their price-normalized R remains unknown.
        raw = sig or Signal(case['id'], case['symbol'], state['direction'], opened,
                            float('nan'), sl if sl is not None and sl > 0 else float('nan'))
        rules = rule_arrays(raw, market, cfg)
        result['events'] = scan_events(raw, market, cfg, numbered_tps=targets, path=path, rules=rules)
    if sig and path.bars:
        for name, codes in cfg.strategies.items():
            chart[name] = _policy(sig, market, cfg, name, codes, 'indicator', path, targets, closed, rules=rules)
        base = chart.get('BASE') or {}
        result['excursions'].update({k:base.get(k) for k in ('mfe_r','mae_r','status')})
    else:
        chart.update(unavailable('missing_levels' if not sig else 'no_forward_bars', True))
    eligibility = snapshot.get('execution_status', 'UNKNOWN')
    ready, decision = _time(case.get('ready_time')), _time(snapshot.get('decision_time'))
    retrospective = case.get('source') == 'retrospective_chart' or case.get('evidence_kind') == 'object_dump'
    if (retrospective or eligibility not in ('READY','REEVALUATED') or ready is None or decision is None
            or decision < max(closed, ready) or snapshot.get('case_id', case['id']) != case['id']):
        execution.update(unavailable('retrospective_chart' if retrospective else eligibility, False))
        return _json(result)
    state = dict(snapshot.get('levels') or {}, direction=snapshot.get('direction'))
    trade = _signal(case, state, opened)
    targets = _levels(state)
    quote = path.first_quote(decision)
    if trade is None or quote is None:
        execution.update(unavailable('missing_decision_levels' if trade is None else 'no_post_decision_quote', False))
        return _json(result)
    spread, spread_source = quote.spread, quote.precision
    observation = snapshot.get('spread') or {}
    if (quote.precision != 'tick' and observation.get('source') != 'm5_bar'
            and _time(observation.get('observed_at')) == quote.time):
        measured = _number(observation.get('price'))
        if measured is not None and measured >= 0:
            spread, spread_source = measured, 'decision_observation'
    if spread is None:
        execution.update(unavailable('missing_entry_spread', False))
        return _json(result)
    entry = quote.open + (spread if trade.sign > 0 else 0.)
    exit_side = quote.open + (spread if trade.sign < 0 else 0.)
    if (exit_side - trade.sl) * trade.sign <= 0 or any((p - exit_side) * trade.sign <= 0 for p in targets.values()):
        execution.update(unavailable('levels_crossed_at_fill', False))
        return _json(result)
    rules = rule_arrays(trade, market, cfg)
    for name, codes in cfg.strategies.items():
        row = _policy(trade, market, cfg, name, codes, 'realistic', path, targets, quote.time,
                      fill_price=entry, entry_bid=quote.open, rules=rules)
        if row['entry_time'] is not None:
            row.update(entry_source=quote.precision, entry_spread=spread, entry_spread_source=spread_source,
                       counterfactual=snapshot.get('core_status') != 'PASS')
        execution[name] = row
    return _json(result)
