import unittest
from bus import Bus, hybrid_snapshot, direct_declarations

class HybridTests(unittest.TestCase):
    def test_control_and_data_are_separate(self):
        cfg={"commands":{"esp":{"led":[0,1]}}, "data_paths":[
            {"id":"video","source":"camera","target":"viewer","protocol":"rtsp"}]}
        b=Bus(cfg)
        b.ingest("esp","temperature",22,"mqtt")
        s=b.snapshot()
        h=hybrid_snapshot(s,cfg,True,True)
        self.assertEqual(h["devices"][0]["autonomy"],"unknown")
        self.assertTrue(h["devices"][0]["commands"][0]["available"])
        self.assertEqual({x["plane"] for x in h["links"]},{"data","control"})
        self.assertEqual(h["links"][-1]["state"],"declared_unverified")
        self.assertEqual(h["links"][-1]["mode"],"direct")
        down=hybrid_snapshot(s,cfg,False,True)
        self.assertEqual(down["devices"][0]["state"],"offline")
        self.assertFalse(down["devices"][0]["commands"][0]["available"])

    def test_retained_is_not_live(self):
        b=Bus({})
        b.ingest("esp","heartbeat",1,"mqtt",retained=True)
        h=hybrid_snapshot(b.snapshot(),{},True,True)
        self.assertEqual(h["devices"][0]["state"],"offline")
        self.assertFalse(h["devices"][0]["properties"][0]["fresh"])

    def test_invalid_direct_paths_never_open(self):
        valid={"id":"a","source":"camera","target":"viewer","protocol":"rtsp"}
        self.assertEqual(len(direct_declarations({"data_paths":[valid,valid,
            dict(valid,id="b",protocol="shell"),dict(valid,id="c",target="camera"),
            dict(valid,id="d",url="http://example.com")]})),1)

    def test_no_gateway_acl_expansion(self):
        b=Bus({})
        b.ingest("esp","heartbeat",1,"mqtt")
        h=hybrid_snapshot(b.snapshot(),{},True,True)
        self.assertEqual(h["devices"][0]["commands"],[])
        with self.assertRaises(ValueError):
            b.command("esp","led",1)

if __name__ == "__main__":
    unittest.main()
