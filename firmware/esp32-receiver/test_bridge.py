import socket, threading, unittest
import bridge
class BridgeTest(unittest.TestCase):
 def test_software_ack(self):
  event=bridge.convert({"source":"SIMULATED", "people":2,"frames":42,"published_unix":123},7,True)
  a,b=socket.socketpair()
  def fake_esp():
   assert b.recv(1024)==b"SG1 7 2 0 1 42\n"
   b.sendall(b"boot log\nSGACK1 6 APPLIED\nSGACK1 7 APPLIED\n")
  worker=threading.Thread(target=fake_esp);worker.start()
  try: self.assertEqual(bridge.send_fd(a.fileno(),event)["ack"],"SGACK1 7 APPLIED")
  finally: worker.join();a.close();b.close()
  self.assertEqual(event["published_unix"],123)
 def test_timeout_wrong_ack(self):
  a,b=socket.socketpair();b.sendall(b"SGACK1 8 APPLIED\n")
  try:
   with self.assertRaises(TimeoutError):bridge.send_fd(a.fileno(),bridge.convert({"people":2},7,True),.02)
  finally:a.close();b.close()
 def test_rdk_wrapper(self):
  e=bridge.convert({"source":"RDK SSH read-only", "returncode":0,"mac_received_unix":234,"payload":{"detections":[{"name":"person"},{"name":"chair"}],"frames":42,"published_unix":123}},8,False)
  self.assertEqual(e["frame"],"SG1 8 1 0 0 42\n")
  self.assertEqual(e["source"],"RDK SSH read-only")
  self.assertEqual(e["mac_received_unix"],234)
  with self.assertRaises(ValueError):bridge.convert({"returncode":1,"payload":{}},8,False)
 def test_invalid(self):
  for data in ({},{"people":-1},{"people":True},{"people":10000},{"people":2,"frames":-1}):
   with self.assertRaises(ValueError):bridge.convert(data,1,True)
if __name__=="__main__":unittest.main(verbosity=2)
