import tempfile
import unittest
from pathlib import Path
from diagnostics import CameraTracker, scan_usb_video

class CameraLinkTest(unittest.TestCase):
    def test_scan_groups_video_nodes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            def put(path,value):
                p=root/path
                p.parent.mkdir(parents=True,exist_ok=True)
                p.write_text(value)
            for k,v in {"idVendor":"abcd","idProduct":"1234","product":"C100 fixture","serial":"private-fixture","devnum":"5","speed":"480"}.items():
                put("bus/usb/devices/1-2/"+k,v)
            put("bus/usb/devices/1-2:1.0/bInterfaceClass","0e")
            for n in ("video0","video1"):
                p=root/"bus/usb/devices/1-2/video4linux"/n
                p.mkdir(parents=True)
                link=root/"class/video4linux"/n
                link.parent.mkdir(parents=True,exist_ok=True)
                link.symlink_to(p,target_is_directory=True)
            items=scan_usb_video(root)
            self.assertEqual(len(items),1)
            self.assertEqual(items[0]["nodes"],["video0","video1"])
            tracker=CameraTracker()
            report=tracker.update(items,1)
            self.assertEqual(report["state"],"video_nodes")
            self.assertNotIn("identity",report["current"])
            self.assertNotIn("private-fixture",str(report))
            self.assertEqual(tracker.update([],2)["state"],"disconnected")
            self.assertEqual(tracker.update(None,3)["state"],"unknown")
            changed=dict(items[0],path="2-1",nodes=["video3"],devnum=9)
            report=tracker.update([changed],4)
            self.assertEqual(report["state"],"video_nodes")
            self.assertEqual(report["events"][-1]["state"],"port_changed")
            self.assertEqual(tracker.update([changed,dict(changed,path="2-2")],5)["state"],"ambiguous")
            self.assertEqual(tracker.update([dict(changed,nodes=[])],6)["state"],"usb_only")
            self.assertEqual(tracker.update([dict(changed,identity="other")],7)["state"],"disconnected")
    def test_initial_unknown_and_multiple(self):
        tracker=CameraTracker()
        self.assertEqual(tracker.update(None,1)["state"],"unknown")
        self.assertEqual(tracker.update([],2)["state"],"waiting")
        self.assertEqual(tracker.update([{"identity":"a"},{"identity":"b"}],3)["state"],"ambiguous")

if __name__=="__main__":
    unittest.main()
