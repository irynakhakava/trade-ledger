import argparse

from .core import run


def main():
    p = argparse.ArgumentParser(prog="ledger", description="Merge broker exports into a USD ledger.")
    p.add_argument("--input", required=True, help="folder with broker_a.csv, broker_b.csv, broker_c.json")
    p.add_argument("--out", required=True, help="output folder")
    p.add_argument("--fx-cache", default=".cache/fx.json", help="FX response cache file")
    a = p.parse_args()
    try:
        trades, pnl, anomalies = run(a.input, a.out, cache_path=a.fx_cache)
    except (OSError, LookupError, ConnectionError) as e:
        raise SystemExit(f"error: {e} (FX rates need network access to api.frankfurter.dev unless cached)")
    print(f"ledger: {len(trades)} trades, {len(pnl)} tickers, {len(anomalies)} anomalies -> {a.out}/")


main()
