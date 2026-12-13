#!/bin/bash
# First-boot setup for the OnBusiness Tender Match instance (Amazon Linux 2023, arm64).
# Runs from user data on every new instance. Safe to run again.
#
# Reads /etc/onbusiness-gem/stack.env (non-secret stack values written by user data).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=/dev/null
source /etc/onbusiness-gem/stack.env

DATA_DIR=/var/lib/onbusiness-gem
APP_UID=10001
LITESTREAM_VERSION=0.5.20
LITESTREAM_SHA256=3d6161620c67fbaa040e17a3cc829216199ecb6b0e0773d77ea93b0c75230328
LOG_DIR=/var/log/onbusiness-gem

log() { echo "[install] $*"; }

mkdir -p "$LOG_DIR"
exec > >(tee -a "$LOG_DIR/install.log") 2>&1

log "packages"
dnf install -y docker amazon-cloudwatch-agent amazon-ecr-credential-helper sqlite jq xfsprogs
systemctl enable --now docker
mkdir -p /root/.docker
echo '{"credsStore": "ecr-login"}' > /root/.docker/config.json

if ! /usr/local/bin/litestream version 2>/dev/null | grep -qx "$LITESTREAM_VERSION"; then
  log "litestream $LITESTREAM_VERSION"
  tmp="$(mktemp -d)"
  curl -fsSL --retry 5 -o "$tmp/litestream.tar.gz" \
    "https://github.com/benbjohnson/litestream/releases/download/v${LITESTREAM_VERSION}/litestream-${LITESTREAM_VERSION}-linux-arm64.tar.gz"
  echo "${LITESTREAM_SHA256}  $tmp/litestream.tar.gz" | sha256sum -c -
  tar -xzf "$tmp/litestream.tar.gz" -C "$tmp" litestream
  install -m 0755 "$tmp/litestream" /usr/local/bin/litestream
  rm -rf "$tmp"
fi

log "data volume $DATA_VOLUME_ID"
by_id="/dev/disk/by-id/nvme-Amazon_Elastic_Block_Store_${DATA_VOLUME_ID/-/}"
imds_token="$(curl -fsS -X PUT http://169.254.169.254/latest/api/token \
  -H 'X-aws-ec2-metadata-token-ttl-seconds: 300')"
instance_id="$(curl -fsS -H "X-aws-ec2-metadata-token: $imds_token" \
  http://169.254.169.254/latest/meta-data/instance-id)"
# On a replacement the old instance holds the volume until CloudFormation terminates it at
# the end of the stack update, so wait up to 45 minutes for it to become available.
for _ in $(seq 1 540); do
  [ -e "$by_id" ] && break
  state="$(aws ec2 describe-volumes --region "$AWS_REGION" --volume-ids "$DATA_VOLUME_ID" \
    --query 'Volumes[0].State' --output text 2>/dev/null || echo unknown)"
  if [ "$state" = "available" ]; then
    log "attaching data volume to $instance_id"
    aws ec2 attach-volume --region "$AWS_REGION" --volume-id "$DATA_VOLUME_ID" \
      --instance-id "$instance_id" --device /dev/sdf >/dev/null || true
  fi
  sleep 5
done
if [ ! -e "$by_id" ]; then
  log "data volume is not attached; refusing to continue without persistent storage"
  exit 1
fi
device="$(readlink -f "$by_id")"
# Format only a blank volume. An existing filesystem is never touched.
if [ -z "$(blkid -o value -s TYPE "$device" || true)" ]; then
  log "formatting blank data volume"
  # XFS labels are limited to 12 characters.
  mkfs.xfs -L obgem-data "$device"
fi
uuid="$(blkid -o value -s UUID "$device")"
mkdir -p "$DATA_DIR"
if ! grep -q "UUID=$uuid " /etc/fstab; then
  echo "UUID=$uuid $DATA_DIR xfs defaults,nofail,noatime 0 2" >> /etc/fstab
fi
mountpoint -q "$DATA_DIR" || mount "$DATA_DIR"
install -d -o "$APP_UID" -g "$APP_UID" -m 0750 "$DATA_DIR" "$DATA_DIR/tmp"
chown "$APP_UID:$APP_UID" "$DATA_DIR"

log "configuration"
install -d -m 0755 /etc/onbusiness-gem
sed -e "s|\${BUCKET}|$BUCKET|g" -e "s|\${KMS_KEY_ARN}|$KMS_KEY_ARN|g" -e "s|\${AWS_REGION}|$AWS_REGION|g" \
  "$HERE/litestream.yml" > /etc/litestream.yml
chmod 0644 /etc/litestream.yml
sed -e "s|\${LOG_GROUP_SYSTEM}|$LOG_GROUP_SYSTEM|g" -e "s|\${METRICS_NAMESPACE}|$METRICS_NAMESPACE|g" \
  "$HERE/cloudwatch-agent.json" > /opt/aws/amazon-cloudwatch-agent/etc/onbusiness-gem.json
/opt/aws/amazon-cloudwatch-agent/bin/amazon-cloudwatch-agent-ctl -a fetch-config -m ec2 -s \
  -c file:/opt/aws/amazon-cloudwatch-agent/etc/onbusiness-gem.json

# Amazon Linux sudo does not accept a numeric uid. systemd units still use User=10001.
if ! id -u onbusiness >/dev/null 2>&1; then
  groupadd --system --gid "$APP_UID" onbusiness
  useradd --system --uid "$APP_UID" --gid "$APP_UID" --home-dir "$DATA_DIR" \
    --no-create-home --shell /sbin/nologin onbusiness
fi

log "restore SQLite from S3 only when app.db is absent"
if [ ! -e "$DATA_DIR/app.db" ]; then
  sudo -u onbusiness /usr/local/bin/litestream restore -config /etc/litestream.yml \
    -if-db-not-exists -if-replica-exists "$DATA_DIR/app.db"
fi

log "services"
install -m 0644 "$HERE"/systemd/*.service "$HERE"/systemd/*.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable onbusiness-gem.service litestream.service onbusiness-backup-verify.timer
systemctl restart onbusiness-gem.service
systemctl restart litestream.service
systemctl start onbusiness-backup-verify.timer
log "done"
