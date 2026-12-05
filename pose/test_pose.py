import copy,hmac,hashlib,json,math,struct,unittest,zlib
from pathlib import Path
from pose.engine import Engine,turns
from pose.protocol import encode,decode


def person(tid=1,dx=0,dy=0):
    xy=[[.5,.12],[.48,.11],[.52,.11],[.45,.13],[.55,.13],[.42,.3],[.58,.3],[.4,.43],[.6,.43],[.4,.54],[.6,.54],[.45,.56],[.55,.56],[.45,.74],[.55,.74],[.45,.92],[.55,.92],[.5,.25],[.5,.57]]
    return {'track_id':tid,'keypoints':[[(x+dx)*640,(y+dy)*480] for x,y in xy],'keypoint_confidence':[.9]*19}

def run(engine,fn,seconds=4,total=1):
    result=None
    for i in range(int(seconds*10)+1):result=engine.update(fn(i/10),[],640,480,total,i/10+1)
    return result

class Rules(unittest.TestCase):
    def test_stand_still_group_not_empty(self):
        e=Engine();r=run(e,lambda t:[person()],6)
        self.assertIn('stand',r['people'][0]['labels']);self.assertIn('still',r['people'][0]['labels']);self.assertFalse(r['group']['active'])
        r=run(Engine(),lambda t:[person(),person(2,.1)],6,total=2);self.assertTrue(r['group']['active']);self.assertEqual(r['group']['participants'],2)
        r=run(Engine(),lambda t:[person(),person(2,.1)],6,total=3);self.assertFalse(r['group']['active'])
        r=run(Engine(),lambda t:[],6,total=0);self.assertFalse(r['group']['active']);self.assertFalse(r['valid'])
    def test_raise_both_distinct(self):
        def one(t):
            p=person();p['keypoints'][9][1]=80;return [p]
        r=run(Engine(),one,1);self.assertIn('raise',r['people'][0]['labels']);self.assertNotIn('both_raised',r['people'][0]['labels'])
        def both(t):
            p=one(t)[0];p['keypoints'][10][1]=80;return [p]
        r=run(Engine(),both,1);self.assertIn('both_raised',r['people'][0]['labels']);self.assertNotIn('raise',r['people'][0]['labels'])
    def test_unknown_confidence_and_gap(self):
        e=Engine();run(e,lambda t:[person()],3)
        r=e.update([],[],640,480,1,5);self.assertEqual(r['people'],[]);self.assertFalse(r['valid'])
        p=person();p['keypoint_confidence']=[0]*19
        r=e.update([p],[],640,480,1,5.1);self.assertEqual(r['main'],'unknown')
    def test_limits(self):
        r=run(Engine(),lambda t:[person(i) for i in range(15)],1,total=15)
        self.assertEqual(r['total'],15);self.assertEqual(len(r['people']),15);self.assertTrue(all(len(p['points'])==17 for p in r['people']))
    def test_wave_and_no_single_pose_jump_or_dance(self):
        def wave(t):
            p=person();p['keypoints'][9]=[320+80*math.sin(t*math.pi*4),80];return [p]
        r=run(Engine(),wave,2);self.assertIn('wave',r['people'][0]['labels'])
        r=run(Engine(),lambda t:[person()],4);self.assertNotIn('jump',r['people'][0]['labels']);self.assertNotIn('dance_candidate',r['people'][0]['labels'])
    def test_jump_process_rejects_one_frame_spike(self):
        for upframes,expected in [(1,False),(3,True)]:
            e=Engine();labels=[]
            for i in range(20):
                p=person(dy=-.08 if 10<=i<10+upframes else 0)
                r=e.update([p],[],640,480,1,1+i/10)
                labels.extend(r['people'][0]['labels'])
            self.assertEqual('jump' in labels,expected)
    def test_squat_walk_dance_rules(self):
        def squat(t):
            p=person()
            if t>=1:
                p['keypoints'][11]=[.4*640,.7*480];p['keypoints'][12]=[.6*640,.7*480]
                p['keypoints'][13]=[.6*640,.78*480];p['keypoints'][14]=[.4*640,.78*480]
            return [p]
        r=run(Engine(),squat,2);self.assertIn('squat',r['people'][0]['labels'])
        def walking(t):
            p=person(dx=t*.04);p['keypoints'][15][0]+=30*math.sin(t*8);p['keypoints'][16][0]-=30*math.sin(t*8);return [p]
        r=run(Engine(),walking,3);self.assertIn('walk',r['people'][0]['labels'])
        def dancing(t):
            p=person()
            for i in [7,8,9,10,13,14]:p['keypoints'][i][0]+=30*math.sin(t*10+i)
            return [p]
        r=run(Engine(),dancing,4);self.assertIn('dance_candidate',r['people'][0]['labels'])
    def test_confirmation_is_continuous(self):
        e=Engine();out=[]
        for i in range(12):
            p=person()
            if i%2==0:p['keypoints'][9][1]=80
            r=e.update([p],[],640,480,1,1+i/10);out.extend(r['people'][0]['labels'])
        self.assertNotIn('raise',out)
    def test_missing_hand_confidence_and_ambiguity(self):
        e=Engine();p=person();h={'keypoints':[[256,259]]*21,'keypoint_confidence':[]}
        r=e.update([p],[h],640,480,1,1);self.assertEqual(len(r['hands']),1);self.assertIsNone(r['hands'][0]['points'][0][2])
        h['keypoint_confidence']=[.9]*21
        r=e.update([p],[h],640,480,1,1.1);self.assertEqual(len(r['hands']),1);self.assertEqual(r['hands'][0]['side'],0)
        r=e.update([p,person(2)],[h],640,480,2,1.2);self.assertEqual(r['hands'],[])

if __name__=='__main__':unittest.main()
