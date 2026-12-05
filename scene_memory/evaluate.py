"""Replay recorded observations; independent annotations are never generated here."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile

if __package__:
    from .episodic import Engine, Store
else:
    from episodic import Engine, Store


def score(truth, predicted, tolerance=3):
    # Maximum cardinality bipartite match. Wrong-time same-type predictions are FP+FN.
    edges={j:sorted([i for i,t in enumerate(truth) if t['type']==p['type']
        and abs(t['ts']-p['start'])<=tolerance],key=lambda i:abs(truth[i]['ts']-p['start']))
        for j,p in enumerate(predicted)}
    matches={}
    def augment(j,seen):
        for i in edges[j]:
            if i in seen:continue
            seen.add(i)
            if i not in matches or augment(matches[i],seen):matches[i]=j;return True
        return False
    for j in range(len(predicted)):augment(j,set())
    tp=len(matches);fp=len(predicted)-tp;fn=len(truth)-tp
    delays=[abs(truth[i]['ts']-predicted[j]['start']) for i,j in matches.items()]
    confirm_delays=[predicted[j]['confirmed']-truth[i]['ts'] for i,j in matches.items()]
    return dict(tp=tp,fp=fp,fn=fn,precision=tp/(tp+fp) if tp+fp else None,
        recall=tp/(tp+fn) if tp+fn else None,time_errors_s=delays,confirmation_delays_s=confirm_delays,
        unmatched_truth=[t for i,t in enumerate(truth) if i not in matches],
        unmatched_predictions=[p for j,p in enumerate(predicted) if j not in matches.values()])


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('observations',type=Path)
    p.add_argument('--labels',required=True,type=Path);p.add_argument('--output',required=True,type=Path);p.add_argument('--video',required=True,type=Path)
    a=p.parse_args();labels=json.loads(a.labels.read_text())
    if (labels.get('independent') is not True or not labels.get('annotator') or labels.get('split')!='acceptance'
        or not labels.get('video_sha256') or not labels.get('reviewed_full_clip')):
        p.error('independent full-clip acceptance labels and video hash required')
    if hashlib.sha256(a.video.read_bytes()).hexdigest()!=labels['video_sha256']:p.error('video hash mismatch')
    if labels.get('unknown_intervals'):p.error('unknown-interval scoring is not implemented; do not silently exclude intervals')
    if any(e.get('type') not in ('presence_enter','presence_leave','dwell') or type(e.get('ts')) not in (int,float) for e in labels.get('events',[])):p.error('invalid event annotation')
    # Bind labels to this observation stream; prevents evaluating a different recording.
    digest=hashlib.sha256(a.observations.read_bytes()).hexdigest()
    if labels.get('observations_sha256')!=digest:p.error('observation hash mismatch')
    with tempfile.TemporaryDirectory() as temp:
        store=Store(Path(temp)/'replay.sqlite3');engine=Engine(store)
        for line in a.observations.open():engine.ingest(json.loads(line))
        kinds={'presence_enter','presence_leave','dwell'}
        predicted=[dict(r) for r in store.db.execute("SELECT * FROM events WHERE type IN ('presence_enter','presence_leave','dwell') AND status='confirmed' ORDER BY start")]
        result=score(labels['events'],predicted)
        result['integrity']=store.integrity();result['observations_sha256']=digest
        result['status']='PASS' if (result['precision'] is not None and result['precision']>=.9
            and result['recall'] is not None and result['recall']>=.85
            and all(x<=3 for x in result['time_errors_s'])) else 'FAIL'
        result['scope']='event accuracy only; hardware FPS/offline/regression require separate real measurements'
        store.close()
    a.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
