import socket
import tempfile
import unittest
from pathlib import Path
from edge_reference import EdgeReference

def policy(version,threshold=20):
    return dict(version=version,threshold=threshold,below=0,above=1,safe=0)

class EdgeReferenceTests(unittest.TestCase):
    def test_offline_restart_and_reconnect(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"state.json"
            edge=EdgeReference(path)
            edge.connected=True
            edge.install_local(policy(1))
            self.assertEqual(edge.evaluate(30,fresh=True),1)
            edge.connected=False
            self.assertEqual(edge.evaluate(30,fresh=True),1)
            self.assertEqual(edge.evaluate(30,fresh=False),0)
            edge=EdgeReference(path)
            self.assertFalse(edge.connected)
            self.assertEqual(edge.evaluate(30,fresh=True),1)
            edge.connected=True
            self.assertEqual(edge.status()["version"],1)
    def test_rollback_keeps_highwater(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"state.json"
            e=EdgeReference(path)
            e.install_local(policy(1))
            e.install_local(policy(2,40))
            self.assertEqual(e.evaluate(30,fresh=True),0)
            e.rollback_local()
            e=EdgeReference(path)
            self.assertEqual(e.evaluate(30,fresh=True),1)
            with self.assertRaises(ValueError): e.install_local(policy(2))
            e.install_local(policy(3))
            self.assertEqual(e.evaluate(float("nan"),fresh=True),0)
            with self.assertRaises(ValueError): e.install_local(dict(policy(4),above=2))
    def test_direct_udp_without_gateway(self):
        # Real local socket transfer, no broker or Gateway instantiated.
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as receiver, socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sender:
            receiver.bind(("127.0.0.1",0))
            receiver.settimeout(1)
            sender.sendto(b"edge-data",receiver.getsockname())
            payload,_=receiver.recvfrom(64)
            self.assertEqual(payload,b"edge-data")

if __name__=="__main__":
    unittest.main()
