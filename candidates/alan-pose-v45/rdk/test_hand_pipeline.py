"""Synthetic input through actual Source/Engine/codec; no identity/physical claims."""
import copy
import time
import unittest
from source import Source
from pose59 import build,assemble


def person(tid=7,shift=0):
    points=[[300+shift,220] for _ in range(17)]
    points[9]=[200+shift,240];points[10]=[400+shift,240]
    return {'track_id':tid,'keypoints':points,'keypoint_confidence':[.9]*17}


def hand(x=200,unknown=True):
    # Original finite source coordinates, fingers vary rather than fabricated wrist copies.
    return {'hand_id':4,'keypoints':[[x+i%5,240+i//5] for i in range(21)],
            'keypoint_confidence':[None]*21 if unknown else [.8]*21}


class HandPipeline(unittest.TestCase):
    def sample(self,persons,hands):
        source=Source();meta={'updated_at':time.time(),'source_frame':'frame1','server_instance':'one',
            'active':True,'stale':False,'persons':persons,'hands':hands,'count':len(persons)}
        source.get=lambda path: {'model':'tros-body'} if path=='/status' else copy.deepcopy(meta)
        return source.sample()[1]

    def test_late_same_frame_revision_is_processed_once(self):
        source=Source();meta={'updated_at':time.time(),'source_frame':'one','source_revision':0,'server_instance':'one',
            'active':True,'stale':False,'persons':[person()],'hands':[],'count':1}
        source.get=lambda path:{'model':'tros-body'} if path=='/status' else copy.deepcopy(meta)
        self.assertEqual(source.sample()[1]['hand_counts']['associated'],0)
        self.assertIsNone(source.sample()[1])
        meta['source_revision']=1;meta['hands']=[hand()]
        self.assertEqual(source.sample()[1]['hand_counts']['associated'],1)
        self.assertIsNone(source.sample()[1])

    def test_actual_engine_to_source_to_wire_preserves_unknown_and_laterality(self):
        frame=self.sample([person()],[hand(),hand(400,False)])
        self.assertEqual(frame['hand_counts'],{'raw':2,'associated':2,'left':1,'right':1})
        left=frame['people'][0]['left_hand'];right=frame['people'][0]['right_hand']
        self.assertEqual(len(left),21);self.assertEqual(len(right),21)
        self.assertIsNone(left[0][2]);self.assertAlmostEqual(left[7][0],202/640)
        key=b'K'*32;sid='12'*16
        plan=build(frame,sid,1,key);decoded=assemble(plan['hands']['parts'],sid,key)
        pts=decoded['records'][0]['points']
        self.assertEqual(pts[0][3],1);self.assertEqual(pts[21][3],3)

    def test_invalid_mcp_does_not_drop_remaining_hand_or_invent_coordinate(self):
        h=hand();h['keypoints'][5]=[670,-3]
        frame=self.sample([person()],[h]);points=frame['people'][0]['left_hand']
        self.assertEqual(frame['hand_counts']['associated'],1)
        self.assertEqual(points[5],[670/640,-3/480,None,False])
        self.assertTrue(points[6][3])
        key=b'K'*32;sid='12'*16
        decoded=assemble(build(frame,sid,1,key)['hands']['parts'],sid,key)
        self.assertEqual(decoded['records'][0]['points'][5],(0,0,0,0))

    def test_multiple_people_ambiguity_is_explicit_and_not_drawn(self):
        frame=self.sample([person(),person(8,5)],[hand(202)])
        self.assertEqual(frame['hand_counts']['associated'],0)
        self.assertEqual(frame['hand_diagnostics'][0]['reason'],'ambiguous_wrist')
        self.assertFalse(frame['people'][0]['left_hand'])

    def test_failure_reasons_and_invalid_wrist(self):
        cases=[([], 'keypoint_count'), ([[800,240]]*21,'invalid_hand_wrist'),
               ([[40,40]]*21,'outside_wrist_radius')]
        for xy,reason in cases:
            h=hand();h['keypoints']=xy
            f=self.sample([person()],[h]);self.assertEqual(f['hand_diagnostics'][0]['reason'],reason)
        p=person();p['keypoint_confidence'][9]=0;p['keypoint_confidence'][10]=0
        self.assertEqual(self.sample([p],[hand()])['hand_diagnostics'][0]['reason'],'no_valid_body_wrist')

    def test_duplicate_hands_do_not_claim_same_wrist(self):
        f=self.sample([person()],[hand(),hand(201)])
        self.assertEqual(f['hand_counts']['associated'],0)
        self.assertEqual([d['reason'] for d in f['hand_diagnostics']],['ambiguous_slot']*2)


if __name__=='__main__':unittest.main()
