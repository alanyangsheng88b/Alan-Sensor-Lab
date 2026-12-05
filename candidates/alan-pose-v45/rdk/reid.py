"""Image-only appearance Re-ID. Baseline is deliberately conservative, not biometric identity."""
import json
import time
from collections import deque
import numpy as np
try:
    from .store import dumps
except ImportError:
    from store import dumps

class AppearanceReID:
    def __init__(self, store, model_path=None, confirmations=3, threshold=0.94, margin=0.06):
        self.store, self.confirmations, self.threshold, self.margin = store, confirmations, threshold, margin
        self.tracks, self.claims = {}, {}
        self.net = None
        self.extractor = 'hsv-lbp-v1'
        if model_path:
            import cv2
            self.net = cv2.dnn.readNetFromONNX(str(model_path))
            self.extractor = 'onnx:' + __import__('hashlib').sha256(__import__('pathlib').Path(model_path).read_bytes()).hexdigest()

    def feature(self, crop):
        a = np.asarray(crop)
        if a.ndim != 3 or a.shape[2] != 3 or min(a.shape[:2]) < 16 or not np.isfinite(a).all() or a.min() < 0 or a.max() > 255:
            raise ValueError('crop must be finite HxWx3 BGR in [0,255], at least 16x16')
        if self.net is not None:
            import cv2
            blob = cv2.dnn.blobFromImage(a.astype(np.float32), 1/255., (128,256), swapRB=True)
            blob = (blob - np.asarray([.485,.456,.406],dtype=np.float32).reshape(1,3,1,1)) / np.asarray([.229,.224,.225],dtype=np.float32).reshape(1,3,1,1)
            self.net.setInput(blob)
            f = self.net.forward().reshape(-1).astype(float)
        else:
            # HSV conversion without an OpenCV dependency. Spatial bands preserve clothing layout.
            rgb = a[..., ::-1].astype(float)/255
            mx, mn = rgb.max(2), rgb.min(2)
            d = mx-mn
            h = np.zeros_like(mx)
            nz = d > 1e-9
            for i in range(3):
                m = nz & (rgb.argmax(2)==i)
                h[m] = ((rgb[..., (i+1)%3][m]-rgb[..., (i+2)%3][m])/d[m]+2*i)/6
            h %= 1
            s = np.divide(d, mx, out=np.zeros_like(d), where=mx>0)
            gray = rgb.mean(2)
            pieces=[]
            for band in np.array_split(np.arange(a.shape[0]), 3):
                hist = np.histogramdd(np.stack((h[band].ravel(),s[band].ravel(),mx[band].ravel()),1), bins=(12,4,4), range=((0,1),(0,1),(0,1)))[0].ravel()
                pieces.append(np.sqrt(hist/max(hist.sum(),1)))
            center=gray[1:-1,1:-1]
            lbp=np.zeros(center.shape,dtype=np.uint8)
            for bit,(dy,dx) in enumerate(((-1,-1),(-1,0),(-1,1),(0,1),(1,1),(1,0),(1,-1),(0,-1))):
                lbp |= ((gray[1+dy:gray.shape[0]-1+dy,1+dx:gray.shape[1]-1+dx]>=center).astype(np.uint8)<<bit)
            hist=np.bincount(lbp.ravel(),minlength=256).astype(float)
            pieces.append(.25*np.sqrt(hist/max(hist.sum(),1)))
            f=np.concatenate(pieces)
        norm=np.linalg.norm(f)
        if not np.isfinite(f).all() or norm<1e-9:
            raise ValueError('invalid appearance embedding')
        return f/norm

    @staticmethod
    def crop_quality(crop):
        a = np.asarray(crop)
        if a.ndim != 3 or a.shape[2] != 3 or min(a.shape[:2]) < 16:
            return {'accepted': False, 'reason': 'crop_too_small', 'score': 0.}
        gray = a.astype(float).mean(axis=2)
        brightness, contrast = float(gray.mean()), float(gray.std())
        # No artificial view-angle claims: size/light are measured; embedding diversity
        # is only appearance diversity, not calibrated body orientation.
        accepted = a.shape[0] >= 48 and a.shape[1] >= 32 and 12 < brightness < 245 and contrast >= 4
        return {'accepted': bool(accepted), 'reason': 'ok' if accepted else 'poor_crop_quality',
                'score': min(1., contrast/20.) if accepted else 0.,
                'height': int(a.shape[0]), 'width': int(a.shape[1]), 'brightness': brightness, 'contrast': contrast}

    def enrollment_status(self, track_id, now=None, max_age=3):
        s = self.tracks.get(str(track_id))
        count = len(s['features']) if s else 0
        fresh = s is not None and (now is None or 0 <= float(now)-s['now'] <= max_age)
        span = s['times'][-1]-s['times'][0] if s and s.get('times') else 0.
        coherent = False
        if count:
            mean = np.mean(s['features'], axis=0); mean /= max(float(np.linalg.norm(mean)), 1e-9)
            coherent = all(float(f@mean) >= .85 for f in s['features'])
        ready = fresh and count >= self.confirmations and span >= .4 and coherent
        return {'status': 'ready' if ready else 'collecting', 'observations': count,
                'required': self.confirmations, 'fresh': bool(fresh), 'span_seconds': span, 'coherent': coherent}

    def observe(self, track_id, crop, now=None):
        now = time.time() if now is None else float(now)
        if not np.isfinite(now): raise ValueError('invalid timestamp')
        f=self.feature(crop)
        quality = self.crop_quality(crop)
        state = self.tracks.get(str(track_id))
        if state is None or now-state['now'] > 3 or now <= state['now']:
            state = {'features':deque(maxlen=12), 'times':deque(maxlen=12), 'metadata':deque(maxlen=12),
                     'candidate':None, 'count':0, 'profile_id':None, 'last_adapt':-float('inf')}
            self.tracks[str(track_id)] = state
        state['now'] = now
        self.tracks=dict(sorted(((t,s) for t,s in self.tracks.items() if now-s['now']<30), key=lambda v:v[1]['now'])[-64:])
        state['quality'] = quality
        if quality['accepted']:
            state['features'].append(f); state['times'].append(now); state['metadata'].append(quality)
        else:
            state.update(candidate=None, count=0, profile_id=None)
            return {'profile_id':None, 'name':'#'+str(track_id), 'confidence':0.,
                    'extractor':self.extractor, 'status':'poor_crop_quality'}
        # Each observation expires stale claims, so departed people cannot reserve an identity forever.
        self.claims={p:(t,ts) for p,(t,ts) in self.claims.items() if now-ts<2}
        scores={}
        for row in self.store.rows('SELECT profile_id,feature FROM appearances WHERE extractor=?',(self.extractor,)):
            e=np.asarray(json.loads(row['feature']))
            if e.shape==f.shape: scores[row['profile_id']]=max(scores.get(row['profile_id'],-1),float(f@e))
        for row in self.store.rows('SELECT profile_id,feature FROM identity_feedback WHERE extractor=?',(self.extractor,)):
            e=np.asarray(json.loads(row['feature']))
            if e.shape==f.shape and float(f@e)>.97: scores.pop(row['profile_id'],None)
        ranked=sorted(scores.items(),key=lambda v:v[1],reverse=True)
        pid=ranked[0][0] if ranked and ranked[0][1]>=self.threshold and (len(ranked)<2 or ranked[0][1]-ranked[1][1]>=self.margin) else None
        if pid in self.claims and self.claims[pid][0]!=str(track_id): pid=None
        state['count']=state['count']+1 if pid is not None and state['candidate']==pid else (1 if pid is not None else 0)
        state['candidate']=pid
        state['profile_id']=pid if state['count']>=self.confirmations else None
        if state['profile_id']:
            self._adapt(state, pid, f, ranked, now)
            self.claims[pid]=(str(track_id),now)
            name=self.store.rows('SELECT name FROM profiles WHERE id=?',(pid,))[0]['name']
        else: name='#'+str(track_id)
        # Bounded track state, including unclaimed strangers.
        self.tracks=dict(sorted(((t,s) for t,s in self.tracks.items() if now-s['now']<30), key=lambda v:v[1]['now'])[-64:])
        return {'profile_id':state['profile_id'],'name':name,'confidence':ranked[0][1] if ranked else 0.,'extractor':self.extractor,'status':'confirmed' if state['profile_id'] else 'unknown'}

    def _adapt(self, state, pid, feature, ranked, now):
        # Only trusted consistent live matches can add templates, at most once/minute.
        if state['count'] < max(8, self.confirmations) or now-state['last_adapt'] < 60:
            return
        if ranked[0][1] < max(.98, self.threshold) or (len(ranked)>1 and ranked[0][1]-ranked[1][1] < max(.08, self.margin)):
            return
        rows = self.store.rows('SELECT id,feature,metadata FROM appearances WHERE profile_id=? AND extractor=?',(pid,self.extractor))
        if len(rows) >= 24: return
        similar = [row for row in rows if float(np.asarray(json.loads(row['feature']))@feature) > .995]
        meta = state['metadata'][-1]
        # Bound near-identical templates; permit measured lighting or scale diversity.
        diverse = not similar
        for row in similar:
            old = json.loads(row['metadata'])
            if old and (abs(meta['brightness']-old.get('brightness',meta['brightness'])) >= 20 or
                        abs(np.log(meta['height']/max(1,old.get('height',meta['height'])))) >= .25):
                diverse = True
        if not diverse: return
        with self.store.transaction() as db:
            db.execute('INSERT INTO appearances(profile_id,feature,extractor,created,quality,provenance,metadata) VALUES(?,?,?,?,?,?,?)',
                       (pid,dumps(feature.tolist()),self.extractor,time.time(),meta['score'],'auto_consistent',dumps(meta)))
        state['last_adapt'] = now

    def name(self, track_id, name, now=None):
        name=str(name).strip()
        if name=='0': return self.reject(track_id)
        if not name or len(name)>12: raise ValueError('name must contain 1..12 characters')
        s=self.tracks.get(str(track_id))
        if self.enrollment_status(track_id, now)['status'] != 'ready': raise ValueError('insufficient fresh quality appearance observations')
        if s['profile_id']: return self.rename(s['profile_id'],name)
        mean=np.mean(s['features'],axis=0);mean/=max(float(np.linalg.norm(mean)),1e-9)
        if self.store.rows('SELECT id FROM profiles WHERE name=?',(name,)):
            raise ValueError('name already enrolled; confirm identity or use explicit rename')
        for row in self.store.rows('SELECT feature FROM appearances WHERE extractor=?',(self.extractor,)):
            existing=np.asarray(json.loads(row['feature']))
            if existing.shape==mean.shape and float(existing@mean)>=self.threshold:
                raise ValueError('appearance already enrolled or ambiguous; do not create duplicate profile')
        if len(self.store.rows('SELECT id FROM profiles LIMIT 129')) >= 128: raise ValueError('profile resource limit reached')
        with self.store.transaction() as db:
            row=db.execute("SELECT value FROM settings WHERE key='profile_id_sequence'").fetchone()
            maximum=db.execute('SELECT COALESCE(MAX(id),0) FROM profiles').fetchone()[0]
            pid=max(int(row[0]) if row else 0,maximum)+1
            if pid > 0xffffffff: raise ValueError('profile ID resource limit reached')
            db.execute('INSERT INTO profiles(id,name,created) VALUES(?,?,?)',(pid,name,time.time()))
            db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('profile_id_sequence',?)",(str(pid),))
            for f,meta in zip(s['features'], s['metadata']):
                db.execute('INSERT INTO appearances(profile_id,feature,extractor,created,quality,provenance,metadata) VALUES(?,?,?,?,?,?,?)',(pid,dumps(f.tolist()),self.extractor,time.time(),meta['score'],'explicit_enrollment',dumps(meta)))
        s.update(profile_id=pid,candidate=pid,count=self.confirmations)
        self.claims[pid]=(str(track_id),s['now'])
        return {'profile_id':pid,'name':name,'status':'enrolled','saved':True,'identity_accuracy':'unverified'}

    def reject(self, track_id):
        s=self.tracks.get(str(track_id))
        if not s or not s['profile_id']: return {'status':'no_confirmed_identity'}
        pid=s['profile_id']
        with self.store.transaction() as db:
            for f in s['features']:
                db.execute('INSERT INTO identity_feedback(profile_id,feature,extractor,created) VALUES(?,?,?,?)',(pid,dumps(f.tolist()),self.extractor,time.time()))
            db.execute('DELETE FROM identity_feedback WHERE profile_id=? AND id NOT IN (SELECT id FROM identity_feedback WHERE profile_id=? ORDER BY id DESC LIMIT 128)',(pid,pid))
        self.claims.pop(pid,None)
        s.update(profile_id=None,candidate=None,count=0)
        return {'status':'rejected','profile_id':pid}

    def rename(self, profile_id, name):
        name=str(name).strip()
        if not name or name=='0' or len(name)>12: raise ValueError('invalid name')
        if self.store.rows('SELECT id FROM profiles WHERE name=? AND id<>?',(name,int(profile_id))):
            raise ValueError('name already enrolled; explicit profile merge required')
        with self.store.transaction() as db:
            if db.execute('UPDATE profiles SET name=? WHERE id=?',(name,int(profile_id))).rowcount!=1: raise ValueError('unknown profile')
        return {'profile_id':int(profile_id),'name':name,'status':'renamed'}

    def merge(self, source_id, target_id):
        """Explicit operator correction only; never silently merge based on appearance."""
        source_id, target_id = int(source_id), int(target_id)
        if source_id == target_id: raise ValueError('different profiles required')
        with self.store.transaction() as db:
            rows = db.execute('SELECT id FROM profiles WHERE id IN (?,?)',(source_id,target_id)).fetchall()
            if len(rows) != 2: raise ValueError('unknown profile')
            db.execute('UPDATE appearances SET profile_id=? WHERE profile_id=?',(target_id,source_id))
            db.execute('UPDATE identity_feedback SET profile_id=? WHERE profile_id=?',(target_id,source_id))
            db.execute('DELETE FROM appearances WHERE profile_id=? AND id NOT IN (SELECT id FROM appearances WHERE profile_id=? ORDER BY quality DESC,id DESC LIMIT 24)',(target_id,target_id))
            db.execute('DELETE FROM profiles WHERE id=?',(source_id,))
        self.claims.pop(source_id,None); self.claims.pop(target_id,None)
        for s in self.tracks.values():
            if s['profile_id'] in (source_id,target_id): s.update(profile_id=None,candidate=None,count=0)
        return {'status':'merged','source_id':source_id,'profile_id':target_id}

    def delete(self, profile_id):
        with self.store.transaction() as db: db.execute('DELETE FROM profiles WHERE id=?',(int(profile_id),))
        self.claims.pop(int(profile_id),None)
        for s in self.tracks.values():
            if s['profile_id']==int(profile_id): s.update(profile_id=None,candidate=None,count=0)
        return {'status':'deleted','profile_id':int(profile_id)}
