#!/usr/bin/env python3
"""RDK-local behavior sidecar. Existing pose, optional installed YOLOv5, no recording."""
import argparse
from collections import Counter
import fcntl
import hashlib
import json
import os
from pathlib import Path
import resource
import signal
import sys
import time

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
if (HERE/'dependencies.json').exists():
    sys.path.insert(0,json.loads((HERE/'dependencies.json').read_text())['v1_release'])
else:sys.path.insert(0,str(HERE.parent))
from episodic import Store
from local_memory import get
from engine import Engine,VehicleTracker,box,center,iou,finite
from storage import Ledger

ROOT=Path.home()/'digua-scene-memory'
DB=ROOT/'data/memory.sqlite3'
STATE=ROOT/'data/cafe-status.json'


def read_pose():
    start=time.time();i=get('/interaction');s=get('/status');now=time.time()
    if (not i.get('active') or i.get('stale') or i.get('model')!='tros-body' or s.get('model')!='tros-body'
            or s.get('error') or s.get('model_error') or not 0<=now-i.get('updated_at',0)<1. or not 0<=now-s.get('published_unix',0)<1.
            or now-start>1.):raise ValueError('fresh TROS pose unavailable; no automatic model switch')
    targets=[]
    for p in i.get('persons',[])[:64]:
        if box(p.get('bbox')):
            targets.append(dict(id=p['track_id'],kind='person',bbox=p['bbox'],keypoints=p.get('keypoints',[]),keypoint_confidence=p.get('keypoint_confidence',[]),score=None))
    for p in targets:
        p['ambiguous']=any(other is not p and iou(p['bbox'],other['bbox'])>.35 for other in targets)
    return dict(ts=i['updated_at'],mono=time.monotonic(),session=i['server_instance'],frame_ref=str(i['source_frame']),
        valid=True,targets=targets,objects=[],model_version='pending',read_interval_unix=[start,now]),s


def associate(objects,targets):
    for obj in objects:
        candidates=[]
        for p in targets:
            if p['kind']!='person' or p.get('ambiguous'):continue
            kp,cf=p.get('keypoints',[]),p.get('keypoint_confidence',[])
            wrists=[kp[i] for i in (9,10) if len(kp)>i and len(cf)>i and finite(cf[i]) and cf[i]>=.5 and len(kp[i])==2 and all(finite(v) for v in kp[i])]
            if wrists:
                dist=min(__import__('math').dist(center(obj['bbox']),w) for w in wrists)/max(1,p['bbox'][3]-p['bbox'][1])
                if dist<.22:candidates.append((dist,p['id']))
        obj['person_id']=candidates[0][1] if len(candidates)==1 else None
    return objects


