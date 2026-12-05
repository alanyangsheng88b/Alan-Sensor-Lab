#!/usr/bin/env python3
"""Standalone, read-only ten-second observation. No provider or cloud transport."""
import argparse,json,time,uuid,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'voice')) if '__file__' in globals() else None
from collections import deque
from mcp_server import PeopleReader,SourceError
from vision import SceneReader,VisionError
try:
 from scene_memory_core import SceneMemory
except ImportError:
 from memory import SceneMemory

try:
 from scene_memory_analysis import analyze
except ImportError:
 from analysis import analyze

class FrameRing:
 def __init__(self,window=10,max_frames=12,max_bytes=12*1024*1024):
  self.window=window;self.max_frames=max_frames;self.max_bytes=max_bytes;self.frames=deque();self.size=0
 def trim(self,now):
  while self.frames and (now-self.frames[0][0]>=self.window or len(self.frames)>self.max_frames or self.size>self.max_bytes):
   _,jpeg,_=self.frames.popleft();self.size-=len(jpeg)
 def add(self,now,jpeg,metadata):
  self.frames.append((now,jpeg,metadata));self.size+=len(jpeg);self.trim(now)
 def summary(self,now):
  self.trim(now)
  return {'frame_count':len(self.frames),'bytes_in_ram':self.size,'window_seconds':self.window,
   'oldest_age_seconds':round(now-self.frames[0][0],3) if self.frames else None,
   'newest':self.frames[-1][2] if self.frames else None,
   'image_exported':False,'image_saved_to_disk':False,'purpose':'仅有界RAM帧记忆；当前事件分析只使用检测元数据，不理解图像内容'}

def run(seconds=15,interval=1,base_url='http://127.0.0.1:8080'):
 if not 1<=seconds<=60 or not .5<=interval<=5:raise ValueError('测试时长1..60秒，间隔0.5..5秒')
 people=PeopleReader(base_url);images=SceneReader(base_url);memory=SceneMemory();ring=FrameRing()
 start=time.monotonic();observations=[];errors=[];session='probe-'+uuid.uuid4().hex
 while time.monotonic()-start<seconds:
  tick=time.monotonic()
  try:
   p=people.read()
   memory.add(count=p['count'],frame_id=p['source_frame'],model=p['model'],session=session)
   observations.append({'elapsed_s':round(time.monotonic()-start,3),'count':p['count'],'model':p['model'],'source_frame':p['source_frame']})
   f=images.capture()
   ring.add(f['received_monotonic']-f['capture_age_at_receive_s'],f['jpeg'],{k:v for k,v in f.items() if k not in ('jpeg','_status','received_monotonic')})
  except (SourceError,VisionError,ValueError) as e:
   errors.append({'elapsed_s':round(time.monotonic()-start,3),'code':getattr(e,'code','INVALID_SAMPLE')})
   memory.mark_fault(reason=getattr(e,'code','INVALID_SAMPLE'))
  time.sleep(max(0,interval-(time.monotonic()-tick)))
 now=time.monotonic()
 return {'mode':'standalone read-only; no daemon or MCP edits','observations':observations,'errors':errors,
  'memory':memory.snapshot(),'analysis':analyze(memory.snapshot()),'frames':ring.summary(now),'elapsed_s':round(now-start,3),
  'limitations':['人数增减不是人员身份级进出证明','没有动作/物品/意图推断','无云API，无外部图像请求','本测试结束后RAM帧自动释放']}

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--seconds',type=float,default=15);p.add_argument('--interval',type=float,default=1);a=p.parse_args()
 print(json.dumps(run(a.seconds,a.interval),ensure_ascii=False,indent=2))
if __name__=='__main__':main()
