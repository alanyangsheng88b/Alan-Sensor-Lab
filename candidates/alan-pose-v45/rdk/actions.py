"""Bounded scene-keypoint teaching with explicit missing masks and DTW matching."""
import json
import math
import time
from collections import deque, Counter
import numpy as np
try:
    from .store import dumps
except ImportError:
    from store import dumps


def clean_frame(frame):
    ts=float(frame['timestamp'])
    if not math.isfinite(ts): raise ValueError('non-finite timestamp')
    people=frame.get('people',[])
    if not isinstance(people,list) or len(people)>16: raise ValueError('people must be list of at most 16')
    result={'timestamp':ts,'model_version':str(frame.get('model_version','unknown'))[:128],'people':[]}
    result['raw_hands']=[]
    result['raw_hands_coordinate_space']={'unit':'pixel','width':640,'height':480,'source':'TROS interaction.hands; unassociated hands retained'}
    raw_hands=frame.get('raw_hands',[])
    if not isinstance(raw_hands,list) or len(raw_hands)>32: raise ValueError('too many raw hands')
    for hand in raw_hands:
        pts=hand.get('keypoints',[])
        if len(pts)!=21: raise ValueError('raw hand must have 21 points')
        points=[]
        for q in pts:
            if len(q)!=2 or not all(math.isfinite(float(v)) for v in q): raise ValueError('invalid raw hand pixels')
            points.append([float(v) for v in q])
        confidence=hand.get('keypoint_confidence',[])
        if confidence is None: confidence=[]
        if len(confidence) not in (0,21) or any(not math.isfinite(float(v)) or not 0<=float(v)<=1 for v in confidence): raise ValueError('invalid raw hand confidence')
        result['raw_hands'].append({'hand_id':str(hand.get('hand_id','')),'keypoints':points,'keypoint_confidence':[float(v) for v in confidence],'valid_mask':[0<=q[0]<=640 and 0<=q[1]<=480 for q in points]})
    ids=set()
    for p in people:
        tid=str(p['track_id'])
        if tid in ids: raise ValueError('duplicate track_id')
        ids.add(tid)
        out={'track_id':tid}
        for key,n in [('body',17),('left_hand',21),('right_hand',21)]:
            pts=p.get(key,[None]*n)
            if key!='body' and (pts is None or len(pts)==0): pts=[None]*n
            if len(pts)!=n: raise ValueError('wrong '+key+' size')
            a=[]; mask=[];geometry=[];known=[]
            for q in pts:
                if q is None: a.append([0.,0.,0.]);mask.append(False);geometry.append(False);known.append(False);continue
                if len(q) not in (3,4): raise ValueError('point must be [x,y,confidence,optional validity] or null')
                if len(q)==4 and type(q[3]) is not bool: raise ValueError('point validity must be boolean')
                if q[0] is None or q[1] is None: a.append([0.,0.,0.]);mask.append(False);geometry.append(False);known.append(False);continue
                if len(q)==4 and not q[3]:
                    xy=[float(x) for x in q[:2]]
                    if not all(math.isfinite(x) for x in xy): raise ValueError('non-finite invalid-point coordinate')
                    score=None if q[2] is None else float(q[2])
                    if score is not None and (not math.isfinite(score) or not 0<=score<=1): raise ValueError('invalid confidence')
                    a.append(xy+[0. if score is None else score]);mask.append(False);geometry.append(False);known.append(score is not None);continue
                if q[2] is None:
                    xy=[float(x) for x in q[:2]]
                    if not all(math.isfinite(x) and 0<=x<=1 for x in xy): raise ValueError('invalid unknown-confidence coordinate')
                    a.append(xy+[0.]);mask.append(False);geometry.append(True);known.append(False);continue
                v=[float(x) for x in q[:3]]
                if not all(math.isfinite(x) and 0<=x<=1 for x in v): raise ValueError('point outside finite normalized range')
                a.append(v);mask.append(v[2]>=.3);geometry.append(v[2]>=.3);known.append(True)
            out[key]=a;out[key+'_mask']=mask;out[key+'_geometry_mask']=geometry;out[key+'_confidence_known']=known
        result['people'].append(out)
    return result


