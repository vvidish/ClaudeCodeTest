"""
Email parser for Zerodha (PDF contract notes) and Groww (HTML trade confirmations).
Connects via IMAP — works with Gmail App Passwords.
"""
import imaplib
import email
import io
import re
import uuid
import logging
from datetime import datetime, timedelta

import pdfplumber
from bs4 import BeautifulSoup
from dateutil import parser as dateparser

log = logging.getLogger(__name__)

# Zerodha sender patterns
ZERODHA_SENDERS = ["no-reply@zerodha.com", "donotreply@zerodha.com", "contract@zerodha.com"]
# Groww sender patterns
GROWW_SENDERS = ["no-reply@groww.in", "noreply@groww.in", "support@groww.in", "trade@groww.in"]

SYMBOL_NORMALIZE = {
    'TRANSRAILLIGHTINGLIMITED': 'TRANSRAILL',
    'UJJIVANSMALLFINANCEBANKLIM': 'UJJIVSFIN',
    'EQUITASSMALLFINANCEBANK': 'EQUITASBNK',
    'NUVAMAWEALTHMANAGEMENTLIMIT': 'NUVAMA',
    'NARAYANAHRUDAYALAYALIMITED': 'NH',
    'SANSERAENGINEERINGLIMITED': 'SANSERA',
    'GLENMARKLIFESCIENCESLIMITED': 'GLS',
    'SBICARDSANDPAYMENTSERVICES': 'SBICARD',
    'SBILIFEINSURANCECOLTD': 'SBILIFE',
}


def _normalize_symbol(raw: str) -> str:
    cleaned = re.sub(r'\s+(EQ|BE|N1|SM|BL|IL)$', '', raw.strip(), flags=re.IGNORECASE)
    cleaned = re.sub(r'^(NSE:|BSE:)', '', cleaned).strip().upper()
    key = re.sub(r'[\s\-]', '', cleaned).upper()
    return SYMBOL_NORMALIZE.get(key, cleaned)


def _parse_date(s: str) -> str | None:
    """Parse a date string to YYYY-MM-DD, return None on failure."""
    if not s:
        return None
    try:
        return dateparser.parse(s, dayfirst=True).strftime("%Y-%m-%d")
    except Exception:
        return None


def _make_trade(broker, trade_date, symbol, txn_type, qty, price, charges=0.0,
                isin="", exchange="NSE", raw_key=None) -> dict | None:
    if not symbol or qty <= 0 or price <= 0:
        return None
    gross = qty * price
    net = -(gross + charges) if txn_type == "buy" else (gross - charges)
    if raw_key is None:
        raw_key = f"{broker}|{txn_type}|{symbol}|{trade_date}|{qty}|{price}"
    return {
        "id": str(uuid.uuid5(uuid.NAMESPACE_URL, raw_key)),
        "broker": broker,
        "trade_date": trade_date,
        "symbol": symbol,
        "isin": isin,
        "exchange": exchange,
        "segment": "EQ",
        "txn_type": txn_type,
        "quantity": qty,
        "price": price,
        "gross_amount": gross,
        "charges": charges,
        "net_cash_flow": net,
        "source": "email-parse",
        "raw_key": raw_key,
    }


