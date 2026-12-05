#!/usr/bin/env python3
"""Passive DGC4 verification on the RDK. No injected commands or key output."""
import argparse
import json
from pathlib import Path
import shlex
from release import ROOT, bundle, ssh

PROBE = r'''
import json,pathlib,socket,statistics,struct,sys,time,urllib.request
base=pathlib.Path(DEST);sys.path.insert(0,str(base/'rdk'))
from control import decode
key=bytes.fromhex(pathlib.Path('/home/sunrise/.config/digua-yolo/wireless-key').read_text().strip())
status=json.load(urllib.request.urlopen('http://127.0.0.1:8080/status',timeout=3))
wireless=status['wireless'];expected_session=wireless['session'];esp=wireless['esp_host']
requests={};replies={};latencies=[];invalid=0;request_packets=0;reply_packets=0;state=[]
with socket.socket(socket.AF_PACKET,socket.SOCK_RAW,socket.htons(3)) as sock:
    sock.bind(('wlan0',0));sock.settimeout(.2)
    start=time.monotonic()
    while time.monotonic()-start<SECONDS:
        try:packet=sock.recv(4096)
        except socket.timeout:continue
        if len(packet)<42:continue
        ethertype=struct.unpack_from('!H',packet,12)[0];offset=14
        if ethertype==0x8100 and len(packet)>=46:
            ethertype=struct.unpack_from('!H',packet,16)[0];offset=18
        if ethertype!=0x0800 or packet[offset+9]!=17:continue
        iplen=(packet[offset]&15)*4
        if iplen<20 or len(packet)<offset+iplen+8:continue
        sport,dport,udp_len=struct.unpack_from('!HHH',packet,offset+iplen)
        if (sport,dport) not in ((37867,37868),(37868,37867)):continue
        src=socket.inet_ntoa(packet[offset+12:offset+16]);dst=socket.inet_ntoa(packet[offset+16:offset+20])
        if esp not in (src,dst):continue
        body=packet[offset+iplen+8:offset+iplen+udp_len]
        try:kind,session,rid,payload=decode(body,key)
        except (ValueError,TypeError,UnicodeError):invalid+=1;continue
        if session!=expected_session:continue
        now=time.monotonic()-start
        if kind==1 and sport==37867 and src==esp:
            request_packets+=1;requests.setdefault(rid,{'time_s':now,'op':payload.get('op')})
        elif kind==2 and sport==37868 and dst==esp:
            reply_packets+=1;replies[rid]={'time_s':now,'ok':payload.get('ok'),'status':payload.get('status')}
            if rid in requests:latencies.append((now-requests[rid]['time_s'])*1000)
            result=payload.get('result',{})
            state.append({'request_id':rid,'ok':payload.get('ok'),'status':payload.get('status'),'source_fresh':result.get('source_fresh'),'people_in_page':len(result.get('people',[])),'action_status':result.get('action',{}).get('status'),'learning_active':result.get('learning',{}).get('active')})
matched=[rid for rid in requests if rid in replies and replies[rid]['ok'] is True]
out={'scope':'passive actual ESP/RDK DGC4 on wlan0, HMAC and active session verified; no command injection','request_packets':request_packets,'unique_requests':len(requests),'reply_packets':reply_packets,'matched_successful_requests':len(matched),'invalid_packets_from_endpoint':invalid,'request_ops':sorted(set(str(v['op']) for v in requests.values())),'rdk_request_receive_to_reply_send_ms_median':statistics.median(latencies) if latencies else None,'rdk_request_receive_to_reply_send_ms_max':max(latencies) if latencies else None,'state_replies':state,'continuous_new_requests_after_replies':len(requests)>3 and request_packets==len(requests) and len(matched)>=len(requests)-1}
print(json.dumps(out,ensure_ascii=False,indent=2))
'''


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--seconds',type=int,default=20)
    a=ap.parse_args()
    if not 5<=a.seconds<=30:ap.error('use 5-30 seconds')
    dest='/home/sunrise/digua-pose-v45/releases/'+bundle()[0]
    code=PROBE.replace('DEST',repr(dest)).replace('SECONDS',str(a.seconds))
    r=ssh('sudo -n python3 -c '+shlex.quote(code),timeout=a.seconds+8)
    out=ROOT/'validation/2026-10-29-pose-v45-hardware'
    out.mkdir(exist_ok=True)
    (out/'wireless-probe.stderr.log').write_bytes(r.stderr)
    if r.stdout:(out/'wireless-probe.json').write_bytes(r.stdout)
    r.check_returncode()
    result=json.loads(r.stdout)
    print(json.dumps({k:v for k,v in result.items() if k!='state_replies'},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
