"""ECB rates via Frankfurter: one range request per non-USD currency."""
import bisect
import json
import os
import time
import urllib.error
import urllib.request
from datetime import timedelta
from decimal import Decimal

BASE_URL = "https://api.frankfurter.dev/v1"
MAX_HTTP_CALLS = 10  # hard budget per run, retries included


def _get(url, budget, sleep=time.sleep):
    """GET with exponential backoff on network errors, 5xx and 429. `budget` is a
    one-element list holding the remaining HTTP calls for the whole run."""
    delay, last = 1.0, None
    while budget[0] > 0:
        budget[0] -= 1
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "trade-ledger-cli"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode()
        except urllib.error.HTTPError as e:
            if e.code != 429 and e.code < 500:
                raise
            last = e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
        if budget[0] > 0:
            sleep(delay)
            delay *= 2
    raise ConnectionError(f"FX request failed after retries: {last}")


def fetch_rates(currencies, start, end, cache_path=None):
    """Return {cur: {'YYYY-MM-DD': Decimal USD-per-unit}}. `start`/`end` are dates."""
    # look back 10 days so weekends/holidays at the start still resolve
    start = start - timedelta(days=10)
    cache = {}
    if cache_path and os.path.exists(cache_path):
        cache = json.load(open(cache_path))
    out = {}
    budget = [MAX_HTTP_CALLS]
    for cur in sorted(set(currencies) - {"USD"}):
        key = f"{cur}:{start}:{end}"
        if key not in cache:
            url = f"{BASE_URL}/{start}..{end}?base={cur}&symbols=USD"
            data = json.loads(_get(url, budget), parse_float=str)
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
