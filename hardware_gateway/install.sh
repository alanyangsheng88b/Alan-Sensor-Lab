#!/usr/bin/env bash
# Run once on RDK; refuses to replace existing installations.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
[[ $EUID == 0 ]] || { echo '请在 RDK 以 sudo 运行'; exit 1; }
IP="$(python3 -c 'import ipaddress,sys; a=ipaddress.IPv4Address(sys.argv[1]); allowed=any(a in ipaddress.IPv4Network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16","169.254.0.0/16")); assert allowed, "LAN IPv4 required"; print(a)' "${1:?传入 RDK 局域网 IPv4}")"
export IP
command -v flock >/dev/null
exec 9>/run/lock/alan-gateway-install.lock
flock -n 9 || { echo 'Another installer is active'; exit 1; }
ip -j -4 addr show | python3 -c 'import json,os,sys; assert any(x.get("local")==os.environ["IP"] for i in json.load(sys.stdin) for x in i.get("addr_info",[])), "IP is not assigned to this RDK"'
HOST="$(hostname -s)"
[[ "$HOST" =~ ^[a-zA-Z0-9-]+$ ]] || exit 1
for command in mosquitto mosquitto_passwd openssl ss systemctl runuser; do command -v "$command" >/dev/null || { echo "缺少 $command"; exit 1; }; done
for path in /opt/alan-gateway /etc/alan-gateway /etc/alan-mqtt /etc/systemd/system/alan-gateway.service /etc/systemd/system/alan-mqtt.service /etc/systemd/system/alan-gateway-recover.service; do
  [[ ! -e "$path" ]] || { echo "已有安装: $path"; exit 1; }
done
for port in 18883 8883 8780 9000; do
  [[ -z "$(ss -H -lntu "sport = :$port")" ]] || { echo "端口冲突: $port"; exit 1; }
