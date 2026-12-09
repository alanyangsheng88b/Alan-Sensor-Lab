import tempfile
import unittest
from pathlib import Path
from collections import deque
from diagnostics import inventory, inventory_history

class InventoryTest(unittest.TestCase):
    def test_detected_only_and_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            def put(path,value):
                p=root/path
                p.parent.mkdir(parents=True,exist_ok=True)
                p.write_text(value)
            put("proc/device-tree/model","RDK X5\\x00")
            put("sys/class/leds/user/brightness","1")
            put("sys/class/leds/user/max_brightness","1")
            put("sys/class/leds/user/trigger","none [heartbeat]")
            put("sys/class/input/event0/device/name","gpio-keys")
            put("sys/class/video4linux/video0/name","USB camera node")
            host={"memory":{"MemTotal":100,"MemAvailable":75},"thermal":[{"name":"thermal_zone0","type":"soc","celsius":42}],"interfaces":[]}
            items=inventory(host,root/"sys",root/"proc")
            by={a["id"]:a for a in items}
            self.assertEqual(by["led:user"]["metrics"]["brightness"]["value"],1)
            self.assertEqual(by["led:user"]["values"]["trigger"],"heartbeat")
            self.assertEqual(by["input:event0"]["kind"],"button")
            self.assertEqual(by["video:video0"]["kind"],"video")
            self.assertFalse(any(a["kind"]=="sensor" for a in items))
            self.assertTrue(all(a["access"]=="read_only" for a in items))
            self.assertEqual(by["host:memory"]["metrics"]["usage"]["value"],25)
            hist=deque(maxlen=2)
            for i in range(3): samples=inventory_history(items,i,hist)
            self.assertEqual(len(samples),2)
            self.assertEqual(samples[-1]["values"]["thermal:thermal_zone0/temperature"],42)

if __name__=="__main__":
    unittest.main()
