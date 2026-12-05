"""Bounded durable business queue. No socket, key or inference ownership here."""
import json
import time
from control import request_digest
from store import dumps

class ReliableJobs:
    def __init__(self, store):
        self.store = store
        with store.transaction() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS reliable_jobs(
                id TEXT PRIMARY KEY, digest TEXT NOT NULL, payload TEXT NOT NULL,
                target TEXT, response TEXT NOT NULL, done INTEGER NOT NULL,
                created REAL NOT NULL, updated REAL NOT NULL)''')
            # Never replay a volatile scene/track binding into a different process.
            response = dumps(dict(ok=False, status='interrupted', final=True,
                                  result={'reason':'service_restarted; submit again after checking scene'}))
            db.execute('UPDATE reliable_jobs SET response=?,done=1,updated=? WHERE done=0', (response,time.time()))

    def lookup(self, rid):
        rows = self.store.rows('SELECT response FROM reliable_jobs WHERE id=?', (rid,))
        return json.loads(rows[0]['response']) if rows else dict(ok=False,status='not_found',final=True,result={})

    def accept(self, rid, payload, target=None):
        if not isinstance(rid,str) or len(rid)!=32:
            raise ValueError('invalid request_id')
        bytes.fromhex(rid)
        digest = request_digest(payload)
        now = time.time()
        with self.store.transaction() as db:
            row = db.execute('SELECT digest,response FROM reliable_jobs WHERE id=?',(rid,)).fetchone()
            if row:
                if row['digest']!=digest:
                    return dict(ok=False,status='request_id_conflict',final=True,result={})
                return json.loads(row['response'])
            # A bounded queue refuses new work rather than silently losing it.
            if db.execute('SELECT COUNT(*) FROM reliable_jobs WHERE done=0').fetchone()[0]>=16:
                return dict(ok=False,status='busy',final=True,result={})
            response = dict(ok=True,status='accepted',final=False,result={})
            db.execute('INSERT INTO reliable_jobs VALUES(?,?,?,?,?,?,?,?)',
                       (rid,digest,dumps(payload),dumps(target),dumps(response),0,now,now))
            # Keep terminal results indefinitely up to fixed capacity; refuse rather
            # than silently expire an ID and execute its old retry again.
            if db.execute('SELECT COUNT(*) FROM reliable_jobs').fetchone()[0]>16384:
                raise ValueError('request ledger full; archive explicitly')
            return response

    def pending(self):
        return self.store.rows('SELECT * FROM reliable_jobs WHERE done=0 ORDER BY created,id LIMIT 16')

    def finish(self, rid, response, done=True):
        response = dict(response,final=done)
        self.store.db.execute('UPDATE reliable_jobs SET response=?,done=?,updated=? WHERE id=?',
                              (dumps(response),int(done),time.time(),rid))
        return response
