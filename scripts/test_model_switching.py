#!/usr/bin/env python3
"""Exercise live model switching and receive real MJPEG frames for each mode."""
import argparse,json,subprocess,sys,time,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent
parser=argparse.ArgumentParser();parser.add_argument('--seconds',type=int,default=20);parser.add_argument('--output',default='results/ai-audit/live');parser.add_argument('--restore',default='yolov5');args=parser.parse_args()
OUT=Path(args.output);OUT=OUT if OUT.is_absolute() else ROOT/OUT;OUT.mkdir(parents=True,exist_ok=True)
URL='http://127.0.0.1:8765'
def status():
 with urllib.request.urlopen(URL+'/status',timeout=5) as r:return json.load(r)
def switch(name):
 started=time.monotonic()
 with urllib.request.urlopen(urllib.request.Request(URL+'/model?name='+name,method='POST'),timeout=5) as r:r.read()
 while time.monotonic()-started<35:
  s=status()
  if s.get('model_error'):raise RuntimeError(s['model_error'])
  if s['model']==name:return time.monotonic()-started
  time.sleep(.2)
 raise RuntimeError('switch timeout '+name)
rows=[]
try:
 for name in ['yolov5','yolov8','yolov10','yolov8-seg','tros-body']:
  row={'model':name}
  try:
   row['switch_seconds']=switch(name);time.sleep(2)
   proc=subprocess.run([sys.executable,str(ROOT/'scripts/measure_stream.py'),'--seconds',str(args.seconds),'--output',str(OUT/name)],capture_output=True,text=True)
   (OUT/name/'client.log').write_text(proc.stdout+proc.stderr)
   if proc.returncode:raise RuntimeError(proc.stderr or proc.stdout)
   row.update(status='PASS',**json.loads((OUT/name/'measurement.json').read_text())['summary'])
   with urllib.request.urlopen(URL+'/snapshot.jpg',timeout=5) as r:(OUT/name/'final.jpg').write_bytes(r.read())
   (OUT/name/'status.json').write_text(json.dumps(status(),indent=2))
  except Exception as e:row.update(status='FAIL',error=repr(e))
  rows.append(row);(OUT/'summary.json').write_text(json.dumps(rows,indent=2));print(json.dumps(row),flush=True)
finally:
 try:switch(args.restore);print('RESTORED_'+args.restore,flush=True)
 except Exception as e:print('RESTORE_FAILED',repr(e),flush=True)
