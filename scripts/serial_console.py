#!/usr/bin/env python3
"""115200 8N1 serial console; JSON lines {send, wait, log}. No credential logging."""
import os,sys,termios,select,time,json,pathlib,re
from runtime import CFG
fd=os.open(CFG['rdk_debug_port'],os.O_RDWR|os.O_NOCTTY|os.O_NONBLOCK)
a=termios.tcgetattr(fd); a[0]=0;a[1]=0;a[2]=termios.CS8|termios.CREAD|termios.CLOCAL;a[3]=0;a[4]=a[5]=termios.B115200;a[6][termios.VMIN]=0;a[6][termios.VTIME]=0
termios.tcsetattr(fd,termios.TCSANOW,a)
local_attrs=termios.tcgetattr(sys.stdin) if sys.stdin.isatty() else None
if local_attrs:
 local_raw=termios.tcgetattr(sys.stdin); local_raw[3] &= ~(termios.ICANON|termios.ECHO); termios.tcsetattr(sys.stdin,termios.TCSANOW,local_raw)
print('SERIAL_READY',flush=True)
try:
 for line in sys.stdin:
  try: r=json.loads(line)
  except json.JSONDecodeError: continue
  if 'send' in r: os.write(fd,r['send'].encode())
  end=time.monotonic()+r.get('wait',2); data=b''
  while time.monotonic()<end:
   if select.select([fd],[],[],min(.2,max(0,end-time.monotonic())))[0]:
    try: data+=os.read(fd,65536)
    except BlockingIOError: pass
  s=data.decode(errors='replace')
  if r.get('log'): pathlib.Path(r['log']).open('a').write(s)
  print(re.sub(r'\x1b(?:\[[0-?]*[ -/]*[@-~]|.)', '', s),flush=True)
except KeyboardInterrupt:
 pass
finally:
 os.close(fd)
 if local_attrs: termios.tcsetattr(sys.stdin,termios.TCSANOW,local_attrs)
