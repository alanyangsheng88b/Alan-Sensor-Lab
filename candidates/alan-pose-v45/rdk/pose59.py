"""DGP4 body17 + associated hands42, independently paged and authenticated.

This module never opens the camera or mutates original DGP3 traffic. Default
PoseSender.update only plans packets. Real sending needs explicit emit=True.
"""
import hashlib
import hmac
import math
import struct
import time
import zlib
from collections import deque

HEADER=struct.Struct('<4sBBHIQHBB16sHHHH')
POINT=struct.Struct('<HHBB')
MAX_PACKET=1200
CAPACITY=64
SIZES={1:(17,106,10),2:(42,256,4)}
ACTIONS=['unknown','raise','both_raised','wave','stand','squat','walk','still','jump','dance_candidate','group_still']


def _point(q):
    if q is None:return POINT.pack(0,0,0,0)
    if not isinstance(q,(list,tuple)) or len(q) not in (3,4):raise ValueError('point must have 3 or 4 values')
    x,y,c=q[:3]
    if c is not None and (not isinstance(c,(int,float)) or not math.isfinite(c) or not 0<=c<=1):
        raise ValueError('invalid confidence')
    valid=bool(q[3]) if len(q)==4 else c is None or c>0
    if not valid:return POINT.pack(0,0,0,0)
    if x is None or y is None:return POINT.pack(0,0,0,0)
    if not all(isinstance(v,(int,float)) and math.isfinite(v) and 0<=v<=1 for v in (x,y)):
        raise ValueError('coordinate outside normalized range')
    return POINT.pack(round(x*65535),round(y*65535),round(c*255) if c is not None else 0,1|(2 if c is not None else 0))


def _records(frame):
    people=frame.get('people',[])
    if not isinstance(people,list) or len(people)>65535:raise ValueError('invalid people list')
    bodies=[];hands=[];seen=set();hand_source=0
    for i,p in enumerate(people):
        tid=p['track_id']
        if isinstance(tid,str) and tid.isascii() and tid.isdecimal():tid=int(tid)
        if type(tid) is not int or not 0<=tid<=0xffffffff or tid in seen:raise ValueError('invalid or duplicate track ID')
        seen.add(tid)
        body=p.get('body',[])
        if not isinstance(body,(list,tuple)) or len(body)!=17:raise ValueError('body must have 17 points')
        body_bytes=struct.pack('<I',tid)+b''.join(_point(q) for q in body)
        hs=[]
        for side in ('left_hand','right_hand'):
            points=p.get(side)
            if points is None or points==[]:points=[None]*21
            if not isinstance(points,(list,tuple)) or len(points)!=21:raise ValueError('associated hand must have 21 points')
            hs.extend(points)
        packed=b''.join(_point(q) for q in hs)
        present=any(packed[j+5]&1 for j in range(0,len(packed),6))
        if present:hand_source+=1
        if i<CAPACITY:
            bodies.append(body_bytes)
            if present:hands.append(struct.pack('<I',tid)+packed)
    return bodies,hands,len(people),hand_source


