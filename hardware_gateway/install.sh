#!/usr/bin/env bash
# Run once on RDK; refuses to replace existing installations.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
[[ $EUID == 0 ]] || { echo '请在 RDK 以 sudo 运行'; exit 1; }
IP="$(python3 -c 'import ipaddress,sys; print(ipaddress.IPv4Address(sys.argv[1]))' "${1:?传入 RDK 局域网 IPv4}")"
HOST="$(hostname -s)"
[[ "$HOST" =~ ^[a-zA-Z0-9-]+$ ]] || exit 1
for command in mosquitto mosquitto_passwd openssl ss systemctl; do command -v "$command" >/dev/null || { echo "缺少 $command"; exit 1; }; done
for path in /opt/alan-gateway /etc/alan-gateway /etc/alan-mqtt /etc/systemd/system/alan-gateway.service /etc/systemd/system/alan-mqtt.service; do
  [[ ! -e "$path" ]] || { echo "已有安装: $path"; exit 1; }
done
for port in 18883 8883 8780 9000; do
  [[ -z "$(ss -H -lntu "sport = :$port")" ]] || { echo "端口冲突: $port"; exit 1; }
done
getent passwd alan-gateway >/dev/null || useradd --system --user-group --no-create-home --shell /usr/sbin/nologin alan-gateway
install -d -m 0755 /opt/alan-gateway
install -m 0644 gateway.py bus.py diagnostics.py requirements.txt index.html /opt/alan-gateway/
python3 -m venv /opt/alan-gateway/.venv
/opt/alan-gateway/.venv/bin/pip install -r /opt/alan-gateway/requirements.txt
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
install -g mosquitto -m 0640 deployment/mosquitto.conf deployment/acl /etc/alan-mqtt/
python3 - <<'PY'
import json,secrets
from pathlib import Path
p=Path('/etc/alan-gateway/config.json')
c=json.loads(Path('config.example.json').read_text())
c.update(mqtt_password=secrets.token_hex(32),web_token=secrets.token_urlsafe(32))
p.write_text(json.dumps(c,indent=2)+'\n')
# Create a Mosquitto plaintext password file, then hash via mosquitto_passwd -U.
Path('/etc/alan-mqtt/passwords').write_text('gateway:'+c['mqtt_password']+'\n')
PY
mosquitto_passwd -U /etc/alan-mqtt/passwords
chgrp mosquitto /etc/alan-mqtt/passwords
chmod 0640 /etc/alan-mqtt/passwords
chgrp alan-gateway /etc/alan-gateway/config.json
chmod 0640 /etc/alan-gateway/config.json
install -m 0644 deployment/alan-{gateway,mqtt}.service /etc/systemd/system/
if [[ -d /etc/avahi/services ]]; then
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
printf '\n访问 https://%s:8780 （先导入并信任 alan-ca.crt）\n证书: /etc/alan-gateway/alan-ca.crt\n令牌: sudo 查看 /etc/alan-gateway/config.json 中 web_token（不要公开）\n' "$IP"
