"""
Portfolio Sync — local FastAPI server.

Endpoints:
  GET  /api/status                   → health + last sync time
  GET  /api/transactions             → all trades (dashboard format)
  GET  /api/holdings                 → current holdings
  GET  /api/sync/upstox/auth         → open browser for Upstox OAuth
  GET  /api/sync/upstox/callback     → OAuth redirect handler
  POST /api/sync/trigger             → run a full sync now
  POST /api/import                   → accept transactions from dashboard (one-time CSV import)

Run:
  python server.py
"""
import json
import logging
import webbrowser
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse

import db
from brokers import upstox as upstox_broker
from brokers.email_parser import EmailParser

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger(__name__)

CONFIG_PATH = Path(__file__).parent / "config.json"

app = FastAPI(title="Portfolio Sync")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def load_config() -> dict:
    if not CONFIG_PATH.exists():
        raise HTTPException(500, "config.json not found. Copy config.json.example and fill in your credentials.")
    return json.loads(CONFIG_PATH.read_text())


def save_config(cfg: dict):
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2))


@app.on_event("startup")
def startup():
    db.init_db()
    log.info("Portfolio Sync server started on http://localhost:8000")


# ------------------------------------------------------------------ #
#  STATUS
# ------------------------------------------------------------------ #
@app.get("/api/status")
def status():
    return {
        "server": "running",
        "last_synced": db.last_sync_time(),
    }


# ------------------------------------------------------------------ #
#  DATA — serve to dashboard
# ------------------------------------------------------------------ #
@app.get("/api/transactions")
def get_transactions():
    """Returns all trades in the format expected by portfolio-xirr.html."""
    raw = db.get_all_trades()
    # Convert snake_case DB fields → camelCase dashboard fields
    out = []
    for t in raw:
        out.append({
            "id": t["id"],
            "broker": t["broker"],
            "tradeDate": t["trade_date"],
            "symbol": t["symbol"],
            "isin": t.get("isin", ""),
            "exchange": t.get("exchange", "NSE"),
            "segment": t.get("segment", "EQ"),
            "txnType": t["txn_type"],
            "quantity": t["quantity"],
            "price": t["price"],
            "grossAmount": t["gross_amount"],
            "charges": t.get("charges", 0),
            "netCashFlow": t["net_cash_flow"],
            "source": t.get("source", "api-sync"),
            "audit": f"synced from {t['broker']} ({t.get('source', 'api-sync')})",
        })
    return out


@app.get("/api/holdings")
def get_holdings():
    return db.get_holdings()


# ------------------------------------------------------------------ #
#  UPSTOX OAUTH
# ------------------------------------------------------------------ #
@app.get("/api/sync/upstox/auth")
def upstox_auth():
    cfg = load_config()
    url = upstox_broker.get_auth_url(
        cfg["upstox"]["api_key"],
        cfg["upstox"]["redirect_uri"],
    )
    webbrowser.open(url)
    return HTMLResponse("""
    <html><body style="font-family:sans-serif;padding:2rem;background:#0d1117;color:#e6edf3">
    <h2>Upstox login opened in your browser.</h2>
    <p>Approve the request, then close this tab.</p>
    </body></html>
    """)


@app.get("/api/sync/upstox/callback")
async def upstox_callback(code: str):
    cfg = load_config()
    try:
        token = await upstox_broker.exchange_code(
            code,
            cfg["upstox"]["api_key"],
            cfg["upstox"]["api_secret"],
            cfg["upstox"]["redirect_uri"],
        )
        cfg["upstox"]["access_token"] = token
        save_config(cfg)
        log.info("Upstox access token saved.")
    except Exception as e:
        log.error(f"Upstox OAuth failed: {e}")
        return HTMLResponse(f"<h2>OAuth error: {e}</h2>", status_code=400)

    return HTMLResponse("""
    <html><body style="font-family:sans-serif;padding:2rem;background:#0d1117;color:#e6edf3">
    <h2>✓ Upstox connected!</h2>
    <p>You can close this tab. The dashboard will auto-sync shortly.</p>
    </body></html>
    """)


