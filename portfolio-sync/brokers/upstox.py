"""
Upstox API v2 integration.
- OAuth 2.0 (daily token refresh required)
- Fetches long-term holdings and trade P&L for the current FY
"""
import httpx
import uuid
import re
from datetime import datetime, timezone

BASE_URL = "https://api.upstox.com/v2"

# Same normalization map as portfolio-xirr.html
SYMBOL_NORMALIZE = {
    'TRANSRAILLIGHTINGLIMITED': 'TRANSRAILL',
    'TRANSRAILLIGHTING': 'TRANSRAILL',
    'UJJIVANSMALLFINANCEBANKLIM': 'UJJIVSFIN',
    'UJJIVANSMALLFINANCEBANK': 'UJJIVSFIN',
    'EQUITASSMALLFINANCEBANK': 'EQUITASBNK',
    'EQUITASHOLDINGSLIMITED': 'EQUITAS',
    'NUVAMAWEALTHMANAGEMENTLIMIT': 'NUVAMA',
    'NUVAMAWEALTHMANAGEMENT': 'NUVAMA',
    'NARAYANAHRUDAYALAYALIMITED': 'NH',
    'NARAYANAHRUDAYALAYA': 'NH',
    'SANSERAENGINEERINGLIMITED': 'SANSERA',
    'SANSERAENGINEERING': 'SANSERA',
    'GLENMARKLIFESCIENCESLIMITED': 'GLS',
    'GLENMARKLIFESCIENCES': 'GLS',
    'SBICARDSANDPAYMENTSERVICES': 'SBICARD',
    'SBILIFEINSURANCECOLTD': 'SBILIFE',
}


def get_auth_url(api_key: str, redirect_uri: str) -> str:
    return (
        f"https://api.upstox.com/v2/login/authorization/dialog"
        f"?response_type=code"
        f"&client_id={api_key}"
        f"&redirect_uri={redirect_uri}"
    )


async def exchange_code(code: str, api_key: str, api_secret: str, redirect_uri: str) -> str:
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            f"{BASE_URL}/login/authorization/token",
            data={
                "code": code,
                "client_id": api_key,
                "client_secret": api_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        resp.raise_for_status()
        return resp.json()["access_token"]


def _headers(access_token: str) -> dict:
    return {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/json",
    }


def _current_fy() -> str:
    """Returns Upstox FY string e.g. '2425' for FY 2024-25."""
    now = datetime.now()
    year = now.year if now.month >= 4 else now.year - 1
    return f"{year % 100:02d}{(year + 1) % 100:02d}"


def _normalize_symbol(raw: str) -> str:
    cleaned = re.sub(r'[-\s](EQ|BE|N1|SM)$', '', raw.strip(), flags=re.IGNORECASE)
    cleaned = re.sub(r'^(NSE:|BSE:)', '', cleaned).strip().upper()
    key = re.sub(r'\s+', '', cleaned).upper()
    return SYMBOL_NORMALIZE.get(key, cleaned)


async def fetch_holdings(access_token: str) -> list[dict]:
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{BASE_URL}/portfolio/long-term-holdings",
            headers=_headers(access_token),
        )
        resp.raise_for_status()
    holdings = []
    for h in resp.json().get("data", []) or []:
        symbol = _normalize_symbol(h.get("tradingsymbol", ""))
        if not symbol:
            continue
        holdings.append({
            "symbol": symbol,
            "broker": "Upstox",
            "quantity": float(h.get("quantity", 0)),
            "avg_price": float(h.get("average_price", 0)),
            "ltp": float(h.get("last_price", 0)),
            "isin": h.get("isin", ""),
            "exchange": h.get("exchange", "NSE"),
        })
    return holdings


async def fetch_pnl_trades(access_token: str) -> list[dict]:
    """
    Fetches realized P&L from Upstox for the current FY.
    Each record represents a closed position (buy+sell pair).
    We model each as two transactions: a buy and a sell.
    NOTE: Upstox P&L API returns aggregated data, not individual trade dates.
          We use the financial year start as the approximate buy date.
    """
    fy = _current_fy()
    fy_start_year = 2000 + int(fy[:2])
    fy_start = f"{fy_start_year}-04-01"
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    trades = []
    async with httpx.AsyncClient(timeout=30) as client:
        for segment in ["EQ"]:
            page = 1
            while True:
                resp = await client.get(
                    f"{BASE_URL}/trade-profit-loss/data",
                    headers=_headers(access_token),
                    params={
                        "segment": segment,
                        "financial_year": fy,
                        "page_number": page,
                        "page_size": 500,
                    },
                )
                if resp.status_code != 200:
                    break
                data = resp.json().get("data", {}) or {}
                items = data.get("trades_and_pnl", []) or []

                for item in items:
                    symbol = _normalize_symbol(item.get("tradingsymbol", ""))
                    if not symbol:
                        continue

                    buy_qty = float(item.get("buy_quantity") or 0)
                    buy_avg = float(item.get("buy_average") or 0)
                    sell_qty = float(item.get("sell_quantity") or 0)
                    sell_avg = float(item.get("sell_average") or 0)
                    # trade_date is the sell date when available
                    sell_date = item.get("trade_date") or today
                    buy_date = fy_start  # approximation — no buy date in P&L API

                    if buy_qty > 0 and buy_avg > 0:
                        gross = buy_qty * buy_avg
                        raw_key = f"upstox|buy|{symbol}|{buy_date}|{buy_qty}|{buy_avg}"
                        trades.append({
                            "id": str(uuid.uuid5(uuid.NAMESPACE_URL, raw_key)),
                            "broker": "Upstox",
                            "trade_date": buy_date,
                            "symbol": symbol,
                            "isin": item.get("isin", ""),
                            "exchange": "NSE",
                            "segment": segment,
                            "txn_type": "buy",
                            "quantity": buy_qty,
                            "price": buy_avg,
                            "gross_amount": gross,
                            "charges": 0,
                            "net_cash_flow": -gross,
                            "source": "api-sync",
                            "raw_key": raw_key,
                        })

                    if sell_qty > 0 and sell_avg > 0:
                        gross = sell_qty * sell_avg
                        raw_key = f"upstox|sell|{symbol}|{sell_date}|{sell_qty}|{sell_avg}"
                        trades.append({
                            "id": str(uuid.uuid5(uuid.NAMESPACE_URL, raw_key)),
                            "broker": "Upstox",
                            "trade_date": sell_date,
                            "symbol": symbol,
                            "isin": item.get("isin", ""),
                            "exchange": "NSE",
                            "segment": segment,
                            "txn_type": "sell",
                            "quantity": sell_qty,
                            "price": sell_avg,
                            "gross_amount": gross,
                            "charges": 0,
                            "net_cash_flow": gross,
                            "source": "api-sync",
                            "raw_key": raw_key,
                        })

                if len(items) < 500:
                    break
                page += 1

    return trades