def _encode(records,kind,source,frame,session,seq,key):
    points,size,per_page=SIZES[kind]
    if len(key)!=32:raise ValueError('key must have 32 bytes')
    try:sid=bytes.fromhex(session)
    except (TypeError,ValueError):raise ValueError('session must be 32 hex characters') from None
    if len(sid)!=16 or type(seq) is not int or not 0<=seq<=0xffffffff:raise ValueError('session/sequence')
    stamp=frame.get('timestamp')
    if not isinstance(stamp,(int,float)) or not math.isfinite(stamp) or not 0<=stamp<2**64/1000:raise ValueError('invalid timestamp')
    total=frame.get('total',source)
    if type(total) is not int or not 0<=total<=9999:total=min(9999,source)
    action=frame.get('action','unknown')
    action=ACTIONS.index(action) if action in ACTIONS else 0
    pages=max(1,(len(records)+per_page-1)//per_page);out=[]
    for page in range(pages):
        chunk=records[page*per_page:(page+1)*per_page]
        payload=bytes([len(chunk)])+b''.join(chunk)
        packet=HEADER.pack(b'DGP4',4,kind,len(payload),seq,round(stamp*1000),total,action,bool(frame.get('baseline_valid',False)),sid,page,pages,len(records),source)+payload
        packet+=struct.pack('<I',zlib.crc32(packet));packet+=hmac.new(key,packet,hashlib.sha256).digest()
        if len(packet)>MAX_PACKET:raise ValueError('packet size limit')
        out.append(packet)
    return {'parts':out,'count':len(records),'source':source,'bytes':sum(map(len,out)),'packets':len(out)}


def build(frame,session,seq,key,hand_limit=None,hand_offset=0):
    """Return body/hands plans; caller must not log authenticated packet contents.

    Source counts include overflow beyond 64. Hands include only explicit per-body
    associations from Source.sample, never raw unassociated detections.
    """
    bodies,hands,body_source,hand_source=_records(frame)
    if hand_limit is not None and (type(hand_limit) is not int or hand_limit<0):raise ValueError('invalid hand limit')
    if hands:
        offset=int(hand_offset)%len(hands);hands=hands[offset:]+hands[:offset]
    if hand_limit is not None:hands=hands[:hand_limit]
    body=_encode(bodies,1,body_source,frame,session,seq,key)
    hand=_encode(hands,2,hand_source,frame,session,seq,key)
    return {'body':body,'hands':hand,'seq':seq,'source_frame':frame.get('source_frame'),
            'bytes':body['bytes']+hand['bytes'],'packets':body['packets']+hand['packets'],
            'truncated_targets':max(0,body_source-CAPACITY),'hand_truncated_targets':max(0,hand_source-hand['count'])}


def decode(packet,session,key):
    if len(key)!=32 or not 85<=len(packet)<=MAX_PACKET:raise ValueError('length/key')
    if not hmac.compare_digest(hmac.new(key,packet[:-32],hashlib.sha256).digest(),packet[-32:]):raise ValueError('HMAC')
    if zlib.crc32(packet[:-36])!=struct.unpack('<I',packet[-36:-32])[0]:raise ValueError('CRC')
    magic,version,kind,size,seq,stamp,total,action,valid,sid,page,pages,n,source=HEADER.unpack_from(packet)
    if magic!=b'DGP4' or version!=4 or kind not in SIZES or sid!=bytes.fromhex(session):raise ValueError('header/session')
    points,record_size,per_page=SIZES[kind]
    if size!=len(packet)-84 or n>CAPACITY or source<n or pages!=max(1,(n+per_page-1)//per_page) or page>=pages or action>=len(ACTIONS) or valid>1 or total>9999:raise ValueError('header')
    count=packet[48];expected=min(per_page,max(0,n-page*per_page))
    if count!=expected or len(packet)!=85+count*record_size:raise ValueError('records')
    records=[];seen=set()
    for i in range(count):
        off=49+i*record_size;tid=struct.unpack_from('<I',packet,off)[0]
        if tid in seen:raise ValueError('duplicate track ID')
        seen.add(tid);pts=[POINT.unpack_from(packet,off+4+j*6) for j in range(points)]
        if any(q[3]>3 or q[3]==2 or not q[3]&2 and q[2]!=0 or q[3]==0 and (q[0]!=0 or q[1]!=0) for q in pts):raise ValueError('point flags')
        records.append({'track_id':tid,'points':pts})
    return {'kind':kind,'seq':seq,'timestamp_ms':stamp,'total':total,'action':ACTIONS[action],
            'valid':bool(valid),'page':page,'pages':pages,'count':n,'source':source,'records':records}


def assemble(parts,session,key,now_ms=None):
    """Independent body OR hand stream. Reject incomplete, mixed or stale pages."""
    if not parts:raise ValueError('incomplete stream')
    pages=[decode(part,session,key) for part in parts]
    first=pages[0];signature=tuple(first[k] for k in ('kind','seq','timestamp_ms','pages','count','source'))
    if any(tuple(p[k] for k in ('kind','seq','timestamp_ms','pages','count','source'))!=signature for p in pages):
        raise ValueError('mixed stream')
    if now_ms is not None and not 0<=now_ms-first['timestamp_ms']<=600:raise ValueError('stale stream')
    if len(pages)!=first['pages'] or {p['page'] for p in pages}!=set(range(first['pages'])):raise ValueError('incomplete stream')
    records=[r for page in sorted(pages,key=lambda p:p['page']) for r in page['records']]
    if len({r['track_id'] for r in records})!=len(records):raise ValueError('duplicate track ID')
    return dict(first,records=records)


class PoseSender:
    """Observed combined 1-second byte budget; body wins over hand detail.

    DGP3 runs independently. Its observed counter deltas are charged before new
    traffic; a future DGP3 burst cannot be predicted or throttled here. Such external
    overruns are reported and stop new plans until the accounting window clears.
    """
    def __init__(self,key,sock=None,target=None,budget=64000):
        if len(key)!=32:raise ValueError('key must have 32 bytes')
        if type(budget) is not int or budget<0:raise ValueError('invalid budget')
        self.key=key;self.sock=sock;self.target=target;self.budget=budget
        self.seq=0;self.last_frame=None;self.rotation=0;self.history=deque();self.previous_v3=None;self.last_now=None;self.accounting_start=None
        self.stats={'body_count':0,'body_source':0,'hand_count':0,'hand_source':0,'bytes':0,'packets':0,
                    'budgetdrops':0,'external_overruns':0,'source_drops':0,'planned_bytes':0,'planned_packets':0}

    def update(self,status,frame,now=None,emit=False):
        if emit and (self.sock is None or self.target is None):raise ValueError('explicit socket and target required to emit')
        now=time.monotonic() if now is None else float(now)
        if not math.isfinite(now) or self.last_now is not None and now<self.last_now:raise ValueError('monotonic time required')
        self.last_now=now
        while self.history and now-self.history[0][0]>=1:self.history.popleft()
        wireless=status.get('wireless',{})
        v3=wireless.get('pose',{}).get('bytes')
        if type(v3) is not int or v3<0:
            self.stats['source_drops']+=1
            return {'body':{'parts':[]},'hands':{'parts':[]},'stats':dict(self.stats),'status':'v3_accounting_required'}
        if self.accounting_start is None:self.accounting_start=now
        delta=max(0,v3-self.previous_v3) if self.previous_v3 is not None else 0
        self.previous_v3=v3
        if delta:self.history.append((now,delta))
        used=sum(n for _,n in self.history)
        if used>self.budget:self.stats['external_overruns']+=1
        empty={'body':{'parts':[]},'hands':{'parts':[]},'stats':dict(self.stats)}
        if now-self.accounting_start<1:return dict(empty,status='accounting_warmup')
        if frame is None or not wireless.get('esp_online') or not 0<=wireless.get('ack_age_s',999)<=2:
            return dict(empty,status='offline_or_no_frame')
        wall_stamp=frame.get('timestamp')
        if not isinstance(wall_stamp,(int,float)) or not math.isfinite(wall_stamp) or not 0<=time.time()-wall_stamp<=.6:
            self.stats['source_drops']+=1;return dict(empty,stats=dict(self.stats),status='stale_source')
        fid=frame.get('source_frame')
        if fid is None or fid==self.last_frame:return dict(empty,status='duplicate_source')
        if self.seq==0xffffffff:raise ValueError('sequence exhausted; restart sidecar')
        plan=build(frame,wireless.get('session'),self.seq+1,self.key,hand_limit=0)
        available=max(0,self.budget-used)
        if plan['body']['bytes']>available:
            self.stats['budgetdrops']+=1;return dict(empty,stats=dict(self.stats),status='body_budget_drop')
        full=build(frame,wireless.get('session'),self.seq+1,self.key,hand_offset=self.rotation)
        hand_n=full['hands']['count']
        # Costs are monotone and each target is fixed-size; at most 64 iterations.
        while hand_n and plan['body']['bytes']+85*max(1,(hand_n+3)//4)+hand_n*256>available:hand_n-=1
        plan=build(frame,wireless.get('session'),self.seq+1,self.key,hand_limit=hand_n,hand_offset=self.rotation)
        if plan['bytes']>available:
            plan['hands']['parts']=[];plan['hands']['bytes']=0;plan['hands']['packets']=0
            plan['bytes']=plan['body']['bytes'];plan['packets']=plan['body']['packets']
        if hand_n<full['hands']['count']:self.stats['budgetdrops']+=1
        self.seq+=1;self.last_frame=fid;self.rotation+=max(1,hand_n)
        self.history.append((now,plan['bytes']))
        self.stats.update(body_count=plan['body']['count'],body_source=plan['body']['source'],
                          hand_count=plan['hands']['count'],hand_source=plan['hands']['source'],
                          combined_observed_bytes=used+plan['bytes'])
        self.stats['planned_bytes']+=plan['bytes'];self.stats['planned_packets']+=plan['packets']
        if emit:
            for part in plan['body']['parts']+plan['hands']['parts']:
                self.sock.sendto(part,self.target);self.stats['bytes']+=len(part);self.stats['packets']+=1
        return dict(plan,stats=dict(self.stats),status='sent' if emit else 'shadow_plan')