# ------------------------------------------------------------------ #
#  SYNC TRIGGER
# ------------------------------------------------------------------ #
@app.post("/api/sync/trigger")
async def trigger_sync():
    cfg = load_config()
    results = {"upstox": None, "email": None, "errors": []}

    # ── Upstox API ──
    access_token = cfg.get("upstox", {}).get("access_token", "")
    if access_token:
        try:
            holdings = await upstox_broker.fetch_holdings(access_token)
            db.upsert_holdings(holdings)

            pnl_trades = await upstox_broker.fetch_pnl_trades(access_token)
            added = db.upsert_trades(pnl_trades)
            db.log_sync("Upstox", added, "ok")
            results["upstox"] = {"holdings": len(holdings), "trades_added": added}
            log.info(f"Upstox: {len(holdings)} holdings, {added} new trades")
        except Exception as e:
            msg = str(e)
            db.log_sync("Upstox", 0, "error", msg)
            results["errors"].append(f"Upstox: {msg}")
            log.error(f"Upstox sync failed: {e}")
    else:
        results["errors"].append("Upstox: no access token — visit /api/sync/upstox/auth first")

    # ── Email (Zerodha + Groww) ──
    email_cfg = cfg.get("email", {})
    if email_cfg.get("address") and email_cfg.get("app_password"):
        try:
            parser = EmailParser(email_cfg)
            email_trades = parser.fetch_all_trades(days_back=cfg.get("email", {}).get("days_back", 90))
            added = db.upsert_trades(email_trades)
            db.log_sync("Email", added, "ok")
            results["email"] = {"trades_added": added}
            log.info(f"Email: {added} new trades")
        except Exception as e:
            msg = str(e)
            db.log_sync("Email", 0, "error", msg)
            results["errors"].append(f"Email: {msg}")
            log.error(f"Email sync failed: {e}")
    else:
        results["errors"].append("Email: not configured in config.json")

    total = db.get_all_trades()
    results["total_trades_in_db"] = len(total)
    return results


# ------------------------------------------------------------------ #
#  ONE-TIME IMPORT from dashboard CSV upload
# ------------------------------------------------------------------ #
@app.post("/api/import")
async def import_transactions(request: Request):
    """
    Accepts a JSON array of transaction objects from the dashboard
    (when user does a manual file upload and clicks 'Save to sync server').
    """
    body = await request.json()
    trades = []
    for t in body:
        trade_date = t.get("tradeDate") or t.get("trade_date", "")
        # Accept ISO strings or date objects
        if hasattr(trade_date, "strftime"):
            trade_date = trade_date.strftime("%Y-%m-%d")
        elif trade_date:
            trade_date = str(trade_date)[:10]

        trades.append({
            "id": t.get("id", ""),
            "broker": t.get("broker", "Unknown"),
            "trade_date": trade_date,
            "symbol": t.get("symbol", ""),
            "isin": t.get("isin", ""),
            "exchange": t.get("exchange", "NSE"),
            "segment": t.get("segment", "EQ"),
            "txn_type": t.get("txnType") or t.get("txn_type", "buy"),
            "quantity": float(t.get("quantity", 0)),
            "price": float(t.get("price", 0)),
            "gross_amount": float(t.get("grossAmount") or t.get("gross_amount", 0)),
            "charges": float(t.get("charges", 0)),
            "net_cash_flow": float(t.get("netCashFlow") or t.get("net_cash_flow", 0)),
            "source": "file-import",
            "raw_key": f"import|{t.get('broker')}|{t.get('txnType')}|{t.get('symbol')}|{trade_date}|{t.get('quantity')}|{t.get('price')}",
        })

    added = db.upsert_trades(trades)
    db.log_sync("Import", added, "ok")
    return {"imported": len(trades), "new": added}


if __name__ == "__main__":
    uvicorn.run(app, host="localhost", port=8000, log_level="info")
