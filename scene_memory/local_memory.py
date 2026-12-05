#!/usr/bin/env python3
"""RDK-local collector/query CLI; never opens the camera or changes YOLO/ESP."""
import argparse
import datetime
import re
import hashlib
import json
import os
from pathlib import Path
import signal
import resource
import sys
import time
import urllib.request

if __package__:
    from .episodic import Engine, Store
    from .recording import Recorder
else:
    from episodic import Engine, Store
    from recording import Recorder


def get(path, binary=False):
    # Fixed loopback endpoint; ignore environment proxy settings.
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open('http://127.0.0.1:8080'+path,timeout=2) as r:
        data=r.read(2*1024*1024+1)
        if len(data)>2*1024*1024:
            raise ValueError('source_response_too_large')
        return data if binary else json.loads(data)


def sample():
    mono=time.monotonic();ts=time.time()
    i=get('/interaction');s=get('/status')
    end=time.time()
    if (s.get('error') or s.get('model_error') or end-s.get('published_unix',0)>2
        or end<s.get('published_unix',0)-.2 or time.monotonic()-s.get('captured_monotonic',0)>2
        or s.get('captured_monotonic',0)>time.monotonic()+.2 or end-ts>1.5):
        raise ValueError('stale_or_faulty_source')
    if s.get('model')=='tros-body' and (i.get('stale') or not i.get('active') or end-i.get('updated_at',0)>2):
        raise ValueError('stale_tros')
    return dict(ts=s['published_unix'],mono=s['captured_monotonic'],session=i['server_instance'],
        model=s['model'],frame=s['frames'],detections=s['detections'],valid=True,
        read_interval_unix=[ts,end],received_monotonic=mono,
        source_frame=i.get('source_frame'),capture_id=s.get('capture_id'),
        model_version='installed-runtime; see audit source/model SHA256',
        frame_alignment='status detections; interaction/raw image not guaranteed same frame')


def source_manifest():
    files={}
    release=Path('/home/sunrise/digua-yolo-wireless/current').resolve()
    candidates=list(release.glob('*.py'))
    candidates+=list(Path('/opt/hobot/model/x5/basic').glob('*yolo*.bin'))
    body=Path('/opt/tros/humble/lib/mono2d_body_detection')
    candidates+=[p for p in body.rglob('*') if p.is_file() and p.suffix in ('.bin','.hbm','.json')]
    if (body/'mono2d_body_detection').is_file():candidates.append(body/'mono2d_body_detection')
    for path in candidates:
        digest=hashlib.sha256()
        with path.open('rb') as source:
            for chunk in iter(lambda:source.read(1024*1024),b''):digest.update(chunk)
        files[str(path)]=digest.hexdigest()
    data=json.dumps(files,sort_keys=True)
    return hashlib.sha256(data.encode()).hexdigest(),files


