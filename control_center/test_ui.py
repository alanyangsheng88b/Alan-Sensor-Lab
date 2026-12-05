"""Static two-page UI contract; no browser or hardware required."""
import re
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT=Path(__file__).parent
class Reader(HTMLParser):
    def __init__(self):
        super().__init__();self.ids=[];self.attrs={}
    def handle_starttag(self, tag, attrs):
        data=dict(attrs)
        if 'id' in data:
            self.ids.append(data['id']);self.attrs[data['id']]=(tag,data)
class UIContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html=(ROOT/'index.html').read_text()
        cls.js=(ROOT/'app.js').read_text()
        cls.css=(ROOT/'style.css').read_text()
        cls.document=Reader();cls.document.feed(cls.html)
    def test_unique_ids_and_references(self):
        self.assertEqual(len(self.document.ids),len(set(self.document.ids)))
        used=re.findall(r"\$\('([^']+)'\)",self.js)
        self.assertFalse(set(used)-set(self.document.ids))
        bindings=re.findall(r"bind\('([^']+)'",self.js)
        self.assertFalse(set(bindings)-set(self.document.ids))
    def test_exact_two_pages_and_sections(self):
        for name in ('pageNetwork','pagePose','navNetwork','navPose','usbSummary','wifiSummary','poseServiceStatus','frame','actions','personList','observationList'):
            self.assertIn(name,self.document.ids)
        self.assertIn('hidden',self.document.attrs['pagePose'][1])
        self.assertIn('state-pass',self.css)
        self.assertIn('state-fail',self.css)
    def test_wifi_password_never_rendered_from_saved_profiles(self):
        tag,attrs=self.document.attrs['wifiPassword']
        self.assertEqual(tag,'input')
        self.assertEqual(attrs.get('type'),'password')
        self.assertEqual(attrs.get('autocomplete'),'off')
        self.assertNotIn('value',attrs)
        self.assertIn("if(known)",self.js)
        self.assertIn("$('wifiPassword').hidden=known",self.js)
        self.assertIn("action:'profiles'",self.js)
    def test_mac_local_storage_scope(self):
        server=(ROOT/'server.py').read_text()
        self.assertIn("ANNOTATION_PATH=ROOT/'.private/control-center/annotations.json'",server)
        self.assertIn("app.router.add_post('/api/annotations',annotations)",server)

if __name__=="__main__":
    unittest.main()
