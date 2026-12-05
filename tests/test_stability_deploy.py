import json,subprocess,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'candidates/alan-pose-v45'))
import stability_deploy as d
class DeploymentTest(unittest.TestCase):
 def plan(self):return {'primary':'/home/sunrise/new','previous_primary':'/home/sunrise/old','sidecar':'/home/sunrise/side','plan_id':'a'*64}
 def test_scripts_parse_without_execution(self):
  for script in [d.activate_script(self.plan()),d.rollback_script(self.plan())]:
   p=subprocess.run(['bash','-n'],input=script,text=True,capture_output=True);self.assertEqual(p.returncode,0,p.stderr)
 def test_limited_scope_and_rollback_trap(self):
  s=d.activate_script(self.plan());self.assertIn('trap recover EXIT',s);self.assertIn('stable>=10',s);self.assertIn('--retained',s)
  for forbidden in ['erase_flash','write_flash','NetworkManager','nmcli','rm -rf','DROP TABLE']:self.assertNotIn(forbidden,s)
  rollback=d.rollback_script(self.plan());self.assertNotIn('candidate.sqlite3',rollback);self.assertIn('both databases retained',rollback)