done
# All managed paths were checked absent. Roll back only this transaction.
units_touched=0
avahi_created=0
committed=0
cleanup(){
  rc=$?
  trap - EXIT
  if [[ $committed == 0 ]]; then
    set +e
    if [[ $units_touched == 1 ]]; then
      for unit in alan-gateway.service alan-mqtt.service alan-gateway-recover.service; do
        systemctl show "$unit" -p Result -p ExecMainCode -p ExecMainStatus --no-pager
      done
      systemctl disable --now alan-gateway.service alan-mqtt.service
      systemctl stop alan-gateway-recover.service
      rm -f /etc/systemd/system/alan-gateway.service /etc/systemd/system/alan-mqtt.service /etc/systemd/system/alan-gateway-recover.service
      systemctl daemon-reload
    fi
    if [[ $avahi_created == 1 ]]; then rm -f /etc/avahi/services/alan-gateway.service; fi
    rm -rf -- /opt/alan-gateway /etc/alan-gateway /etc/alan-mqtt
    echo 'Initial install rolled back; existing network/vision services unchanged' >&2
    [[ $rc != 0 ]] || rc=1
  fi
  exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
getent passwd alan-gateway >/dev/null || useradd --system --user-group --no-create-home --shell /usr/sbin/nologin alan-gateway
install -d -m 0755 /opt/alan-gateway
install -m 0700 admin.py /opt/alan-gateway/admin.py
install -d -m 0755 /opt/alan-gateway/.bootstrap
install -m 0644 gateway.py bus.py diagnostics.py index.html /opt/alan-gateway/.bootstrap/
/usr/bin/python3 -I /opt/alan-gateway/admin.py initialize /opt/alan-gateway/.bootstrap
rm -rf -- /opt/alan-gateway/.bootstrap
install -m 0644 requirements.txt /opt/alan-gateway/
# Code/dependencies must be readable by the dedicated non-root service account.
# Keep the outer umask 077 for certificates, keys and credentials.
(
  umask 022
  python3 -m venv /opt/alan-gateway/.venv
  /opt/alan-gateway/.venv/bin/pip install --only-binary=:all: -r /opt/alan-gateway/requirements.txt
)
install -d -m 0750 -o root -g alan-gateway /etc/alan-gateway
install -d -m 0750 -o root -g mosquitto /etc/alan-mqtt
install -d -m 0700 /etc/alan-gateway/ca
openssl req -x509 -newkey rsa:3072 -nodes -sha256 -days 1825 -subj '/CN=Alan Gateway local CA' -addext 'basicConstraints=critical,CA:TRUE' -addext 'keyUsage=critical,keyCertSign,cRLSign' -keyout /etc/alan-gateway/ca/ca.key -out /etc/alan-gateway/ca/ca.crt
openssl req -new -newkey rsa:2048 -nodes -subj "/CN=$HOST.local" -keyout /etc/alan-gateway/server.key -out /etc/alan-gateway/ca/server.csr
printf 'subjectAltName=DNS:%s.local,IP:%s\nbasicConstraints=critical,CA:FALSE\nextendedKeyUsage=serverAuth\nkeyUsage=critical,digitalSignature,keyEncipherment\n' "$HOST" "$IP" >/etc/alan-gateway/ca/ext
openssl x509 -req -in /etc/alan-gateway/ca/server.csr -CA /etc/alan-gateway/ca/ca.crt -CAkey /etc/alan-gateway/ca/ca.key -CAcreateserial -days 365 -sha256 -extfile /etc/alan-gateway/ca/ext -out /etc/alan-gateway/server.crt
chgrp alan-gateway /etc/alan-gateway/server.{key,crt}
chmod 0640 /etc/alan-gateway/server.{key,crt}
install -m 0644 /etc/alan-gateway/ca/ca.crt /etc/alan-gateway/alan-ca.crt
install -g mosquitto -m 0640 /etc/alan-gateway/server.key /etc/alan-mqtt/server.key
install -g mosquitto -m 0640 /etc/alan-gateway/server.crt /etc/alan-mqtt/server.crt
install -g mosquitto -m 0640 deployment/acl /etc/alan-mqtt/
sed "s/@LAN_IPV4@/$IP/g" deployment/mosquitto.conf >/etc/alan-mqtt/mosquitto.conf
chgrp mosquitto /etc/alan-mqtt/mosquitto.conf
chmod 0640 /etc/alan-mqtt/mosquitto.conf
python3 - <<'PY'
import json,secrets,os
from pathlib import Path
p=Path('/etc/alan-gateway/config.json')
c=json.loads(Path('config.example.json').read_text())
c.update(mqtt_password=secrets.token_hex(32),web_token=secrets.token_urlsafe(32),web_bind=os.environ['IP'])
p.write_text(json.dumps(c,indent=2)+'\n')
# Create a Mosquitto plaintext password file, then hash via mosquitto_passwd -U.
Path('/etc/alan-mqtt/passwords').write_text('gateway:'+c['mqtt_password']+'\n')
PY
mosquitto_passwd -U /etc/alan-mqtt/passwords
chgrp mosquitto /etc/alan-mqtt/passwords
chmod 0640 /etc/alan-mqtt/passwords
chgrp alan-gateway /etc/alan-gateway/config.json
chmod 0640 /etc/alan-gateway/config.json
# Exercise the real interpreter, imports and TLS access with the service UID.
(
  cd /opt/alan-gateway/current
  runuser -u alan-gateway -- /opt/alan-gateway/.venv/bin/python -B -c '
import gateway, json, ssl
from pathlib import Path
cfg = json.loads(Path("/etc/alan-gateway/config.json").read_text())
assert gateway.lan_bind(cfg["web_bind"]) == cfg["web_bind"]
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.load_cert_chain("/etc/alan-gateway/server.crt", "/etc/alan-gateway/server.key")
assert len(cfg["web_token"]) >= 32
print("GATEWAY SERVICE UID PREFLIGHT PASSED")
'
)
units_touched=1
install -m 0644 deployment/alan-{gateway,mqtt,gateway-recover}.service /etc/systemd/system/
if [[ -d /etc/avahi/services && ! -e /etc/avahi/services/alan-gateway.service ]]; then
  avahi_created=1
  cat >/etc/avahi/services/alan-gateway.service <<'XML'
<?xml version="1.0" standalone='no'?>
<!DOCTYPE service-group SYSTEM "avahi-service.dtd">
<service-group><name replace-wildcards="yes">Alan Gateway on %h</name><service><type>_alan-gateway._tcp</type><port>8780</port></service></service-group>
XML
  chmod 0644 /etc/avahi/services/alan-gateway.service
fi
systemctl daemon-reload
systemctl enable --now alan-mqtt.service alan-gateway.service
systemctl is-active alan-mqtt.service alan-gateway.service
# Verify TLS web response and broker TLS handshake using the new local CA.
python3 - <<'PY'
import os, ssl, socket, time, urllib.request
ip=os.environ["IP"]
ctx=ssl.create_default_context(cafile="/etc/alan-gateway/alan-ca.crt")
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPSHandler(context=ctx))
for attempt in range(20):
    try:
        with opener.open("https://"+ip+":8780/",timeout=2) as r:
            assert r.status==200 and b"Alan Hardware Gateway" in r.read(65536)
        with socket.create_connection((ip,8883),timeout=2) as sock:
            with ctx.wrap_socket(sock,server_hostname=ip): pass
        break
    except (OSError,AssertionError):
        if attempt==19: raise
        time.sleep(1)
PY
systemctl is-active --quiet alan-mqtt.service
systemctl is-active --quiet alan-gateway.service
committed=1
printf '\n访问 https://%s:8780 （先导入并信任 alan-ca.crt）\n证书: /etc/alan-gateway/alan-ca.crt\n令牌: sudo 查看 /etc/alan-gateway/config.json 中 web_token（不要公开）\n' "$IP"
