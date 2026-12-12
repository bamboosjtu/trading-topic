import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from bank_dca_research.analysis import (
    build_repo_level,
    build_stock_level,
    calc_xirr,
    reconcile_stock_events,
    rolling_backtest,
    simulate_level_dca,
)


class AnalysisTests(unittest.TestCase):
    def test_xirr_requires_unique_root_and_small_residual(self):
        day = pd.Timestamp("2020-01-02")
        self.assertTrue(np.isnan(calc_xirr([-1000, 1000], [day, day])))
        self.assertTrue(np.isnan(calc_xirr([-1000, 100, -50], [day, day + pd.Timedelta(1, "D"),
                                                                    day + pd.Timedelta(2, "D")])))
        self.assertEqual(calc_xirr([-1000, -200, 1200], [day, day + pd.Timedelta(2, "D"),
                                                         day + pd.Timedelta(2, "D")]), 0)
        dates = [day, day + pd.Timedelta(days=1)]
        rate = calc_xirr([-1000, 950], dates)
        self.assertTrue(np.isnan(rate) or abs(-1000 + 950 / (1 + rate) ** (1 / 365.25)) < 1e-6)
        self.assertAlmostEqual(calc_xirr([-1000, 1100], [day, day + pd.Timedelta(days=1461)]),
                               1.1 ** 0.25 - 1)

    def test_price_gap_requires_audited_exclusion(self):
        dates = pd.to_datetime(["2006-01-04", "2006-01-11", "2006-02-27", "2006-03-01"])
        prices = pd.DataFrame({"date": dates, "close": [10., 10., 8., 8.]})
        events = pd.DataFrame({
            "date": pd.to_datetime(["2005-01-03", "2006-02-24", "2006-03-01"]),
            "cash_dividend_per_share": [0., 0., 1.], "bonus_share_ratio": [0., 0.08589, 0.],
        })
        with self.assertRaisesRegex(ValueError, "缺少报价"):
            build_stock_level(prices, events)
        with self.assertRaisesRegex(ValueError, "600016.*2006-02-24"):
            reconcile_stock_events("600016", prices, events)
        sample, actions, audit = reconcile_stock_events("600036", prices, events)
        self.assertEqual(audit["outside"], ["2005-01-03"])
        self.assertEqual(audit["unpriced"], ["2006-02-24"])
        self.assertEqual(audit["matched"], ["2006-03-01"])
        self.assertEqual(build_stock_level(sample, actions).tolist(), [8., 9.])
        events.loc[1, "bonus_share_ratio"] = .20
        with self.assertRaisesRegex(ValueError, "需核实"):
            reconcile_stock_events("600036", prices, events)

    def test_nonfinite_rolling_xirr_is_not_a_loss(self):
        level = pd.Series(10., index=pd.date_range("2020-01-01", periods=12, freq="MS"))
        with patch("bank_dca_research.analysis.calc_xirr", return_value=np.nan):
            self.assertTrue(rolling_backtest(level, 1).empty)

    def test_contribution_does_not_hide_drawdown(self):
        level = pd.Series(
            [100.0, 90.0, 80.0],
            index=pd.to_datetime(["2020-01-02", "2020-01-31", "2020-02-03"]),
        )
        _, summary = simulate_level_dca(level, "2020-01", "2020-02")
        self.assertAlmostEqual(summary["asset_max_drawdown_pct"], -20.0)
        self.assertAlmostEqual(summary["strategy_max_drawdown_pct"], -20.0)
        self.assertAlmostEqual(summary["max_principal_loss_pct"], -10.0)

    def test_cash_dividend_reinvestment_offsets_ex_dividend_drop(self):
        prices = pd.DataFrame({
            "date": pd.to_datetime(["2020-01-02", "2020-01-03"]),
            "close": [100.0, 90.0],
        })
        dividends = pd.DataFrame({
            "date": pd.to_datetime(["2020-01-03"]),
            "cash_dividend_per_share": [10.0],
            "bonus_share_ratio": [0.0],
        })
        level = build_stock_level(prices, dividends, reinvest_dividends=True)
        self.assertAlmostEqual(level.iloc[-1] / level.iloc[0], 1.0)

        price_only = build_stock_level(prices, dividends, reinvest_dividends=False)
        self.assertAlmostEqual(price_only.iloc[-1] / price_only.iloc[0], 0.9)

    def test_bonus_shares_offset_price_adjustment(self):
        prices = pd.DataFrame({
            "date": pd.to_datetime(["2020-01-02", "2020-01-03"]),
            "close": [100.0, 50.0],
        })
        dividends = pd.DataFrame({
            "date": pd.to_datetime(["2020-01-03"]),
            "cash_dividend_per_share": [0.0],
            "bonus_share_ratio": [1.0],
        })
        level = build_stock_level(prices, dividends)
        self.assertAlmostEqual(level.iloc[-1] / level.iloc[0], 1.0)

    def test_repo_rate_uses_actual_calendar_days(self):
        repo = pd.DataFrame({
            "date": pd.to_datetime(["2020-01-03", "2020-01-06"]),
            "rate_pct": [365.0, 365.0],
        })
        level = build_repo_level(repo)
        self.assertAlmostEqual(level.iloc[-1] / level.iloc[0], 1.03)

    def test_rolling_window_ends_in_its_own_month(self):
        dates = pd.date_range("2020-01-02", "2021-12-31", freq="B")
        level = pd.Series(
            [100.0 if date.year == 2020 else 200.0 for date in dates],
            index=dates,
        )
        result = rolling_backtest(level, holding_years=1)
        first = result.iloc[0]
        self.assertEqual(first["end_date"], "2020-12-31")
        self.assertEqual(first["periods"], 12)


if __name__ == "__main__":
    unittest.main()
