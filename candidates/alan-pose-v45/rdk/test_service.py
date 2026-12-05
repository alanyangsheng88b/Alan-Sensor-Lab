"""V4.6 failure-injection and real loopback UDP; fixtures aren't identity accuracy."""
import json
from pathlib import Path
import queue
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import numpy as np
from control import REQUEST, decode, encode
from service import Controller, ControlSocket
from store import Store

SID,RID,KEY='11'*16,'22'*16,b'K'*32

class ReliableControl(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'test.sqlite'
        self.store=Store(self.path);self.c=Controller(self.store)
    def tearDown(self):
        self.store.close();self.tmp.cleanup()
    def ready(self):
        self.c.stamp=time.monotonic();self.c.people[7]=dict(name='#7',profile_id=None)
        self.c.bind_visible({7},'source-a')
        crop=np.zeros((64,32,3),np.uint8);crop[:]=[20,60,220];crop[::3]=[10,30,110]
        for i in range(3):self.c.reid.observe(7,crop,time.monotonic()-1+i*.5)
        return {'op':'identity.name','args':{'track_id':7,'name':'王晓岚','target':self.c.targets[7]['token']}}
    def test_lost_accept_final_cross_session_retry_and_restart(self):
        p=self.ready();first=self.c.submit(SID,RID,p)
        self.assertEqual(first['status'],'accepted');self.assertFalse(first['final'])
        self.assertEqual(first,self.c.submit(SID,RID,p))  # accept ACK lost
        self.assertEqual(len(self.c.jobs.pending()),1)
        self.c.advance();saved=self.c.jobs.lookup(RID)
        self.assertTrue(saved['final']);self.assertTrue(saved['ok']);self.assertEqual(saved['status'],'enrolled')
        self.assertEqual(saved,self.c.submit('33'*16,RID,p)) # final ACK lost + new lease
        self.store.close();self.store=Store(self.path);self.c=Controller(self.store)
        self.assertEqual(saved,self.c.submit('44'*16,RID,p))
        self.assertEqual(self.store.rows('SELECT COUNT(*) FROM profiles')[0][0],1)
        self.assertEqual(saved,self.c.submit(SID,'55'*16,{'op':'request.get','args':{'request_id':RID}}))
    def test_collecting_not_timeout_then_target_reuse_refused(self):
        p=self.ready();self.c.reid.tracks.clear()
        self.c.submit(SID,RID,p);self.c.advance()
        self.assertEqual(self.c.jobs.lookup(RID)['status'],'collecting_features')
        self.assertFalse(self.c.jobs.lookup(RID)['final'])
        self.c.bind_visible(set(),'source-a');self.c.bind_visible({7},'source-a')
        self.c.advance();final=self.c.jobs.lookup(RID)
        self.assertFalse(final['ok']);self.assertIn('target_changed',final['result']['reason'])
        self.assertEqual(self.store.rows('SELECT COUNT(*) FROM profiles')[0][0],0)
    def test_wrong_target_and_restart_pending_do_not_enroll(self):
        p=self.ready();p['args']['target']='stale-selection'
        self.c.submit(SID,RID,p);self.c.advance()
        self.assertFalse(self.c.jobs.lookup(RID)['ok'])
        p=self.ready();self.c.submit(SID,'66'*16,p)
        self.store.close();self.store=Store(self.path);self.c=Controller(self.store)
        self.assertEqual(self.c.jobs.lookup('66'*16)['status'],'interrupted')
        self.c.advance();self.assertEqual(self.store.rows('SELECT COUNT(*) FROM profiles')[0][0],0)
    def test_conflict_and_unicode(self):
        p=self.ready();self.c.submit(SID,RID,p)
        p['args']['name']='新名字'
        self.assertEqual(self.c.submit(SID,RID,p)['status'],'request_id_conflict')
        self.c.advance();self.assertEqual(self.c.jobs.lookup(RID)['result']['name'],'王晓岚')
    def test_atomic_failure_undoes_profile_and_memory(self):
        p=self.ready();self.c.submit(SID,RID,p)
        original=self.c.jobs.finish
        def failing(*args,**kwargs):
            import sqlite3
            raise sqlite3.OperationalError('disk full')
        self.c.jobs.finish=failing;self.c.advance()
        self.assertEqual(self.store.rows('SELECT COUNT(*) FROM profiles')[0][0],0)
        self.assertIsNone(self.c.reid.tracks['7']['profile_id'])
        self.assertFalse(self.c.jobs.lookup(RID)['final'])
        self.c.jobs.finish=original;self.c.advance()
        self.assertEqual(self.store.rows('SELECT COUNT(*) FROM profiles')[0][0],1)
    def test_negative_feedback_exactly_once(self):
        p=self.ready();self.c.submit(SID,RID,p);self.c.advance()
        p['op']='identity.reject';p['args'].pop('name');rid='77'*16
        self.c.submit(SID,rid,p);self.c.advance()
        count=self.store.rows('SELECT COUNT(*) FROM identity_feedback')[0][0]
        self.assertGreater(count,0)
        self.c.submit('88'*16,rid,p);self.c.advance()
        self.assertEqual(count,self.store.rows('SELECT COUNT(*) FROM identity_feedback')[0][0])
        self.assertEqual(self.store.rows('SELECT COUNT(*) FROM profiles')[0][0],1)
    def test_queue_limit_and_unknown_query(self):
        p={'op':'action.stop'}
        for i in range(16):self.assertEqual(self.c.submit(SID,f'{i:032x}',p)['status'],'accepted')
        self.assertEqual(self.c.submit(SID,'ff'*16,p)['status'],'busy')
        self.assertEqual(self.c.jobs.lookup('ee'*16)['status'],'not_found')
    def test_target_expiry_and_unknown_name_never_inherits_old_name(self):
        p=self.ready();self.c.people[7].update(name='旧档案',profile_id=42)
        self.c.bind_visible({7},'source-a',now=time.monotonic()+2)
        self.assertEqual(self.c.people[7]['name'],'#7')
        self.assertNotEqual(p['args']['target'],self.c.targets[7]['token'])
        p['args']['target']=self.c.targets[7]['token']
        self.c.targets[7]['seen']=time.monotonic()-2
        self.c.submit(SID,RID,p);self.c.advance()
        self.assertFalse(self.c.jobs.lookup(RID)['ok'])
        self.assertEqual(self.store.rows('SELECT COUNT(*) FROM profiles')[0][0],0)
    def test_final_result_not_visible_before_atomic_commit(self):
        p=self.ready();self.c.submit(SID,RID,p)
        entered,resume,queried=threading.Event(),threading.Event(),threading.Event()
        original=self.c.dispatch;results=[]
        def dispatch(op,args):
            result=original(op,args);entered.set();resume.wait(2);return result
        self.c.dispatch=dispatch
        worker=threading.Thread(target=self.c.advance);worker.start();self.assertTrue(entered.wait(1))
        def query():results.append(self.c.jobs.lookup(RID));queried.set()
        reader=threading.Thread(target=query);reader.start()
        self.assertFalse(queried.wait(.05))
        resume.set();worker.join(2);reader.join(2)
        self.assertTrue(queried.is_set());self.assertTrue(results[0]['final']);self.assertEqual(results[0]['status'],'enrolled')
    def test_failure_after_ledger_write_rolls_back_entire_commit(self):
        p=self.ready();self.c.submit(SID,RID,p);original=self.c.jobs.finish
        def fail_after_write(*args,**kwargs):
            import sqlite3
            original(*args,**kwargs)
            raise sqlite3.OperationalError('simulated commit failure')
        self.c.jobs.finish=fail_after_write;self.c.advance()
        self.assertEqual(self.store.rows('SELECT COUNT(*) FROM profiles')[0][0],0)
        self.assertEqual(self.c.jobs.lookup(RID)['status'],'accepted')
        self.assertIsNone(self.c.reid.tracks['7']['profile_id'])
    def test_unexpected_processing_failure_rolls_back_memory_and_sqlite(self):
        p=self.ready();self.c.submit(SID,RID,p);original=self.c.dispatch
        def crash(op,args):
            original(op,args)
            raise RuntimeError('injected model failure')
        self.c.dispatch=crash;self.c.advance()
        self.assertEqual(self.c.jobs.lookup(RID)['status'],'processing_failed')
        self.assertEqual(self.store.rows('SELECT COUNT(*) FROM profiles')[0][0],0)
        self.assertIsNone(self.c.reid.tracks['7']['profile_id'])
    def test_real_udp_accept_while_vision_worker_is_not_running(self):
        p=self.ready();stop=threading.Event()
        server=ControlSocket(KEY,queue.Queue(16),stop,handler=self.c.submit)
        server.authorize({'wireless':{'esp_online':True,'ack_age_s':0,'session':SID,'esp_host':'127.0.0.1'}})
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as client:
            client.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);client.bind(('127.0.0.1',37867));client.settimeout(1)
            server.start();time.sleep(.08)
            try:
                start=time.monotonic()
                for _ in range(4):  # four duplicate datagrams cannot grow worker backlog
                    client.sendto(encode(REQUEST,SID,RID,p,KEY),('127.0.0.1',37868))
                    response=decode(client.recvfrom(1200)[0],KEY)[3]
                    self.assertEqual(response['status'],'accepted')
                self.assertLess(time.monotonic()-start,1)
                self.assertEqual(len(self.c.jobs.pending()),1)
                self.assertEqual(self.store.rows('SELECT COUNT(*) FROM profiles')[0][0],0)
                self.c.advance()
                query={'op':'request.get','args':{'request_id':RID}}
                client.sendto(encode(REQUEST,SID,'99'*16,query,KEY),('127.0.0.1',37868))
                final=decode(client.recvfrom(1200)[0],KEY)[3]
                self.assertTrue(final['final']);self.assertEqual(final['status'],'enrolled')
            finally:stop.set();server.join(2)

if __name__=='__main__':unittest.main()
