#!/usr/bin/env python3
"""RDK-local outbound XiaoZhi MCP transport. Never logs endpoint/token or speech."""
import argparse,asyncio,json,logging,os,time
from pathlib import Path
from urllib.parse import urlsplit
from mcp_server import MCPServer,PeopleReader
from vision import SceneReader
from vlm_provider import configured_provider

def read_config(path):
 p=Path(path)
 if p.stat().st_mode & 0o077:raise ValueError('Config must have owner-only permissions')
 cfg=json.loads(p.read_text());url=cfg.get('endpoint','');u=urlsplit(url)
 if u.scheme!='wss' or not u.hostname or u.username or u.password or u.fragment:raise ValueError('A secure wss endpoint is required')
 return url

def save(path,state):
 if not path:return
 p=Path(path);p.parent.mkdir(mode=0o700,parents=True,exist_ok=True);tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(state,ensure_ascii=False,indent=2)+'\n');tmp.chmod(0o600);tmp.replace(p)

async def run(config,state_path,base_url):
 import websockets
 logging.getLogger('websockets').disabled=True
 state={'pid':os.getpid(),'status':'STARTING','tool_calls':0,'source':'RDK-local loopback','mac_relay':False};backoff=1
 while True:
  try:
   endpoint=read_config(config);save(state_path,state)
   async with websockets.connect(endpoint,max_size=65536,ping_interval=20,ping_timeout=20,open_timeout=15,close_timeout=5) as ws:
    try:provider=configured_provider()
    except Exception:provider=None
    server=MCPServer(PeopleReader(base_url),vision=SceneReader(base_url,provider=provider));state.update(status='CONNECTED',connected_unix=time.time(),error_type=None);save(state_path,state);backoff=1
    print('Voice MCP connected',flush=True)
    async for data in ws:
     try:request=json.loads(data)
     except (ValueError,RecursionError,UnicodeError):response=server.error(None,-32700,'Parse error');request=None
     else:response=await asyncio.to_thread(server.handle,request)
     if response is not None:await ws.send(json.dumps(response,ensure_ascii=False,allow_nan=False))
     if isinstance(request,dict) and request.get('method')=='tools/call':
      state['tool_calls']+=1;state['last_tool']=request.get('params',{}).get('name');state['last_call_unix']=time.time();result=(response or {}).get('result',{});state['last_call_ok']=result.get('isError') is False
      if state['last_call_ok']:
       answer=json.loads(result['content'][0]['text']);state['last_result']=answer
      save(state_path,state)
    raise ConnectionError('MCP stream ended')
  except asyncio.CancelledError:raise
  except Exception as exc:
   state.update(status='RECONNECTING',error_type=type(exc).__name__,retry_seconds=backoff);save(state_path,state)
   # Exceptions can contain auth URLs: deliberately print only the class.
   print('Voice MCP retry: '+type(exc).__name__,flush=True);await asyncio.sleep(backoff);backoff=min(backoff*2,60)

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--config',required=True);ap.add_argument('--state');ap.add_argument('--base-url',default='http://127.0.0.1:8080');a=ap.parse_args()
 try:asyncio.run(run(a.config,a.state,a.base_url))
 except KeyboardInterrupt:pass
if __name__=='__main__':main()