def sequence_features(frames):
    """Order/ID invariant scene summaries plus timestamp-scaled per-track motion.

    Each joint contributes mean relative position and observed fraction. Hands remain
    independent 21-point inputs. Person centers retain scene geometry and trajectories.
    """
    features=[];previous={};previous_time=None
    for frame in frames:
        people=frame['people']; rows=[];centers=[];vel=[]
        dt=max(.001,frame['timestamp']-previous_time) if previous_time is not None else 1
        current={}
        for p in people:
            body=np.asarray(p['body']);bm=np.asarray(p['body_mask'])
            if bm.sum()<5: continue
            center=body[bm,:2].mean(0)
            scale=max(.08,float(np.ptp(body[bm,:2],axis=0).max()))
            centers.append(center);current[p['track_id']]=center
            if p['track_id'] in previous: vel.append(np.clip((center-previous[p['track_id']])/dt,-3,3))
            else: vel.append(np.zeros(2))
            row=[]
            for key in ('body','left_hand','right_hand'):
                a=np.asarray(p[key]);mask=np.asarray(p[key+'_mask'])
                gm=np.asarray(p.get(key+'_geometry_mask',p[key+'_mask']))
                pos=np.where(gm[:,None],(a[:,:2]-center)/scale,0)
                row.extend(np.column_stack((pos,mask.astype(float))).ravel())
            rows.append(row)
        if rows:
            r=np.asarray(rows);cs=np.asarray(centers)
            pair=[float(np.linalg.norm(cs[i]-cs[j])) for i in range(len(cs)) for j in range(i)]
            feature=np.concatenate(([min(len(rows),16)/4],r.mean(0),r.std(0),cs.mean(0),cs.std(0),np.asarray(vel).mean(0),[np.mean(pair) if pair else 0,np.std(pair) if pair else 0]))
        else: feature=np.zeros(1+177*2+8)
        raw=frame.get('raw_hands',[])
        if raw:
            points=[q for h in raw for q,valid in zip(h['keypoints'],h['valid_mask']) if valid]
            coords=np.asarray(points,dtype=float)/np.asarray([640.,480.]) if points else np.zeros((1,2))
            raw_feature=[len(raw)/4,*coords.mean(axis=0),*coords.std(axis=0),float(np.mean([bool(h['keypoint_confidence']) for h in raw]))]
        else: raw_feature=[0.]*6
        feature=np.concatenate((feature,raw_feature))
        features.append(feature.tolist());previous=current;previous_time=frame['timestamp']
    return features


def distance(a,b):
    a=np.asarray(a,dtype=float);b=np.asarray(b,dtype=float)
    if a.ndim!=2 or b.ndim!=2 or not len(a) or not len(b) or a.shape[1]!=b.shape[1]: return float('inf')
    # Joint presence masks have the same weight as geometry; count and centers are amplified.
    a=a.copy();b=b.copy();a[:,0]*=8;b[:,0]*=8
    a[:,-14:]*=3;b[:,-14:]*=3
    # Compute all feature costs once in NumPy; DP itself uses bounded scalar work.
    cost=np.sqrt(np.maximum(0.,(np.einsum('ij,ij->i',a,a)[:,None]+np.einsum('ij,ij->i',b,b)[None,:]-2*(a@b.T))/a.shape[1]))
    prev=np.full(len(b)+1,np.inf);prev[0]=0
    band=max(8,int(max(len(a),len(b))*.25))
    for i in range(len(a)):
        row=np.full(len(b)+1,np.inf)
        center=(i+.5)*len(b)/len(a)-.5
        for j in range(max(0,int(center-band)),min(len(b),int(center+band)+1)):
            row[j+1]=float(cost[i,j])+min(prev[j+1],row[j],prev[j])
        prev=row
    return float(prev[-1]/max(len(a),len(b)))

