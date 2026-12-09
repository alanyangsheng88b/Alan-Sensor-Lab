import unittest
from gateway import origin_allowed

class OriginTests(unittest.TestCase):
    def test_default(self):
        self.assertTrue(origin_allowed("https://alan-rdk.local:8780","alan-rdk.local:8780",[]))
        self.assertFalse(origin_allowed("https://other.example","alan-rdk.local:8780",[]))
    def test_explicit_exact(self):
        self.assertTrue(origin_allowed("https://app.example","alan-rdk.local:8780",["https://app.example"]))
        self.assertFalse(origin_allowed("https://app.example.evil","alan-rdk.local:8780",["https://app.example"]))
        for x in ("http://app.example","https://*.example","https://app.example/path","https://user@app.example","null"):
            self.assertFalse(origin_allowed(x,"alan-rdk.local:8780",[x]))
