#!/usr/bin/env python3
"""Measure received MJPEG throughput and software latency without synchronized clocks."""
import argparse,json,statistics,threading,time,urllib.request
from pathlib import Path

def main():
    p=argparse.ArgumentParser();p.add_argument('--url',default='http://127.0.0.1:8765');p.add_argument('--seconds',type=int,default=90);p.add_argument('--output',default='results/live');a=p.parse_args();dest=Path(a.output);dest.mkdir(parents=True,exist_ok=True)
    start=time.monotonic(); arrivals=[]; statuses=[]; latencies=[]; errors=[]; jpeg=None
    def poll():
        nonlocal jpeg
        while time.monotonic()-start<a.seconds:
            try:
                t=time.monotonic()
                with urllib.request.urlopen(a.url+'/status',timeout=5) as r: row=json.load(r)
                row['http_rtt_ms']=(time.monotonic()-t)*1000; row['test_elapsed_s']=time.monotonic()-start; statuses.append(row)
                t=time.monotonic()
                with urllib.request.urlopen(a.url+'/snapshot.jpg',timeout=5) as r:
                    age=float(r.headers['X-Capture-To-Send-Ms']); image=r.read()
                transfer=(time.monotonic()-t)*1000
                latencies.append({'capture_to_send_ms':age,'request_download_ms':transfer,'capture_to_mac_upper_ms':age+transfer})
                if any(d['name']=='person' for d in row['detections']): jpeg=image
            except Exception as e: errors.append(str(e))
            time.sleep(1)
    thread=threading.Thread(target=poll);thread.start()
    try:
        with urllib.request.urlopen(a.url+'/stream.mjpg',timeout=8) as r:
            while time.monotonic()-start<a.seconds:
                line=r.readline()
                if not line:raise RuntimeError('MJPEG stream ended')
                if line.strip()!=b'--frame':continue
                headers={}
                while True:
                    h=r.readline()
                    if h==b'\r\n':break
                    key,value=h.decode().split(':',1);headers[key.lower()]=value.strip()
                n=int(headers['content-length']); chunks=[]; remaining=n
                while remaining:
                    b=r.read(remaining)
                    if not b:raise RuntimeError('truncated JPEG')
                    chunks.append(b);remaining-=len(b)
                img=b''.join(chunks)
                if not img.startswith(b'\xff\xd8') or not img.endswith(b'\xff\xd9'):raise RuntimeError('invalid JPEG frame')
                arrivals.append(time.monotonic())
                if jpeg is None:jpeg=img
    except Exception as e:errors.append(str(e))
    thread.join()
    def pct(values,p):
        v=sorted(values);return v[min(len(v)-1,int((len(v)-1)*p))] if v else None
    summary={'duration_s':time.monotonic()-start,'received_frames':len(arrivals),'received_fps':(len(arrivals)-1)/(arrivals[-1]-arrivals[0]) if len(arrivals)>1 else 0,'max_interframe_gap_ms':max([(b-a)*1000 for a,b in zip(arrivals,arrivals[1:])],default=0),'errors':errors,'status_samples':len(statuses),'person_status_samples':sum(any(d['name']=='person' for d in row['detections']) for row in statuses)}
    for field in ['bpu_ms','processing_ms','fps','http_rtt_ms']:
        vals=[r[field] for r in statuses];summary[field+'_mean']=statistics.mean(vals) if vals else None;summary[field+'_p95']=pct(vals,.95)
    for field in ['capture_to_send_ms','request_download_ms','capture_to_mac_upper_ms']:
        vals=[r[field] for r in latencies];summary[field+'_mean']=statistics.mean(vals) if vals else None;summary[field+'_p95']=pct(vals,.95)
    (dest/'measurement.json').write_text(json.dumps({'summary':summary,'status_samples':statuses,'latencies':latencies},indent=2));
    if jpeg:(dest/'detected.jpg').write_bytes(jpeg)
    print(json.dumps(summary,indent=2),flush=True)
    if errors:raise SystemExit(1)
if __name__=='__main__':main()
