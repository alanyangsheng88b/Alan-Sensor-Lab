"""Per-class evaluation from independent onsite notes; never creates truth from detections."""
import argparse
import datetime
import hashlib
import json
import math
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from evaluate import score
KINDS=('pedestrian_pass','pedestrian_stay','pedestrian_return','vehicle_pass','vehicle_stop','drink_candidate','eat_candidate')


def evaluate(labels,predicted,tolerance=3):
    if not labels.get('independent') or not labels.get('annotator') or not labels.get('complete_window'):
        raise ValueError('independent complete-window annotations required')
    start,end=labels['start'],labels['end']
    if not all(type(t) in (float,int) and math.isfinite(t) for t in (start,end)) or start>=end:raise ValueError('invalid annotation interval')
    if labels.get('unknown_intervals'):raise ValueError('unknown interval scoring requires an explicit reviewed protocol; not silently excluded')
    result={}
    covered=labels.get('covered_types',[])
    for kind in KINDS:
        if kind not in covered:
            result[kind]=dict(status='NOT TESTED',tp=None,fp=None,fn=None,precision=None,recall=None,time_errors_s=[]);continue
        truth=[e for e in labels['events'] if e['type']==kind and start<=e['ts']<=end]
        preds=[e for e in predicted if e['type']==kind and start<=e['confirmed']<=end]
        aligned=[dict(e,interval_start=e['start'],start=e['start'] if kind in ('pedestrian_stay','vehicle_stop') else e['confirmed']) for e in preds]
        metrics=score(truth,aligned,tolerance)
        metrics['timestamp_definition']='stationary onset' if kind in ('pedestrian_stay','vehicle_stop') else 'rule completion'
        metrics['status']='MEASURED' if metrics['precision'] is not None and metrics['recall'] is not None else 'INSUFFICIENT_POSITIVES'
        metrics['source']='independent onsite notes; no video replay confirmation'
        result[kind]=metrics
    return dict(per_type=result,range=[start,end],evidence_limitations=labels.get('limitations',[]),
        annotator=labels['annotator'],truth_source='现场人工记录（无录像）',
        meaning='drink/eat score candidate gestures only; cannot validate coffee contents or ingestion')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--labels',type=Path,required=True)
    p.add_argument('--predictions',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();labels=json.loads(a.labels.read_text());pred=json.loads(a.predictions.read_text())
    rows=pred['events'] if isinstance(pred,dict) else pred
    out=evaluate(labels,rows)
    out['labels_sha256']=hashlib.sha256(a.labels.read_bytes()).hexdigest()
    out['predictions_sha256']=hashlib.sha256(a.predictions.read_bytes()).hexdigest()
    a.output.write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n');print(json.dumps(out,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
