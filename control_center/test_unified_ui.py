"""Static V1.1 contracts. Does not contact any hardware."""
import re
import unittest
from pathlib import Path
from html.parser import HTMLParser

ROOT=Path(__file__).parent
class Parser(HTMLParser):
    def __init__(self):
        super().__init__();self.ids=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if 'id' in a:self.ids.append(a['id'])

class UnifiedUI(unittest.TestCase):
    def test_pages(self):
        p=Parser();p.feed((ROOT/'index.html').read_text())
        self.assertEqual(len(p.ids),len(set(p.ids)))
        for name in ('Dashboard','Network','Pose','Scene','Voice','System'):
            self.assertIn('nav'+name,p.ids);self.assertIn('page'+name,p.ids)
        js=(ROOT/'app.js').read_text()
        self.assertFalse(set(re.findall(r"\$\('([^']+)'\)",js))-set(p.ids))
    def test_entry_map(self):
        scripts=list(ROOT.parent.glob('*.command'))
        self.assertEqual(len(scripts),22)
        mapping=(ROOT.parent/'CONTROL_ENTRY_MAP.md').read_text()
        for script in scripts:self.assertIn('| '+script.stem+' |',mapping)
    def test_safe_action_contract(self):
        server=(ROOT/'server.py').read_text()
        self.assertIn("if name=='pose-stop':",server)
        self.assertIn("if risk and d.get('confirm')!=label",server)
        self.assertIn("ACTION_LOCK=asyncio.Lock()",server)
        self.assertIn("async def scene_transition(name):",server)
        self.assertIn('sys.modules["runtime"]=runtime',server)
        self.assertIn("'cafe-process-status'",server)

if __name__=='__main__':unittest.main()
