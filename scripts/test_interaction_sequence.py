#!/usr/bin/env python3
"""Exercise the full corrected ROS bridge with two-person/empty/return replay."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json,os,signal,subprocess,threading,time
from pathlib import Path
import cv2,numpy as np
from person_interaction import PersonInteraction
ROOT=Path.home()/'digua-yolo';OUT=ROOT/'results/interaction/full-sequence';OUT.mkdir(parents=True,exist_ok=True)
def main():
 image=cv2.imread(str(ROOT/'results/interaction/multi-person/composite-input.jpg'))
 if image is None:raise RuntimeError('missing composite fixture')
 _,person=cv2.imencode('.jpg',image,[1,90]);_,blank=cv2.imencode('.jpg',np.zeros_like(image),[1,90]);first=[None]
 class Handler(BaseHTTPRequestHandler):
  def log_message(self,*args):pass
  def do_GET(self):
   if first[0] is None:first[0]=time.monotonic()
   elapsed=time.monotonic()-first[0];content=blank.tobytes() if 4<=elapsed<7.5 else person.tobytes()
   self.send_response(200);self.send_header('Content-Type','image/jpeg');self.send_header('Content-Length',str(len(content)));self.end_headers();self.wfile.write(content)
 server=ThreadingHTTPServer(('127.0.0.1',8092),Handler);threading.Thread(target=server.serve_forever,daemon=True).start()
 env={**os.environ,'ROS_DOMAIN_ID':'88','ROS_LOCALHOST_ONLY':'1'};log=(OUT/'worker.log').open('w')
 proc=subprocess.Popen(['/usr/bin/python3',str(ROOT/'scripts/tros_live_worker.py'),'--domain','88','--url','http://127.0.0.1:8092/raw.jpg','--output',str(OUT/'worker')],env=env,stdout=log,stderr=subprocess.STDOUT)
 tracker=PersonInteraction();rows=[];last=-1;start=time.monotonic();started_wall=time.time()
 try:
  while time.monotonic()-start<25 and (first[0] is None or time.monotonic()-first[0]<12):
   if proc.poll() is not None:raise RuntimeError('worker exited')
   try:data=json.loads((OUT/'worker/latest.json').read_text())
   except (OSError,ValueError):time.sleep(.02);continue
   if first[0] is None or data.get('updated_at',0)<started_wall:time.sleep(.01);continue
   if data['frame_count']==last:time.sleep(.01);continue
   last=data['frame_count'];state=tracker.update(data.get('persons',[]));rows.append({'elapsed':time.monotonic()-first[0],'count':state['count'],'detections':len(data.get('persons',[])),'source':data.get('result_source'),'state':state})
 finally:
  proc.send_signal(signal.SIGTERM)
  try:proc.wait(timeout=18)
  except subprocess.TimeoutExpired:proc.kill();proc.wait()
  server.shutdown();server.server_close();log.close()
 events=tracker.events_after()['events'];summary={'source':'two copies of recorded person, then blank, then return; not two live humans','frames':len(rows),'max_people':max((x['count'] for x in rows),default=0),'empty_detector_frames':sum(x['detections']==0 for x in rows),'body_fallback_frames':sum(x['source']=='body_fallback' for x in rows),'enter_events':sum(e['type']=='enter' for e in events),'leave_events':sum(e['type']=='leave' for e in events),'events':events}
 summary['pass']=summary['max_people']==2 and summary['empty_detector_frames']>=5 and summary['enter_events']>=4 and summary['leave_events']>=2
 (OUT/'results.json').write_text(json.dumps({'summary':summary,'frames':rows},indent=2));print(json.dumps(summary,indent=2))
 if not summary['pass']:raise SystemExit(1)
if __name__=='__main__':main()