def collect(a):
    version,manifest=source_manifest()
    a.db.parent.mkdir(parents=True,exist_ok=True)
    (a.db.parent/('source-manifest-'+version+'.json')).write_text(json.dumps(manifest,indent=2)+'\n')
    store=Store(a.db,max_bytes=a.max_mib*1024*1024)
    engine=Engine(store,camera=a.camera,scene=a.scene,roi=a.roi)
    stop=False
    def finish(*_):
        nonlocal stop
        stop=True
    signal.signal(signal.SIGTERM,finish);signal.signal(signal.SIGINT,finish)
    # fcntl advisory lock prevents two collectors writing the same database.
    import fcntl
    lock=open(str(a.db)+'.collector.lock','a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    root=None;index=None;stream=None;recorder=None
    if a.record:
        root=a.record
        root.mkdir(parents=True,exist_ok=False)
        index=(root/'frames.jsonl').open('x')
        stream=(root/'observations.jsonl').open('x')
        recorder=Recorder(root,get);recorder.start()
    start=time.monotonic();deadline=start+a.seconds if a.seconds else float('inf')
    seq=0;valid=0;faults=0;events=[]
    try:
        while not stop and time.monotonic()<deadline:
            begin=time.monotonic();seq+=1
            try:
                s=sample()
            except (OSError,ValueError,KeyError,TypeError) as e:
                s=dict(ts=time.time(),mono=time.monotonic(),session='unavailable',model='unknown',
                       frame=seq,detections=[],valid=False,reason=str(e))
            s['model_version']=version
            if root and s['valid']:
                # Timestamp bracket is evidence alignment, NOT exact detector frame matching.
                t0=time.time()
                try:
                    jpeg=get('/raw.jpg',True)
                    if not jpeg.startswith(b'\xff\xd8') or not jpeg.endswith(b'\xff\xd9'):
                        raise ValueError('invalid_jpeg')
                    name='%06d.jpg'%seq
                    (root/name).write_bytes(jpeg)
                    ref=dict(path=name,sha256=hashlib.sha256(jpeg).hexdigest(),
                             read_interval_unix=[t0,time.time()],observation_ts=s['ts'],
                             exact_detector_frame_match=False)
                    index.write(json.dumps(ref)+'\n');index.flush()
                    s['visual_evidence']=dict(ref,root=str(root.resolve()))
                except (OSError,ValueError) as e:
                    s['visual_evidence_error']=str(e)
            result=engine.ingest(s)
            valid+=s['valid'];faults+=not s['valid'];events.extend(result['events'])
            if stream:
                stream.write(json.dumps(s)+'\n');stream.flush()
            status=dict(unix=time.time(),pid=os.getpid(),model_version=version,**result)
            pending=a.db.parent/'collector-status.tmp'
            pending.write_text(json.dumps(status,ensure_ascii=False)+'\n')
            pending.replace(a.db.parent/'collector-status.json')
            print(json.dumps(status,ensure_ascii=False),flush=True)
            time.sleep(max(0,a.interval-(time.monotonic()-begin)))
    finally:
        if recorder:recorder.close()
        if index:index.close()
        if stream:stream.close()
        usage=resource.getrusage(resource.RUSAGE_SELF)
        summary=dict(cpu_user_s=usage.ru_utime,cpu_system_s=usage.ru_stime,max_rss_kib=usage.ru_maxrss,elapsed_s=time.monotonic()-start,samples=seq,valid=valid,faults=faults,
                     event_ids=events,integrity=store.integrity(),video_mode='timestamped JPEG sequence; sampled, not 30FPS continuous video' if root else 'not_recorded')
        if root:(root/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
        print(json.dumps(summary),flush=True)
        store.close();lock.close()


def answer(store, question, camera='c100', scene='full', now=None):
    now=time.time() if now is None else now
    tz=datetime.timezone(datetime.timedelta(hours=7))
    if question in ('过去十分钟是否有人出现？','过去十分钟是否有人出现','刚才是否有人？','刚才是否有人'):
        return store.presence(now-600,now,camera,scene)
    if question in ('上一次有人离开是什么时候？','上一次有人离开是什么时候'):
        row=store.db.execute("SELECT id FROM events WHERE camera=? AND scene=? AND type='presence_leave' AND status='confirmed' ORDER BY start DESC LIMIT 1",(camera,scene)).fetchone()
        if not row:return dict(status='unknown',answer='无法确认：没有已确认的离开证据。',event_ids=[])
        event=store.event(row[0])
        return dict(status='supported',answer='上一次确认场景从有人转为无人：'+datetime.datetime.fromtimestamp(event['start'],tz).isoformat(),event_ids=[event['id']],event=event,confidence=None)
    if question in ('今天有哪些已确认的场景事件？','今天有哪些已确认的场景事件'):
        start=datetime.datetime.fromtimestamp(now,tz).replace(hour=0,minute=0,second=0,microsecond=0).timestamp()
        result=store.query(start,now,camera,scene)
        result.update(answer='查到 %d 条已确认场景事件（UTC+07:00 当日范围）。'%len(result['events']),status='supported' if result['events'] else 'unknown')
        return result
    match=re.fullmatch(r'依据[:： ]+([a-f0-9]{64})',question)
    if match:return dict(answer='以下为该事件的检测元数据、时间、规则及修正记录。',event=store.event(match[1]))
    return dict(status='unsupported_query',answer='仅支持：过去十分钟是否有人出现？／上一次有人离开是什么时候？／今天有哪些已确认的场景事件？／依据 EVENT_ID。未猜测其他问题。')


def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--db',type=Path,default=Path.home()/'digua-scene-memory/data/memory.sqlite3')
    p.add_argument('--camera',default='c100');p.add_argument('--scene',default='full')
    sub=p.add_subparsers(dest='cmd',required=True)
    c=sub.add_parser('collect');c.add_argument('--seconds',type=float,default=0)
    c.add_argument('--interval',type=float,default=.5);c.add_argument('--record',type=Path)
    c.add_argument('--roi',type=float,nargs=4,default=(0,0,640,480));c.add_argument('--max-mib',type=int,default=256)
    for verb in ('events','presence','semantic'):
        q=sub.add_parser(verb);q.add_argument('--start',type=float,required=True);q.add_argument('--end',type=float,required=True)
        if verb=='events':q.add_argument('--type')
    e=sub.add_parser('evidence');e.add_argument('id')
    b=sub.add_parser('backup');b.add_argument('destination',type=Path)
    r=sub.add_parser('correct');r.add_argument('id');r.add_argument('--actor',required=True);r.add_argument('--reason',required=True)
    r.add_argument('--status',choices=['confirmed','retracted'],default='retracted')
    d=sub.add_parser('prune');d.add_argument('--before',type=float,required=True)
    sub.add_parser('integrity')
    q=sub.add_parser('last-leave')
    q=sub.add_parser('ask');q.add_argument('question')
    a=p.parse_args()
    if a.cmd=='collect':
        if a.seconds<0 or not .2<=a.interval<=2 or a.max_mib<1:p.error('invalid collection bounds')
        collect(a);return
    if not a.db.exists():p.error('database does not exist; cannot confirm history')
    store=Store(a.db)
    try:
        if a.cmd=='ask':result=answer(store,a.question,a.camera,a.scene)
        elif a.cmd=='evidence':result=store.event(a.id)
        elif a.cmd=='presence':result=store.presence(a.start,a.end,a.camera,a.scene)
        elif a.cmd=='events':result=store.query(a.start,a.end,a.camera,a.scene,a.type)
        elif a.cmd=='semantic':result=store.semantic(a.start,a.end,a.camera,a.scene)
        elif a.cmd=='last-leave':
            row=store.db.execute("SELECT id FROM events WHERE camera=? AND scene=? AND type='presence_leave' AND status='confirmed' ORDER BY start DESC LIMIT 1",(a.camera,a.scene)).fetchone()
            result=store.event(row[0]) if row else dict(status='unknown',answer='无法确认：没有已确认的离开证据。')
        elif a.cmd=='correct':store.correct(a.id,a.actor,a.reason,a.status);result=store.event(a.id)
        elif a.cmd=='backup':store.backup(a.destination);result=dict(backup=str(a.destination))
        elif a.cmd=='prune':result=store.prune(a.before)
        else:result=store.integrity()
        print(json.dumps(result,ensure_ascii=False,indent=2))
    finally:store.close()

if __name__=='__main__':main()
