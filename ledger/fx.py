"""ECB rates via Frankfurter: one range request per non-USD currency."""
import bisect
import json
import os
import urllib.request
from datetime import timedelta
from decimal import Decimal

BASE_URL = "https://api.frankfurter.dev/v1"


def fetch_rates(currencies, start, end, cache_path=None):
    """Return {cur: {'YYYY-MM-DD': Decimal USD-per-unit}}. `start`/`end` are dates."""
    # look back 10 days so weekends/holidays at the start still resolve
    start = start - timedelta(days=10)
    cache = {}
    if cache_path and os.path.exists(cache_path):
        cache = json.load(open(cache_path))
    out = {}
    for cur in sorted(set(currencies) - {"USD"}):
        key = f"{cur}:{start}:{end}"
        if key not in cache:
            url = f"{BASE_URL}/{start}..{end}?base={cur}&symbols=USD"
            req = urllib.request.Request(url, headers={"User-Agent": "trade-ledger-cli"})
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.loads(r.read().decode(), parse_float=str)
            cache[key] = {d: v["USD"] for d, v in data["rates"].items()}
        out[cur] = {d: Decimal(v) for d, v in cache[key].items()}
    if cache_path:
        os.makedirs(os.path.dirname(cache_path) or ".", exist_ok=True)
        json.dump(cache, open(cache_path, "w"))
    return out


def lookup(rates, currency, day):
    """(rate, fx_date) for `day` (date); latest earlier date if no rate that day."""
    if currency == "USD":
        return Decimal(1), day.isoformat()
    table = rates[currency]
    days = sorted(table)
    i = bisect.bisect_right(days, day.isoformat())
    if i == 0:
        raise LookupError(f"no {currency} rate on or before {day}")
    return table[days[i - 1]], days[i - 1]
