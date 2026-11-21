#!/bin/bash
set -eux
mkdir -p /etc/docker
cat > /etc/docker/daemon.json <<'EOF'
{"exec-opts": ["native.cgroupdriver=cgroupfs"]}
EOF
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y docker.io docker-compose-v2 rsync python3
usermod -aG docker ubuntu
systemctl enable --now docker
touch /var/tmp/bench-ready
