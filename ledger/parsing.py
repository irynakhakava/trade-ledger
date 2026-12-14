"""Parse the three broker exports into raw trade dicts or anomalies."""
import csv
import json
import re
from datetime import datetime, timezone
from decimal import Decimal

KNOWN_CURRENCIES = {"USD", "EUR", "PLN", "CHF", "GBP"}
BUY_WORDS = {"BUY", "B"}
SELL_WORDS = {"SELL", "S"}
_NUM = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)$")


def parse_number(text, decimal_comma=False):
    """Strict decimal parser. Raises ValueError on anything unexpected."""
    if text is None:
        raise ValueError("missing")
    s = str(text).strip().replace(" ", "").replace(" ", "")
    if decimal_comma:
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", "")
    if not _NUM.match(s):
        raise ValueError(f"not a number: {text!r}")
    return Decimal(s)


def parse_side(text):
    s = (text or "").strip().upper()
    if s in BUY_WORDS:
        return "BUY"
    if s in SELL_WORDS:
        return "SELL"
    return None


def read_text(path):
    data = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def build_trade(broker, source_file, source_row, raw, dt, ticker, side, currency,
                qty, price, fee, decimal_comma=False):
    """Validate one row. Returns (trade, None) or (None, anomaly)."""
    def bad(reason):
        return None, {"source_file": source_file, "source_row": source_row,
                      "reason": reason, "raw": raw}

    if dt is None:
        return bad("bad_date")
    ticker = (ticker or "").strip().upper()
    if not ticker:
        return bad("missing_ticker")
    side = parse_side(side)
    if side is None:
        return bad("bad_side")
    currency = (currency or "").strip().upper()
    if currency not in KNOWN_CURRENCIES:
        return bad("unknown_currency")
    try:
        qty = parse_number(qty, decimal_comma)
        price = parse_number(price, decimal_comma)
        fee = Decimal(0) if fee is None or str(fee).strip() == "" else parse_number(fee, decimal_comma)
    except ValueError:
        return bad("unparseable_number")
    if qty <= 0:
        return bad("non_positive_quantity")
    if price <= 0:
        return bad("non_positive_price")
    return {
        "trade_id": f"{broker}-{source_row}", "broker": broker, "dt": dt,
        "ticker": ticker, "side": side, "quantity": qty, "price": price,
        "currency": currency, "fee": fee, "source_file": source_file,
        "source_row": source_row, "raw": raw,
    }, None


def _utc(dt):
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).replace(microsecond=0)


def _date_only(text, fmt):
    try:
        return datetime.strptime(text.strip(), fmt).replace(tzinfo=timezone.utc)
    except (ValueError, AttributeError):
        return None


def _csv_rows(path, delimiter):
    """Yield (physical_line_no, raw_line, fields-dict) for non-blank data lines."""
    lines = read_text(path).replace("\r\n", "\n").replace("\r", "\n").split("\n")
    header = None
    for no, line in enumerate(lines, start=1):
        if no == 1:
            header = [h.strip().lower() for h in next(csv.reader([line], delimiter=delimiter))]
            continue
        if not line.strip():
            continue
        fields = next(csv.reader([line], delimiter=delimiter))
        yield no, line, dict(zip(header, [f.strip() for f in fields])), len(fields) >= len(header) - 1


def parse_broker_a(path, name):
    trades, anomalies = [], []
    for no, raw, f, ok in _csv_rows(path, ","):
        dt = _date_only(f.get("date", ""), "%m/%d/%Y")
        t, a = build_trade("A", name, no, raw, dt, f.get("symbol"), f.get("side"), "USD",
                           f.get("quantity"), f.get("price"), f.get("commission"))
        (trades if t else anomalies).append(t or a)
    return trades, anomalies


def parse_broker_b(path, name):
    trades, anomalies = [], []
    for no, raw, f, ok in _csv_rows(path, ";"):
        dt = _date_only(f.get("trade date", ""), "%d.%m.%Y")
        ticker = f.get("instrument", "").strip()
        ticker = ticker.rsplit(".", 1)[0] if "." in ticker else ticker
        t, a = build_trade("B", name, no, raw, dt, ticker, f.get("direction"), f.get("currency"),
                           f.get("quantity"), f.get("price"), f.get("fee"), decimal_comma=True)
        (trades if t else anomalies).append(t or a)
    return trades, anomalies


def parse_broker_c(path, name):
    text = read_text(path)
    plain = json.loads(text)                       # for `raw` output
    exact = json.loads(text, parse_float=str)      # exact numeric text
    trades, anomalies = [], []
    n = 0
    for order, porder in zip(exact.get("orders", []), plain.get("orders", [])):
        for fill, pfill in zip(order.get("fills", []), porder.get("fills", [])):
            n += 1
            raw = json.dumps(pfill, ensure_ascii=False)
            try:
                dt = _utc(datetime.fromisoformat(str(fill.get("executed_at")).strip()))
            except (ValueError, TypeError):
                dt = None
            qty = fill.get("quantity")
            t, a = build_trade("C", name, n, raw, dt, order.get("symbol"), order.get("side"),
                               order.get("currency"),
                               None if qty is None else str(qty),
                               None if fill.get("price") is None else str(fill.get("price")),
                               None if fill.get("fee") is None else str(fill.get("fee")))
            (trades if t else anomalies).append(t or a)
    return trades, anomalies
