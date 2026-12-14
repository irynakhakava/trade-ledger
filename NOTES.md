# Notes

## Assumptions the data forced
- Row validation order: bad_date, missing_ticker, bad_side, unknown_currency, unparseable_number, non_positive_quantity, non_positive_price. One reason per row (the first that fails).
- Blank lines are skipped silently (they still count towards `source_row`); the UTF-8 BOM in broker A is stripped.
- Broker B: decimal comma, space as thousands separator (`1 179,46`), exchange suffix removed (`AAPL.US` -> `AAPL`), stray spaces and lower case in tickers are normalised.
- Broker C: sides `B/BUY/buy` -> BUY, `S/Sell/SELL` -> SELL; anything else (`hold`) is `bad_side`. Quantity `1O` (letter O) is `unparseable_number`. Offsets are converted to UTC.
- Duplicates are checked after validation, in file order, against kept rows of the same broker/ticker/side/quantity/price with |dt| <= 1s. Chains are compared to the kept row only, not to other duplicates. Date-only rows (A, B) with equal fields on the same day are therefore duplicates.
- FX: one range request per currency (`base=<CUR>&symbols=USD`, starting 10 days before the first trade) so the rate is USD per unit directly. Unrounded rates are used in calculations; rounding only happens on write.
- P&L uses unrounded `price_usd`/`fee_usd`. Broker A and B trades of the same ticker (AAPL) share one FIFO queue, as specified. `AAPL.US` is quoted in EUR in broker B, so it is converted at the EUR rate.
- Anomalies are sorted by source_file, source_row, reason. `sell_exceeds_holdings` rows stay in the ledger (one: TSLA, C row 13).

- FX HTTP calls retry with exponential backoff on network errors, 429 and 5xx; retries share the 10-call budget per run. 4xx errors are not retried.

- Duplicate detection is O(n log n): kept timestamps are indexed per (broker, ticker, side, quantity, price) and checked with bisect. Measured: 16,500 rows (100x the sample) in ~0.1 s, down from 28 s with the naive scan.

## Next
- Property tests for parsing, a golden-file test on the sample data, offline fixture for FX.
- Configurable validation-reason priority and per-broker schema mapping.

## Time spent
About 20 minutes of wall-clock time with an AI assistant (reading the task, checking the data, implementation, tests, notes).
