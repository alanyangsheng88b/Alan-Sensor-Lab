"""Sparse events in V1 tables. Zero schema changes, zero continuous pose logging."""
import hashlib
import json


class Ledger:
    def __init__(self,store,camera='c100',scene='cafe'):
        self.store,self.camera,self.scene=store,camera,scene

    def put(self,event):
        self.store.capacity()
        rule={k:v for k,v in event.items() if k not in ('type','start','end','confirmed','confidence','evidence')}
        eid=hashlib.sha256(json.dumps([self.camera,self.scene,event['type'],rule['rule_sha256'],
            event['track_ref'],[(x['session'],x['frame_ref']) for x in event['evidence']]],sort_keys=True).encode()).hexdigest()
        status='candidate' if event['certainty']=='action_candidate' else 'confirmed'
        # State restoration after process restart must not repeatedly count a stay.
        if event['type'] in ('pedestrian_stay','vehicle_stop'):
            for r in self.store.db.execute('SELECT rule FROM events WHERE camera=? AND scene=? AND type=? AND end>=? AND status!=?',
                (self.camera,self.scene,event['type'],event['end']-60,'retracted')):
                previous=json.loads(r[0])
                if previous.get('track_ref')==event['track_ref']:return None
        with self.store.db:
            inserted=self.store.db.execute('INSERT OR IGNORE INTO events VALUES(?,?,?,?,?,?,?,?,?,?)',
                (eid,self.camera,self.scene,event['type'],event['start'],event['end'],event['confirmed'],None,status,json.dumps(rule,sort_keys=True))).rowcount
            if not inserted:return None
            for evidence in event['evidence']:
                payload=json.dumps(dict(evidence,observation_type='behavior_event_evidence'),sort_keys=True,allow_nan=False)
                oid=hashlib.sha256(json.dumps([self.camera,self.scene,payload]).encode()).hexdigest()
                self.store.db.execute('INSERT OR IGNORE INTO observations VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (oid,self.camera,self.scene,evidence['ts'],evidence['mono'],evidence['session'],None,
                     evidence['model_version'],int(evidence['kind']=='person'),1,None,payload))
                self.store.db.execute('INSERT OR IGNORE INTO evidence VALUES(?,?)',(eid,oid))
        return eid

    def query(self,start,end,kind=None,limit=100):
        if not start<=end or not 1<=limit<=500:raise ValueError('invalid bounds')
        sql="SELECT id FROM events WHERE camera=? AND scene=? AND start<=? AND end>=? AND status IN ('confirmed','candidate')"
        args=[self.camera,self.scene,end,start]
        if kind:sql+=' AND type=?';args.append(kind)
        rows=self.store.db.execute(sql+' ORDER BY start LIMIT ?',(*args,limit+1)).fetchall()
        events=[self.store.event(r[0]) for r in rows[:limit]]
        for e in events:e['rule']=json.loads(e['rule'])
        return dict(answer='查到%d条规则事件/动作候选；候选不能解释为已确认喝咖啡或进食。'%len(events) if events else '无法确认：该范围没有对应的行为事件证据。',
            status='evidence_available' if events else 'unknown',events=events,truncated=len(rows)>limit,
            confidence=None,range=[start,end])

    def aggregate(self,start,end):
        rows=self.store.db.execute("SELECT type,status,COUNT(*) events FROM events WHERE camera=? AND scene=? AND start BETWEEN ? AND ? AND status IN ('confirmed','candidate') GROUP BY type,status",
            (self.camera,self.scene,start,end)).fetchall()
        return dict(event_counts=[dict(r) for r in rows],meaning='规则事件/候选次数，不是顾客人数、饮用次数或消费统计；撤销项已排除')
