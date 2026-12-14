"""Dedup, FX conversion, FIFO P&L and output writing."""
import bisect
import csv
import os
from collections import defaultdict, deque
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from . import fx, parsing

LEDGER_COLS = ["trade_id", "broker", "executed_at_utc", "ticker", "side", "quantity", "price",
               "currency", "fee", "price_usd", "fee_usd", "fx_rate", "fx_date",
               "source_file", "source_row"]
PNL_COLS = ["ticker", "buys", "sells", "quantity_bought", "quantity_sold",
            "realized_pnl_usd", "fees_usd", "open_quantity"]
ANOM_COLS = ["source_file", "source_row", "reason", "raw"]


def fixed(d, places):
    r = d.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    if r == 0:
        r = abs(r)
    return format(r, "f")


def plain(d):
    return format(d.normalize(), "f") if d != 0 else "0"


def dedupe(trades):
    """Keep first of each duplicate group (file order); return (kept, anomalies).

    Kept timestamps are indexed per (broker, ticker, side, quantity, price) in a
    sorted list, so each row only checks its nearest neighbours: O(n log n)."""
    seen = defaultdict(list)
    kept, anomalies = [], []
    window = timedelta(seconds=1)
    for t in trades:
        times = seen[(t["broker"], t["ticker"], t["side"], t["quantity"], t["price"])]
        i = bisect.bisect_left(times, t["dt"])
        near = times[max(i - 1, 0):i + 1]
        if any(abs(k - t["dt"]) <= window for k in near):
            anomalies.append({"source_file": t["source_file"], "source_row": t["source_row"],
                              "reason": "duplicate", "raw": t["raw"]})
        else:
            times.insert(i, t["dt"])
            kept.append(t)
    return kept, anomalies


def apply_fx(trades, rates):
    for t in trades:
        rate, fx_date = fx.lookup(rates, t["currency"], t["dt"].date())
        t["fx_rate"], t["fx_date"] = rate, fx_date
        t["price_usd"], t["fee_usd"] = t["price"] * rate, t["fee"] * rate
        t["executed_at_utc"] = t["dt"].strftime("%Y-%m-%dT%H:%M:%SZ")
    trades.sort(key=lambda t: (t["executed_at_utc"], t["trade_id"]))
    return trades


def compute_pnl(trades):
    """FIFO per ticker over ledger order. Returns (rows, anomalies)."""
    by = defaultdict(list)
    for t in trades:
        by[t["ticker"]].append(t)
    rows, anomalies = [], []
    for ticker in sorted(by):
        lots, realized = deque(), Decimal(0)
        buys = sells = 0
        qb = qs = matched_total = fees = Decimal(0)
        for t in by[ticker]:
            fees += t["fee_usd"]
            if t["side"] == "BUY":
                buys += 1
                qb += t["quantity"]
                lots.append([t["quantity"], t["price_usd"]])
                continue
            sells += 1
            qs += t["quantity"]
            remaining = t["quantity"]
            while remaining > 0 and lots:
                take = min(remaining, lots[0][0])
                realized += take * (t["price_usd"] - lots[0][1])
                matched_total += take
                remaining -= take
                lots[0][0] -= take
                if lots[0][0] == 0:
                    lots.popleft()
            if remaining > 0:
                anomalies.append({"source_file": t["source_file"], "source_row": t["source_row"],
                                  "reason": "sell_exceeds_holdings", "raw": t["raw"]})
        rows.append({"ticker": ticker, "buys": buys, "sells": sells,
                     "quantity_bought": plain(qb), "quantity_sold": plain(qs),
                     "realized_pnl_usd": fixed(realized - fees, 2), "fees_usd": fixed(fees, 2),
                     "open_quantity": plain(qb - matched_total)})
    return rows, anomalies


def load_all(input_dir):
    trades, anomalies = [], []
    for fname, parser in (("broker_a.csv", parsing.parse_broker_a),
                          ("broker_b.csv", parsing.parse_broker_b),
                          ("broker_c.json", parsing.parse_broker_c)):
        path = os.path.join(input_dir, fname)
        if not os.path.exists(path):
            raise FileNotFoundError(path)
        t, a = parser(path, fname)
        trades += t
        anomalies += a
    return trades, anomalies


def write_csv(path, cols, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def run(input_dir, out_dir, rates=None, cache_path=None):
    trades, anomalies = load_all(input_dir)
    trades, dups = dedupe(trades)
    anomalies += dups
    if rates is None and trades:
        days = [t["dt"].date() for t in trades]
        rates = fx.fetch_rates({t["currency"] for t in trades}, min(days), max(days), cache_path)
    apply_fx(trades, rates)
    pnl_rows, sell_anoms = compute_pnl(trades)
    anomalies += sell_anoms
    anomalies.sort(key=lambda a: (a["source_file"], a["source_row"], a["reason"]))

    os.makedirs(out_dir, exist_ok=True)
    ledger_rows = [{
        **{k: t[k] for k in ("trade_id", "broker", "executed_at_utc", "ticker", "side",
                             "currency", "fx_date", "source_file", "source_row")},
        "quantity": plain(t["quantity"]), "price": plain(t["price"]), "fee": plain(t["fee"]),
        "price_usd": fixed(t["price_usd"], 4), "fee_usd": fixed(t["fee_usd"], 4),
        "fx_rate": fixed(t["fx_rate"], 6)} for t in trades]
    write_csv(os.path.join(out_dir, "ledger.csv"), LEDGER_COLS, ledger_rows)
    write_csv(os.path.join(out_dir, "pnl.csv"), PNL_COLS, pnl_rows)
    write_csv(os.path.join(out_dir, "anomalies.csv"), ANOM_COLS, anomalies)
    return trades, pnl_rows, anomalies
