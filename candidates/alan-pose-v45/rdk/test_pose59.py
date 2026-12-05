"""Real codec, authenticator, paging and budget tests; no hardware/network writes."""
import copy
import hashlib
import hmac
import struct
import time
import unittest
from unittest.mock import patch
from pose59 import HEADER,build,decode,assemble,PoseSender

KEY=b'k'*32;SESSION='12'*16


def scene(count=1,fid=1):
    return {'timestamp':time.time(),'source_frame':fid,'people':[
        {'track_id':i+1,'body':[[.1,.2,.9]]*17,'left_hand':[[.3,.4,None]]*21,
         'right_hand':[[.5,.6,.8]]*21} for i in range(count)]}


def status(v3=0):
    return {'wireless':{'pose':{'bytes':v3},'esp_online':True,'ack_age_s':0.,'session':SESSION}}


class Protocol59Tests(unittest.TestCase):
    def test_invalid_outside_coordinates_do_not_poison_valid_body(self):
        frame=scene();frame['people'][0]['left_hand'][2]=[1.2,-.1,0.]
        hand=assemble(build(frame,SESSION,1,KEY)['hands']['parts'],SESSION,KEY)
        self.assertEqual(hand['records'][0]['points'][2],(0,0,0,0))
    def test_multiperson_paging_sizes_and_unknown_hands(self):
        frame=scene(64);plan=build(frame,SESSION,17,KEY)
        self.assertEqual(HEADER.size,48)
        self.assertEqual(len(plan['body']['parts']),7);self.assertEqual(len(plan['hands']['parts']),16)
        self.assertTrue(all(len(p)<=1200 for p in plan['body']['parts']+plan['hands']['parts']))
        b=assemble(plan['body']['parts'][::-1],SESSION,KEY);h=assemble(plan['hands']['parts'][::-1],SESSION,KEY)
        self.assertEqual(b['seq'],h['seq']);self.assertEqual(len(b['records'][0]['points']),17)
        pts=h['records'][0]['points'];self.assertEqual(len(pts),42)
        self.assertEqual(pts[0][2:],(0,1));self.assertEqual(pts[21][3],3)
        self.assertEqual(len(b['records']),64);self.assertEqual(len(h['records']),64)
    def test_missing_is_flag_zero_and_no_raw_hand_association_invention(self):
        frame=scene();frame['people'][0]['left_hand']=[];frame['people'][0]['right_hand']=[None]*21
        frame['raw_hands']=[{'keypoints':[[99,99]]*21}]
        plan=build(frame,SESSION,1,KEY)
        self.assertEqual(plan['hands']['source'],0);self.assertEqual(plan['hands']['count'],0)
        frame['people'][0]['right_hand'][0]=[.5,.6,None]
        pts=assemble(build(frame,SESSION,2,KEY)['hands']['parts'],SESSION,KEY)['records'][0]['points']
        self.assertEqual(pts[0],(0,0,0,0));self.assertEqual(pts[21][3],1)
    def test_hmac_crc_session_and_length_rejected(self):
        p=bytearray(build(scene(),SESSION,1,KEY)['body']['parts'][0]);p[50]^=1
        with self.assertRaisesRegex(ValueError,'HMAC'):decode(p,SESSION,KEY)
        p[-32:]=hmac.new(KEY,p[:-32],hashlib.sha256).digest()
        with self.assertRaisesRegex(ValueError,'CRC'):decode(p,SESSION,KEY)
        valid=build(scene(),SESSION,1,KEY)['body']['parts'][0]
        with self.assertRaisesRegex(ValueError,'session'):decode(valid,'13'*16,KEY)
        with self.assertRaises(ValueError):decode(valid[:-1],SESSION,KEY)
    def test_hand_packet_loss_does_not_block_body_and_stale_rejected(self):
        plan=build(scene(13),SESSION,18,KEY)
        self.assertEqual(len(assemble(plan['body']['parts'],SESSION,KEY)['records']),13)
        with self.assertRaisesRegex(ValueError,'incomplete'):assemble(plan['hands']['parts'][:-1],SESSION,KEY)
        b=decode(plan['body']['parts'][0],SESSION,KEY)
        with self.assertRaisesRegex(ValueError,'stale'):assemble(plan['body']['parts'],SESSION,KEY,b['timestamp_ms']+601)
        other=build(scene(13),SESSION,19,KEY)
        with self.assertRaisesRegex(ValueError,'mixed'):assemble([plan['body']['parts'][0],other['body']['parts'][1]],SESSION,KEY)
    def test_capacity_and_hand_rotation_report_actual_source(self):
        plan=build(scene(70),SESSION,1,KEY,hand_limit=4,hand_offset=7)
        self.assertEqual(plan['body']['source'],70);self.assertEqual(plan['body']['count'],64)
        self.assertEqual(plan['truncated_targets'],6)
        self.assertEqual(plan['hands']['source'],70);self.assertEqual(plan['hands']['count'],4)
        hands=assemble(plan['hands']['parts'],SESSION,KEY)
        self.assertEqual(hands['records'][0]['track_id'],8)
    def test_duplicate_and_invalid_points_rejected(self):
        f=scene(2);f['people'][1]['track_id']=1
        with self.assertRaises(ValueError):build(f,SESSION,1,KEY)
        f=scene();f['people'][0]['body'][0]=[2.,.5,.8]
        with self.assertRaises(ValueError):build(f,SESSION,1,KEY)


