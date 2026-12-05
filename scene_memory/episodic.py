"""Conservative occupancy FSM and SQLite evidence ledger. Standard library only."""
import hashlib
import json
import math
import os
import sqlite3
import shutil
import time
import uuid
from pathlib import Path


def finite(x):
    return type(x) in (int, float) and math.isfinite(x)


class Store:
    def __init__(self, path, max_bytes=256*1024*1024):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.max_bytes = max_bytes
        self.db = sqlite3.connect(str(path), timeout=10)
        os.chmod(self.path, 0o600)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.execute('PRAGMA wal_autocheckpoint=100')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS observations(
          id TEXT PRIMARY KEY, camera TEXT NOT NULL, scene TEXT NOT NULL,
          ts REAL NOT NULL, mono REAL NOT NULL, session TEXT NOT NULL,
          frame INTEGER, model TEXT, count INTEGER, valid INTEGER NOT NULL,
          reason TEXT, payload TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS obs_time ON observations(camera,scene,ts);
        CREATE TABLE IF NOT EXISTS events(
          id TEXT PRIMARY KEY, camera TEXT NOT NULL, scene TEXT NOT NULL,
          type TEXT NOT NULL, start REAL NOT NULL, end REAL NOT NULL,
          confirmed REAL NOT NULL, confidence REAL, status TEXT NOT NULL,
          rule TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS event_time ON events(camera,scene,start,type);
        CREATE TABLE IF NOT EXISTS evidence(
          event_id TEXT REFERENCES events(id) ON DELETE CASCADE,
          observation_id TEXT REFERENCES observations(id),
          PRIMARY KEY(event_id,observation_id));
        CREATE TABLE IF NOT EXISTS revisions(
          id INTEGER PRIMARY KEY, event_id TEXT NOT NULL, ts REAL NOT NULL,
          actor TEXT NOT NULL, reason TEXT NOT NULL, before TEXT NOT NULL, after TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS maintenance(
          ts REAL NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL);
        PRAGMA user_version=1;
        ''')

    def size(self):
        return sum(p.stat().st_size for p in (self.path, Path(str(self.path)+'-wal'),
                   Path(str(self.path)+'-shm')) if p.exists())

    def capacity(self):
        if self.size() >= self.max_bytes or shutil.disk_usage(self.path.parent).free < 32*1024*1024:
            raise RuntimeError('storage_capacity_reached: memory writes stopped; history preserved')

    def event(self, eid):
        row = self.db.execute('SELECT * FROM events WHERE id=?', (eid,)).fetchone()
        if row is None:
            raise KeyError(eid)
        result = dict(row)
        result['evidence'] = [dict(r) for r in self.db.execute('''SELECT o.* FROM observations o
            JOIN evidence e ON o.id=e.observation_id WHERE e.event_id=? ORDER BY o.ts''', (eid,))]
        for r in result['evidence']:
            r['payload'] = json.loads(r['payload'])
        result['revisions'] = [dict(r) for r in self.db.execute(
            'SELECT * FROM revisions WHERE event_id=? ORDER BY id', (eid,))]
        return result

    def query(self, start, end, camera='c100', scene='full', kind=None, limit=200):
        if not finite(start) or not finite(end) or end < start or not 1 <= limit <= 1000:
            raise ValueError('invalid query range/limit')
        args = [camera, scene, start, end]
        sql = "SELECT * FROM events WHERE camera=? AND scene=? AND end>=? AND start<=? AND status='confirmed'"
        if kind:
            sql += ' AND type=?'
            args.append(kind)
        sql += ' ORDER BY start LIMIT ?'
        rows = self.db.execute(sql, (*args, limit+1)).fetchall()
        return {'events': [self.event(r['id']) for r in rows[:limit]],
                'truncated': len(rows)>limit, 'range': [start, end]}

    def presence(self, start, end, camera='c100', scene='full', gap=2.5):
        """No detections is never an unqualified negative. Point samples aren't continuous video."""
        if not finite(start) or not finite(end) or end < start:
            raise ValueError('invalid range')
        positive = self.db.execute('''SELECT o.id,o.ts FROM observations o JOIN evidence e ON o.id=e.observation_id
            JOIN events v ON v.id=e.event_id WHERE o.camera=? AND o.scene=? AND o.ts BETWEEN ? AND ?
            AND o.valid=1 AND o.count>0 AND v.status='confirmed'
            AND v.type IN ('presence_enter','presence_observed','dwell') ORDER BY o.ts LIMIT 1''',
            (camera, scene, start, end)).fetchone()
        if positive:
            events = self.db.execute('''SELECT event_id FROM evidence JOIN events ON events.id=evidence.event_id
                WHERE observation_id=? AND status='confirmed' ''', (positive['id'],)).fetchall()
            return dict(answer='有已确认的人体出现证据。', status='supported',
                        at=positive['ts'], observation_id=positive['id'], event_ids=[r[0] for r in events],
                        confidence=None, meaning='检测证据，不证明身份或真实门口穿越')
        return dict(answer='无法确认：没有可支持该时间段有人出现的已确认事件；不能据此断言无人。',
                    status='unknown', event_ids=[], confidence=None)

    def correct(self, eid, actor, reason, status='retracted'):
        if status not in ('retracted', 'confirmed') or not actor.strip() or not reason.strip():
            raise ValueError('actor, reason and valid status required')
        before = self.event(eid)
        with self.db:
            self.db.execute('UPDATE events SET status=? WHERE id=?', (status, eid))
            self.db.execute('INSERT INTO revisions(event_id,ts,actor,reason,before,after) VALUES(?,?,?,?,?,?)',
                (eid, time.time(), actor, reason, json.dumps({k:v for k,v in before.items() if k not in ('evidence','revisions')}),
                 json.dumps({'status':status})))

    def semantic(self, start, end, camera='c100', scene='full'):
        # Derived afresh so retracting an event cannot leave stale permanent facts.
        rows = self.db.execute('''SELECT CAST(start/86400 AS INTEGER) day, COUNT(*) n FROM events
          WHERE camera=? AND scene=? AND start BETWEEN ? AND ? AND status='confirmed'
          AND type='presence_enter' GROUP BY day ORDER BY day''', (camera, scene, start, end)).fetchall()
        return dict(status='insufficient_evidence' if len(rows)<7 else 'descriptive_statistic_only',
            reliable_fact=None, basis=[dict(r) for r in rows], timezone='UTC',
            meaning='仅统计有事件的UTC日期；无完整观察覆盖与独立精度验收，不写永久规律')

    def backup(self, destination):
        if Path(destination).exists():
            raise FileExistsError(destination)
        dest = sqlite3.connect(str(destination))
        try:
            self.db.backup(dest)
            if dest.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise RuntimeError('backup integrity failed')
        finally:
            dest.close()

    def prune(self, before):
        if not finite(before):
            raise ValueError('invalid cutoff')
        # Preserve all evidence for retained events, even if older than the cutoff.
        with self.db:
            n = self.db.execute('DELETE FROM events WHERE end<?', (before,)).rowcount
            m = self.db.execute('''DELETE FROM observations WHERE ts<? AND id NOT IN
                (SELECT observation_id FROM evidence)''', (before,)).rowcount
            self.db.execute('INSERT INTO maintenance VALUES(?,?,?)',
                (time.time(), 'explicit_retention_delete', json.dumps(dict(before=before,events=n,observations=m))))
        self.db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        self.db.execute('VACUUM')
        return dict(events=n, observations=m)

    def integrity(self):
        return dict(integrity=[r[0] for r in self.db.execute('PRAGMA integrity_check')],
                    foreign_keys=[tuple(r) for r in self.db.execute('PRAGMA foreign_key_check')],
                    bytes=self.size())

    def close(self):
        self.db.close()


class Engine:
    """Scene occupancy transitions, never individual crossing/identity inference.

    Requires advancing source frame/capture, stable session, valid time and inputs.
    A new process begins UNKNOWN regardless of database history.
    """
    def __init__(self, store, camera='c100', scene='full', roi=(0,0,640,480),
                 enter_s=1.5, leave_s=3., dwell_s=10., max_gap_s=2.5, min_samples=3):
        if (len(roi)!=4 or not all(finite(x) for x in roi) or roi[2]<=roi[0] or roi[3]<=roi[1]
                or min(enter_s,leave_s,dwell_s,max_gap_s)<=0 or min_samples<2):
            raise ValueError('invalid FSM configuration')
        self.store, self.camera, self.scene, self.roi = store, camera, scene, tuple(roi)
        self.enter_s,self.leave_s,self.dwell_s,self.gap,self.min_samples = enter_s,leave_s,dwell_s,max_gap_s,min_samples
        self.config = hashlib.sha256(json.dumps([roi,enter_s,leave_s,dwell_s,max_gap_s,min_samples]).encode()).hexdigest()
        self.last=None
        self.reset()

    def reset(self):
        self.state='unknown'
        self.candidate=None
        self.pending=[]
        self.present_since=None
        self.dwell_done=False
        self.anchor=None

    def _parse(self, s):
        for k in ('ts','mono'):
            if not finite(s.get(k)) or s[k]<=0:
                raise ValueError('invalid_'+k)
        if not isinstance(s.get('session'),str) or not s['session'] or not isinstance(s.get('model'),str):
            raise ValueError('missing_source_identity')
        if not s.get('valid',True):
            raise ValueError(s.get('reason','source_fault'))
        if type(s.get('frame')) is not int or s['frame']<0:
            raise ValueError('invalid_frame')
        if not isinstance(s.get('detections'),list):
            raise ValueError('missing_detections')
        persons=[]
        for d in s['detections']:
            if d.get('name') not in ('person','body'):
                continue
            b=d.get('bbox')
            if not isinstance(b,list) or len(b)!=4 or not all(finite(x) for x in b) or b[2]<=b[0] or b[3]<=b[1]:
                raise ValueError('invalid_bbox')
            if d.get('score_valid',True):
                if not finite(d.get('score')) or not 0<=d['score']<=1:
                    raise ValueError('invalid_score')
                if d['score']<.5:
                    continue
            elif s['model']!='tros-body':
                raise ValueError('unknown_detector_confidence')
            # Bottom-center relation to rectangular ROI; no physical crossing inferred.
            x,y=(b[0]+b[2])/2,b[3]
            if self.roi[0]<=x<=self.roi[2] and self.roi[1]<=y<=self.roi[3]:
                persons.append(d)
        return len(persons)

    def ingest(self, sample):
        # Preserve invalid floats as explicit nulls instead of emitting non-JSON NaN.
        s=json.loads(json.dumps(sample),parse_constant=lambda value: None)
        # Invalid source time is stored with receipt time but cannot enter inference.
        reason=None
        try:
            n=self._parse(s)
            if self.last:
                a=self.last
                if s['session']!=a['session'] or s['model']!=a['model']:
                    self.reset()
                elif (s['frame']<=a['frame'] or s['mono']<=a['mono'] or s['ts']<=a['ts']
                      or abs((s['ts']-a['ts'])-(s['mono']-a['mono']))>1):
                    raise ValueError('source_or_clock_discontinuity')
                elif s['mono']-a['mono']>self.gap:
                    self.reset()
            self.last={k:s[k] for k in ('session','model','frame','mono','ts')}
        except (ValueError,KeyError,TypeError) as e:
            n=None;reason=str(e);self.reset();self.last=None
        s['config_sha256']=self.config
        oid=hashlib.sha256(json.dumps([self.camera,self.scene,self.config,s],sort_keys=True,allow_nan=False).encode()).hexdigest()
        ts=s['ts'] if finite(s.get('ts')) else time.time()
        mono=s['mono'] if finite(s.get('mono')) else time.monotonic()
        self.store.capacity()
        events=[]
        with self.store.db:
            inserted=self.store.db.execute('INSERT OR IGNORE INTO observations VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                (oid,self.camera,self.scene,ts,mono,str(s.get('session','unknown')),s.get('frame'),s.get('model'),n,
                 int(reason is None),reason,json.dumps(s,sort_keys=True,allow_nan=False))).rowcount
            if not inserted:
                self.reset();self.last=None
                return dict(state='unknown',reason='duplicate_observation',events=[])
            if reason:
                return dict(state='unknown',reason=reason,events=[])
            target='empty' if n==0 else 'single' if n==1 else 'multiple'
            present=target!='empty'
            previous_present=self.state not in ('unknown','empty')
            if target!=self.state:
                if self.candidate!=target:
                    self.candidate=target;self.pending=[]
                self.pending.append((mono,ts,oid))
                threshold=self.enter_s if present else self.leave_s
                if len(self.pending)>=self.min_samples and mono-self.pending[0][0]>=threshold:
                    first=self.pending[0]
                    refs=[x[2] for x in self.pending]
                    if self.anchor:
                        refs.insert(0,self.anchor)
                    if present and self.state=='empty':
                        kind='presence_enter'
                    elif not present and previous_present:
                        kind='presence_leave'
                    elif present and self.state=='unknown':
                        kind='presence_observed'
                    elif not present:
                        kind='empty_observed'
                    else:
                        kind='occupancy_changed'
                    events.append(self._event(kind,first[1],ts,refs))
                    if present and not previous_present:
                        self.present_since=(first[0],first[1],first[2]);self.dwell_done=False
                    if not present:
                        self.present_since=None;self.dwell_done=False
                    self.state=target;self.anchor=oid;self.pending=[];self.candidate=None
                else:
                    return dict(state='unknown' if self.state=='unknown' else self.state,
                                pending=target,events=[],count=n,uncertain=True)
            else:
                self.pending=[];self.candidate=None
                # Bounded positive evidence refresh permits long-range presence queries.
                if present and self.last_presence_ts is not None and ts-self.last_presence_ts>=30:
                    events.append(self._event('presence_observed',ts,ts,[oid]))
                self.anchor=oid
            if present and self.present_since and not self.dwell_done and mono-self.present_since[0]>=self.dwell_s:
                events.append(self._event('dwell',self.present_since[1],ts,[self.present_since[2],oid]))
                self.dwell_done=True
        return dict(state=self.state,count=n,events=events,uncertain=False)

    @property
    def last_presence_ts(self):
        row=self.store.db.execute("SELECT MAX(confirmed) FROM events WHERE camera=? AND scene=? AND type IN ('presence_observed','presence_enter','dwell') AND status='confirmed'",(self.camera,self.scene)).fetchone()
        return row[0]

    def _event(self, kind, start, confirmed, refs):
        eid=hashlib.sha256(json.dumps([self.camera,self.scene,self.config,kind,refs[0],refs[-1]]).encode()).hexdigest()
        self.store.db.execute('INSERT OR IGNORE INTO events VALUES(?,?,?,?,?,?,?,?,?,?)',
            (eid,self.camera,self.scene,kind,start,confirmed,confirmed,None,'confirmed',
             json.dumps(dict(version=1,config_sha256=self.config,meaning='ROI occupancy evidence; no identity or doorway crossing proof'))))
        for oid in set(refs):
            self.store.db.execute('INSERT OR IGNORE INTO evidence VALUES(?,?)',(eid,oid))
        return eid
