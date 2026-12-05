import importlib.util
from pathlib import Path
import unittest

spec=importlib.util.spec_from_file_location('cafe_evaluation',Path(__file__).with_name('evaluate.py'))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)


class Evaluation(unittest.TestCase):
    def labels(self):
        return dict(independent=True,annotator='test fixture, not real truth',complete_window=True,start=10,end=30,covered_types=['pedestrian_pass'],events=[dict(type='pedestrian_pass',ts=15)])
    def test_per_type_raw_counts_and_untested_categories(self):
        r=m.evaluate(self.labels(),[dict(type='pedestrian_pass',start=16,confirmed=17)])
        x=r['per_type']['pedestrian_pass'];self.assertEqual((x['tp'],x['fp'],x['fn']),(1,0,0))
        self.assertEqual(r['per_type']['drink_candidate']['status'],'NOT TESTED')
    def test_independent_complete_notes_required(self):
        d=self.labels();d['independent']=False
        with self.assertRaises(ValueError):m.evaluate(d,[])
    def test_unknown_interval_not_silently_excluded(self):
        d=self.labels();d['unknown_intervals']=[[12,14]]
        with self.assertRaises(ValueError):m.evaluate(d,[])

if __name__=='__main__':unittest.main()
