import ast,json,sys,threading,time,unittest,urllib.request,urllib.error,types
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from health_monitor import HealthMonitor
class HealthHttpTest(unittest.TestCase):
 def test_real_handler_routes_are_private_and_readonly(self):
  source=Path(__file__).resolve().parents[1]/'scripts/yolo_stream.py'
  cls=next(x for x in ast.parse(source.read_text()).body if isinstance(x,ast.ClassDef) and x.name=='Handler')
  scope={'BaseHTTPRequestHandler':BaseHTTPRequestHandler,'Path':Path,'json':json,'__file__':str(source),'time':time}
  exec(compile(ast.Module(body=[cls],type_ignores=[]),str(source),'exec'),scope)
  import tempfile
  with tempfile.TemporaryDirectory() as tmp:
   monitor=HealthMonitor(lambda:({'model':'tros-body','published_unix':time.time(),'frames':1,'capture_id':1,'people':[{'name':'PRIVATE_NAME'}],'wireless':{'esp_online':True,'ack_age_s':.1,'key':'PRIVATE_KEY'}},time.monotonic(),{}),Path(tmp),system=lambda:{})
   monitor.sample();server=ThreadingHTTPServer(('127.0.0.1',0),scope['Handler']);server.pipeline=object();server.health=monitor
   thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
   try:
    url='http://127.0.0.1:'+str(server.server_port)
    with urllib.request.urlopen(url+'/health') as r:page=r.read().decode();self.assertIn('系统健康',page)
    for path in ['/health/status','/health/report']:
     with urllib.request.urlopen(url+path) as r:data=r.read().decode()
     self.assertNotIn('PRIVATE_',data);self.assertTrue(json.loads(data)['read_only'])
    server.pipeline=types.SimpleNamespace(cv=threading.Condition(),frame=types.SimpleNamespace(copy=lambda:'stale'),rotation=0,capture_time=time.monotonic()-3,capture_id=1)
    with self.assertRaises(urllib.error.HTTPError) as error:urllib.request.urlopen(url+'/raw.jpg')
    self.assertEqual(error.exception.code,503);error.exception.close()
   finally:server.shutdown();server.server_close();thread.join()