def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--db',type=Path,default=DB)
    sub=p.add_subparsers(dest='cmd',required=True)
    c=sub.add_parser('collect');c.add_argument('--seconds',type=float,default=0)
    c.add_argument('--pose-hz',type=float,default=4);c.add_argument('--object-hz',type=float,default=2)
    c.add_argument('--config',type=Path,default=HERE/'config.json');c.add_argument('--report',type=Path)
    c.add_argument('--dry-run',action='store_true',help='measure rules without writing events')
    q=sub.add_parser('query');q.add_argument('--start',type=float,required=True);q.add_argument('--end',type=float,required=True);q.add_argument('--type')
    q=sub.add_parser('aggregate');q.add_argument('--start',type=float,required=True);q.add_argument('--end',type=float,required=True)
    q=sub.add_parser('evidence');q.add_argument('id')
    a=p.parse_args()
    if not a.db.exists():p.error('V1 database missing; will not create a second memory database')
    store=Store(a.db);ledger=Ledger(store)
    if a.cmd!='collect':
        if a.cmd=='query':out=ledger.query(a.start,a.end,a.type)
        elif a.cmd=='aggregate':out=ledger.aggregate(a.start,a.end)
        else:out=store.event(a.id)
        print(json.dumps(out,ensure_ascii=False,indent=2));store.close();return
    if not all(finite(x) for x in (a.seconds,a.pose_hz,a.object_hz)) or a.seconds<0 or not 1<=a.pose_hz<=8 or not 0<=a.object_hz<=2:p.error('invalid sampling bounds')
    lock=(ROOT/'data/cafe-collector.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    cfg=json.loads(a.config.read_text());engine=Engine(cfg);tracker=VehicleTracker()
    stop=False
    def end(*_):
        nonlocal stop
        stop=True
    signal.signal(signal.SIGTERM,end);signal.signal(signal.SIGINT,end)
    # Source/model manifest lives in V1; no new model or runtime is downloaded.
    state=json.loads((ROOT/'data/collector-status.json').read_text())
    version=state['model_version'];manifest=json.loads((ROOT/'data'/('source-manifest-'+version+'.json')).read_text())
    version=hashlib.sha256(json.dumps([manifest,'yolov5s_672x672_nv12.bin',engine.version],sort_keys=True).encode()).hexdigest()
    detector=None
    if a.object_hz:
        source=Path('/home/sunrise/digua-yolo-wireless/current').resolve();sys.path.insert(0,str(source))
        from camera_yolov5 import s as installed,infer
        import cv2,numpy as np
        detector=installed.dnn.load('/opt/hobot/model/x5/basic/yolov5s_672x672_nv12.bin')[0]
    start=time.monotonic();start_unix=time.time();usage0=resource.getrusage(resource.RUSAGE_SELF)
    first_status=get('/status');size0=store.db.execute('PRAGMA page_count').fetchone()[0]*store.db.execute('PRAGMA page_size').fetchone()[0]
    counts=Counter();object_counts=Counter();errors=Counter();events=[];stats=[];last_frame=None;last_session=None;next_object=0;objects=[];vehicles=[]
    try:
        while not stop and (not a.seconds or time.monotonic()-start<a.seconds):
            cycle=time.monotonic()
            try:
                sample,status=read_pose();counts['polls']+=1
                if sample['session']!=last_session:
                    tracker=VehicleTracker();objects=[];vehicles=[];next_object=0;last_frame=None;last_session=sample['session'];engine.reset()
                if sample['frame_ref']==last_frame:
                    counts['duplicate_frames']+=1;time.sleep(max(0,1/a.pose_hz-(time.monotonic()-cycle)));continue
                last_frame=sample['frame_ref'];counts['valid_frames']+=1
                if detector is not None and cycle>=next_object:
                    t0=time.time();image=cv2.imdecode(np.frombuffer(get('/raw.jpg',True),np.uint8),1);t1=time.time()
                    if image is None:raise ValueError('raw JPEG decode failed')
                    ds,bpu,total=infer(detector,image);counts['object_inferences']+=1;object_counts.update(d['name'] for d in ds)
                    stamp=(t0+t1)/2;ref='raw-read-'+str(time.time_ns())
                    objects=[dict(d,ts=stamp,frame_ref=ref) for d in ds if d.get('name') in ('cup','sandwich') and box(d.get('bbox'))]
                    vehicles=tracker.update(ds,stamp);next_object=cycle+1/a.object_hz
                    # Vehicle rules only receive new detector samples, never cached duplicates.
                    vs=dict(sample,targets=vehicles,objects=[],frame_ref=ref,ts=stamp,mono=cycle,session=sample['session']+':vehicles',model_version=version)
                    if not hasattr(engine,'vehicle_engine'):engine.vehicle_engine=Engine(cfg)
                    vehicle_events=engine.vehicle_engine.update(vs) if cfg.get('vehicle_events_enabled',True) else []
                    for event in vehicle_events:
                        eid=ledger.put(event) if not a.dry_run else None
                        counts[event['type']]+=1
                        if eid:events.append(eid)
                    stats.append(dict(unix=stamp,bpu_ms=bpu,total_ms=total))
                    stats=stats[-240:]
                    del image
                sample['objects']=associate(objects,sample['targets']);sample['model_version']=version
                for event in engine.update(sample):
                    eid=ledger.put(event) if not a.dry_run else None
                    counts[event['type']]+=1
                    if eid:events.append(eid)
                current=dict(unix=time.time(),pid=os.getpid(),state='observing',counts=dict(counts),objects=dict(object_counts),
                    tracks=len(engine.tracks),vehicle_state='enabled_unvalidated' if cfg.get('vehicle_events_enabled',True) else 'unknown_visibility_blocked',candidate_diagnostics=dict(engine.rejections),ram_sample_bound=engine.cfg['max_tracks']*engine.cfg['max_points'],
                    latest_event_ids=events[-20:],model_version=version,rule_sha256=engine.version,recording=False,dry_run=a.dry_run)
            except (OSError,ValueError,KeyError,TypeError) as e:
                engine.reset()
                if hasattr(engine,'vehicle_engine'):engine.vehicle_engine.reset()
                tracker=VehicleTracker();objects=[];vehicles=[];errors[str(e)]+=1
                current=dict(unix=time.time(),pid=os.getpid(),state='unknown',error=str(e),recording=False)
            pending=STATE.with_suffix('.tmp');pending.write_text(json.dumps(current,ensure_ascii=False)+'\n');pending.replace(STATE)
            events=events[-100:]
            time.sleep(max(0,1/a.pose_hz-(time.monotonic()-cycle)))
    finally:
        usage=resource.getrusage(resource.RUSAGE_SELF);final=get('/status');elapsed=time.monotonic()-start
        size1=store.db.execute('PRAGMA page_count').fetchone()[0]*store.db.execute('PRAGMA page_size').fetchone()[0]
        report=dict(start_unix=start_unix,end_unix=time.time(),elapsed_s=elapsed,counts=dict(counts),errors=dict(errors),
            fps=(final['frames']-first_status['frames'])/elapsed,processed_frames=final['frames']-first_status['frames'],
            cpu_percent_one_core=100*((usage.ru_utime+usage.ru_stime)-(usage0.ru_utime+usage0.ru_stime))/elapsed,
            max_rss_kib=usage.ru_maxrss,db_logical_growth_bytes=size1-size0,
            object_inference_samples=stats,object_class_counts=dict(object_counts),event_ids=events,
            model_version=version,rule_sha256=engine.version,config=engine.cfg,integrity=store.integrity(),
            esp_before=first_status['wireless'],esp_after=final['wireless'],recording=False,dry_run=a.dry_run)
        if a.report:a.report.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
        print('CAFE_JSON='+json.dumps(report,ensure_ascii=False),flush=True)
        store.close();lock.close()

if __name__=='__main__':main()
