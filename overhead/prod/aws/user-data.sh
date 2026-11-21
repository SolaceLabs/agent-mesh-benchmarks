#!/bin/bash
# Instance setup for the runtime benchmark: Docker with the cgroupfs driver (overhead/prod/cgmon.py
# reads /sys/fs/cgroup/docker/<id>), Compose v2, rsync and Python. The instance powers itself off,
# which terminates it, after MAX_HOURS so a forgotten run cannot keep billing.
set -eux
shutdown -h +__MAX_MINUTES__
mkdir -p /etc/docker
cat > /etc/docker/daemon.json <<'EOF'
{"exec-opts": ["native.cgroupdriver=cgroupfs"]}
EOF
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y docker.io docker-compose-v2 rsync python3
usermod -aG docker ubuntu
systemctl enable --now docker
touch /var/tmp/bench-ready
