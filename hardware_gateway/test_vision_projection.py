import unittest
from gateway import vision_projection

class VisionProjectionTest(unittest.TestCase):
    def test_live_and_bounded(self):
        status={"model":"tros-body","fps":9.8,"capture_age_s":.1,"wireless":{"key":"private"}}
        meta={"active":True,"updated_at":99.5,"count":1,"persons":[{"track_id":99,"name":"private","keypoints":[[20,30],[21,31],[640,5],[10,10]],"keypoint_confidence":[.9,.1,.9]}],"hands":[{"keypoints":[[40,50]]}]}
        v=vision_projection(status,meta,100)
        self.assertEqual(v["state"],"live")
        self.assertEqual(v["people"][0]["points"],[[20,30,.9],None,None,[10,10,None]])
        self.assertEqual(v["hands"][0]["points"],[[40,50,None]])
        self.assertNotIn("private",str(v))
        self.assertNotIn("track_id",str(v))
        self.assertEqual(vision_projection(status,meta,102)["people"],[])
        self.assertEqual(vision_projection(dict(status,model="yolov5"),meta,100)["state"],"other_model")
    def test_bad_points(self):
        v=vision_projection({"model":"tros-body"},{"active":True,"updated_at":10,"count":0,"persons":[{"keypoints":[[float("nan"),0],None,["x",1]]}]},10)
        self.assertEqual(v["people"],[])

if __name__=="__main__":
    unittest.main()
