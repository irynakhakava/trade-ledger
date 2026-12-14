# trade-ledger
Merges three broker exports (A: US CSV, B: EU CSV, C: JSON) into a USD ledger with FIFO P&L.

- Python 3.11+, no dependencies (stdlib only); FX rates come from api.frankfurter.dev (4 HTTP calls).
- Put `broker_a.csv`, `broker_b.csv`, `broker_c.json` in `data/`.
- Run: `python -m ledger --input data/ --out output/`
- Outputs: `ledger.csv`, `pnl.csv`, `anomalies.csv`. FX responses are cached in `.cache/fx.json`.
- Tests: `python -m unittest discover -s tests -t .`
- Assumptions and next steps: see NOTES.md
