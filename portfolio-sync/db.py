"""
SQLite persistence layer.
Stores trades cumulatively so each daily sync only adds new records.
"""
import sqlite3
import json
from pathlib import Path
from datetime import datetime, timezone

DB_PATH = Path(__file__).parent / "cache" / "portfolio.db"


def _conn():
    DB_PATH.parent.mkdir(exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with _conn() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS trades (
            id          TEXT PRIMARY KEY,
            broker      TEXT NOT NULL,
            trade_date  TEXT NOT NULL,
            symbol      TEXT NOT NULL,
            isin        TEXT DEFAULT '',
            exchange    TEXT DEFAULT '',
            segment     TEXT DEFAULT 'EQ',
            txn_type    TEXT NOT NULL,
            quantity    REAL NOT NULL,
            price       REAL NOT NULL,
            gross_amount REAL NOT NULL,
            charges     REAL DEFAULT 0,
            net_cash_flow REAL NOT NULL,
            source      TEXT DEFAULT 'api-sync',
            raw_key     TEXT UNIQUE,
            created_at  TEXT DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS holdings (
            symbol      TEXT NOT NULL,
            broker      TEXT NOT NULL,
            quantity    REAL NOT NULL,
            avg_price   REAL NOT NULL,
            ltp         REAL DEFAULT 0,
            isin        TEXT DEFAULT '',
            exchange    TEXT DEFAULT 'NSE',
            updated_at  TEXT,
            PRIMARY KEY (symbol, broker)
        );

        CREATE TABLE IF NOT EXISTS sync_log (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            synced_at    TEXT,
            broker       TEXT,
            trades_added INTEGER DEFAULT 0,
            status       TEXT,
            error        TEXT
        );
        """)


def upsert_trades(trades: list[dict]) -> int:
    """Insert new trades, skip duplicates via raw_key. Returns count added."""
    added = 0
    with _conn() as con:
        for t in trades:
            try:
                con.execute("""
                    INSERT OR IGNORE INTO trades
                    (id, broker, trade_date, symbol, isin, exchange, segment,
                     txn_type, quantity, price, gross_amount, charges, net_cash_flow,
                     source, raw_key)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """, (
                    t["id"], t["broker"], t["trade_date"], t["symbol"],
                    t.get("isin", ""), t.get("exchange", ""), t.get("segment", "EQ"),
                    t["txn_type"], t["quantity"], t["price"],
                    t["gross_amount"], t.get("charges", 0), t["net_cash_flow"],
                    t.get("source", "api-sync"), t.get("raw_key"),
                ))
                if con.execute("SELECT changes()").fetchone()[0]:
                    added += 1
            except Exception:
                pass
    return added


def upsert_holdings(holdings: list[dict]):
    now = datetime.now(timezone.utc).isoformat()
    with _conn() as con:
        for h in holdings:
            con.execute("""
                INSERT INTO holdings (symbol, broker, quantity, avg_price, ltp, isin, exchange, updated_at)
                VALUES (?,?,?,?,?,?,?,?)
                ON CONFLICT(symbol, broker) DO UPDATE SET
                    quantity=excluded.quantity,
                    avg_price=excluded.avg_price,
                    ltp=excluded.ltp,
                    isin=excluded.isin,
                    updated_at=excluded.updated_at
            """, (
                h["symbol"], h["broker"], h["quantity"], h["avg_price"],
                h.get("ltp", 0), h.get("isin", ""), h.get("exchange", "NSE"), now
            ))


def get_all_trades() -> list[dict]:
    with _conn() as con:
        rows = con.execute(
            "SELECT * FROM trades ORDER BY trade_date ASC"
        ).fetchall()
    return [dict(r) for r in rows]


def get_holdings() -> list[dict]:
    with _conn() as con:
        rows = con.execute(
            "SELECT * FROM holdings ORDER BY symbol"
        ).fetchall()
    return [dict(r) for r in rows]


def log_sync(broker: str, trades_added: int, status: str, error: str = ""):
    now = datetime.now(timezone.utc).isoformat()
    with _conn() as con:
        con.execute(
            "INSERT INTO sync_log (synced_at, broker, trades_added, status, error) VALUES (?,?,?,?,?)",
            (now, broker, trades_added, status, error)
        )


def last_sync_time() -> str | None:
    with _conn() as con:
        row = con.execute(
            "SELECT synced_at FROM sync_log WHERE status='ok' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    return row["synced_at"] if row else None
