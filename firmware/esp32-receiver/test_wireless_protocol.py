#!/usr/bin/env python3
"""Compile the actual C datagram parser on Mac with UI/time/socket stubs.
HMAC implementation uses host OpenSSL; event vectors are signed independently by Python.
No serial, Wi-Fi, device, or RDK access. No key disclosure.
"""
import hashlib,hmac,json,os,pathlib,subprocess,tempfile
root=pathlib.Path(__file__).resolve().parent
project=root.parents[1]
key=bytes.fromhex((project/'.private/wireless-key').read_text().strip())
source=(root/'firmware/main/APP/yolo_wireless.c').read_text()
functions=source[source.index('static bool integer('):source.index('void yw_init(')]
sdk=pathlib.Path('/path/to/toolchains/esp-idf-v5.4.1')
cjson=sdk/'components/json/cJSON'
work=pathlib.Path(tempfile.mkdtemp(prefix='digua-wireless-protocol-'))
os.chmod(work,0o700)
preamble=r'''
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <math.h>
#include <ctype.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <openssl/hmac.h>
#include "cJSON.h"
#include "space_groove.h"
#include "wireless_secret.h"
#define OFFLINE_US 3000000LL
#define MBEDTLS_MD_SHA256 1
typedef int mbedtls_md_info_t;
static const mbedtls_md_info_t *mbedtls_md_info_from_type(int x){static int a;return &a;}
static int mbedtls_md_hmac(const int*a,const unsigned char*k,size_t kn,const unsigned char*p,size_t n,unsigned char*out){unsigned z;return HMAC(EVP_sha256(),k,kn,p,n,out,&z)?0:-1;}
static char device_id[18]="aa:bb:cc:dd:ee:ff",active_session[65],retired[32][65];
static int64_t retired_until[32],last_event,fake_now=1000000;
static uint32_t last_seq;
static struct sockaddr_in owner;
static bool ui_online;
static int sock=1,applied,acks;
static int64_t esp_timer_get_time(void){return fake_now;}
void sg_apply_space(const sg_space_state_t*s){assert(s->people<=9999);applied++;}
void sg_network_status(const char*s,bool online){assert(online);}
static ssize_t test_sendto(int fd,const void*buf,size_t n,int flags,const struct sockaddr*a,socklen_t len){
 cJSON *o=cJSON_ParseWithLength(buf,n);assert(o);cJSON *t=cJSON_GetObjectItem(o,"type");
 if(t&&!strcmp(t->valuestring,"ack")){assert(applied>0);assert(cJSON_IsString(cJSON_GetObjectItem(o,"auth")));acks++;}cJSON_Delete(o);return n;
}
#define sendto test_sendto
'''
cases=[]
def event(session='a'*32,seq=5,people=2,frames=8,model='yolov5',**changes):
    d=dict(type='event',session=session,seq=seq,people=people,frames=frames,model=model)
    d['auth']=hmac.new(key,f'{session}|{seq}|{people}|{frames}|{model}'.encode(),hashlib.sha256).hexdigest()
    d.update(changes)
    return d

def add(packet,applied,acks,now=1000000,ip='127.0.0.1',port=37866):cases.append(dict(packet=packet,applied=applied,acks=acks,now=now,ip=ip,port=port))
add(event(),1,1)
add(event(),1,2) # duplicate only ACK
add(event(seq=4),1,2)
add(event(seq=6,auth='0'*64),1,2)
add(event(seq=6),1,2,ip='127.0.0.2')
add(event(seq=6),1,2,port=37867)
add(event(seq=6,people=-1),1,2)
add(event(seq=6,people=10000),1,2)
add(event(seq=6,model='YOLOv5'),1,2)
add(event(session='b'*32,seq=1),1,2)
add(event(session='b'*32,seq=1),2,3,now=5000000)
add(event(seq=7),2,3,now=9000000) # retired session
add(event(session='b'*32,seq=2),3,4,now=9000000)
add(event(session='b'*32,seq=2),3,5,now=14000000) # duplicate doesn't renew freshness
add(event(session='c'*32,seq=0),4,6,now=14000000)
# 40 handoffs spaced >3s; retirement expiry allows normal long-running use.
for i in range(40):add(event(session=f'{i+100:032x}',seq=0),5+i,7+i,now=18000000+i*4000000)
body=['int main(void){struct sockaddr_in from={.sin_family=AF_INET};']
for c in cases:
    packet=json.dumps(c['packet'],separators=(',',':'))
    body.append('fake_now=%d;from.sin_addr.s_addr=inet_addr(%s);from.sin_port=htons(%d);{cJSON*o=cJSON_Parse(%s);assert(o);datagram(o,&from);cJSON_Delete(o);}assert(applied==%d);assert(acks==%d);'%(c['now'],json.dumps(c['ip']),c['port'],json.dumps(packet),c['applied'],c['acks']))
body.append('puts("PASS actual C parser: independently signed HMAC, duplicate/old seq, bad auth/source/port/model/ranges, offline takeover, retired session, 40 restarts with expiry; UI-before-ACK");return 0;}')
(work/'test.c').write_text(preamble+'\n#include <arpa/inet.h>\n'+functions+'\n'+'\n'.join(body))
cmd=['cc','-std=c11','-Wno-deprecated-declarations','-I'+str(cjson),'-I'+str(root/'firmware/main/APP'),'-I/opt/homebrew/opt/openssl@3/include',str(work/'test.c'),str(cjson/'cJSON.c'),'-L/opt/homebrew/opt/openssl@3/lib','-lcrypto','-lm','-o',str(work/'test')]
subprocess.run(cmd,check=True,capture_output=True)
subprocess.run([str(work/'test')],check=True)
print('Software only; no physical Wi-Fi/display/ACK claim. Temp harness permissions 0700.')
