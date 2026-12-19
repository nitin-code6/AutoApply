#!/usr/bin/env bash
# Installs or updates the AutoApply web version on a fresh Ubuntu server.
#   git clone https://github.com/nitin-code6/AutoApply.git && cd job-bot && bash deploy/install.sh
# Run it again later to update to the newest version; your settings and data are kept.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== 1/4 Docker =="
if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sudo sh
fi

# Small servers (1-2 GB of memory) need swap space so Chrome does not run out of memory.
mem_mb=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
if [ "$mem_mb" -lt 3500 ] && ! swapon --show | grep -q .; then
  echo "== Adding 4 GB of swap (this server has ${mem_mb} MB of memory) =="
  sudo fallocate -l 4G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab > /dev/null
fi

echo "== 2/4 Latest code =="
git pull --ff-only || true

echo "== 3/4 Settings =="
if [ ! -f .env ]; then
  ip=$(curl -fsS https://api.ipify.org)
  default_site="${ip//./-}.sslip.io"
  read -rp "Your email (this account becomes the owner with the Admin page): " owner
  read -rp "Your domain, if you have one pointed at this server [${default_site}]: " site
  site=${site:-$default_site}
  rand() { openssl rand -base64 48 | tr -d '\n/+='; }
  cat > .env <<EOF
SITE_ADDRESS=${site}
PUBLIC_URL=https://${site}
OWNER_EMAIL=${owner}
JWT_SECRET=$(rand)
SECRET_KEY=$(rand)
DATABASE_URL=
TZ=Asia/Kolkata
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
RESEND_API_KEY=
RESEND_FROM=
EOF
  chmod 600 .env
  echo "Saved settings in $(pwd)/.env"
fi

echo "== 4/4 Build and start (the first time takes 5-10 minutes) =="
sudo docker compose up -d --build

site=$(grep '^SITE_ADDRESS=' .env | cut -d= -f2)
echo
echo "AutoApply is starting at: https://${site}"
echo "Sign up there with your owner email. Your sign-up code is in the server log:"
echo "  sudo docker compose logs app | grep owner"
