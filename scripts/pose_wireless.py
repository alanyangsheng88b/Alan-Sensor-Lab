"""Opt-in adapter on existing sender socket. Native models and metadata remain intact."""
import sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from pose.engine import Engine
from pose.adapter import transport_people
from pose.protocol import encode,CAPACITY
class PosePublisher:
    def __init__(self):
        self.engine=Engine();self.frame=None;self.seq=0;self.last=0.;self.credit=16464.;self.last_credit=None;self.selected=set()
        self.stats={'version':3,'budget_drops':0,'source_targets':0,'sent_targets':0,'truncated_targets':0,'bytes':0,'packets':0}
    def packets(self,pipeline,total,session,key,now,recipient_count=1):
        c=self.engine.c
        if self.last_credit is not None:self.credit=min(16464,self.credit+(now-self.last_credit)*c['wire_bytes_per_second'])
        self.last_credit=now
        with pipeline.cv:meta=dict(pipeline.interaction_meta)
        if pipeline.model_name!='tros-body' or time.time()-meta.get('updated_at',0)>c['source_timeout_s']:
            self.engine.reset();self.frame=None;return []
        fid=meta.get('source_frame')
        if fid is None or fid==self.frame or now-self.last<1/c['wire_max_fps']:return []
        self.frame=fid;self.last=now
        state=self.engine.update(meta.get('persons',[]),meta.get('hands',[]),640,480,total,now)
        all_people=transport_people(state)
        ranked=sorted(all_people,key=lambda p:p['quality']+.05*(p['track_id'] in self.selected),reverse=True)
        people=ranked[:min(CAPACITY,c['transport_capacity'])];self.selected={p['track_id'] for p in people}
        source=state['source_pose_count'];self.stats.update(source_targets=source,sent_targets=len(people),truncated_targets=max(0,source-len(people)))
        if self.seq==0xffffffff:raise ValueError('pose sequence exhausted; restart sender')
        packets=encode(people,total,state['main'],state['valid'],session,self.seq+1,int(time.time()*1000),key,source)
        size=sum(map(len,packets))*recipient_count
        if size>self.credit:self.stats['budget_drops']+=1;return []
        self.credit-=size;self.seq+=1;self.stats['bytes']+=size;self.stats['packets']+=len(packets)*recipient_count
        return packets
