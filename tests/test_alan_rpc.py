import sys,json,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'voice'))
from mcp_server import MCPServer
class AlanTests(unittest.TestCase):
 def server(self,vision=None):
  s=MCPServer(vision=vision);s.initialized=True;return s
 def call(self,s,args):return s.handle({'jsonrpc':'2.0','id':2,'method':'tools/call','params':{'name':'vision.describe_scene','arguments':args}})
 def test_both_tools_listed(self):
  r=self.server().handle({'jsonrpc':'2.0','id':1,'method':'tools/list'})
  self.assertEqual([t['name'] for t in r['result']['tools']],['get_people_count','vision.describe_scene'])
 def test_no_model_explicit_failure_not_fake_scene(self):
  r=self.call(self.server(),{'question':'你看到了什么？'})['result']
  self.assertTrue(r['isError']);self.assertEqual(json.loads(r['content'][0]['text'])['error_code'],'VLM_NOT_CONFIGURED')
 def test_question_validation(self):
  for args in [{},{'question':''},{'question':'a'*501},{'question':'桌上有什么','endpoint':'https://elsewhere.invalid'}]:
   self.assertEqual(self.call(self.server(),args)['error']['code'],-32602)
 def test_dispatch_question_and_no_credential_in_error(self):
  class Failing:
   def describe(self,q):raise RuntimeError('private-token')
  r=self.call(self.server(Failing()),{'question':'左边的人在做什么？'})
  self.assertNotIn('private-token',json.dumps(r));self.assertTrue(r['result']['isError'])
 def test_success_retains_source_metadata(self):
  class Fake:
   def describe(self,q):return {'answer':'测试占位回答','source':'fixture-only','question':q,'image_uploaded':False}
  r=self.call(self.server(Fake()),{'question':'桌上有什么？'})
  self.assertEqual(json.loads(r['result']['content'][0]['text'])['source'],'fixture-only')
if __name__=='__main__':unittest.main()
