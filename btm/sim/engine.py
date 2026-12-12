"""Central trade simulator. Intrabar orders precede decisions at the bar close."""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from btm.config import parse_hhmm
from btm.exits.policies import a4_condition, b4_condition, rule_arrays
from btm.sim.fills import entry_fill
from btm.sim.intrabar import price_path


@dataclass
class TradeResult:
    signal_id: str
    strategy: str
    mode: str
    entry_price: float | None
    entry_time: pd.Timestamp | None = None
    exit_time: pd.Timestamp | None = None
    exit_price: float | None = None
    exit_reason: str = 'OPEN'
    exit_time_precision: str | None = None
    result_r: float = 0.
    result_r_gross: float = 0.
    mfe_r: float = 0.
    mae_r: float = 0.
    time_to_mfe_min: float | None = None
    highest_tp: int = 0
    tp_times: dict = field(default_factory=dict)
    holding_min: float = 0.
    ambiguous: bool = False
    remaining: float = 1.
    partials: list = field(default_factory=list)
    log: list = field(default_factory=list)
    possible_exit_rs: list = field(default_factory=list)


def _routes(q, adj, s, stop, tag, targets, final, be):
    """Feasible touch sequences. Stops fill at worse gaps, targets at limit.

    A B1 move introduces another feasible reversal at TP1 even when both
    conventional high/low orderings would have reached the final target.
    """
    opening = q.open + adj
    high, low, close = q.high + adj, q.low + adj, q.close + adj
    fav, adv = (high, low) if s > 0 else (low, high)
    def walk(points):
        active, sl_tag, pending = stop, tag, list(targets)
        hits = []
        for j, price in enumerate(points):
            if (price - active) * s <= 0:
                hits.append((sl_tag, 0, price if j == 0 else active))
                break
            while pending and (price - pending[0][1]) * s >= 0:
                k, value = pending.pop(0)
                hits.append(('TP', k, value))
                if k == final:
                    return hits
                if k == 1 and be is not None and (be - active) * s > 0:
                    active, sl_tag = be, 'BE'
        return hits
    if (adv - stop) * s > 0 and (be is None or (adv - be) * s > 0):
        return [walk((opening, fav))]
    routes = [walk((opening, adv, fav, close))]
    if targets and (fav - targets[0][1]) * s >= 0:
        routes.append(walk((opening, fav, adv, close)))
        if be is not None and targets[0][0] == 1 and (targets[0][1] - opening)*s > 0:
            routes.append(walk((opening, targets[0][1], adv, fav, close)))
    return routes


