"""Actual loopback UDP/HTTP and Controller tests. No cameras or hardware access."""
import copy
import json
import queue
import socket
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from actions import clean_frame
from control import REQUEST, REPLY, decode, encode, Lease
from service import Controller, ControlSocket
from source import Source
from store import Store
from test_learning import frame as synthetic_frame

class ControllerIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.store=Store(Path(self.tmp.name)/'candidate.sqlite')
        self.c=Controller(self.store);self.sid='12'*16;self.rid='34'*16
    def tearDown(self):self.store.close();self.tmp.cleanup()
    def enroll(self):
        crop=np.zeros((64,32,3),dtype=np.uint8);crop[:]=[20,60,220];crop[::3]=[10,30,110]
        for i in range(3):self.c.reid.observe(17,crop,time.monotonic()-1+i*.5)
        self.c.people[17]={'name':'#17','profile_id':None};self.c.stamp=time.monotonic()
        return self.c.request(self.sid,self.rid,{'op':'identity.name','args':{'track_id':17,'name':'Alan'}})
    def test_lease_expiry_and_malformed_refresh_revoke_trust(self):
        lease=Lease();status={'wireless':{'esp_online':True,'ack_age_s':0.,'session':self.sid,'esp_host':'127.0.0.1'}}
        lease.refresh(status,100.)
        self.assertTrue(lease.accepts(('127.0.0.1',37867),self.sid,101.))
        self.assertFalse(lease.accepts(('127.0.0.1',37867),self.sid,103.))
        self.assertFalse(lease.accepts(('127.0.0.1',12345),self.sid,101.))
        status['wireless']['session']='z'*32
        lease.refresh(status,101.)
        self.assertFalse(lease.accepts(('127.0.0.1',37867),self.sid,101.))

    def test_actual_algorithm_idempotency_zero_and_restart(self):
        first=self.enroll();self.assertTrue(first['ok'])
        repeat=self.c.request(self.sid,self.rid,{'op':'identity.name','args':{'track_id':17,'name':'Alan'}})
        self.assertEqual(first,repeat);self.assertEqual(self.store.rows('SELECT COUNT(*) FROM profiles')[0][0],1)
        conflict=self.c.request(self.sid,self.rid,{'op':'identity.delete','args':{'profile_id':first['result']['profile_id']}})
        self.assertEqual(conflict['status'],'request_id_conflict')
        zero=self.c.request(self.sid,'35'*16,{'op':'identity.name','args':{'track_id':17,'name':'0'}})
        self.assertTrue(zero['ok']);self.assertIsNone(self.c.people[17]['profile_id'])
        self.assertEqual(self.store.rows('SELECT COUNT(*) FROM profiles')[0][0],1)
        self.assertGreater(self.store.rows('SELECT COUNT(*) FROM identity_feedback')[0][0],0)
        restarted=Controller(self.store)
        self.assertEqual(restarted.request(self.sid,self.rid,{'op':'identity.name','args':{'track_id':17,'name':'Alan'}}),first)
    def test_rejected_mutation_is_ledgered_without_database_side_effect(self):
        self.c.stamp=time.monotonic()
        payload={'op':'action.rollback','args':{'version':9999}}
        first=self.c.request(self.sid,self.rid,payload)
        self.assertFalse(first['ok']);self.assertEqual(self.c.request(self.sid,self.rid,payload),first)
        self.assertEqual(self.store.rows('SELECT COUNT(*) FROM action_versions')[0][0],0)
        self.assertEqual(self.store.rows('SELECT COUNT(*) FROM control_requests')[0][0],1)
    def test_stale_identity_reject_is_not_applied(self):
        self.enroll();self.c.stamp=time.monotonic()-10
        response=self.c.request(self.sid,'36'*16,{'op':'identity.reject','args':{'track_id':17}})
        self.assertFalse(response['ok'])
        self.assertEqual(self.store.rows('SELECT COUNT(*) FROM identity_feedback')[0][0],0)
    def test_maximum_state_can_be_encoded_and_paginated(self):
        self.c.stamp=time.monotonic();self.c.error='x'*96
        self.c.people={4294967295-i:{'name':'左右镜像学习命名横屏竖屏','profile_id':9223372036854775807-i} for i in range(64)}
        self.c.action={'label':'左右镜像学习命名横屏竖屏开始学习','confidence':.9999999999999999,'status':'recognized','distance':.0000001234567}
        response=self.c.request(self.sid,self.rid,{'op':'state.get','args':{}})
        self.assertLessEqual(len(encode(REPLY,self.sid,self.rid,response,b'x'*32)),1200)
        self.assertGreater(response['result']['next_offset'],0)
        seen=set();offset=0
        for _ in range(20):
            page=self.c.request(self.sid,self.rid,{'op':'state.get','args':{'offset':offset}})
            self.assertLessEqual(len(encode(REPLY,self.sid,self.rid,page,b'x'*32)),1200)
            seen.update(p['track_id'] for p in page['result']['people'])
            offset=page['result']['next_offset']
            if not offset:break
        self.assertEqual(len(seen),64)
    def test_baseline_rule_zero_and_custom_sample_precedence(self):
        self.c.stamp=time.monotonic()
        def observation(t):
            f=synthetic_frame(t);f.update(baseline_valid=True,baseline_label='站立')
            return self.c.observe_frame(f)
        for i in range(10):result=observation(i*.2)
        self.assertEqual(result['status'],'baseline_rule')
        response=self.c.request(self.sid,'66'*16,{'op':'action.start','args':{'label':'0'}})
        self.assertTrue(response['ok']);self.assertEqual(response['status'],'rejected')
        self.assertEqual(self.c.state()['action']['label'],'识别中')
        self.assertEqual(self.store.rows('SELECT COUNT(*) FROM action_feedback')[0][0],1)
        for i in range(20):result=observation(10+i*.2)
        self.assertEqual(result['status'],'unknown')
        self.c.actions.start('Wave')
        for i in range(16):observation(20+i*.2)
        self.assertEqual(self.c.actions.stop()['status'],'needs_more_samples')
        for i in range(20):result=observation(30+i*.2)
        self.assertEqual(result['status'],'unknown')
        self.assertNotEqual(result['label'],'站立')

    def test_available_pretrained_model_actual_forward(self):
        model=Path(__file__).resolve().parent.parent/'models/osnet_x0_25_msmt17.onnx'
        if not model.exists():self.skipTest('optional pretrained model not included')
        c=Controller(self.store,str(model));self.assertIsNone(c.model_error)
        crop=np.zeros((128,64,3),dtype=np.uint8);crop[:]=[60,90,180]
        embedding=c.reid.feature(crop)
        self.assertEqual(embedding.shape,(512,));self.assertAlmostEqual(float(np.linalg.norm(embedding)),1.,places=5)
        self.assertTrue(c.reid.extractor.startswith('onnx:'))

    def test_actual_udp_authenticated_roundtrip_and_duplicate(self):
        self.enroll();stop=threading.Event();incoming=queue.Queue(16)
        real_socket=socket.socket
        class LoopbackOnlySocket(real_socket):
            def bind(self,addr):return super().bind(('127.0.0.1',addr[1]) if addr[0]=='' else addr)
        try:
            client=real_socket(socket.AF_INET,socket.SOCK_DGRAM);client.bind(('127.0.0.1',37867));client.settimeout(1)
        except OSError as exc:self.skipTest('loopback test port in use: '+str(exc))
        with patch('service.socket.socket',LoopbackOnlySocket):
            server=ControlSocket(b'x'*32,incoming,stop)
            server.authorize({'wireless':{'ack_age_s':0.,'esp_online':True,'session':self.sid,'esp_host':'127.0.0.1'}})
            server.start()
            def work():
                while not stop.is_set():
                    try:
                        addr,sid,rid,payload=incoming.get(timeout=.05)
                        server.outgoing.put((addr,sid,rid,self.c.request(sid,rid,payload)))
                    except queue.Empty:pass
            worker=threading.Thread(target=work,daemon=True);worker.start()
            try:
                deadline=time.monotonic()+1
                while server.error is None and not server.is_alive() and time.monotonic()<deadline:time.sleep(.01)
                time.sleep(.05)
                if server.error:self.fail(server.error)
                packet=encode(REQUEST,self.sid,'56'*16,{'op':'identity.rename','args':{'profile_id':1,'name':'Alan2'}},b'x'*32)
                responses=[]
                for _ in range(2):
                    client.sendto(packet,('127.0.0.1',37868));reply,addr=client.recvfrom(1201)
                    kind,sid,rid,response=decode(reply,b'x'*32)
                    self.assertEqual((kind,sid,rid),(REPLY,self.sid,'56'*16));self.assertTrue(response['ok']);responses.append(response)
                self.assertEqual(*responses)
                self.assertEqual(self.store.rows("SELECT COUNT(*) FROM control_requests WHERE id=?",('56'*16,))[0][0],1)
                client.settimeout(.15)
                tampered=bytearray(packet);tampered[-1]^=1;client.sendto(tampered,('127.0.0.1',37868))
                with self.assertRaises(socket.timeout):client.recvfrom(1201)
            finally:
                stop.set();server.join(1);worker.join(1);client.close()

