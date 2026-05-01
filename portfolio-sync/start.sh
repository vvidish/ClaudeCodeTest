#!/bin/bash
# Start the Portfolio Sync server + daily scheduler

cd "$(dirname "$0")"

if [ ! -f "config.json" ]; then
  echo "Error: config.json not found. Run setup.sh first."
  exit 1
fi

if [ ! -d ".venv" ]; then
  echo "Error: .venv not found. Run setup.sh first."
  exit 1
fi

echo "Starting Portfolio Sync…"
echo "  Server:    http://localhost:8000"
echo "  Dashboard: open portfolio-xirr.html in your browser"
echo ""
echo "Press Ctrl+C to stop."
echo ""

# Start server in background, scheduler in foreground
.venv/bin/python server.py &
SERVER_PID=$!

trap "kill $SERVER_PID 2>/dev/null; exit" INT TERM

sleep 1
.venv/bin/python scheduler.py