class SceneActions:
    def __init__(self,store,sample_hz=5,max_seconds=20,min_seconds=2,threshold=.16,margin=.025):
        self.store=store;self.period=1/float(sample_hz);self.limit=int(sample_hz*max_seconds)
        if self.limit<2: raise ValueError('invalid sample bounds')
        self.max_seconds=max_seconds;self.min_seconds=min_seconds;self.threshold=threshold;self.margin=margin
        self.history_seconds=10.;self.history=deque(maxlen=int(sample_hz*10)+1);self.ring=deque(maxlen=self.limit);self.teaching=None;self.last_result=None;self.last_match=-float('inf')
        self.current={'label':'识别中','confidence':0.,'status':'unknown'}
        self.last_timestamp=None

    def observe(self,frame):
        try:
            f=clean_frame(frame)
        except (ValueError,TypeError,KeyError):
            if self.teaching is not None: self.teaching['overflow']=True
            raise
        ts=f['timestamp']
        if self.last_timestamp is not None and ts<=self.last_timestamp: raise ValueError('timestamps must increase')
        self.last_timestamp=ts
        if self.ring and ts-self.ring[-1]['timestamp']<self.period*.95: return self.current
        self.ring.append(f)
        self.history.append(f)
        while self.history and ts-self.history[0]['timestamp']>self.history_seconds+1e-6: self.history.popleft()
        # Time bounds matter when observations are throttled or the camera stalls.
        horizon=max(self.history_seconds,float(self.max_seconds))
        while self.ring and ts-self.ring[0]['timestamp']>horizon: self.ring.popleft()
        if self.teaching is not None:
            if (len(self.teaching['frames'])>=self.limit or self.teaching['frames'] and
                    ts-self.teaching['frames'][0]['timestamp']>self.max_seconds):
                self.teaching['overflow']=True
            else: self.teaching['frames'].append(f)
            return {'label':'学习中','status':'recording','frames':len(self.teaching['frames'])}
        if ts-self.last_match<1: return self.current
        self.last_match=ts
        samples=self.active_samples()
        best=[]
        by_label={}
        for s in samples: by_label.setdefault(s['label'],[]).append(s)
        for label,ss in by_label.items():
            if len(ss)<2: continue
            ds=[];candidate_features=None
            for s in ss:
                sf=json.loads(s['features']);n=len(sf)
                if len(self.ring)<n: continue
                segment=list(self.ring)[-n:]
                if self.quality(segment)<.5: continue
                if any(f['model_version']!=s['model_version'] for f in segment): continue
                feat=sequence_features(segment)
                ds.append((distance(feat,sf),feat))
            if len(ds)>=2:
                ds.sort(key=lambda x:x[0]);score=float(np.mean([v[0] for v in ds[:2]]));candidate_features=ds[0][1]
                # A correction suppresses only a nearby temporal pattern of that label.
                rejected=any(distance(candidate_features,json.loads(r['features']))<self.threshold for r in self.store.rows('SELECT features FROM action_feedback WHERE label=? AND created>=? AND created<=?',(label,ts-300,ts)))
                if not rejected: best.append((score,label,candidate_features))
        best.sort(key=lambda x:x[0])
        if best and best[0][0]<self.threshold and (len(best)<2 or best[1][0]-best[0][0]>self.margin):
            d,label,feat=best[0];self.last_result=(label,feat,ts)
            self.current={'label':label,'confidence':max(0.,1-d/self.threshold),'status':'recognized','distance':d}
        else:
            self.last_result=None;self.current={'label':'识别中','confidence':0.,'status':'unknown'}
        return self.current

    def start(self,label):
        label=str(label).strip()
        if label=='0': return self.reject()
        if not label or len(label)>16: raise ValueError('invalid label')
        if self.teaching is not None: raise ValueError('learning already active')
        self.teaching={'label':label,'frames':[],'overflow':False}
        return {'status':'recording','label':label}

    @staticmethod
    def quality(frames):
        if not frames: return 0.
        values=[]
        for f in frames:
            ps=f['people']
            values.append(np.mean([sum(p['body_mask'])/17 for p in ps]) if ps else 0)
        return float(np.mean(values))

    def stop(self):
        if self.teaching is None: raise ValueError('learning not active')
        recording=self.teaching;self.teaching=None;fs=recording['frames'];quality=self.quality(fs)
        duration=fs[-1]['timestamp']-fs[0]['timestamp'] if len(fs)>1 else 0
        if recording['overflow'] or len(fs)<6 or duration<self.min_seconds or duration>self.max_seconds or quality<.5 or len({f['model_version'] for f in fs})!=1:
            return {'status':'rejected_quality','quality':quality,'duration':duration,'overflow':recording['overflow']}
        active=self.active_samples()
        if len(active)>=32 or sum(x['label']==recording['label'] for x in active)>=8:
            return {'status':'rejected_resource_limit','max_total':32,'max_per_label':8}
        features=sequence_features(fs)
        # Separate teaching sessions must not overlap in time.
        for s in self.active_samples():
            old=json.loads(s['frames'])
            if max(fs[0]['timestamp'],old[0]['timestamp'])<=min(fs[-1]['timestamp'],old[-1]['timestamp']):
                return {'status':'rejected_overlap'}
        with self.store.transaction() as db:
            sid=db.execute('INSERT INTO action_samples(label,frames,features,quality,created,model_version) VALUES(?,?,?,?,?,?)',(recording['label'],dumps(fs),dumps(features),quality,time.time(),fs[0]['model_version'])).lastrowid
            version=self._snapshot(db,'add sample')
        count=sum(s['label']==recording['label'] and s['model_version']==fs[0]['model_version'] for s in self.active_samples())
        return {'status':'ready' if count>=2 else 'needs_more_samples','sample_id':sid,'version':version,'quality':quality,'samples':count,'saved':True,'recognition_status':'unverified','message':'样本已保存，识别效果待验证'}

    def _snapshot(self,db,reason):
        v=db.execute('INSERT INTO action_versions(created,reason) VALUES(?,?)',(time.time(),reason)).lastrowid
        db.execute('INSERT INTO version_samples(version,sample_id) SELECT ?,id FROM action_samples WHERE valid=1',(v,))
        db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('action_version',?)",(str(v),))
        return v

    def active_samples(self):
        if self.store.rows('SELECT COUNT(*) FROM action_samples WHERE valid=1')[0][0]>32:
            raise RuntimeError('active action sample resource limit exceeded (32)')
        if self.store.rows('SELECT label FROM action_samples WHERE valid=1 GROUP BY label HAVING COUNT(*)>8 LIMIT 1'):
            raise RuntimeError('per-label action sample resource limit exceeded (8)')
        return self.store.rows('SELECT * FROM action_samples WHERE valid=1 ORDER BY id LIMIT 32')

    def invalidate(self,sample_id):
        with self.store.transaction() as db:
            if db.execute('UPDATE action_samples SET valid=0 WHERE id=?',(int(sample_id),)).rowcount!=1: raise ValueError('unknown sample')
            return {'status':'invalidated','version':self._snapshot(db,'invalidate sample')}

    def recent_frames(self, seconds=10):
        if not self.history: return []
        seconds = min(10., max(0., float(seconds)))
        cutoff = self.history[-1]['timestamp']-seconds
        return [f for f in self.history if f['timestamp'] >= cutoff-1e-6]

    def reject(self, label=None):
        if self.last_result is None and label is None: return {'status':'no_current_action'}
        if label is None: label=self.last_result[0]
        label=str(label).strip()
        if not label or label in ('识别中','0') or len(label)>16: return {'status':'no_current_action'}
        fs=self.recent_frames()
        if len(fs)<2 or self.quality(fs)<.5: return {'status':'insufficient_recent_scene'}
        feat=sequence_features(fs);ts=fs[-1]['timestamp']
        duration=ts-fs[0]['timestamp']
        with self.store.transaction() as db:
            db.execute('INSERT INTO action_feedback(label,features,created,frames,model_version,duration) VALUES(?,?,?,?,?,?)',
                       (label,dumps(feat),ts,dumps(fs),fs[-1]['model_version'],duration))
            # Negative history is bounded independently of immutable teaching versions.
            db.execute('DELETE FROM action_feedback WHERE id NOT IN (SELECT id FROM action_feedback ORDER BY id DESC LIMIT 128)')
        self.last_result=None;self.current={'label':'识别中','status':'unknown','confidence':0.}
        gap=max(b['timestamp']-a['timestamp'] for a,b in zip(fs,fs[1:]))
        return {'status':'rejected','label':label,'frames':len(fs),'observed_span_seconds':duration,
                'max_gap_seconds':gap,'full_window_observed':duration>=10-1e-6 and gap<=max(1.,self.period*3)}

    def rollback(self,version):
        with self.store.transaction() as db:
            if db.execute('SELECT id FROM action_versions WHERE id=?',(int(version),)).fetchone() is None: raise ValueError('unknown version')
            db.execute('UPDATE action_samples SET valid=0')
            db.execute('UPDATE action_samples SET valid=1 WHERE id IN (SELECT sample_id FROM version_samples WHERE version=?)',(int(version),))
            new=self._snapshot(db,'rollback to '+str(int(version)))
        self.current={'label':'识别中','status':'unknown','confidence':0.};self.last_result=None
        return {'status':'rolled_back','source_version':int(version),'version':new}
