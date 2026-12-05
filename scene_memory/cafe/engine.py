"""Bounded temporal geometry rules. No identities, images or trained action claims."""
from collections import deque,Counter
import hashlib
import json
import math

RULE_VERSION='cafe-v2.4'
VEHICLES={'car','motorbike','motorcycle','bus','truck'}


def finite(x):
    return type(x) in (int,float) and math.isfinite(x)


def box(b):
    return isinstance(b,(list,tuple)) and len(b)==4 and all(finite(x) for x in b) and b[2]>b[0] and b[3]>b[1]


def center(b):return [(b[0]+b[2])/2,(b[1]+b[3])/2]


def iou(a,b):
    inter=max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))
    return inter/max(1,(a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-inter)


DEFAULT=dict(roi=[0,0,640,480],axis=0,track_ttl_s=1.,max_tracks=64,max_points=120,
    min_track_s=1.,stay_s=8.,vehicle_stop_s=4.,stay_radius_px=16.,
    pass_gates=[.25,.75],return_travel=.18,return_radius=.08,joint_min=.5,
    object_age_s=.65,alignment_s=.4,action_near=.22,action_far=.34,action_hold_s=.5,
    action_min_samples=3,action_max_s=8.,action_cycles_s=30.,trajectory_s=30.,vehicle_motion_px=30.,vehicle_max_stop_s=30.,vehicle_events_enabled=True)


class Engine:
    def __init__(self,config=None):
        self.cfg=dict(DEFAULT,**(config or {}));c=self.cfg
        if not box(c['roi']) or c['axis'] not in (0,1) or not 2<=c['max_points']<=1000 or not 1<=c['max_tracks']<=128:
            raise ValueError('invalid geometry/buffer bounds')
        if not all(finite(c[k]) and c[k]>0 for k in ('track_ttl_s','min_track_s','stay_s','vehicle_stop_s','stay_radius_px','object_age_s','alignment_s','action_hold_s','action_max_s','action_cycles_s')):
            raise ValueError('invalid timing/distance bounds')
        if not 0<c['pass_gates'][0]<c['pass_gates'][1]<1:raise ValueError('invalid gates')
        self.version=hashlib.sha256(json.dumps([RULE_VERSION,c],sort_keys=True).encode()).hexdigest()
        self.tracks={};self.last=None;self.rejections=Counter()

    def reset(self):self.tracks.clear();self.last=None

    def _new(self,key,s,p):
        return dict(points=deque(maxlen=self.cfg['max_points']),first=s['ts'],last=s['ts'],
            origin=None,extreme=None,direction=None,gate=None,gate_sample=None,stationary_origin=None,stay=deque(maxlen=self.cfg['max_points']),
            emitted=set(),moved=False,action={},cycles=deque(maxlen=6),kind=p['kind'],ref=key)

    def _emit(self,kind,t,points,certainty='rule_confirmed',**meta):
        points=list({p['frame_ref']:p for p in points}.values())[-4:]
        return dict(type=kind,start=points[0]['ts'],end=points[-1]['ts'],confirmed=points[-1]['ts'],
            track_ref=t['ref'],certainty=certainty,confidence=None,rule_version=RULE_VERSION,
            rule_sha256=self.version,physical_action_confirmed=False,evidence=points,metadata=meta)

    def update(self,s):
        c=self.cfg
        if (not s.get('valid',True) or not finite(s.get('ts')) or not finite(s.get('mono')) or
                not s.get('session') or not isinstance(s.get('frame_ref'),str)):
            self.reset();return []
        if self.last:
            last=self.last
            if s['session']!=last['session'] or s.get('model_version')!=last.get('model_version'):
                self.reset()
            elif (s['mono']<=last['mono'] or s['ts']<=last['ts'] or
                    abs((s['ts']-last['ts'])-(s['mono']-last['mono']))>1 or
                    s['mono']-last['mono']>c['track_ttl_s']):
                self.reset()
            elif s['frame_ref']==last['frame_ref']:
                return []
            elif s['frame_ref'].isdigit() and last['frame_ref'].isdigit() and int(s['frame_ref'])<int(last['frame_ref']):
                self.reset()
        self.last={k:s.get(k) for k in ('mono','ts','session','frame_ref','model_version')}
        for key,t in list(self.tracks.items()):
            if s['ts']-t['last']>c['track_ttl_s']:del self.tracks[key]
        persons=s.get('targets',[])
        events=[]
        for p in persons[:128]:
            if not box(p.get('bbox')) or p.get('ambiguous') or p.get('kind') not in ('person',*VEHICLES):
                # Ambiguity must interrupt prior state, not merely hide one point.
                if p.get('id') is not None:
                    self.tracks.pop(self._key(s,p),None)
                continue
            b=p['bbox'];x,y=(b[0]+b[2])/2,b[3]
            if not c['roi'][0]<=x<=c['roi'][2] or not c['roi'][1]<=y<=c['roi'][3]:
                self.tracks.pop(self._key(s,p),None);continue
            if p.get('id') is None:continue
            key=self._key(s,p)
            if key not in self.tracks:
                if len(self.tracks)>=c['max_tracks']:continue
                self.tracks[key]=self._new(key,s,p)
            t=self.tracks[key]
            xy=[x,y]
            if t['points'] and math.dist(xy,t['points'][-1]['xy'])>.3*math.hypot(c['roi'][2]-c['roi'][0],c['roi'][3]-c['roi'][1]):
                t=self._new(key,s,p);self.tracks[key]=t
            q=dict(ts=s['ts'],mono=s['mono'],frame_ref=s['frame_ref'],session=s['session'],
                model_version=s['model_version'],xy=xy,bbox=list(b),kind=p['kind'],source='tros_native' if p['kind']=='person' else 'yolov5_iou',
                detector_score=p.get('score'),detector_confidence_available=p.get('score') is not None)
            t['last']=s['ts'];t['points'].append(q)
            axis=c['axis'];pos=xy[axis];length=c['roi'][axis+2]-c['roi'][axis];low=c['roi'][axis]+c['pass_gates'][0]*length;high=c['roi'][axis]+c['pass_gates'][1]*length
            gate='low' if pos<=low else 'high' if pos>=high else None
            if t['gate'] is not None and t['gate_sample'] and q['ts']-t['gate_sample']['ts']>c['trajectory_s']:
                t['gate']=None;t['gate_sample']=None
            if t['gate'] is None and gate:
                t['gate']=gate;t['gate_sample']=q
            elif gate and gate!=t['gate'] and 'pass' not in t['emitted'] and q['ts']-t['gate_sample']['ts']>=c['min_track_s']:
                event='pedestrian_pass' if p['kind']=='person' else 'vehicle_pass'
                events.append(self._emit(event,t,[t['gate_sample'],q],direction='positive' if gate=='high' else 'negative',axis=axis))
                t['emitted'].add('pass')
            elif gate and gate==t['gate']:
                t['gate_sample']=q
            if t['origin'] is None:t['origin']=q;t['extreme']=q
            origin=t['origin']['xy'][axis];extreme=t['extreme']['xy'][axis]
            if t['direction'] is None and abs(pos-origin)>=c['return_travel']*length:
                # Use the last point near the origin, not initial camera visibility.
                near_origin=[v for v in t['points'] if abs(v['xy'][axis]-origin)<=c['stay_radius_px']]
                if near_origin:t['origin']=near_origin[-1]
                t['direction']=1 if pos>origin else -1;t['extreme']=q
            elif t['direction']:
                if q['ts']-t['origin']['ts']>c['trajectory_s']:
                    t['origin']=q;t['extreme']=q;t['direction']=None;continue
                if (pos-extreme)*t['direction']>0:t['extreme']=q
                elif p['kind']=='person' and 'return' not in t['emitted'] and (extreme-pos)*t['direction']>=c['return_travel']*length and abs(pos-origin)<=c['return_radius']*length and q['ts']-t['origin']['ts']>=c['min_track_s']:
                    events.append(self._emit('pedestrian_return',t,[t['origin'],t['extreme'],q],axis=axis));t['emitted'].add('return')
            # Stationary window restarts on displacement, not total visible duration.
            if t['stay'] and math.dist(xy,t['stationary_origin']['xy'])>c['stay_radius_px']:
                duration=t['stay'][-1]['ts']-t['stationary_origin']['ts']
                if p['kind'] in VEHICLES and t['moved'] and 'stay' not in t['emitted'] and c['vehicle_stop_s']<=duration<=c['vehicle_max_stop_s']:
                    events.append(self._emit('vehicle_stop',t,[t['stationary_origin'],t['stay'][-1],q],stationary_s=duration,meaning='motion observed before stationary interval, then movement resumed'));t['emitted'].add('stay')
                t['stay'].clear();t['stationary_origin']=None
            if math.dist(xy,t['points'][0]['xy'])>=c['vehicle_motion_px']:t['moved']=True
            if t['stationary_origin'] is None:t['stationary_origin']=q
            t['stay'].append(q)
            threshold=c['stay_s'] if p['kind']=='person' else c['vehicle_stop_s']
            if p['kind']=='person' and 'stay' not in t['emitted'] and q['ts']-t['stationary_origin']['ts']>=threshold and len(t['stay'])>=4:
                events.append(self._emit('pedestrian_stay' if p['kind']=='person' else 'vehicle_stop',t,[t['stationary_origin'],q],duration_s=q['ts']-t['stationary_origin']['ts']))
                t['emitted'].add('stay')
            if p['kind']=='person':events.extend(self._actions(t,p,q,s))
        return events

    def _key(self,s,p):
        return hashlib.sha256(json.dumps([s['session'],p.get('kind'),p.get('id')]).encode()).hexdigest()[:24]

    def _actions(self,t,p,q,s):
        c=self.cfg;events=[];kp=p.get('keypoints',[]);cf=p.get('keypoint_confidence',[])
        def joint(i):
            return kp[i][:2] if len(kp)>i and len(cf)>i and finite(cf[i]) and cf[i]>=c['joint_min'] and len(kp[i])>=2 and all(finite(v) for v in kp[i][:2]) else None
        nose=joint(0);wrists=[j for j in (joint(9),joint(10)) if j]
        if not nose or not wrists:
            self.rejections['insufficient_head_or_wrist_confidence']+=1;t['action'].clear();return []
        height=max(1,p['bbox'][3]-p['bbox'][1])
        # Nose is only a head proxy, never an asserted mouth coordinate.
        for label,event_kind in [('cup','drink_candidate'),('sandwich','eat_candidate')]:
            state=t['action'].setdefault(label,dict(phase='unknown',last_valid=q['ts']))
            matches=[]
            for obj in s.get('objects',[])[:64]:
                if (obj.get('name')!=label or not box(obj.get('bbox')) or not finite(obj.get('ts')) or
                    not finite(obj.get('score')) or obj['score']<.5 or not 0<=q['ts']-obj['ts']<=c['object_age_s'] or abs(q['ts']-obj['ts'])>c['alignment_s']):continue
                # Only uniquely associated objects are eligible; another nearby person => unknown.
                ob=center(obj['bbox']);dist=min(math.dist(ob,w) for w in wrists)/height
                if dist<.22 and obj.get('person_id')==p['id']:matches.append((math.dist(ob,nose)/height,obj))
            if not matches:
                self.rejections[label+'_no_fresh_unique_hand_object_evidence']+=1
                if q['ts']-state['last_valid']>c['object_age_s']:t['action'][label]=dict(phase='unknown',last_valid=q['ts'])
                continue
            if len(matches)!=1:
                self.rejections[label+'_multiple_objects_ambiguous']+=1;t['action'][label]=dict(phase='unknown',last_valid=q['ts']);continue
            distance,obj=matches[0];state['last_valid']=q['ts']
            self.rejections[label+('_near_evidence' if distance<=c['action_near'] else '_far_evidence' if distance>=c['action_far'] else '_transition_evidence')]+=1
            evidence=dict(q,head_proxy=nose,wrists=wrists,object=dict(name=label,bbox=obj['bbox'],score=obj['score'],ts=obj['ts'],frame_ref=obj['frame_ref']),strict_same_frame=False)
            if state['phase']=='unknown':
                if distance>=c['action_far']:state.update(phase='far',anchor=evidence)
            elif state['phase']=='far':
                if distance<=c['action_near']:state.update(phase='near_pending',near=evidence,samples=1,object_frames={obj['frame_ref']})
                elif distance>=c['action_far']:state['anchor']=evidence
            elif state['phase']=='near_pending':
                if distance>c['action_near']:state.update(phase='far' if distance>=c['action_far'] else 'unknown');continue
                state['samples']+=1;state['object_frames'].add(obj['frame_ref'])
                if q['ts']-state['near']['ts']>=c['action_hold_s'] and state['samples']>=c['action_min_samples'] and len(state['object_frames'])>=2:state.update(phase='near_confirmed')
            elif state['phase']=='near_confirmed' and distance>=c['action_far']:
                points=[state['anchor'],state['near'],evidence]
                if q['ts']-state['near']['ts']<=c['action_max_s']:
                    if label=='cup':
                        events.append(self._emit(event_kind,t,points,'action_candidate',meaning='container-hand-head cycle; beverage and consumption unobservable'))
                    else:
                        t['cycles'].append(points)
                        while t['cycles'] and q['ts']-t['cycles'][0][-1]['ts']>c['action_cycles_s']:t['cycles'].popleft()
                        if len(t['cycles'])>=2:
                            events.append(self._emit(event_kind,t,[t['cycles'][-2][0],*points],'action_candidate',cycles=2,meaning='repeated food-hand-head cycles; ingestion unobservable'));t['cycles'].clear()
                state.update(phase='far',anchor=evidence)
            if state.get('near') and q['ts']-state['near']['ts']>c['action_max_s']:
                t['action'][label]=dict(phase='unknown',last_valid=q['ts'])
        return events


class VehicleTracker:
    """Small greedy IoU association. Ambiguous overlaps break tracks conservatively."""
    def __init__(self,max_tracks=32,ttl=1.):self.tracks={};self.next=1;self.max=max_tracks;self.ttl=ttl
    def update(self,ds,ts):
        self.tracks={k:v for k,v in self.tracks.items() if ts-v['ts']<=self.ttl}
        ds=[d for d in ds if d.get('name') in VEHICLES and box(d.get('bbox')) and finite(d.get('score')) and d['score']>=.5][:32]
        result=[];used=set()
        for d in ds:
            peers=[j for j in ds if j is not d and j['name']==d['name'] and iou(j['bbox'],d['bbox'])>.25]
            candidates=sorted([(iou(v['bbox'],d['bbox']),k) for k,v in self.tracks.items() if v['name']==d['name'] and k not in used],reverse=True)
            candidates=[x for x in candidates if x[0]>.2]
            if peers or len(candidates)>1 and candidates[0][0]-candidates[1][0]<.15:
                for _,k in candidates:self.tracks.pop(k,None)
                continue
            if candidates:k=candidates[0][1]
            else:
                if len(self.tracks)>=self.max:continue
                k=self.next;self.next+=1
            self.tracks[k]=dict(d,ts=ts);used.add(k)
            result.append(dict(id=k,kind=d['name'],bbox=d['bbox'],score=d['score']))
        return result
