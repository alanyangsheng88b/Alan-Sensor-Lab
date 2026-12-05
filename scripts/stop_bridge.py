from pathlib import Path
import subprocess,os,signal,time,json
from runtime import ROOT,RUN
base=RUN;p=base/'live-bridge-state.json'
if not p.exists():raise SystemExit(0)
s=json.loads(p.read_text())
try:
 c=subprocess.check_output(['ps','-p',str(s['pid']),'-o','command='],text=True)
 if str(ROOT/'scripts/live_bridge.py') in c:
  os.kill(s['pid'],signal.SIGTERM)
  for _ in range(24):
   time.sleep(.25)
   if json.loads(p.read_text()).get('status')=='STOPPED':break
except (ProcessLookupError,subprocess.CalledProcessError):pass
print('持续串口联动已停止。')
