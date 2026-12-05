#!/usr/bin/env python3
"""Collect live perception, session transitions and native gesture events on Mac."""
import argparse,json,time,urllib.request
from pathlib import Path

def main():
 p=argparse.ArgumentParser();p.add_argument('--seconds',type=int,default=90);p.add_argument('--output',default='results/interaction/live');a=p.parse_args();out=Path(a.output);out.mkdir(parents=True,exist_ok=True)
 base='http://127.0.0.1:8765';start=time.monotonic();rows=[];errors=[];seen=set()
 def get(path):
  with urllib.request.urlopen(base+path,timeout=5) as r:return json.load(r)
 while time.monotonic()-start<a.seconds:
  cycle=time.monotonic()
  try:
   data=get('/interaction');status=get('/status');events=get('/events');rows.append({'elapsed':time.monotonic()-start,'interaction':data,'status':status,'events':events})
   for h in data.get('hands',[]):
    key=h.get('label')
    if key not in [None,'Unknown','Background'] and key not in seen:
     seen.add(key)
     with urllib.request.urlopen(base+'/snapshot.jpg',timeout=5) as r:(out/(key+'.jpg')).write_bytes(r.read())
   (out/'samples.json').write_text(json.dumps({'samples':rows,'errors':errors},indent=2))
  except Exception as e:errors.append(repr(e))
  time.sleep(max(0,.5-(time.monotonic()-cycle)))
 print(json.dumps({'samples':len(rows),'errors':errors,'observed_gestures':sorted(seen),'max_people':max((r['interaction']['count'] for r in rows),default=0),'events':rows[-1]['events'] if rows else None},indent=2))
if __name__=='__main__':main()
