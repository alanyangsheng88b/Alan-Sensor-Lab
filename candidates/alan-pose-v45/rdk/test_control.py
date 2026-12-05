"""Actual protocol/controller tests. Synthetic fixtures are not identity acceptance."""
import hashlib
import hmac
import json
from pathlib import Path
import tempfile
import time
import unittest

from control import HEADER, Lease, REQUEST, decode, encode
from service import Controller
from source import Source
from store import Store

KEY, SID, RID = b'x'*32, 'a1'*16, 'b2'*16


class Wire(unittest.TestCase):
    def test_roundtrip_and_reject(self):
        b = encode(REQUEST, SID, RID, {'op': 'identity.name', 'args': {'track_id': 1, 'name': '小明'}}, KEY)
        self.assertEqual(decode(b, KEY)[3]['args']['name'], '小明')
        for n in range(len(b)):
            with self.assertRaises((ValueError, UnicodeError)):
                decode(b[:n], KEY)
        for offset in range(len(b)):
            c = bytearray(b)
            c[offset] ^= 1
            with self.assertRaises(ValueError):
                decode(c, KEY)
        with self.assertRaises(ValueError):
            encode(REQUEST, SID, RID, {'op': 'x'*1200}, KEY)

    def test_nonfinite_duplicate(self):
        for body in (b'{"op":"state.get","op":"action.stop"}', b'{"op":NaN}'):
            prefix = HEADER.pack(b'DGC4', 4, REQUEST, len(body), bytes.fromhex(SID), bytes.fromhex(RID))+body
            with self.assertRaises(ValueError):
                decode(prefix+hmac.digest(KEY, prefix, 'sha256'), KEY)

    def test_lease(self):
        l = Lease()
        status = {'wireless': {'esp_online': True, 'session': SID, 'ack_age_s': .3, 'esp_host': '127.0.0.2'}}
        l.refresh(status, 1)
        self.assertTrue(l.accepts(('127.0.0.2', 37867), SID, 2))
        for addr, sid, now in [(('127.0.0.3', 37867), SID, 2), (('127.0.0.2', 37866), SID, 2), (('127.0.0.2', 37867), RID, 2), (('127.0.0.2', 37867), SID, 4)]:
            self.assertFalse(l.accepts(addr, sid, now))
        l.refresh({'wireless': {}}, 2)
        self.assertFalse(l.accepts(('127.0.0.2', 37867), SID, 2))


class Transactions(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name)/'candidate.sqlite3'
        self.store = Store(self.db)
        self.c = Controller(self.store)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_retry_restart_conflict(self):
        # Actual dispatch mutates SQLite; persistent reply proves retries do not repeat it.
        def mutation(op, args):
            with self.store.transaction() as db:
                db.execute('INSERT INTO profiles(name,created) VALUES(?,?)', ('Alan', time.time()))
            return {'status': 'enrolled'}
        self.c.dispatch = mutation
        p = {'op': 'identity.name', 'args': {'track_id': 1, 'name': 'Alan'}}
        reply = self.c.request(SID, RID, p)
        self.assertEqual(reply, self.c.request(SID, RID, p))
        self.assertEqual(len(self.store.rows('SELECT * FROM profiles')), 1)
        self.store.close()
        self.store = Store(self.db)
        self.c = Controller(self.store)
        self.assertEqual(reply, self.c.request(SID, RID, p))
        self.assertEqual(self.c.request(SID, RID, {'op': 'action.stop'})['status'], 'request_id_conflict')
        self.assertEqual(len(self.store.rows('SELECT * FROM profiles')), 1)

    def test_failure_atomic_and_stale(self):
        def mutation(op, args):
            with self.store.transaction() as db:
                db.execute('INSERT INTO profiles(name,created) VALUES(?,?)', ('Alan', time.time()))
            raise ValueError('failure after mutation')
        self.c.dispatch = mutation
        self.assertFalse(self.c.request(SID, RID, {'op': 'action.start'})['ok'])
        self.assertEqual(len(self.store.rows('SELECT * FROM profiles')), 0)
        c = Controller(self.store)
        self.assertFalse(c.request(SID, 'c3'*16, {'op': 'identity.name', 'args': {'track_id': 1, 'name': 'Alan'}})['ok'])
        self.assertFalse(c.state()['source_fresh'])
        self.assertEqual(self.store.db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')

    def test_state_size(self):
        self.c.stamp = time.monotonic()
        self.c.people = {i: {'name': '小明'*6, 'profile_id': i} for i in range(64)}
        p = self.c.request(SID, RID, {'op': 'state.get'})
        from control import REPLY
        self.assertLessEqual(len(encode(REPLY, SID, RID, p, KEY)), 1200)
        self.assertEqual(p['result']['truncated'], 60)


class NativeSource(unittest.TestCase):
    def test_body_hand_adapter_and_stale(self):
        s = Source()
        p = {'track_id': 1, 'keypoints': [[100+i*7, 100+i*7] for i in range(19)], 'keypoint_confidence': [.9]*19}
        meta = {'active': True, 'stale': False, 'updated_at': time.time(), 'source_frame': 1, 'persons': [p], 'hands': [], 'count': 1, 'server_instance': 'a'}
        s.get = lambda path: {'model': 'tros-body'} if path == '/status' else meta
        _, frame, _ = s.sample()
        self.assertEqual(len(frame['people'][0]['body']), 17)
        self.assertEqual(frame['people'][0]['left_hand'], [])
        self.assertIsNone(s.sample()[1])
        meta['updated_at'] -= 2
        with self.assertRaises(ValueError):
            s.sample()


if __name__ == '__main__':
    unittest.main()
