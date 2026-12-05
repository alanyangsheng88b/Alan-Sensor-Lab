import sys,tempfile,json,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'voice'))
from vlm_provider import CompatibleVLM,ProviderError,NoRedirect
class ProviderTests(unittest.TestCase):
 def setup_provider(self,**updates):
  t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);p=Path(t.name)/'config.json'
  c={'endpoint':'https://example.invalid/v1/chat/completions','model':'vision','enabled':True};c.update(updates)
  p.write_text(json.dumps(c));p.chmod(0o600);return p
 def test_upload_requires_explicit_permission(self):
  with self.assertRaises(ProviderError):CompatibleVLM(self.setup_provider())
 def test_loopback_does_not_require_external_upload(self):
  self.assertFalse(CompatibleVLM(self.setup_provider(endpoint='http://127.0.0.1:9999/v1/chat/completions')).external)
 def test_bad_endpoint_or_disabled(self):
  for endpoint in ['http://example.invalid','https://user:password@example.invalid','https://example.invalid?a=token']:
   with self.subTest(endpoint=endpoint),self.assertRaises(ProviderError):CompatibleVLM(self.setup_provider(endpoint=endpoint,allow_image_upload=True))
  with self.assertRaises(ProviderError):CompatibleVLM(self.setup_provider(enabled=False))
 def test_world_readable_rejected(self):
  p=self.setup_provider(allow_image_upload=True);p.chmod(0o644)
  with self.assertRaises(ProviderError):CompatibleVLM(p)
 def test_no_redirect(self):self.assertIsNone(NoRedirect().redirect_request(None,None,302,'',None,'https://elsewhere.invalid'))
 def test_errors_do_not_leak_keys(self):
  v=CompatibleVLM(self.setup_provider(allow_image_upload=True,api_key='secret-test'))
  class Broken:
   def open(self,*a,**k):raise OSError('secret-test')
  v.opener=Broken()
  with self.assertRaises(ProviderError) as e:v(b'jpeg','what?')
  self.assertNotIn('secret-test',str(e.exception))
if __name__=='__main__':unittest.main()
