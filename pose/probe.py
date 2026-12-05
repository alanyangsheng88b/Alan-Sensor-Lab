#!/usr/bin/env python3
"""Read-only bounded live API probe. No transmission, inference or image access."""
import argparse,json,statistics,time,urllib.request,resource
from pathlib import Path
from pose.engine import Engine
from pose.adapter import transport_people

def get(url):
    with urllib.request.urlopen(url,timeout=3) as r:return json.load(r)

def main():
    p=argparse.ArgumentParser();p.add_argument('--url',default='http://127.0.0.1:8765');p.add_argument('--seconds',type=float,default=15);p.add_argument('--out',required=True);a=p.parse_args()
    usage_start=resource.getrusage(resource.RUSAGE_SELF);engine=Engine();start=time.monotonic();seen=None;results=[];errors=[];cost=[];last=None
    while time.monotonic()-start<a.seconds:
        cycle=time.monotonic()
        try:
            i=get(a.url+'/interaction');s=get(a.url+'/status')
            if i.get('stale') or time.time()-i.get('updated_at',0)>.6:raise ValueError('stale source')
            if i.get('server_instance')!=seen:engine.reset();seen=i.get('server_instance');last=None
            fid=i.get('source_frame')
            if fid!=last:
                last=fid;t=time.perf_counter();state=engine.update(i.get('persons',[]),i.get('hands',[]),640,480,i['count'],time.monotonic());cost.append((time.perf_counter()-t)*1000)
                results.append({'t':time.monotonic()-start,'source_frame':fid,'main':state['main'],'total':state['total'],'bodies':len(state['people']),'hands':len(state['hands']),'raw_hands':len(i.get('hands',[])),'hand_confidence_lengths':[len(h.get('keypoint_confidence',[])) for h in i.get('hands',[])],'fps':s['fps'],'ack':s.get('wireless',{}).get('last_ack_seq'),'ack_online':s.get('wireless',{}).get('esp_online'),'group':state['group'],'transport_records':len(transport_people(state)),'points_per_record':19,'valid_palms':sum(q[3] for p in transport_people(state) for q in p['points'][17:]),'unknown_confidence_palms':sum(q[3] and q[2] is None for p in transport_people(state) for q in p['points'][17:]),'body_point_counts':[len(p.get('keypoints',[])) for p in i.get('persons',[])]})
        except (OSError,ValueError,KeyError) as e:errors.append(str(e))
        time.sleep(max(0,.08-(time.monotonic()-cycle)))
    elapsed=time.monotonic()-start
    usage=resource.getrusage(resource.RUSAGE_SELF)
    report={'process_cpu_percent':100*(usage.ru_utime+usage.ru_stime-usage_start.ru_utime-usage_start.ru_stime)/elapsed,'process_maxrss_native':usage.ru_maxrss,'status':'PARTIAL','mode':'real metadata, read-only shadow; no screen or behavior ground truth','elapsed_s':elapsed,'observed_span_s':results[-1]['t']-results[0]['t'] if len(results)>1 else 0,'unique_frames':len(results),'observed_frame_rate':(len(results)-1)/(results[-1]['t']-results[0]['t']) if len(results)>1 else 0,'rule_ms_mean':statistics.mean(cost) if cost else None,'rule_ms_max':max(cost) if cost else None,'errors':errors,'samples':results}
    Path(a.out).write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k!='samples'},ensure_ascii=False))
if __name__=='__main__':main()