class EmailParser:
    def __init__(self, config: dict):
        self.host = config.get("imap_host", "imap.gmail.com")
        self.address = config["address"]
        self.password = config["app_password"]

    def _connect(self) -> imaplib.IMAP4_SSL:
        mail = imaplib.IMAP4_SSL(self.host)
        mail.login(self.address, self.password)
        return mail

    def fetch_all_trades(self, days_back: int = 90) -> list[dict]:
        trades = []
        mail = self._connect()
        mail.select("INBOX")

        date_since = (datetime.now() - timedelta(days=days_back)).strftime("%d-%b-%Y")

        trades.extend(self._fetch_zerodha(mail, date_since))
        trades.extend(self._fetch_groww(mail, date_since))

        mail.logout()
        log.info(f"Email parse: {len(trades)} trades found")
        return trades

    # ------------------------------------------------------------------ #
    #  ZERODHA — PDF contract notes
    # ------------------------------------------------------------------ #
    def _fetch_zerodha(self, mail, date_since: str) -> list[dict]:
        trades = []
        for sender in ZERODHA_SENDERS:
            _, msg_ids = mail.search(None, f'(FROM "{sender}" SINCE "{date_since}")')
            for mid in (msg_ids[0] or b"").split():
                _, data = mail.fetch(mid, "(RFC822)")
                msg = email.message_from_bytes(data[0][1])
                email_date = _parse_date(msg.get("Date", "")) or datetime.now().strftime("%Y-%m-%d")

                for part in msg.walk():
                    if part.get_content_type() == "application/pdf":
                        pdf_bytes = part.get_payload(decode=True)
                        parsed = self._parse_zerodha_pdf(pdf_bytes, email_date)
                        trades.extend(parsed)
                        log.info(f"Zerodha PDF: {len(parsed)} trades from email {mid}")
        return trades

    def _parse_zerodha_pdf(self, pdf_bytes: bytes, fallback_date: str) -> list[dict]:
        """
        Zerodha contract note PDF table columns (typical):
        Trade No | Order No | Trade Time | Security/Symbol | B/S | Qty | Gross Rate | Brokerage | Net Rate | Closing Rate | Net Total
        """
        trades = []
        try:
            with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
                # Extract trade date from first page text (e.g. "Trade Date: 15/01/2025")
                first_text = pdf.pages[0].extract_text() or ""
                date_match = re.search(
                    r'(?:trade\s*date|contract\s*date)[:\s]+(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})',
                    first_text, re.IGNORECASE
                )
                trade_date = _parse_date(date_match.group(1)) if date_match else fallback_date

                for page in pdf.pages:
                    tables = page.extract_tables()
                    for table in tables:
                        for row in table or []:
                            if not row or len(row) < 7:
                                continue
                            # Identify B/S column — typically index 4 in Zerodha format
                            action_raw = str(row[4] or "").strip().upper()
                            if action_raw not in ("B", "S", "BUY", "SELL"):
                                continue

                            symbol_raw = str(row[3] or "").strip()
                            symbol = _normalize_symbol(symbol_raw)

                            try:
                                qty = float(str(row[5] or "0").replace(",", "").strip())
                                price = float(str(row[6] or "0").replace(",", "").strip())
                            except ValueError:
                                continue

                            # Brokerage is usually index 7
                            try:
                                charges = float(str(row[7] or "0").replace(",", "").strip())
                            except (ValueError, IndexError):
                                charges = 0.0

                            # Trade time may contain the actual date (DD/MM/YYYY HH:MM)
                            time_cell = str(row[2] or "").strip()
                            row_date = _parse_date(time_cell[:10]) or trade_date

                            txn_type = "buy" if action_raw in ("B", "BUY") else "sell"
                            t = _make_trade(
                                "Zerodha", row_date, symbol, txn_type,
                                qty, price, charges,
                                raw_key=f"zerodha|{txn_type}|{symbol}|{row_date}|{qty}|{price}"
                            )
                            if t:
                                trades.append(t)
        except Exception as e:
            log.error(f"Zerodha PDF parse error: {e}")
        return trades

    # ------------------------------------------------------------------ #
    #  GROWW — HTML trade confirmation emails
    # ------------------------------------------------------------------ #
    def _fetch_groww(self, mail, date_since: str) -> list[dict]:
        trades = []
        for sender in GROWW_SENDERS:
            _, msg_ids = mail.search(None, f'(FROM "{sender}" SINCE "{date_since}")')
            for mid in (msg_ids[0] or b"").split():
                _, data = mail.fetch(mid, "(RFC822)")
                msg = email.message_from_bytes(data[0][1])
                email_date = _parse_date(msg.get("Date", "")) or datetime.now().strftime("%Y-%m-%d")
                subject = str(msg.get("Subject", "")).lower()

                # Only process trade confirmation emails
                if not any(kw in subject for kw in ("order", "trade", "executed", "bought", "sold", "purchase")):
                    continue

                body_html = ""
                body_text = ""
                for part in msg.walk():
                    ct = part.get_content_type()
                    if ct == "text/html":
                        body_html = part.get_payload(decode=True).decode("utf-8", errors="ignore")
                    elif ct == "text/plain" and not body_text:
                        body_text = part.get_payload(decode=True).decode("utf-8", errors="ignore")

                parsed = self._parse_groww_email(body_html or body_text, email_date, use_html=bool(body_html))
                trades.extend(parsed)
                log.info(f"Groww email: {len(parsed)} trades from email {mid}")
        return trades

    def _parse_groww_email(self, body: str, fallback_date: str, use_html: bool = True) -> list[dict]:
        trades = []

        if use_html:
            soup = BeautifulSoup(body, "lxml")
            text = soup.get_text(" ", strip=True)
        else:
            text = body

        # Pattern 1: "BUY 10 shares of RELIANCE at ₹2500.00"
        pattern1 = re.compile(
            r'\b(BUY|SELL|BOUGHT|SOLD)\b[\s\S]{0,30}?'
            r'(\d+(?:\.\d+)?)\s*(?:shares?|units?|qty)[\s\S]{0,30}?'
            r'(?:of\s+)?([A-Z][A-Z0-9&\s\-]{1,40}?)'
            r'(?:\s+at\s+|\s+@\s+|\s+price\s+)[₹Rs.\s]*'
            r'([\d,]+(?:\.\d+)?)',
            re.IGNORECASE
        )
        for m in pattern1.finditer(text):
            action_raw, qty_s, sym_raw, price_s = m.groups()
            txn_type = "sell" if action_raw.upper() in ("SELL", "SOLD") else "buy"
            symbol = _normalize_symbol(sym_raw.strip())
            try:
                qty = float(qty_s.replace(",", ""))
                price = float(price_s.replace(",", ""))
            except ValueError:
                continue
            t = _make_trade("Groww", fallback_date, symbol, txn_type, qty, price)
            if t:
                trades.append(t)

        # Pattern 2: Table-based HTML — look for table rows with stock/qty/price/type cells
        if use_html and not trades:
            soup = BeautifulSoup(body, "lxml")
            for table in soup.find_all("table"):
                rows = table.find_all("tr")
                headers = [th.get_text(strip=True).lower() for th in (rows[0].find_all(["th", "td"]) if rows else [])]
                if not any(h in headers for h in ("symbol", "stock", "qty", "quantity")):
                    continue
                for row in rows[1:]:
                    cells = [td.get_text(strip=True) for td in row.find_all("td")]
                    if len(cells) < 3:
                        continue
                    # Best-effort column matching
                    row_dict = dict(zip(headers, cells))
                    sym_raw = row_dict.get("symbol") or row_dict.get("stock") or row_dict.get("scrip", "")
                    qty_s = row_dict.get("qty") or row_dict.get("quantity", "0")
                    price_s = row_dict.get("price") or row_dict.get("rate", "0")
                    action_raw = row_dict.get("type") or row_dict.get("action") or row_dict.get("side", "buy")

                    symbol = _normalize_symbol(sym_raw)
                    txn_type = "sell" if "sell" in action_raw.lower() else "buy"
                    try:
                        qty = float(re.sub(r"[^\d.]", "", qty_s))
                        price = float(re.sub(r"[^\d.]", "", price_s))
                    except ValueError:
                        continue
                    t = _make_trade("Groww", fallback_date, symbol, txn_type, qty, price)
                    if t:
                        trades.append(t)

        return trades
