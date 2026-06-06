#!/bin/bash
# deploy.sh — Run this on a fresh Ubuntu 22.04 VM to set up the paper trader agent.
# Usage: bash deploy.sh

set -e
echo "=== Paper Trader — Server Setup ==="

# ── 1. System packages ─────────────────────────────────────────────────────────
echo "[1/6] Installing system packages..."
sudo apt-get update -q
sudo apt-get install -y python3 python3-pip python3-venv git curl nodejs npm

# ── 2. Clone the repo ──────────────────────────────────────────────────────────
echo "[2/6] Cloning repo..."
if [ -d "$HOME/paper-trader" ]; then
  echo "  Repo already exists, pulling latest..."
  cd "$HOME/paper-trader" && git pull
else
  git clone https://github.com/Avishgit700/paper-trader.git "$HOME/paper-trader"
  cd "$HOME/paper-trader"
fi

# ── 3. Python venv + deps ──────────────────────────────────────────────────────
echo "[3/6] Setting up Python environment..."
cd "$HOME/paper-trader"
python3 -m venv .venv
.venv/bin/pip install --quiet -r requirements.txt

# ── 4. Copy .env if not present ────────────────────────────────────────────────
if [ ! -f "$HOME/paper-trader/.env" ]; then
  cp "$HOME/paper-trader/.env.example" "$HOME/paper-trader/.env"
  echo ""
  echo "  *** ACTION REQUIRED ***"
  echo "  Edit $HOME/paper-trader/.env and add your keys:"
  echo "    nano $HOME/paper-trader/.env"
  echo ""
fi

# ── 5. Install systemd service ─────────────────────────────────────────────────
echo "[5/6] Installing systemd service..."
sudo tee /etc/systemd/system/paper-trader.service > /dev/null <<EOF
[Unit]
Description=Paper Trading Agent
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$USER
WorkingDirectory=$HOME/paper-trader/agent
ExecStart=$HOME/paper-trader/.venv/bin/python main.py
Restart=always
RestartSec=10
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable paper-trader
sudo systemctl start paper-trader

# ── 6. Open firewall port for API ──────────────────────────────────────────────
echo "[6/6] Opening firewall port 8090..."
sudo iptables -I INPUT -p tcp --dport 8090 -j ACCEPT
# Make it persist across reboots
sudo apt-get install -y iptables-persistent -q
sudo netfilter-persistent save

echo ""
echo "=== Setup Complete ==="
echo ""
echo "Agent status:  sudo systemctl status paper-trader"
echo "Agent logs:    sudo journalctl -u paper-trader -f"
echo "Restart agent: sudo systemctl restart paper-trader"
echo ""
echo "API running at: http://$(curl -s ifconfig.me):8090/health"
