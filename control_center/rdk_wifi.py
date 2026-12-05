"""RDK-only checkpoint transaction. prepare never switches; activate requires confirmation."""
import json,sys,uuid
import dbus
BUS=dbus.SystemBus();PATH='/org/freedesktop/NetworkManager'
NM=dbus.Interface(BUS.get_object('org.freedesktop.NetworkManager',PATH),'org.freedesktop.NetworkManager')
def props(path,interface):return dbus.Interface(BUS.get_object('org.freedesktop.NetworkManager',path),'org.freedesktop.DBus.Properties').GetAll(interface)
def connection(path):return dbus.Interface(BUS.get_object('org.freedesktop.NetworkManager',path),'org.freedesktop.NetworkManager.Settings.Connection')
def execute(d):
 dev=NM.GetDeviceByIpIface('wlan0');action=d['action']
 manager=dbus.Interface(BUS.get_object('org.freedesktop.NetworkManager',PATH+'/Settings'),'org.freedesktop.NetworkManager.Settings')
 if action=='profiles':
  rows=[]
  for path in manager.ListConnections():
   settings=connection(path).GetSettings()
   if '802-11-wireless' in settings and settings['802-11-wireless'].get('mode','infrastructure')=='infrastructure':
    rows.append({'ssid':bytes(settings['802-11-wireless']['ssid']).decode(errors='replace'),'priority':int(settings['connection'].get('autoconnect-priority',0)),'autoconnect':bool(settings['connection'].get('autoconnect',True))})
  return {'profiles':rows}
 if action=='prepare':
  ssid=d['ssid'];pw=d['password']
  if not 0<len(ssid.encode())<=32 or any(c in ssid+pw for c in '\0\r\n'):raise ValueError('网络输入格式无效')
  active=props(dev,'org.freedesktop.NetworkManager.Device')['ActiveConnection']
  if str(active)=='/' and not d.get('allow_offline'):raise ValueError('原网络未连接，拒绝切换')
  previous=props(active,'org.freedesktop.NetworkManager.Connection.Active') if str(active)!='/' else {'Uuid':''}
  cp=NM.CheckpointCreate([dev],dbus.UInt32(90),dbus.UInt32(2))
  try:
   if not pw:
    for path in manager.ListConnections():
     saved=connection(path).GetSettings()
     if '802-11-wireless' in saved and saved['802-11-wireless'].get('mode','infrastructure')=='infrastructure' and bytes(saved['802-11-wireless']['ssid'])==ssid.encode():
      return {'checkpoint':str(cp),'profile':str(path),'uuid':str(saved['connection']['uuid']),'previous_uuid':str(previous['Uuid'])}
   uid=str(uuid.uuid4());settings={'connection':{'id':'alan-v47-'+uid,'uuid':uid,'type':'802-11-wireless','autoconnect':False},'802-11-wireless':{'ssid':dbus.ByteArray(ssid.encode()),'mode':'infrastructure'},'ipv4':{'method':'auto'},'ipv6':{'method':'auto'}}
   if pw:settings['802-11-wireless-security']={'key-mgmt':'wpa-psk','psk':pw}
   manager=dbus.Interface(BUS.get_object('org.freedesktop.NetworkManager',PATH+'/Settings'),'org.freedesktop.NetworkManager.Settings')
   profile=manager.AddConnectionUnsaved(settings)
   return {'checkpoint':str(cp),'profile':str(profile),'uuid':uid,'previous_uuid':str(previous['Uuid'])}
  except Exception:NM.CheckpointRollback(cp);raise
 cp=d['checkpoint']
 if not cp.startswith(PATH+'/Checkpoint/') or not cp.rsplit('/',1)[-1].isdigit():raise ValueError('无效事务')
 if action=='activate':
  NM.ActivateConnection(dbus.ObjectPath(d['profile']),dev,dbus.ObjectPath('/'));return {'pending':True}
 if action=='rollback':NM.CheckpointRollback(cp);return {'ok':True}
 if action=='keep':
  active=props(dev,'org.freedesktop.NetworkManager.Device')['ActiveConnection']
  current=props(active,'org.freedesktop.NetworkManager.Connection.Active')
  if str(current['Uuid'])!=d['uuid']:raise ValueError('新网络尚未连接，不能保存')
  c=connection(d['profile']);settings=c.GetSettings();settings['connection']['autoconnect']=True;settings['connection']['autoconnect-priority']=dbus.Int32(d.get('priority',100));c.Update(settings)
  NM.CheckpointDestroy(cp);return {'ok':True}
 raise ValueError('未知操作')
if __name__=='__main__':
 try:print(json.dumps(execute(json.load(sys.stdin))))
 except Exception:print(json.dumps({'error':'配网未完成；检查权限、密码或等待90秒本机回滚'}));sys.exit(1)
