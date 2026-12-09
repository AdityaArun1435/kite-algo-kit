#!/usr/bin/env bash
# Set up kite-algo-kit on a fresh Ubuntu 22.04/24.04 server (e.g. AWS Lightsail Mumbai, static IP attached).
# Usage: curl -fsSL https://raw.githubusercontent.com/AdityaArun1435/kite-algo-kit/main/deploy/setup_server.sh | bash
set -euo pipefail
sudo timedatectl set-timezone Asia/Kolkata
sudo apt-get update -y
sudo apt-get install -y ca-certificates curl git ufw
if ! command -v docker >/dev/null; then
  curl -fsSL https://get.docker.com | sudo sh
  sudo usermod -aG docker "$USER"
fi
# Only SSH is open to the internet. Dashboard and OpenAlgo are reached through an SSH tunnel.
sudo ufw allow OpenSSH
sudo ufw --force enable
[ -d kite-algo-kit ] || git clone https://github.com/AdityaArun1435/kite-algo-kit.git
cd kite-algo-kit
mkdir -p data openalgo
[ -f data/.env ] || cp .env.example data/.env
echo
echo "Next:"
echo "  1. Fill in openalgo/.env (see docs/deploy.md) and data/.env"
echo "  2. Log out and back in (docker group), then: cd kite-algo-kit && docker compose up -d --build"
echo "  3. From your laptop: ssh -L 5000:127.0.0.1:5000 -L 8000:127.0.0.1:8000 ubuntu@<static-ip>"
echo "     then open http://127.0.0.1:5000 (Zerodha login) and http://127.0.0.1:8000 (dashboard)"
