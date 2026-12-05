#!/usr/bin/env python3
"""Continuously relay the existing preview's real detector state; no firmware writes."""
from pathlib import Path
import os,sys,time,json,urllib.request,logging,logging.handlers,serial,signal,fcntl
from runtime import ROOT,RUN,LOGS,CFG,URL
import serial_protocol as bridge
base=RUN
PORT=CFG['esp32_port']
statefile=base/'live-bridge-state.json'
stop=False
def halt(*_):
 global stop;stop=True
def normalize(status,interaction=None):
 if status.get('error') or status.get('model_error'):raise ValueError('Detector reports an error')
 model=status.get('model','yolov5')
 if model=='tros-body':
  if not interaction or interaction.get('stale') or not interaction.get('active') or interaction.get('model')!=model:raise ValueError('TROS interaction state stale/inactive')
  n=interaction.get('count');people=interaction.get('people',[])
  if type(n) is not int or n<0 or n!=len(people):raise ValueError('Invalid TROS session count')
  stay=int(sum(float(p.get('dwell_seconds',0)) for p in people)/n) if n else 0
 else:
  ds=status.get('detections')
  if not isinstance(ds,list):raise ValueError('Missing detections')
  n=sum(d.get('name')=='person' for d in ds);stay=0
 return {'people':n,'avg_stay_s':min(max(stay,0),864000),'frames':status['frames'],'published_unix':status.get('published_unix'),'source':f'rdk:{CFG["host"]}:{CFG["remote_port"]}/{"interaction" if model=="tros-body" else "status"}','model':model}
def get(route):
 with urllib.request.urlopen(URL+route,timeout=2) as r:return json.load(r)
def save(state):
 p=statefile.with_suffix('.tmp');p.write_text(json.dumps(state,ensure_ascii=False,indent=2)+'\n');p.replace(statefile)
def main():
 global stop
 lock=(base/'live-bridge.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 signal.signal(signal.SIGTERM,halt);signal.signal(signal.SIGINT,halt)
 old=json.loads(statefile.read_text()) if statefile.exists() else {}
 seq=max(2026102200,int(old.get('last_seq',0))+1)
 state={'pid':os.getpid(),'port':PORT,'status':'STARTING','last_seq':seq-1,'acked':0,'errors':0,'started_unix':time.time()}
 save(state)
 logger=logging.getLogger('live');logger.setLevel(logging.INFO)
 h=logging.handlers.RotatingFileHandler(LOGS/'live-bridge-events.jsonl',maxBytes=2_000_000,backupCount=2);logger.addHandler(h)
 ser=None;last_frame=None;last_progress=time.monotonic()
 try:
  while not stop:
   start=time.monotonic()
   stage='source'
   try:
    s=get('/status')
    if s.get('frames')!=last_frame:last_progress=time.monotonic();last_frame=s.get('frames')
    if time.monotonic()-last_progress>3:raise ValueError('Preview frame counter stopped')
    interaction=get('/interaction') if s.get('model')=='tros-body' else None
    sample=normalize(s,interaction)
    if ser is None:
     stage='serial'
     ser=serial.Serial(port=None,baudrate=115200,timeout=.1);ser.dtr=False;ser.rts=False;ser.port=PORT;ser.open()
     # Driver open may restart this board; wait for its normal startup once.
     time.sleep(2.6)
     # Refetch after startup so the first displayed count is current.
     continue
    if seq>4294967295:raise RuntimeError('Sequence exhausted')
    event=bridge.convert(sample,seq,False);event['mac_received_unix']=time.time()
    sent_seq=seq;seq+=1;state['last_seq']=sent_seq;save(state)
    stage='serial'
    ack=bridge.send_fd(ser.fileno(),event,timeout=2)
    record={'time':time.time(),'seq':sent_seq,'model':sample['model'],'people':sample['people'],'frames':sample['frames'],'source':sample['source'],'frame':event['frame'],'ack':ack['ack'],'server_instance':interaction.get('server_instance') if interaction else None}
    logger.info(json.dumps(record,ensure_ascii=False))
    state.update(status='RUNNING',last_seq=sent_seq,people=sample['people'],model=sample['model'],rdk_frame=sample['frames'],last_ack=ack['ack'],last_ack_unix=record['time'],acked=state['acked']+1,error=None)
    if sample['people']==2:
     evidence=ROOT/'results/live-link/live-two-person-evidence.json'
     if not evidence.exists():evidence.write_text(json.dumps({'real_detector_state':sample,'serial_exchange':record,'screen_verified':False},ensure_ascii=False,indent=2)+'\n')
    save(state)
   except Exception as exc:
    state.update(status='RETRYING',error=str(exc),errors=state['errors']+1);save(state)
    logger.info(json.dumps({'time':time.time(),'error':str(exc)}))
    if stage=='serial' and ser is not None:
     ser.close();ser=None
    time.sleep(1)
   delay=float(CFG.get('bridge_interval_seconds',.5))-(time.monotonic()-start)
   if delay>0:time.sleep(delay)
 finally:
  if ser:ser.close()
  state['status']='STOPPED';save(state);h.close()
if __name__=='__main__':main()
