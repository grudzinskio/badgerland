#!/bin/bash
# First-boot setup for the BadgerLand server (EC2 user data, Ubuntu 24.04).
# Installs Docker with the compose plugin and adds swap. See docs/DEPLOY.md.
set -euxo pipefail

# 2 GB swap: headroom for image builds and index rebuilds on a 2 GB instance.
if [ ! -f /swapfile ]; then
  fallocate -l 2G /swapfile
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi
echo 'vm.swappiness=10' > /etc/sysctl.d/99-badgerland.conf
sysctl --system >/dev/null

# Docker Engine + compose plugin from Docker's official script.
curl -fsSL https://get.docker.com | sh
mkdir -p /etc/docker
# Cap container logs so they can't fill the disk.
cat > /etc/docker/daemon.json <<'JSON'
{ "log-driver": "json-file", "log-opts": { "max-size": "10m", "max-file": "3" } }
JSON
systemctl enable docker
systemctl restart docker
usermod -aG docker ubuntu

touch /var/lib/badgerland-ready
