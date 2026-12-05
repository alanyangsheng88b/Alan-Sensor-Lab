"""Conservative COCO geometry + observed-time rules, no identities or emotions.
Outputs are rule candidates; field precision/recall must be measured separately.
"""
import json
import math
from collections import deque
from pathlib import Path
from .adapter import associate

NAMES = {"raise": "举手", "both_raised": "双手举高", "wave": "挥手", "stand": "站立",
         "squat": "下蹲", "walk": "行走", "still": "静止", "jump": "跳跃",
         "dance_candidate": "疑似跳舞", "group_still": "集体静止", "unknown": "识别中"}


def angle(a, b, c):
    u = (a[0]-b[0], a[1]-b[1]); v = (c[0]-b[0], c[1]-b[1])
    d = math.hypot(*u)*math.hypot(*v)
    return math.degrees(math.acos(max(-1, min(1, (u[0]*v[0]+u[1]*v[1])/d)))) if d else 0


def turns(values, amplitude):
    """Count alternating excursions, filtering tiny sign changes."""
    if len(values) < 3: return 0
    anchor = values[0]; direction = 0; extreme = anchor; n = 0
    for x in values[1:]:
        if not direction:
            if abs(x-anchor) >= amplitude: direction = 1 if x > anchor else -1; extreme = x
        elif direction*(x-extreme) >= 0: extreme = x
        elif direction*(extreme-x) >= amplitude: n += 1; direction *= -1; extreme = x
    return n


def covering_window(history, now, duration):
    """Include the sample just before the boundary, never round observed time up."""
    start=next((i for i,(t,_) in enumerate(history) if t>=now-duration),len(history)-1)
    return history[max(0,start-1):]


