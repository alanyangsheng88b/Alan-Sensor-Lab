"""Evidence-based connection guidance; never infer power loss from SSH silence."""
def guidance(result):
 ssh=result.get('ssh',{});ports=result.get('serial',[])
 if result.get('online'):
  if result.get('pose',{}).get('error'):return {'state':'恢复预览','reason':'SSH命令成功，视频接口尚不可用','next':'正在自动恢复独立隧道；无需重启姿态服务。'}
  return {'state':'在线','reason':'固定指纹、公钥认证和命令执行成功','next':'可以打开终端或预览。'}
 if ssh.get('reachable') and not ssh.get('fingerprint'):return {'state':'身份校验失败','reason':'SSH端口可达，但固定指纹未通过','next':'已阻止登录，请人工核实设备身份，不要关闭指纹校验。'}
 if ssh.get('fingerprint') and not ssh.get('authenticated'):
  return {'state':'SSH重新认证','reason':result.get('error') or '认证尚未成功','next':'检查项目私钥权限及sunrise公钥授权；如需安装公钥，先在Terminal登录，安装前另行确认，不覆盖authorized_keys。'}
 if ports:
  p=ports[0]
  return {'state':'自动发现','reason':'尚未找到可认证的RDK；不能据此判断断电或Wi-Fi故障','next':('串口被占用，请恢复原screen会话，勿重复打开。' if p.get('busy') else 'USB已连接；可通过串口登录查看Wi-Fi/IP，并确认Mac与RDK处于可互通网络。')}
 return {'state':'连接中断 → 自动发现','reason':'网络未发现RDK，USB也未枚举','next':'检查电源、USB数据线及Mac当前网络；设备恢复后会低频自动重连。'}
