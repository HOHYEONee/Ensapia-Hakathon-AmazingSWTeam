"""Fixed simulated-persona adaptation experiment on held-out groups only.
No tuning on the holdout; evaluation labels never update weights.
"""
import argparse
import json
from pathlib import Path
from collections import defaultdict
import numpy as np
from .inference import Analyzer
from .personalization import PreferenceState, distribution, uniform
from .features import PERSONAS
from .models import CLASSES
from .data import load_rows
from .train import digest, metrics
from contracts.validation import read_jsonl


def evaluate(model, report, scenarios, labels, seed=42, repeats=20, feedback_count=10):
    report=json.loads(Path(report).read_text(encoding='utf-8'))
    for name,path in [('scenario_sha256',scenarios),('labels_sha256',labels)]:
        if report['provenance'][name]!=digest(path):
            raise ValueError(f'{name} mismatch')
    if report['model_sha256']!=digest(model):
        raise ValueError('model hash mismatch')
    analyzer=Analyzer(model)
    rows=load_rows(scenarios,labels,extractor=analyzer.extractor)
    test=set(report['split']['test_groups']); dev=set(report['split']['dev_groups'])
    if test & dev: raise ValueError('group leakage')
    by_group=defaultdict(list); truth={}; preds={}; conflicts={}
    for r in rows:
        if r['group_id'] in test:
            sid=r['scenario_id']; truth[sid,r['x']['persona_id']]=r['y']
    for s in read_jsonl(scenarios):
        if s['group_id'] not in test: continue
        sid=s['scenario_id']; by_group[s['group_id']].append(sid)
        req={k:v for k,v in s.items() if k not in ('scenario_id','group_id','tags','is_synthetic')};req['trade_id']=sid
        _,cf,pred=analyzer._predict(req);preds[sid]=pred;conflicts[sid]=bool(cf)
    rng=np.random.default_rng(seed); all_results=[]
    for repeat in range(repeats):
        order=rng.permutation(sorted(by_group)); adaptation=set(order[:len(order)//2]); evaluation=set(order[len(order)//2:])
        assert not adaptation & evaluation
        for p in PERSONAS:
            state=PreferenceState(f'{repeat}-{p}','counterparty',True)
            # A fixed synthetic actor provides explicit binary decisions. One observation per group.
            for g in order[:len(order)//2]:
                sid=next((s for s in sorted(by_group[g]) if not conflicts[s] and truth[s,p] in ('accept','reject')),None)
                if sid is not None:
                    state.observe(scope_id=state.scope_id,actor='counterparty',is_simulated=True,trade_id=sid,decision=truth[sid,p],rows=preds[sid])
                if len(state.seen)>=feedback_count: break
            # Exclude rule conflicts in both arms: compare latent preferences, not the rule gate.
            ids=[s for g in sorted(evaluation) for s in sorted(by_group[g]) if not conflicts[s]]
            if not ids: continue
            y=np.array([truth[s,p] for s in ids])
            def pred(weights):
                return np.array([[distribution(preds[s],weights)[c] for c in CLASSES] for s in ids])
            a,b=metrics(y,pred(uniform())),metrics(y,pred(state.weights))
            all_results.append({'repeat':repeat,'persona':p,'feedback':len(state.seen),'eval_rows':len(ids),'uniform':a,'personalized':b,'weights':state.snapshot()['weights']})
    def summarize(records):
        result={'trials':len(records),'mean_feedback':float(np.mean([r['feedback'] for r in records]))}
        for arm in ('uniform','personalized'):
            result[arm]={m:float(np.mean([r[arm][m] for r in records])) for m in ('accuracy','macro_f1','log_loss','balanced_accuracy')}
        result['delta']={m:result['personalized'][m]-result['uniform'][m] for m in result['uniform']}
        return result
    return {'protocol':{'seed':seed,'repeats':repeats,'max_feedback':feedback_count,'holdout_groups':len(test),'heldout_scenarios':len(preds),'rule_conflict_scenarios_excluded':sum(conflicts.values()),'adaptation':'random half of held-out groups; one binary decision per group; no mandatory rule conflicts','evaluation':'disjoint remaining groups; no feedback update; excludes mandatory conflicts','teacher':'fixed synthetic persona, not human; repeated splits overlap, no independent significance claim','note':'Parameters fixed before this experiment; do not tune on these results.'},'overall':summarize(all_results),'per_persona':{p:summarize([r for r in all_results if r['persona']==p]) for p in PERSONAS},'trials':all_results}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('model','report','scenarios','labels','out'): p.add_argument('--'+name,required=True,type=Path)
    a=p.parse_args();r=evaluate(a.model,a.report,a.scenarios,a.labels);a.out.write_text(json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8');print(json.dumps({'protocol':r['protocol'],'overall':r['overall'],'per_persona':r['per_persona']},indent=2))

if __name__=='__main__':main()
