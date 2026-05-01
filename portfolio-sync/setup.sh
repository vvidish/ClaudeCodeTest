#!/bin/bash
# Portfolio Sync — one-time setup

set -e
cd "$(dirname "$0")"

echo "=== Portfolio Sync Setup ==="

# Python 3.11+ required
python3 --version

# Create virtualenv
if [ ! -d ".venv" ]; then
  echo "Creating virtual environment…"
  python3 -m venv .venv
fi

echo "Installing dependencies…"
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt

# Copy config template if needed
if [ ! -f "config.json" ]; then
  cp config.json.example config.json
  echo ""
  echo "✅ config.json created. Fill in your credentials:"
  echo "   • Upstox API key & secret  →  https://developer.upstox.com"
  echo "   • Gmail address + App Password  →  myaccount.google.com/apppasswords"
  echo "   • Then run: ./start.sh"
else
  echo "✅ config.json already exists."
fi

echo ""
echo "=== Setup complete ==="
echo "Next steps:"
echo "  1. Edit config.json with your credentials"
echo "  2. Run:  ./start.sh"
