"""Configure only the enumerated sunrise5 ECM network service; never set a router."""
import subprocess,re

def ensure_usb():
 def command(*args):
  p=subprocess.run(['networksetup',*args],capture_output=True,text=True,timeout=5)
  if p.returncode:raise RuntimeError('USB网络配置需要Mac管理员授权；请检查sunrise5网络服务')
  return p.stdout
 ports=command('-listallhardwareports')
 match=re.search(r'Hardware Port: sunrise5\nDevice: (\S+)',ports)
 if not match:return {'present':False,'note':'未枚举到sunrise5 USB-C网卡'}
 device=match[1];order=command('-listnetworkserviceorder');service=None
 for block in re.split(r'\n(?=\(\d+\))',order):
  if re.search(r'Device: '+re.escape(device)+r'\)',block):
   m=re.search(r'^\(\d+\) (.+)',block.strip());service=m[1] if m else None
 if not service:return {'present':True,'interface':device,'error':'USB网卡存在但没有对应网络服务，请在Mac网络设置添加该服务'}
 info=command('-getinfo',service)
 if 'Manual Configuration' not in info or 'IP address: 192.168.128.11\n' not in info:
  command('-setmanual',service,'192.168.128.11','255.255.255.0','')
 return {'present':True,'interface':device,'service':service,'address':'192.168.128.11','gateway':None}
