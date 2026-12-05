"""Project-local configuration and pinned SSH session, no stored credentials."""
from pathlib import Path
import json,os,hashlib,subprocess,sys,stat
ROOT=Path(__file__).resolve().parent.parent
RUN=ROOT/'.run';RUN.mkdir(mode=0o700,exist_ok=True);RUN.chmod(0o700)
LOGS=ROOT/'logs/runtime';LOGS.mkdir(parents=True,exist_ok=True)
CFG=json.loads((ROOT/'connection.json').read_text())
PYTHON=ROOT/'.venv/bin/python'
URL=f"http://127.0.0.1:{CFG['local_port']}"
state=RUN/'ssh-session.json'
s=json.loads(state.read_text()) if state.exists() else {}
if s.get('host')==CFG['host']:
 CONTROL=Path(s['control_path'])
else:
 d=Path('/private/tmp')/('rdk-yolo-'+str(os.getuid())+'-'+hashlib.sha256(str(ROOT).encode()).hexdigest()[:10])
 d.mkdir(mode=0o700,exist_ok=True);d.chmod(0o700)
 CONTROL=d/('ssh-'+CFG['host'])
 state.write_text(json.dumps({'host':CFG['host'],'control_path':str(CONTROL)},indent=2)+'\n')
def ensure_control_dir():
 # Cached metadata survives /private/tmp cleanup; repair before every SSH attempt.
 d=CONTROL.parent
 d.mkdir(mode=0o700,exist_ok=True)
 info=d.lstat()
 if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid():
  raise RuntimeError('SSH控制套接字目录必须是当前用户拥有的真实目录：'+str(d))
 d.chmod(0o700)
def ssh_options():
 ensure_control_dir()
 return ['-F','/dev/null','-o','ControlPath='+str(CONTROL),'-o','UserKnownHostsFile="'+str(RUN/'known_hosts')+'"','-o','StrictHostKeyChecking=yes','-o','HostKeyAlgorithms=ssh-ed25519','-o','ConnectTimeout=6','-o','ServerAliveInterval=15','-o','ServerAliveCountMax=3']
def target():return CFG.get('user','sunrise')+'@'+CFG['host']
def ensure_ssh():
 global CONTROL
 if subprocess.run(['ssh',*ssh_options(),'-O','check',target()],capture_output=True).returncode==0:return
 from discovery import find
 host=find(CFG,RUN)
 if host!=CFG['host']:
  CFG['host']=host;(ROOT/'connection.json').write_text(json.dumps(CFG,ensure_ascii=False,indent=2)+'\n')
  CONTROL=CONTROL.parent/('ssh-'+host)
  state.write_text(json.dumps({'host':host,'control_path':str(CONTROL)},indent=2)+'\n')
 key=ROOT/'.private/ssh/rdk_ed25519'
 identity=['-o','IdentitiesOnly=yes','-i',str(key)] if key.exists() else []
 cmd=['ssh',*ssh_options(),*identity,'-o','PreferredAuthentications=publickey,password','-M','-fN','-o','ControlPersist=600',target()]
 # Public key works from desktop launchers without a terminal. Password remains fallback.
 if subprocess.run([*cmd[:-1],'-o','BatchMode=yes',cmd[-1]],capture_output=True).returncode==0:return
 if not sys.stdin.isatty():raise RuntimeError('免密码登录尚未就绪，请打开“配置设备网络.command”，或在Terminal运行启动器输入RDK密码。')
 print('请输入RDK登录密码；不回显、不保存。',flush=True)
 ensure_control_dir()
 subprocess.run([*cmd[:-1],'-o','NumberOfPasswordPrompts=1',cmd[-1]],check=True)
