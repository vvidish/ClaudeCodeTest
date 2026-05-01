"""
Daily scheduler — triggers a sync at 6:00 PM IST every weekday.

Run alongside server.py:
  python scheduler.py

Or run both together:
  python server.py &  python scheduler.py
"""
import logging
import httpx
from apscheduler.schedulers.blocking import BlockingScheduler
from pathlib import Path
import json

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger(__name__)

CONFIG_PATH = Path(__file__).parent / "config.json"


def _sync_hour() -> int:
    try:
        cfg = json.loads(CONFIG_PATH.read_text())
        return cfg.get("scheduler", {}).get("hour", 18)
    except Exception:
        return 18


def _sync_minute() -> int:
    try:
        cfg = json.loads(CONFIG_PATH.read_text())
        return cfg.get("scheduler", {}).get("minute", 0)
    except Exception:
        return 0


def run_sync():
    log.info("Scheduled sync starting…")
    try:
        resp = httpx.post("http://localhost:8000/api/sync/trigger", timeout=120)
        result = resp.json()
        log.info(
            f"Sync complete — "
            f"Upstox: {result.get('upstox')}, "
            f"Email: {result.get('email')}, "
            f"Total in DB: {result.get('total_trades_in_db')}"
        )
        if result.get("errors"):
            for err in result["errors"]:
                log.warning(f"  Sync warning: {err}")
    except Exception as e:
        log.error(f"Scheduled sync failed: {e}")


if __name__ == "__main__":
    scheduler = BlockingScheduler(timezone="Asia/Kolkata")
    hour = _sync_hour()
    minute = _sync_minute()

    # Weekdays only (Mon–Fri)
    scheduler.add_job(run_sync, "cron", day_of_week="mon-fri", hour=hour, minute=minute)

    log.info(f"Scheduler started — daily sync at {hour:02d}:{minute:02d} IST (Mon–Fri)")
    log.info("Press Ctrl+C to stop.")
    scheduler.start()
