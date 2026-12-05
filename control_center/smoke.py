"""Real read-only gateway checks. TLS uses the explicitly trusted local certificate."""
import asyncio,ssl
from pathlib import Path
import aiohttp
async def main():
 base='http://127.0.0.1:8747';tls='https://127.0.0.1:8748'
 ctx=ssl.create_default_context(cafile='.private/control-center/cert.pem')
 async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=ctx),cookie_jar=aiohttp.CookieJar(unsafe=True)) as c:
  async with c.get(base+'/api/session') as r:assert r.status==200;assert (await r.json())['local']
  async with c.get(base+'/api/session',headers={'Host':'attacker.invalid:8747'}) as r:assert r.status==403
  async with c.get(tls+'/api/status') as r:assert r.status==401
  async with c.post(base+'/api/action',json={'action':'pose-stop'}) as r:assert r.status==403
  for action in ('pose-stop','memory-stop'):
   async with c.post(base+'/api/action',json={'action':action},headers={'Origin':base}) as r:assert r.status==409
  async with c.post(base+'/api/wifi',json={'action':'switch'},headers={'Origin':base}) as r:assert r.status==409
  async with c.post(tls+'/login',json={'password':Path('.private/control-center/login.txt').read_text()},headers={'Origin':tls}) as r:assert r.status==200
  for path in ('/api/status','/data/status','/data/snapshot.jpg'):
   async with c.get(base+path) as r:
    assert r.status==200;data=await r.read();print(path,r.status,len(data))
    if path=='/api/status':
     import json
     d=json.loads(data);assert d['online'];print('RDK',d['host'],'SSH',d['ssh'],'serial',d['serial'],'FPS',d['pose'].get('fps'));print(d['device']['services'])
  async with c.post(base+'/api/scan',json={},headers={'Origin':base}) as r:assert r.status==200;print('Wi-Fi scan',await r.json())
  async with c.post(base+'/api/terminal',json={'kind':'ssh'},headers={'Origin':base}) as r:t=await r.json();assert r.status==200
  async with c.ws_connect(base+'/terminal?ticket='+t['ticket'],headers={'Origin':base}) as w:
   await w.send_str("printf 'V47终端检查\\n'\r");buf=b''
   for _ in range(10):
    m=await asyncio.wait_for(w.receive(),5)
    if isinstance(m.data,bytes):buf+=m.data
    if buf.count('V47终端检查'.encode())>=2:break
   assert 'V47终端检查'.encode() in buf
  print('PASS: loopback auto-session, trusted TLS login, Host/Origin rejection, confirmations, real SSH/preview/scan')
asyncio.run(main())
