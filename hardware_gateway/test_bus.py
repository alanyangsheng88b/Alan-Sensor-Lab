import unittest
from bus import Bus

class TestBus(unittest.TestCase):
    def setUp(self):
        self.bus=Bus({"commands":{"esp":{"brightness":[0,1]}},"mappings":[
            {"source":"rdk-x5/people","transport":"rdk","input":[0,4],"target":"esp/brightness","output":[0,1]}]})

    def test_mapping(self):
        self.bus.ingest("esp","heartbeat",1,"mqtt")
        item=self.bus.ingest("rdk-x5","people",2,"rdk")
        [(d,s,p)]=list(self.bus.mapped(item))
        self.assertEqual((d,s,p["value"]),("esp","brightness",.5))
        self.assertEqual(list(self.bus.mapped(item)),[])

    def test_reject(self):
        for value in [float("nan"),True,"1",float("inf")]:
            with self.assertRaises(ValueError):
                self.bus.ingest("esp","brightness",value,"mqtt")
        with self.assertRaises(ValueError):
            self.bus.command("esp","brightness",.5)
        self.bus.ingest("esp","heartbeat",1,"mqtt")
        with self.assertRaises(ValueError):
            self.bus.command("esp","brightness",2)
        with self.assertRaises(ValueError):
            self.bus.command("esp","motor",1)

    def test_retained(self):
        self.bus.ingest("esp","heartbeat",1,"mqtt",retained=True)
        self.assertFalse(self.bus.snapshot()["devices"][0]["online"])
        self.assertEqual(list(self.bus.mapped(self.bus.ingest("rdk-x5","people",2,"rdk",retained=True))),[])

    def test_v25_history_and_rule(self):
        self.bus.ingest("esp","heartbeat",1,"mqtt")
        self.bus.ingest("rdk-x5","hands",2,"rdk")
        self.bus.ingest("rdk-x5","hands",3,"rdk",retained=True)
        self.assertEqual([x["value"] for x in self.bus.history_for("rdk-x5","hands")],[2])
        self.bus.ingest("rdk-x5","hands",2,"rdk")
        rule={"source":"rdk-x5/hands","target":"esp/brightness","transport":"rdk","input":[0,4],"output":[0,1]}
        with self.assertRaises(ValueError): self.bus.set_runtime_mappings([rule])
        self.bus.config["mappings"]=[]
        self.assertEqual(len(self.bus.set_runtime_mappings([rule])),1)
        item=self.bus.ingest("rdk-x5","hands",3,"rdk")
        self.assertEqual(list(self.bus.mapped(item))[0][2]["value"],.75)
        with self.assertRaises(ValueError): self.bus.set_runtime_mappings([dict(rule,output=[0,2])])
        self.assertEqual(len(self.bus.runtime_mappings),1)
        self.bus.set_runtime_mappings([])
        self.assertEqual(self.bus.runtime_mappings,[])

    def test_ack(self):
        self.bus.ingest("esp","heartbeat",1,"mqtt")
        p=self.bus.command("esp","brightness",.4)
        self.bus.ack("esp","brightness",{"request_id":p["request_id"],"status":"applied"})
        self.assertEqual(self.bus.snapshot()["acks"][0]["request_id"],p["request_id"])

    def test_ack_rejects_unsolicited_duplicate_and_wrong_channel(self):
        self.bus.ingest("esp","heartbeat",1,"mqtt")
        p=self.bus.command("esp","brightness",.4)
        with self.assertRaises(ValueError):
            self.bus.ack("esp","brightness",{"request_id":"0"*32,"status":"applied"})
        with self.assertRaises(ValueError):
            self.bus.ack("esp","motor",{"request_id":p["request_id"],"status":"applied"})
        self.bus.ack("esp","brightness",{"request_id":p["request_id"],"status":"applied"})
        with self.assertRaises(ValueError):
            self.bus.ack("esp","brightness",{"request_id":p["request_id"],"status":"applied"})

if __name__=="__main__":
    unittest.main()