class Engine:
    def __init__(self, config=None):
        self.c = json.loads(Path(__file__).with_name('config.json').read_text())
        if config: self.c.update(config)
        self.tracks = {}; self.selected = []; self.hand_selected = []; self.last_time = None
        self.group_since = None; self.main = 'unknown'; self.main_until = 0

    def reset(self):
        self.tracks.clear(); self.selected.clear(); self.hand_selected.clear()
        self.group_since = None; self.main = 'unknown'; self.main_until = 0

    def update(self, persons, hands, width, height, total, now):
        if not all(math.isfinite(x) and x > 0 for x in (width, height)) or not math.isfinite(now):
            raise ValueError('invalid image size or timestamp')
        if self.last_time is not None and now <= self.last_time: raise ValueError('timestamp must advance')
        self.last_time = now; c = self.c; visible = []; ids = set()
        for p in persons[:c['state_capacity']]:
            tid = p['track_id']
            if tid in ids: continue
            ids.add(tid); xy = p.get('keypoints', [])[:17]; scores = p.get('keypoint_confidence', [])[:17]
            if len(xy) != 17 or len(scores) != 17: continue
            pts = []
            for q, score in zip(xy, scores):
                ok = len(q) >= 2 and all(math.isfinite(v) for v in (*q[:2], score)) and 0 <= q[0] < width and 0 <= q[1] < height and score >= c['confidence']
                pts.append((q[0]/width, q[1]/height, max(0, min(1, score))) if ok else (0, 0, 0))
            st = self.tracks.get(tid)
            if st is None or now-st['seen'] > c['max_gap_s']:
                st = {'seen': now, 'history': deque(maxlen=240), 'states': {}, 'jump': None}
                self.tracks[tid] = st
            st['seen'] = now; hist = st['history']; hist.append((now, pts))
            while hist and now-hist[0][0] > c['history_s']: hist.popleft()
            labels = self._rules(st, pts, now)
            visible.append({'track_id': tid, 'points': pts, 'labels': labels,
                            'quality': sum(q[2] > 0 for q in pts)/17,
                            'observed_s': now-hist[0][0]})
        self.tracks = {k:v for k,v in self.tracks.items() if now-v['seen'] <= c['max_gap_s']}
        ordered = sorted(visible, key=lambda p: (p['quality']+c['body_retention_bonus']*(p['track_id'] in self.selected), p['observed_s']), reverse=True)
        bodies = ordered; self.selected = [p['track_id'] for p in bodies]
        # Group requires every counted participant to have fresh usable pose.
        participants = [p for p in visible if 'still' in p['labels']]
        group_ok = len(participants) >= c['group_min_people'] and len(participants) == total
        if not group_ok: self.group_since = None
        elif self.group_since is None: self.group_since = now
        duration = now-self.group_since if self.group_since is not None else 0
        group = group_ok and duration >= c['group_duration_s']
        available = {k for p in visible for k in p['labels']}
        if group: available.add('group_still')
        desired = next((k for k in c['priority'] if k in available), 'unknown')
        # Hold only while at least one fresh target still carries the old label.
        if desired != self.main and (now >= self.main_until or self.main not in available):
            self.main = desired; self.main_until = now+c['release_s']
        hand_diagnostics=[]
        assigned = associate(bodies,hands,width,height,c['confidence'],c['hand_wrist_radius'],c['hand_ambiguity_margin'],hand_diagnostics)
        slots={(h['track_id'],h['side']):h for h in assigned}
        for b in bodies:
            b['left_hand']=slots.get((b['track_id'],0));b['right_hand']=slots.get((b['track_id'],1))
            st=self.tracks[b['track_id']];hh=st.setdefault('hand_history',deque(maxlen=240))
            hh.append((now,b['left_hand'],b['right_hand']))
            while hh and now-hh[0][0]>c['history_s']:hh.popleft()
        return {'people': bodies, 'hands': assigned, 'total': total, 'main': self.main,
                'valid': self.main != 'unknown', 'source_pose_count':len(persons),'analysis_overflow':max(0,len(persons)-len(visible)),
                'raw_hands':hands, 'hand_diagnostics':hand_diagnostics, 'group': {'active': group, 'participants': len(participants), 'duration_s': duration}}

    def _rules(self, st, p, now):
        c = self.c; hist = list(st['history']); raw = set()
        def good(indices): return all(p[i][2] >= c['confidence'] for i in indices)
        scale = math.dist(p[5][:2], p[11][:2]) if good([5, 11]) else 0
        if scale < .03: return self._latch(st, set(), now)
        raised = [good([s,w]) and p[w][1] < p[s][1]-c['raise_margin']*scale for s,w in [(5,9),(6,10)]]
        if all(raised): raw.add('both_raised')
        elif any(raised): raw.add('raise')
        window = [(t,q) for t,q in hist if now-t <= c['wave_window_s']]
        for w,up in zip([9,10],raised):
            if up and len(window)>3 and now-window[0][0] >= c['wave_min_span_s'] and all(q[w][2]>=c['confidence'] for _,q in window):
                if turns([q[w][0]/scale for _,q in window],c['wave_amplitude']) >= c['wave_reversals']: raw.add('wave')
        full = good([5,6,11,12,13,14,15,16])
        if full:
            knees = [angle(p[h],p[k],p[a]) for h,k,a in [(11,13,15),(12,14,16)]]
            if min(knees)>=c['knee_standing_deg'] and max(abs(p[s][0]-p[h][0]) for s,h in [(5,11),(6,12)]) < c['stand_max_tilt']*scale: raw.add('stand')
            valid = [(t,q) for t,q in hist if all(q[i][2]>=c['confidence'] for i in [11,12,15,16])]
            if len(valid)>2:
                base=valid[0][1]; hip=lambda q:(q[11][1]+q[12][1])/2
                if max(knees)<c['knee_squat_deg'] and (hip(p)-min(hip(q) for _,q in valid))/scale > c['hip_drop']: raw.add('squat')
                dt=now-valid[0][0]; dx=abs((p[11][0]+p[12][0]-base[11][0]-base[12][0])/2)/scale
                legs=[(q[15][0]-q[16][0])/scale for _,q in valid]
                if dt>=c['walk_window_s'] and dx/dt>=c['walk_speed'] and turns(legs,c['walk_leg_amplitude'])>=2: raw.add('walk')
                # Upward displacement of hips AND ankles, followed by return near baseline.
                jy=st['jump']
                if jy and now-jy['start']>c['jump_max_s']: st['jump']=None; jy=None
                if jy:
                    feet=(p[15][1]+p[16][1])/2
                    rise=min((jy['hip']-hip(p))/scale,(jy['feet']-feet)/scale)
                    if rise>c['jump_rise']:jy['up_samples']+=1
                    jy['peak']=min(jy['peak'],hip(p))
                    if hip(p)>jy['peak']+c['jump_descent']*scale:jy['descending']=True
                    if abs(hip(p)-jy['hip'])/scale<c['jump_land'] and abs(feet-jy['feet'])/scale<c['jump_land']:
                        if jy['up_samples']>=2 and jy['descending'] and now-jy['start']>=c['jump_min_flight_s']:raw.add('jump')
                        st['jump']=None
                elif dt>=.3 and min((hip(base)-hip(p))/scale, ((base[15][1]+base[16][1]-p[15][1]-p[16][1])/2)/scale)>c['jump_rise']:
                    st['jump']={'start':now,'hip':hip(base),'feet':(base[15][1]+base[16][1])/2,'up_samples':1,'peak':hip(p),'descending':False}
        still=covering_window(hist,now,c['still_window_s'])
        indices=[5,6,9,10,11,12,13,14,15,16]
        if len(still)>2 and now-still[0][0]>=c['still_window_s'] and all(all(q[i][2]>=c['confidence'] for i in indices) for _,q in still):
            base=still[0][1]
            if max(math.dist(q[i][:2],base[i][:2])/scale for _,q in still for i in indices)<c['still_motion']: raw.add('still')
        dance=covering_window(hist,now,c['dance_window_s'])
        if len(dance)>8 and now-dance[0][0]>=c['dance_window_s']:
            moving=0
            for i in [7,8,9,10,13,14]:
                if all(q[i][2]>=c['confidence'] and q[11][2]>=c['confidence'] for _,q in dance):
                    vals=[(q[i][0]-q[11][0])/scale for _,q in dance]
                    moving+=turns(vals,c['dance_joint_amplitude'])>=c['dance_reversals']
            if moving>=c['dance_min_joints'] and 'walk' not in raw: raw.add('dance_candidate')
        # Jump is a completed transition, not a sustained per-frame predicate.
        if 'jump' in raw: st['states']['jump']={'since':now-c['confirm_s'],'last':now,'active':True}
        return self._latch(st,raw,now)

    def _latch(self, st, raw, now):
        for k in set(st['states']) | raw:
            s=st['states'].setdefault(k,{'since':now,'last':now,'active':False,'raw':False})
            if k in raw:
                if not s.get('raw',False):s['since']=now
                s['raw']=True;s['last']=now
                if now-s['since']>=self.c['confirm_s']:s['active']=True
            else:
                s['raw']=False
                if now-s['last']>=self.c['release_s']:s['active']=False
        return sorted(k for k,s in st['states'].items() if s['active'])

