#!/usr/bin/env python3
"""Save the user's MCP endpoint locally; does not connect or deploy anything."""
import json,secrets,subprocess,threading
from pathlib import Path
from urllib.parse import urlsplit
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
ROOT=Path(__file__).resolve().parents[1]
PAGE='''<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>地瓜Yolo · 小智MCP配置</title><style>body{font:18px system-ui;max-width:680px;margin:50px auto;padding:20px}input,button{box-sizing:border-box;padding:12px;width:100%;margin:10px 0}</style><h1>连接已有小智语音能力</h1><p>请从语音板绑定的小智后台复制MCP接入点。这里只保存到本机私密文件；不会修改板卡固件，也不会立即连接云端。</p><input id="endpoint" type="password" autocomplete="off" placeholder="wss://… MCP接入点（含令牌）"><button id="save">保存接入点</button><p id="status"></p><script>const token=location.hash.slice(1);history.replaceState(null,'','/');document.getElementById('save').onclick=async()=>{let e=document.getElementById('endpoint'),s=document.getElementById('status');try{let r=await fetch('/save',{method:'POST',headers:{'Content-Type':'application/json','X-Setup-Token':token},body:JSON.stringify({endpoint:e.value.trim()})});let j=await r.json();s.textContent=j.message;if(r.ok)e.value=''}catch(x){s.textContent='保存未完成，请重开配置入口'}}</script>'''
def main():
 token=secrets.token_urlsafe(32)
 class Handler(BaseHTTPRequestHandler):
  def log_message(self,*args):pass
  def reply(self,body,code=200,ctype='application/json'):
   b=body.encode() if isinstance(body,str) else json.dumps(body,ensure_ascii=False).encode();self.send_response(code);self.send_header('Content-Type',ctype+'; charset=utf-8');self.send_header('Content-Length',str(len(b)));self.send_header('Cache-Control','no-store');self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'");self.end_headers();self.wfile.write(b)
  def do_GET(self):self.reply(PAGE,ctype='text/html') if self.path=='/' else self.reply({},404)
  def do_POST(self):
   if self.path!='/save' or not secrets.compare_digest(self.headers.get('X-Setup-Token',''),token):return self.reply({'message':'请从本机入口重新打开'},403)
   try:
    n=int(self.headers.get('Content-Length','0'))
    if not 0<n<=8192:raise ValueError()
    endpoint=json.loads(self.rfile.read(n)).get('endpoint','').strip();u=urlsplit(endpoint)
    if u.scheme!='wss' or not u.hostname or u.username or u.password or u.fragment:raise ValueError()
    d=ROOT/'.private';d.mkdir(mode=0o700,exist_ok=True);p=d/'voice-mcp.json';p.write_text(json.dumps({'endpoint':endpoint})+'\n');p.chmod(0o600)
    self.reply({'message':'已保存到本机私密配置，未连接云端。可以关闭本页。'});print('MCP接入点已保存，未打印或上传。',flush=True)
   except Exception:self.reply({'message':'格式无效，请粘贴完整wss接入点；内容未记录。'},400)
 s=ThreadingHTTPServer(('127.0.0.1',0),Handler);s.daemon_threads=True
 subprocess.run(['open',f'http://127.0.0.1:{s.server_address[1]}/#'+token],check=True);print('本机配置页已打开。完成后Ctrl+C关闭。',flush=True)
 try:s.serve_forever()
 except KeyboardInterrupt:pass
 finally:s.server_close()
if __name__=='__main__':main()
