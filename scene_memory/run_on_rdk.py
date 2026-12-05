#!/usr/bin/env python3
"""Run a frozen probe inside one RDK process. Never installs or changes services."""
import argparse,base64,hashlib,json,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from runtime import ensure_ssh,ssh_options,target

def payload(seconds):
 modules={'mcp_server':ROOT/'voice/mcp_server.py','vision':ROOT/'voice/vision.py','scene_memory_core':ROOT/'scene_memory/memory.py','scene_memory_analysis':ROOT/'scene_memory/analysis.py'}
 code='import sys,types,base64,json\n'
 for name,path in modules.items():
  data=base64.b64encode(path.read_bytes()).decode()
  code+=f'm=types.ModuleType({name!r});sys.modules[{name!r}]=m;exec(base64.b64decode({data!r}),m.__dict__)\n'
 data=base64.b64encode((ROOT/'scene_memory/probe.py').read_bytes()).decode()
 code+=f'm=types.ModuleType("standalone_probe");exec(base64.b64decode({data!r}),m.__dict__)\n'
 code+=f'print(json.dumps(m.run(seconds={seconds!r}),ensure_ascii=False,indent=2))\n'
 return code

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--seconds',type=float,default=15);p.add_argument('--output',type=Path);a=p.parse_args()
 if not 1<=a.seconds<=60:p.error('时长须为1..60秒')
 ensure_ssh()
 # Source travels over stdin, no persistent remote source/config/model/image files.
 r=subprocess.run(['ssh',*ssh_options(),'-o','BatchMode=yes',target(),'python3 -B -'],input=payload(a.seconds),capture_output=True,text=True,timeout=a.seconds+35)
 if r.returncode:
  print('独立测试未完成：'+r.stderr[-1500:],file=sys.stderr);raise SystemExit(r.returncode)
 data=json.loads(r.stdout)
 data['test_passed']=data['memory']['status']=='live' and data['frames']['frame_count']>0
 if a.output:a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
 print(json.dumps(data,ensure_ascii=False,indent=2))
 if not data['test_passed']:raise SystemExit(2)
if __name__=='__main__':main()