class Budget59Tests(unittest.TestCase):
    def ready(self,budget=64000):
        s=PoseSender(KEY,budget=budget);self.assertEqual(s.update(status(),scene(),0)['status'],'accounting_warmup');return s
    def test_shadow_never_sends_and_charges_v3_delta(self):
        class Sock:
            def sendto(self,*args):raise AssertionError('shadow must not send')
        sender=PoseSender(KEY,Sock(),('127.0.0.1',1),budget=64000)
        sender.update(status(),scene(),0)
        plan=sender.update(status(63500),scene(2),1)
        self.assertEqual(plan['status'],'shadow_plan');self.assertEqual(sender.stats['bytes'],0)
        self.assertLessEqual(plan['stats']['combined_observed_bytes'],64000)
        self.assertGreater(plan['body']['count'],0);self.assertEqual(plan['hands']['count'],0)
        self.assertGreater(sender.stats['budgetdrops'],0)
    def test_body_budget_drop_and_external_burst_report(self):
        sender=self.ready();plan=sender.update(status(65000),scene(64),1)
        self.assertEqual(plan['status'],'body_budget_drop');self.assertGreater(sender.stats['external_overruns'],0)
        self.assertEqual(sender.stats['planned_bytes'],0)
    def test_explicit_emit_and_no_duplicate_source(self):
        class Sock:
            def __init__(self):self.packets=[]
            def sendto(self,part,target):self.packets.append((part,target));return len(part)
        sock=Sock();s=PoseSender(KEY,sock,('127.0.0.1',37865));s.update(status(),scene(),0)
        frame=scene();plan=s.update(status(),frame,1,emit=True)
        self.assertEqual(plan['status'],'sent');self.assertEqual(len(sock.packets),plan['packets'])
        self.assertEqual(s.stats['bytes'],plan['bytes']);self.assertEqual(s.update(status(),frame,1.1)['status'],'duplicate_source')
    def test_stale_and_offline_and_missing_counter(self):
        sender=self.ready();frame=scene();frame['timestamp']-=1
        self.assertEqual(sender.update(status(),frame,1)['status'],'stale_source')
        state=status();state['wireless']['esp_online']=False
        self.assertEqual(sender.update(state,scene(),1.1)['status'],'offline_or_no_frame')
        self.assertEqual(sender.update({'wireless':{}},scene(),1.2)['status'],'v3_accounting_required')
        with self.assertRaises(ValueError):sender.update(status(),scene(),1.3,emit=True)