def simulate(sig, mkt, cfg, codes, mode='indicator', strategy='', *, path=None, start=None,
             numbered_tps=None, fill_price=None, entry_bid=None, intrabar_rule=None, censor=False,
             rules=None):
    """Simulate one configured strategy, optionally from an observed decision fill.

    OHLC touch times identify the start of the covering interval. Close rules
    use the actual close timestamp. Reviews censor an unresolved end of data.
    Gross/net R use the observed setup risk as their common denominator.
    """
    tf = pd.Timedelta(minutes=cfg.get('time.base_tf_minutes', 5))
    start = sig.signal_time + tf if start is None else start
    path = price_path(mkt, cfg, sig.signal_time, strict=censor) if path is None else path
    s = sig.sign
    entry_bid = sig.entry if entry_bid is None else entry_bid
    entry = entry_bid if fill_price is None else fill_price
    if fill_price is None and mode == 'realistic':
        quote = path.first_quote(start)
        if quote is None or quote.spread is None:
            return TradeResult(sig.id, strategy, mode, None, exit_reason='NO_ENTRY_QUOTE')
        start, entry_bid = quote.time, quote.open
        entry = entry_fill(entry_bid, s, quote.spread, mode)
    res = TradeResult(sig.id, strategy, mode, entry, start)
    ra = rule_arrays(sig, mkt, cfg) if rules is None else rules
    C = set(codes)
    final = next((int(c[2:]) for c in codes if c.startswith('TP') and c[2:].isdigit()), None)
    observed = dict(enumerate(sig.tps, 1)) if numbered_tps is None else numbered_tps
    if final is None and 'TK_ONLY' not in C:
        final = cfg.get('sim.final_tp', 3)
        if numbered_tps is None and observed:
            final = min(final, max(observed))
    targets = [(k,v) for k,v in sorted(observed.items()) if final is None or k <= final]
    tp1_hit = ro_done = False
    sl, tag = sig.sl, 'SL'
    pre_ro = parse_hhmm(cfg.get('exits.pre_rollover_time', '23:30'))
    order = intrabar_rule or cfg.get('sim.intrabar_rule', 'pessimistic')
    realistic = mode == 'realistic'
    last_quote = None
    first_pos = None

    def record(time, quantity, price, reason, adj, precision):
        res.partials.append((time, quantity, price, reason))
        res.result_r += quantity * (price-entry)*s/sig.R
        res.result_r_gross += quantity * (price-adj-entry_bid)*s/sig.R
        res.remaining -= quantity
        if res.remaining <= 1e-12:
            res.remaining = 0.
            res.exit_time, res.exit_price, res.exit_reason = time, price, reason
            res.exit_time_precision = precision
            res.holding_min = (time - start).total_seconds()/60

    def excursion(price, when):
        value = (price-entry)*s/sig.R
        res.mae_r = min(res.mae_r, value)
        if value > res.mfe_r:
            res.mfe_r = value
            res.time_to_mfe_min = (when-start).total_seconds()/60

    def tighten(value, new_tag, when, why):
        nonlocal sl, tag
        if value is not None and (value-sl)*s > 0:
            sl, tag = value, new_tag
            res.log.append((when, why, sl))

    for bar in path.bars:
        if bar.close_time <= start:
            continue
        i = bar.pos
        for q in bar.quotes:
            if q.time < start:
                continue
            if realistic and q.spread is None:
                res.exit_reason = 'MISSING_SPREAD'
                return res
            if first_pos is None:
                first_pos = i
            adj = q.spread if realistic and s < 0 else 0.
            be = None
            if 'B1' in C and not tp1_hit:
                be = entry + s * ((q.spread or 0.) if cfg.get('exits.b1_buffer_spread', False) else 0.)
            routes = _routes(q, adj, s, sl, tag, targets, final, be)
            def terminal(hits):
                return bool(hits and (hits[-1][0] != 'TP' or hits[-1][1] == final))
            hits = routes[0]
            if any(route != hits for route in routes[1:]):
                res.ambiguous = True
                completed = [route for route in routes if terminal(route)]
                active = [route for route in routes if not terminal(route)]
                for route in completed:
                    value = res.result_r + res.remaining*(route[-1][2]-entry)*s/sig.R
                    res.possible_exit_rs.append(value)
                if order in ('optimistic','continue') and active:
                    hits = active[0]
                elif completed:
                    choose = min if order == 'pessimistic' else max
                    hits = choose(completed, key=lambda route:(route[-1][2]*s,len(route)))
            # Only visited prices contribute on the terminal interval. An OHLC
            # extremum on the other side of the fill has unknown chronology.
            if not terminal(hits) or not hits or hits[-1][0] != 'TP' or (q.open+adj-hits[-1][2])*s < 0:
                excursion(q.open+adj, q.time)
            for why, k, price in hits:
                excursion(price, q.time)
                if why == 'TP':
                    targets = [(n,v) for n,v in targets if n != k]
                    res.tp_times[k] = q.time
                    res.highest_tp = max(res.highest_tp, k)
                    if k == 1:
                        tp1_hit = True
                        tighten(be, 'BE', q.time, 'B1_BE')
                    if k != final:
                        continue
                    why = f'TP{k}'
                record(q.time, res.remaining, price, why, adj, q.precision)
                return res
            excursion(q.high+adj, q.time)
            excursion(q.low+adj, q.time)
            last_quote = q
        if last_quote is None or last_quote.time < bar.close_time-tf:
            continue
        time = bar.close_time
        xc = last_quote.close+adj
        spread = last_quote.spread or 0.
        reason = None
        if not tp1_hit:
            if 'A1' in C and ra.a1[i]:
                reason = 'A1'
            elif 'A3' in C and ra.a3[i]:
                reason = 'A3'
            elif 'A4' in C and a4_condition(ra,i,first_pos-1,False,cfg.get('exits.a4_bars',12)):
                if cfg.get('exits.a4_action','exit') == 'reduce' and res.remaining > .5:
                    record(time,.5,xc,'A4_REDUCE',adj,'close')
                else:
                    reason = 'A4'
        else:
            if 'B2' in C and ra.b2[i]:
                res.log.append((time,'B2_HOLD',None))
            if 'B5' in C and ra.a3[i]:
                reason = 'B5'
            elif 'B6' in C and ra.b6[i]:
                reason = 'B6'
            elif 'B3' in C and ra.b3[i]:
                action = cfg.get('exits.b3_action','exit')
                if action == 'trail_tenkan':
                    tighten(ra.tenkan[i], 'TRAIL', time, 'B3_TRAIL')
                elif action == 'partial' and res.remaining > .5:
                    record(time,.5,xc,'B3_PARTIAL',adj,'close')
                elif action == 'exit':
                    reason = 'B3'
            elif 'B4' in C and b4_condition(ra,i,cfg.get('exits.a1_flat_bars',3),s):
                action = cfg.get('exits.b4_action','trail_tenkan')
                if action == 'partial':
                    frac = cfg.get('exits.b4_partial_frac',.5)
                    if res.remaining > frac:
                        record(time,frac,xc,'B4_PARTIAL',adj,'close')
                else:
                    level = ra.tenkan[i] if action == 'trail_tenkan' else _last_swing(mkt,i,sig)
                    tighten(level,'TRAIL',time,'B4_TRAIL')
        if reason is None and 'TK_ONLY' in C and ra.b6[i]:
            reason = 'TK'
        if not ro_done and time.time() == pre_ro and reason is None:
            ro_done = True
            if 'RO_CLOSE' in C:
                reason = 'RO_CLOSE'
            elif 'RO_BE' in C:
                if (xc-entry)*s/sig.R > cfg.get('exits.ro_be.be_threshold_r',0.):
                    buffer = spread if cfg.get('exits.ro_be.buffer_spread',True) else 0.
                    tighten(entry+s*buffer,'BE',time,'RO_BE')
                elif cfg.get('exits.ro_be.if_in_loss','keep') == 'close':
                    reason = 'RO_LOSS_CLOSE'
        if reason:
            record(time,res.remaining,xc,reason,adj,'close')
            return res
    complete = path.coverage['status'] == 'COMPLETE'
    reason = 'MAX_HOLD' if complete else path.coverage.get('reason','end_of_data').upper()
    if last_quote is not None and (complete or not censor):
        record(path.bars[-1].close_time,res.remaining,xc,reason,adj,'close')
    else:
        res.exit_reason = reason
    return res


def _last_swing(mkt, i, sig):
    from btm.structure.swings import known_pivots
    kind = 'low' if sig.sign > 0 else 'high'
    pivots = known_pivots(mkt.piv_major, i, None, kind)
    return float(pivots.sort_values('pos')['price'].iloc[-1]) if len(pivots) else None
