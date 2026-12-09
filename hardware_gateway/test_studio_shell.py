import unittest
from html.parser import HTMLParser
from pathlib import Path

class Shell(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids=[]
        self.tabs=[]
        self.pages=[]
    def handle_starttag(self, tag, attrs):
        a=dict(attrs)
        if 'id' in a: self.ids.append(a['id'])
        if tag=='a' and 'data-tab' in a: self.tabs.append(a['data-tab'])
        if 'data-page' in a: self.pages.append((a['data-page'],'hidden' in a))

class StudioShellTests(unittest.TestCase):
    def test_navigation_contract(self):
        p=Shell()
        p.feed(Path(__file__).with_name('index.html').read_text())
        names=['home','devices','studio','connect','my']
        self.assertEqual(p.tabs,names)
        self.assertEqual(p.pages,[(n,n!='home') for n in names])
        self.assertEqual(len(p.ids),len(set(p.ids)))
        for key in ['overview','devicesSection','signalsSection','control','loginSection','adminSection','routing','apps','settings','topology','deviceGate','studioGate','signedIn']:
            self.assertIn(key,p.ids)

if __name__=='__main__':
    unittest.main()
