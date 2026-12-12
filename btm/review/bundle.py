"""Publish an immutable MT5 review bundle from observed signal evidence."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

import pandas as pd
from PIL import Image

from btm.config import load_config
from btm.data.loaders import load_sessions, load_symbol, load_symbol_specs
from btm.data.market import load_market
from btm.review.archive import load_archive, load_coverage
from btm.review.evaluator import PROFILES, apply_profiles, compare_m15, snapshot
from btm.review.outcome import outcome
from btm.review.render import render_card
from btm.sim.intrabar import load_ticks


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+'\n', encoding='utf-8')


def stamp(t):
    return pd.Timestamp(t).strftime('%Y.%m.%d %H:%M:%S') if t else ''


def tsv(folder, name, header, rows):
    with (folder / (name+'.tsv')).open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream, delimiter='\t', lineterminator='\n')
        writer.writerow(header.split()); writer.writerows(rows)


def display_status(status):
    return {'ACCEPTED':'PASS', 'REJECTED':'FAIL'}.get(status, status)


def overlay(case, decision):
    """Archive view: observed geometry when available, explicit anchors otherwise."""
    cid = case['id']; opened = case['signal_bar_open']
    arrow = next((o for o in case['objects'] if o.get('type') == 'OBJ_ARROW' and o.get('name','').startswith('l4_hist_')), None)
    if arrow and arrow.get('time1') and arrow.get('price1') is not None:
        yield [cid,'ARROW',arrow['price1'],stamp(arrow['time1']),'',arrow.get('color'),0,arrow.get('width') or 1]
    elif case.get('entry') is not None:
        yield [cid,'REF',case['entry'],stamp(opened),'','#536779',0,1]
    if decision.get('decision_time') and case.get('entry') is not None:
        yield [cid,'DECISION',case['entry'],stamp(decision['decision_time']),'','#993366',2,1]
    for level in case['levels']:
        if level['source'] != 'observed': continue
        role = {'entry':'EN','sl':'SL','tp':f"TP{level['number']}"}[level['kind']]
        start = level.get('time1') or opened
        # For a legacy row only the price is known. A one-bar segment is a display convention.
        end = level.get('time2') or str(pd.Timestamp(start)+pd.Timedelta(minutes=5))
        yield [cid,role,level['price'],stamp(start),stamp(end),level.get('color'),level.get('style'),level.get('width') or 1]


def build(inputs, server, data_dir, output, cfg, *, select=None, policies=('BASE','BASE_RO_CLOSE','BASE_RO_BE','CORE'), coverage=None):
    """Evaluate every case before selecting the display cohort to preserve cluster leaders."""
    output, data_dir = Path(output), Path(data_dir)
    if output.exists(): raise FileExistsError(f'Choose a new immutable bundle name: {output}')
    inputs = list(map(Path, inputs)); cases = load_archive(inputs, server)
    if not cases: raise ValueError('No archived signals in the supplied evidence')
    if set(policies)-cfg.strategies.keys(): raise ValueError('Unknown exit policy')
    symbols = {c['symbol'] for c in cases}; specs = load_symbol_specs(data_dir); markets = {}
    for sym in symbols:
        if Path(sym).name != sym or any(x in sym for x in ('/', '\\', ':')): raise ValueError('Invalid symbol path')
        m = load_market(data_dir,sym,cfg,specs); markets[sym] = m
        if m is None: continue
        m.native_m15 = load_symbol(data_dir,sym,'M15')
        ticks = data_dir / f'{sym}_ticks.csv'
        if ticks.is_file(): m.ticks = load_ticks(ticks)
    by_id = {c['id']: c for c in cases}
    bar, decision = {}, {}
    for cid,c in by_id.items():
        m=markets[c['symbol']]; bar[cid]=snapshot(c,m,cfg,'signal_bar'); decision[cid]=snapshot(c,m,cfg,'decision')
    profiles=apply_profiles(cases,decision,cfg,coverage=coverage,session_windows=load_sessions(data_dir))
    keys = {(c['symbol'],c['signal_bar_open']) for c in cases}
    if select and not set(select)<=keys: raise ValueError(f'Unknown selected cases: {set(select)-keys}')
    cohort=[c for c in cases if not select or (c['symbol'],c['signal_bar_open']) in select]
    raw_coverage=load_coverage(inputs,server)
    output.parent.mkdir(parents=True,exist_ok=True)
    stage=Path(tempfile.mkdtemp(dir=output.parent,prefix='.review-stage-'))
    try:
        screens=[]; rows=[]; lines=[]; metrics=[]; outcomes={}
        for i,c in enumerate(cohort,1):
            cid=c['id']; m=markets[c['symbol']]; b=bar[cid]; d=decision[cid]; p=profiles[cid]; folder=stage/f'case-{i:03d}'; folder.mkdir()
            r=outcome(c,m,cfg,d); outcomes[cid]=r
            dump(folder/'archive.json',c); dump(folder/'signal_bar_snapshot.json',b); dump(folder/'decision_snapshot.json',d); dump(folder/'outcome.json',r); dump(folder/'profiles.json',p)
            def image(view,snap,mode='',policy=''):
                stem=view+(f'-{mode}-{policy}' if mode else '')
                f=folder/(stem+'.bmp'); profile={'name':'CORE_4_ONLY',**p['CORE_4_ONLY']}
                render_card(f,c,m,cfg,snap,outcome=r if view=='outcome' else None,mode=mode,policy=policy,profile=profile if view=='outcome' else None)
                screens.append([cid,view,mode,policy,f.relative_to(stage).as_posix()]);
                if view!='outcome' or (mode=='chart' and policy=='BASE'):
                    with Image.open(f) as img: img.save(f.with_suffix('.png'))
            image('signal',b); image('decision',d)
            for mode in ('chart','execution_simulated'):
                for policy in policies: image('outcome',d,mode,policy)
            source = c['evidence_kind']; failed=','.join(k for k,v in b['conditions'].items() if v['status']=='FAIL')
            summary=f"{source} | bar core {b['core_status']} {failed} | decision {d['execution_status']} | BASE {p[PROFILES[2]]['reason']}"
            if not c['objects']: summary+=' | REF=entry marker; original arrow/endpoints unknown'
            rows.append([cid,c['symbol'],c['tf'],c['direction'],c['score'],stamp(c['signal_bar_open']),stamp(d.get('decision_time')),
                         *(display_status(p[n]['status']) for n in PROFILES[1:]),d['mtf']['last_closed']['status'],summary]);lines.extend(overlay(c,d))
        comparisons={}
        for mode in ('chart','execution_simulated'):
            for policy in policies:
                net={cid:r['policies'][mode][policy].get('result_r') for cid,r in outcomes.items()}; stats=compare_m15(cohort,profiles,net,min_n=cfg.get('analytics.min_n_warning',30)); comparisons[f'{mode}/{policy}']=stats
                for group,v in stats['groups'].items():
                    metrics.append([mode,policy,f"M15_{group} N={v['n_signals']} outcomes={v['n_outcomes']} win={v['win_rate']} meanR={v['mean_net_r']} sumR={v['total_net_r']}"])
                for k in ('removed_losses','missed_profits','breakevens'): metrics.append([mode,policy,f"{k} {stats[k]['count']} / {stats[k]['sum_net_r']}R"])
                metrics.append([mode,policy,f"Drawdown R {stats['drawdown']}; coverage {stats['coverage']}; low sample={stats['low_sample']}"])
        tsv(stage,'cases','id symbol tf direction score signal_bar_open decision_time core base plus_m15 mtf summary',rows)
        tsv(stage,'levels','id role price start end color style width',lines); tsv(stage,'screens','id view mode policy file',screens);tsv(stage,'metrics','mode policy text',metrics)
        dump(stage/'comparison.json',comparisons); dump(stage/'coverage.json',{'schema_version':1,'archive':raw_coverage,'certified_intervals':coverage or {},'imported':len(cases),'selected':len(cohort),'market':{sym:{tf:[str(df.index.min()),str(df.index.max())] if df is not None and len(df) else None for tf,df in [('M5',m.m5),('M15',m.native_m15),('M1',m.m1)]} if m else None for sym,m in markets.items()}})
        manifest={'schema_version':1,'bundle_id':output.name,'server':server,'clock':'naive broker server time','config_hash':cfg.hash,'records':len(cohort),'precision':{s:specs.get(s,{}).get('digits') for s in symbols},'input_sha256':{p.name:digest(p) for p in inputs},'files':{p.relative_to(stage).as_posix():digest(p) for p in sorted(stage.rglob('*')) if p.is_file()}}
        dump(stage/'manifest.json',manifest); (stage/'manifest.ready').write_text(digest(stage/'manifest.json')+'\n',encoding='ascii'); stage.rename(output)
    finally:
        if stage.exists(): shutil.rmtree(stage)
    return output


def main(argv=None):
    ap=argparse.ArgumentParser(description='Create an immutable read-only MT5 review bundle')
    ap.add_argument('inputs',nargs='+',type=Path); ap.add_argument('--server',required=True); ap.add_argument('--out',type=Path,required=True); ap.add_argument('--data-dir',type=Path); ap.add_argument('--config'); ap.add_argument('--select',nargs=2,action='append',metavar=('SYMBOL','SERVER_TIMESTAMP')); ap.add_argument('--policies',nargs='+',default=['BASE','BASE_RO_CLOSE','BASE_RO_BE','CORE']); ap.add_argument('--coverage',type=Path,help='Certified complete signal-stream intervals, JSON mapping symbol to pairs of server timestamps')
    a=ap.parse_args(argv);cfg=load_config(a.config)
    print(build(a.inputs,a.server,a.data_dir or cfg.path('run.data_dir'),a.out,cfg,select=[(s,str(pd.Timestamp(t))) for s,t in a.select or []],policies=a.policies,coverage=json.loads(a.coverage.read_text(encoding='utf-8')) if a.coverage else None))


if __name__=='__main__': main()
