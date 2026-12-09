import unittest
from gateway import lan_bind

class TestLanBind(unittest.TestCase):
    def test_explicit_private(self):
        for addr in ("127.0.0.1","192.168.128.10","172.20.10.3","10.0.0.2","169.254.1.1"):
            self.assertEqual(lan_bind(addr),addr)
    def test_no_wildcard_or_public(self):
        for addr in ("0.0.0.0","8.8.8.8","::","224.0.0.1","not-an-ip"):
            with self.assertRaises(ValueError): lan_bind(addr)
