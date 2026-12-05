"""Start only the already installed and accepted pose services. No deployment."""
SCRIPT=r'''set -eu
primary=/home/sunrise/digua-yolo-wireless/releases/pose-v46-health-299a58dc3f5f
sidecar=/home/sunrise/digua-pose-v46/releases/v46-36ebbe409027809f
test "$(readlink -f /home/sunrise/digua-yolo-wireless/current)" = "$primary"
test "$(readlink -f /home/sunrise/digua-pose-v46/current)" = "$sidecar"
(cd "$primary"; sha256sum -c SHA256SUMS >/dev/null)
(cd "$sidecar"; sha256sum -c SHA256SUMS >/dev/null)
test -f /home/sunrise/digua-pose-v46/data/candidate.sqlite3
systemctl show digua-yolo.service -p ExecStart --value | grep -q -- '--model tros-body'
systemctl show digua-pose-v46.service -p ExecStart --value | grep -q -- '--enable-pose59'
if systemctl is-active --quiet digua-pose-v45.service; then echo 'V4.5服务运行中，拒绝启动并行候选' >&2; exit 1; fi
sudo -n systemctl start digua-yolo.service digua-pose-v46.service
echo '已连接RDK并启动已验证姿态服务；正在等待摄像头与ESP认证ACK'
'''
