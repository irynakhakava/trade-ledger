import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D

from ledger import core, fx, parsing


def trade(tid, side, qty, price_usd, fee=0, ticker="X", dt=None, price=None):
    dt = dt or datetime(2026, 1, 1, tzinfo=timezone.utc)
    return {"trade_id": tid, "broker": "A", "dt": dt, "ticker": ticker, "side": side,
            "quantity": D(qty), "price": D(price or price_usd), "price_usd": D(price_usd),
            "fee_usd": D(fee), "source_file": "f", "source_row": 1, "raw": "r"}


class ParsingTests(unittest.TestCase):
    def test_numbers(self):
        self.assertEqual(parsing.parse_number("1 179,46", decimal_comma=True), D("1179.46"))
        self.assertEqual(parsing.parse_number("1,234.5"), D("1234.5"))
        with self.assertRaises(ValueError):
            parsing.parse_number("1O")

    def test_sides(self):
        self.assertEqual([parsing.parse_side(s) for s in ("buy", "B", " Sell ", "S", "hold")],
                         ["BUY", "BUY", "SELL", "SELL", None])

    def test_invalid_reasons(self):
        dt = datetime(2026, 1, 1, tzinfo=timezone.utc)
        def reason(**kw):
            args = dict(dt=dt, ticker="AAPL", side="BUY", currency="USD", qty="1", price="1", fee="0")
            args.update(kw)
            _, a = parsing.build_trade("A", "f", 2, "raw", args["dt"], args["ticker"], args["side"],
                                       args["currency"], args["qty"], args["price"], args["fee"])
            return a and a["reason"]
        self.assertEqual(reason(dt=None), "bad_date")
        self.assertEqual(reason(ticker=" "), "missing_ticker")
        self.assertEqual(reason(side="x"), "bad_side")
        self.assertEqual(reason(currency="XYZ"), "unknown_currency")
        self.assertEqual(reason(qty="1O"), "unparseable_number")
        self.assertEqual(reason(qty="0"), "non_positive_quantity")
        self.assertEqual(reason(price="-5"), "non_positive_price")
        self.assertIsNone(reason())


class FifoTests(unittest.TestCase):
    def test_fifo_and_fees(self):
        ts = [trade("1", "BUY", 10, 100, fee=1), trade("2", "BUY", 10, 110, fee=1),
              trade("3", "SELL", 15, 120, fee=2)]
        rows, anoms = core.compute_pnl(ts)
        r = rows[0]
        # 10*(120-100) + 5*(120-110) = 250, minus fees 4
        self.assertEqual(r["realized_pnl_usd"], "246.00")
        self.assertEqual((r["open_quantity"], r["quantity_sold"], r["fees_usd"]), ("5", "15", "4.00"))
        self.assertEqual(anoms, [])

    def test_sell_exceeds_holdings(self):
        rows, anoms = core.compute_pnl([trade("1", "BUY", 5, 10), trade("2", "SELL", 8, 12)])
        self.assertEqual(rows[0]["realized_pnl_usd"], "10.00")
        self.assertEqual(rows[0]["open_quantity"], "0")
        self.assertEqual(rows[0]["quantity_sold"], "8")
        self.assertEqual([a["reason"] for a in anoms], ["sell_exceeds_holdings"])


class DedupeAndFxTests(unittest.TestCase):
    def test_duplicate_within_one_second(self):
        t0 = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
        a = trade("1", "BUY", 10, 5, dt=t0)
        b = trade("2", "BUY", 10, 5, dt=t0 + timedelta(seconds=1))
        c = trade("3", "BUY", 10, 5, dt=t0 + timedelta(seconds=2))
        d = trade("4", "BUY", 15, 5, dt=t0)
        kept, dups = core.dedupe([a, b, c, d])
        self.assertEqual([t["trade_id"] for t in kept], ["1", "3", "4"])
        self.assertEqual(dups[0]["reason"], "duplicate")

    def test_fx_falls_back_to_earlier_date(self):
        rates = {"EUR": {"2026-04-03": D("1.1"), "2026-04-06": D("1.2")}}
        self.assertEqual(fx.lookup(rates, "EUR", date(2026, 4, 5)), (D("1.1"), "2026-04-03"))
        self.assertEqual(fx.lookup(rates, "USD", date(2026, 4, 5)), (D(1), "2026-04-05"))



class EndToEndTest(unittest.TestCase):
    def test_sample_data_with_flat_rates(self):
        import os, tempfile
        root = os.path.dirname(os.path.dirname(__file__))
        flat = {c: {"2026-01-01": D(1)} for c in ("EUR", "PLN", "CHF", "GBP")}
        with tempfile.TemporaryDirectory() as out:
            trades, pnl, anoms = core.run(os.path.join(root, "data"), out, rates=flat)
        reasons = sorted(a["reason"] for a in anoms)
        self.assertEqual(len(trades), 159)
        self.assertEqual(reasons.count("duplicate"), 6)
        self.assertEqual(reasons.count("sell_exceeds_holdings"), 1)
        self.assertEqual(len(reasons), 14)


class RetryTests(unittest.TestCase):
    def test_retries_then_succeeds_and_respects_budget(self):
        import io, urllib.error
        from unittest import mock
        calls = []
        def fake(req, timeout=0):
            calls.append(1)
            if len(calls) < 3:
                raise urllib.error.HTTPError(req.full_url, 503, "x", {}, None)
            return io.BytesIO(b"ok")
        with mock.patch("urllib.request.urlopen", fake):
            self.assertEqual(fx._get("http://x", [10], sleep=lambda s: None), "ok")
        self.assertEqual(len(calls), 3)
        calls.clear()
        def always(req, timeout=0):
            calls.append(1)
            raise urllib.error.URLError("down")
        with mock.patch("urllib.request.urlopen", always):
            with self.assertRaises(ConnectionError):
                fx._get("http://x", [4], sleep=lambda s: None)
        self.assertEqual(len(calls), 4)

    def test_client_error_not_retried(self):
        import urllib.error
        from unittest import mock
        def nf(req, timeout=0):
            raise urllib.error.HTTPError(req.full_url, 404, "x", {}, None)
        with mock.patch("urllib.request.urlopen", nf):
            with self.assertRaises(urllib.error.HTTPError):
                fx._get("http://x", [10], sleep=lambda s: None)


class DedupeScaleTest(unittest.TestCase):
    def test_matches_brute_force_and_out_of_order_times(self):
        import random
        random.seed(7)
        base = datetime(2026, 1, 1, tzinfo=timezone.utc)
        rows = [trade(str(i), "BUY", 1, 5, dt=base + timedelta(milliseconds=random.choice(
            [0, 500, 1000, 1500, 2000, 4000, 4500]))) for i in range(200)]
        kept, dups = core.dedupe(rows)
        for i, t in enumerate(kept):          # no two kept rows within 1s
            for u in kept[:i]:
                self.assertGreater(abs(t["dt"] - u["dt"]), timedelta(seconds=1))
        self.assertEqual(len(kept) + len(dups), 200)


if __name__ == "__main__":
    unittest.main()
