import copy,hashlib,hmac,json,math,struct,threading,time,unittest,zlib
from pathlib import Path
from pose.engine import Engine
from pose.adapter import transport_people,PALM_INDICES
from pose.protocol import encode,decode,HEADER,CAPACITY
from pose.test_pose import person
from scripts.pose_wireless import PosePublisher

def hand(p,side,confidence=False):
    wrist=p['keypoints'][9 if side==0 else 10]
    xy=[[wrist[0]+(i%4)*2,wrist[1]-(i//4)*2] for i in range(21)]
    return {'hand_id':300+side,'person_id':999,'keypoints':xy,'keypoint_confidence':[.8]*21 if confidence else [],'bbox':[wrist[0]-10,wrist[1]-20,wrist[0]+20,wrist[1]+20]}

class V3(unittest.TestCase):
    key=b'x'*32;session='12'*16
    def state(self,n=1):
        p=[person(i+1) for i in range(n)]
        return Engine().update(p,[],640,480,n,1)
    def test_real_model_data_preserved_and_palm_algorithm(self):
        p=person();hands=[hand(p,0),hand(p,1,True)];original=copy.deepcopy((p,hands));e=Engine();s=e.update([p],hands,640,480,1,1)
        self.assertEqual((p,hands),original);self.assertEqual(len(s['people'][0]['left_hand']['points']),21);self.assertEqual(len(s['people'][0]['right_hand']['points']),21)
        points=transport_people(s)[0]['points'];self.assertEqual(len(points),19)
        for side in [0,1]:
            expected=[sum(hands[side]['keypoints'][i][k] for i in PALM_INDICES)/5/(640 if k==0 else 480) for k in [0,1]]
            self.assertEqual(list(points[17+side][:2]),expected);self.assertNotEqual(points[17+side][:2],(p['keypoints'][9+side][0]/640,p['keypoints'][9+side][1]/480))
        self.assertIsNone(points[17][2]);self.assertTrue(points[17][3]);self.assertEqual(points[18][2],.8)
        b=encode(transport_people(s),1,'unknown',False,self.session,1,1,self.key)[0]
        d=decode(b,self.session,self.key);self.assertEqual(d['records'][0]['points'][17][2:],(0,1));self.assertEqual(d['records'][0]['points'][18][3],3)
        self.assertEqual(len(e.tracks[1]['hand_history'][0][1]['points']),21)
    def test_missing_ambiguous_never_wrist_substitution(self):
        p=person();h=hand(p,0);s=Engine().update([p,person(2)],[h],640,480,2,1)
        self.assertEqual(s['hands'],[])
        for b in transport_people(s):self.assertEqual(b['points'][17:],[(0.,0.,None,False)]*2)
        s=Engine().update([p],[],640,480,1,1);self.assertFalse(transport_people(s)[0]['points'][17][3])
    def test_dynamic_counts_pages_capacity_and_total(self):
        for n in [0,1,3,11,32,64,96]:
            s=self.state(n);all_people=transport_people(s);self.assertEqual(len(all_people),n)
            chosen=all_people[:CAPACITY];packets=encode(chosen,n,'unknown',False,self.session,1,1,self.key,n)
            records=[]
            for b in packets:
                self.assertLessEqual(len(b),1200);d=decode(b,self.session,self.key);self.assertEqual(d['total'],n);self.assertEqual(d['source'],n);records.extend(d['records'])
            self.assertEqual(len(records),min(n,64));self.assertTrue(all(len(p['points'])==19 for p in records))
        with self.assertRaises(ValueError):encode(all_people,96,'unknown',False,self.session,1,1,self.key)
    def test_corruption_versions_and_flags(self):
        b=encode(transport_people(self.state()),1,'unknown',False,self.session,1,1,self.key)[0]
        for n in [0,48,84,len(b)-1]:
            with self.assertRaises(ValueError):decode(b[:n],self.session,self.key)
        for off,value in [(4,2),(48,8),(58,4)]:
            bad=bytearray(b);bad[off]=value;bad[-36:-32]=struct.pack('<I',zlib.crc32(bad[:-36]));bad[-32:]=hmac.new(self.key,bad[:-32],hashlib.sha256).digest()
            with self.assertRaises(ValueError):decode(bad,self.session,self.key)
        bad=bytearray(b);bad[57]^=1
        with self.assertRaises(ValueError):decode(bad,self.session,self.key)
        with self.assertRaises(ValueError):decode(b,'13'*16,self.key)
    def test_sender_byte_budget_and_no_business_ten_limit(self):
        class Pipeline:pass
        p=Pipeline();p.cv=threading.Condition();p.model_name='tros-body';pub=PosePublisher();emitted=0;frames=0
        for i in range(120):
            p.interaction_meta={'updated_at':time.time(),'source_frame':str(i),'persons':[person(j) for j in range(96)],'hands':[]}
            packets=pub.packets(p,96,self.session,self.key,1+i*.11)
            if packets:
                frames+=1;self.assertEqual(decode(packets[0],self.session,self.key)['total'],96)
                self.assertEqual(decode(packets[0],self.session,self.key)['count'],64)
            emitted+=sum(map(len,packets))
        self.assertLessEqual(emitted,64000*119*.11+16464);self.assertGreater(pub.stats['budget_drops'],0);self.assertEqual(pub.stats['truncated_targets'],32);self.assertGreater(frames,10)

if __name__=='__main__':unittest.main()
