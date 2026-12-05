from pathlib import Path
import subprocess,json,os,time
from runtime import ROOT,RUN,LOGS,PYTHON
base=RUN;state=base/'live-bridge-state.json';script=ROOT/'scripts/live_bridge.py'
if state.exists():
 s=json.loads(state.read_text())
 try:
  cmd=subprocess.check_output(['ps','-p',str(s['pid']),'-o','command='],text=True)
  if str(script) in cmd:print('持续联动已在运行。');raise SystemExit(0)
 except subprocess.CalledProcessError:pass
python=str(PYTHON)
with (LOGS/'live-bridge-process.log').open('ab') as log:p=subprocess.Popen([python,'-u',str(script)],stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
for _ in range(35):
 if p.poll() is not None:raise SystemExit('持续桥接未启动，请查看live-bridge-process.log')
 if state.exists():
  s=json.loads(state.read_text())
  if s.get('pid')==p.pid and s.get('status')=='RUNNING':print(json.dumps(s,ensure_ascii=False));break
 time.sleep(.3)
else:print('持续桥接已启动，正在等待有效检测数据与串口ACK。')
