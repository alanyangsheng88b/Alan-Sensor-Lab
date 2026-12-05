#!/usr/bin/env python3
"""User-authorized RDK Wi-Fi migration over USB; credentials stay in memory."""
from pathlib import Path
import serial,time,re,getpass,json,sys,shlex
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from runtime import ROOT,RUN,CFG
base=RUN
port=CFG['rdk_debug_port'];ssid=CFG.get('wifi_ssid','Lester-Guest')
result={'port':port,'target_ssid':ssid,'credentials_logged':False,'status':'IN_PROGRESS'}
status=base/'rdk-wifi-migration-result.json'
ser=serial.Serial(port=None,baudrate=115200,timeout=.1)
ser.dtr=False;ser.rts=False;ser.port=port
ansi=re.compile(rb'\x1b(?:\[[0-?]*[ -/]*[@-~]|.)')
def wait(pattern,seconds):
 buf=bytearray();end=time.monotonic()+seconds
 while time.monotonic()<end:
  buf.extend(ser.read(4096));clean=ansi.sub(b'',bytes(buf))
  if re.search(pattern,clean,re.I|re.M):return clean
 raise RuntimeError('串口等待超时；未记录原始认证输出。')
def send(s):ser.write(s.encode());ser.flush()
def command(cmd,seconds=10):
 marker='__RDK_CMD_DONE__'
 send(cmd+"; printf '\\n"+marker+"%s\\n' \"$?\"\r")
 data=wait(rb'^'+marker.encode()+rb'\d+\r?$',seconds)
 rc=int(re.search(rb'^'+marker.encode()+rb'(\d+)\r?$',data,re.M).group(1))
 return data.decode(errors='replace'),rc
try:
 ser.open();send('\r')
 data=wait(rb'(?:^|\n)(?:ubuntu )?login:|sunrise@[^\r\n]*[$#] ?',8)
 if re.search(rb'(?:^|\n)(?:ubuntu )?login:',data,re.I):
  send('sunrise\r');wait(rb'Password:',8)
  credential=getpass.getpass('RDK sunrise 登录密码（不回显、不记录）：')
  send(credential+'\r');del credential
  data=wait(rb'Login incorrect|(?:^|\n)(?:ubuntu )?login:|sunrise@[^\r\n]*[$#] ?',15)
  if re.search(rb'Login incorrect|(?:^|\n)(?:ubuntu )?login:',data,re.I):raise RuntimeError('RDK登录未通过；请重新运行并在Terminal输入，不要在聊天发送密码。')
 print('RDK串口登录成功。',flush=True)
 _,rc=command('sudo -n true')
 prefix='sudo -n ' if rc==0 else ''
 result['sudo_noninteractive_available']=rc==0
 send(prefix+"nmcli -w 90 --ask device wifi connect "+shlex.quote(ssid)+" ifname wlan0; printf '\\n__RDK_WIFI_DONE__%s\\n' \"$?\"\r")
 buf=bytearray();end=time.monotonic()+115;password_sent=False;done=None
 while time.monotonic()<end:
  buf.extend(ser.read(4096));clean=ansi.sub(b'',bytes(buf))
  found=re.search(rb'^__RDK_WIFI_DONE__(\d+)\r?$',clean,re.M)
  if found:done=int(found.group(1));break
  if not password_sent and re.search(rb'Password[^\r\n]*:',clean,re.I):
   credential=getpass.getpass(ssid+' Wi-Fi密码（不回显、不记录）：')
   send(credential+'\r');del credential
   password_sent=True;buf.clear()
 if done is None:raise RuntimeError('网络连接等待超时；未保存认证过程。')
 result['nmcli_returncode']=done
 if done:
  # Only known error categories are retained, never raw credential-stage output.
  text=bytes(buf).decode(errors='replace').lower()
  category='nmcli_failed'
  for fragment in ['not authorized','no network with ssid','secrets were required','activation failed','authentication failed']:
   if fragment in text:category=fragment
  result['error_category']=category;raise RuntimeError('Wi-Fi连接失败：'+category)
 data,rc=command('ip -4 -o addr show dev wlan0')
 matches=re.findall(r'inet (\d+\.\d+\.\d+\.\d+)/(\d+)',data)
 result['ipv4']=[{'address':ip,'prefix':int(mask)} for ip,mask in matches]
 # Read safe state fields only; no connection secrets are queried.
 data,rc=command('nmcli -g GENERAL.STATE,GENERAL.CONNECTION device show wlan0')
 lines=[x.strip() for x in data.replace('\r','').splitlines()]
 result['active_connection_seen']=any(x==ssid for x in lines)
 result['status']='CONNECTED' if result['ipv4'] and result['active_connection_seen'] else 'STATE_NEEDS_CHECK'
 if result['status']=='CONNECTED':
  CFG['host']=result['ipv4'][0]['address'];(ROOT/'connection.json').write_text(json.dumps(CFG,ensure_ascii=False,indent=2)+'\n')
 print('RDK网络连接检查完成，新IP：'+', '.join(x['address'] for x in result['ipv4']),flush=True)
except Exception as e:
 result['status']='FAILED';result['error']=str(e);print(str(e),flush=True)
finally:
 if ser.is_open:ser.close()
 status.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
 print('结果已保存；密码未记录。',flush=True)