class LocalHTTPIntegration(unittest.TestCase):
    def test_real_http_source_stale_deduplicate_crops_and_missing_hand(self):
        meta={'updated_at':time.time(),'active':True,'stale':False,'server_instance':'test-1','source_frame':1,'count':1,
              'persons':[{'track_id':17,'bbox':[30,20,220,450],'keypoints':[[80+(i%3)*30,40+(i//3)*50] for i in range(17)],'keypoint_confidence':[.9]*17}], 'hands':[]}
        status={'model':'tros-body','fps':9.7}
        image=np.full((480,640,3),100,dtype=np.uint8);ok,jpeg=cv2.imencode('.jpg',image);self.assertTrue(ok)
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path=='/status':data=json.dumps(status).encode()
                elif self.path=='/interaction':data=json.dumps(meta).encode()
                elif self.path=='/raw.jpg':data=jpeg.tobytes()
                else:self.send_error(404);return
                self.send_response(200);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
            def log_message(self,*args):pass
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
        try:
            src=Source()
            # Only this fixture redirects the already-constructed source. Keep
            # the production constructor's loopback/port allowlist unchanged.
            src.url='http://127.0.0.1:'+str(server.server_port)
            got,frame,raw=src.sample();self.assertEqual(got['fps'],9.7);self.assertEqual(frame['people'][0]['track_id'],17)
            cleaned=clean_frame(frame);self.assertEqual(len(cleaned['people'][0]['left_hand']),21)
            self.assertEqual(src.sample()[1],None)
            # Pin only the metadata clock for the crop contract; OS scheduling
            # contention must not make this independent HTTP/JPEG test flaky.
            stamp=time.time()
            with patch('source.time.time',return_value=stamp):
                self.assertEqual(src.crops(dict(raw,updated_at=stamp))[17].shape,(430,190,3))
            with patch('source.time.time',return_value=stamp+1):
                self.assertEqual(src.crops(dict(raw,updated_at=stamp)),{})
            meta.update(server_instance='test-2',updated_at=time.time());self.assertIsNotNone(src.sample()[1])
            meta['updated_at']=time.time()-2
            with self.assertRaises(ValueError):src.sample()
            with self.assertRaises(ValueError):Source('http://example.org:8080')
        finally:server.shutdown();server.server_close();t.join(1)

if __name__=='__main__':unittest.main()
