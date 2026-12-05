import unittest
from pose_overlay import extract,restore_coordinates,filter_people
class PoseTests(unittest.TestCase):
    def test_recorded_two_people_suppresses_four_spurious_bodies(self):
        import json
        from pathlib import Path
        people=json.loads((Path(__file__).resolve().parent.parent/'examples/interaction-duplicate-persons.json').read_text())
        self.assertEqual(len(people),6)
        kept=filter_people(people)
        self.assertEqual(len(kept),2)
        self.assertEqual({p['track_id'] for p in kept},{7,8})

    def test_inverse_mapping_and_clip(self):
        target=[{'rois':[{'bbox':[40,30,240,130]}],'points':[{'xy':[[40,30],[240,130]]}]}]
        restore_coordinates(target,{'sx':.5,'sy':.5,'ox':40,'oy':30,'width':400,'height':200})
        self.assertEqual(target[0]['points'][0]['xy'],[[0,0],[400,200]])
        self.assertEqual(target[0]['rois'][0]['bbox'],[0,0,399,199])
    def test_hand_ids_are_not_person_ids(self):
        def target(kind,tid,bbox,pts=[]):return {'track_id':tid,'rois':[{'type':kind,'bbox':bbox,'score':0}],'points':pts,'attributes':[]}
        # Hand tracker ID 1 belongs spatially to body 2, not body 1.
        targets=[target('body',1,[0,0,100,200]),target('body',2,[200,0,300,200]),target('hand',1,[220,40,250,70])]
        people,hands=extract(targets)
        self.assertEqual(len(people),2);self.assertEqual(hands[0]['person_id'],2)
    def test_unassociated_hand_never_assigned(self):
        p=[{'track_id':4,'rois':[{'type':'hand','bbox':[0,0,10,10],'score':0}],'points':[],'attributes':[]}]
        people,hands=extract(p);self.assertEqual(people,[]);self.assertIsNone(hands[0]['person_id'])
if __name__=='__main__':unittest.main()
