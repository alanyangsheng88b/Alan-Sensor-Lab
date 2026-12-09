import unittest
from alan_client import AlanClient

class SDKTests(unittest.TestCase):
    def test_reject_bad_cookie_and_insecure_origin(self):
        for cookie in ("x\r\nY: foo","a\nb",""):
            with self.assertRaises(ValueError):
                AlanClient("https://alan-rdk.local:8780",None,cookie)
        with self.assertRaises(ValueError):
            AlanClient("http://alan-rdk.local:8780",None,"session=example")

    def test_valid_cookie(self):
        client=AlanClient("https://alan-rdk.local:8780",None,"session=normal")
        self.assertEqual(client.origin,"https://alan-rdk.local:8780")

if __name__=="__main__":
    unittest.main()
