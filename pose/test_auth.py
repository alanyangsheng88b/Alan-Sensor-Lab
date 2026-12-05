"""Exercise production binary HMAC/source/session gate using host OpenSSL."""
import json,runpy,subprocess
from pathlib import Path
from pose.protocol import encode
root=Path(__file__).resolve().parent.parent
ctx=runpy.run_path(str(root/'firmware/esp32-receiver/test_wireless_protocol.py'))
s=ctx['source'];work=ctx['work'];key=ctx['key'];session='a'*32
state={'people':[],'hands':[],'total':0,'main':'unknown','valid':False}
b=encode([],0,'unknown',False,session,1,1000,key)[0]
code=ctx['preamble']+'\n#include <arpa/inet.h>\n'
code+='''static int received;static uint32_t lv_tick_get(void){return fake_now/1000;}
static bool pv_receive(const uint8_t*p,size_t n,uint32_t now){received++;return true;}
'''
a=s.index('static void pose_datagram(');end=s.index('\n#endif\nvoid yw_poll',a)
code+=s[a:end]
code+='\nint main(void){\nuint8_t p[]={'+','.join(str(v) for v in b)+'};\n'
code+='''struct sockaddr_in from={.sin_family=AF_INET,.sin_addr.s_addr=inet_addr("127.0.0.1"),.sin_port=htons(37866)};
strcpy(active_session,"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa");owner=from;last_event=fake_now;
pose_datagram(p,sizeof p,&from,fake_now);assert(received==1);
p[45]^=1;pose_datagram(p,sizeof p,&from,fake_now);assert(received==1);p[45]^=1;
from.sin_port=htons(37867);pose_datagram(p,sizeof p,&from,fake_now);assert(received==1);from=owner;
from.sin_addr.s_addr=inet_addr("127.0.0.2");pose_datagram(p,sizeof p,&from,fake_now);assert(received==1);from=owner;
active_session[0]='b';pose_datagram(p,sizeof p,&from,fake_now);assert(received==1);active_session[0]='a';
pose_datagram(p,sizeof p,&from,fake_now+4000000);assert(received==1);
for(unsigned n=0;n<85;n++){pose_datagram(p,n,&from,fake_now);assert(received==1);}
puts("PASS production binary HMAC/source/session/freshness gate; damaged packet, wrong IP/port/session, expired count lease and short packets rejected");return 0;}
'''
(work/'auth.c').write_text(code)
cmd=list(ctx['cmd']);cmd=[str(work/'auth.c') if x==str(work/'test.c') else str(work/'auth') if x==str(work/'test') else x for x in cmd]
r=subprocess.run(cmd,capture_output=True,text=True)
if r.returncode:print(r.stderr);r.check_returncode()
subprocess.run([str(work/'auth')],check=True)
