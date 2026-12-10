#!/usr/bin/env bash
# One-time setup of a fresh Oracle Cloud Ampere A1 VM (Ubuntu 24.04, arm64) for Detonate AI.
# Run on the VM as the default "ubuntu" user:  bash deploy/setup.sh
set -euo pipefail

# Docker and Compose from Ubuntu's own packages.
sudo apt-get update
sudo apt-get install -y docker.io docker-compose-v2 docker-buildx git
sudo usermod -aG docker "$USER"

# Oracle's Ubuntu images block every port except SSH in iptables. Open 80 and 443 (HTTPS + HTTP/3),
# before the REJECT rule, and keep the change after a reboot.
for rule in "-p tcp --dport 80" "-p tcp --dport 443" "-p udp --dport 443"; do
  # shellcheck disable=SC2086
  sudo iptables -C INPUT $rule -m state --state NEW -j ACCEPT 2>/dev/null ||
    sudo iptables -I INPUT 6 $rule -m state --state NEW -j ACCEPT
done
sudo apt-get install -y iptables-persistent
sudo netfilter-persistent save

echo "Done. Log out and back in (for the docker group), then follow deploy/README.md step 4."
