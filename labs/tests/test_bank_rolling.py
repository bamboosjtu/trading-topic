import sys
import unittest

import numpy as np
import pandas as pd

from notebook_cells import LABS

sys.path.insert(0, str(next(LABS.glob("01_*"))))
from bank_backtest import _strategy_max_drawdown
from bank_rolling import (
    compute_index_rolling_xirr, compute_repo_rolling_xirr, compute_rolling_winrates,
    index_closes, run_rolling_windows,
)


class BankRollingTests(unittest.TestCase):
    def test_index_points_are_not_one_hundred_share_lots(self):
        days = pd.bdate_range("2024-01-01", "2024-12-31")
        raw = pd.DataFrame({"日期": days, "指数代码": "H00300", "收盘": 5000.})
        raw.loc[len(raw) - 1, "收盘"] = 5500.
        params = dict(symbol="H00300", name="全收益", sessions=days, end_dates=[days[-1]], horizon_years=1)
        prices = index_closes(raw, "H00300")
        result = compute_index_rolling_xirr(prices=prices, **params).iloc[0]
        self.assertEqual(result.contribution_months, 12)
        self.assertAlmostEqual(result.total_return, .1)
        self.assertGreater(result.xirr, 0)
        incomplete = compute_index_rolling_xirr(prices=prices.drop(index=30), **params).iloc[0]
        self.assertFalse(incomplete.full_horizon)
        with self.assertRaisesRegex(ValueError, "全收益"):
            index_closes(raw.assign(指数代码="000300"), "H00300")
    def test_drawdown_excludes_only_new_cash(self):
        for assets, invested, expected in [
            ([1000, 1000], [1000, 1000], 0.),
            ([1000, 2000], [1000, 2000], 0.),
            ([1000, 1800], [1000, 2000], -.2),
            ([1000, 1200, 1080], [1000] * 3, -.1),
            ([1000, 1100, 1900], [1000, 1000, 2000], 900 / 1100 - 1),
        ]:
            frame = pd.DataFrame({"account_asset": assets, "cumulative_contribution": invested})
            with self.subTest(assets=assets):
                self.assertAlmostEqual(_strategy_max_drawdown(frame), expected)

    def test_periods_require_actual_full_months(self):
        sessions = pd.bdate_range("2022-01-03", "2024-12-31")
        for dates, full in [(sessions, True), (sessions[sessions.month != 5], False)]:
            data = run_rolling_windows(
                symbol="601398", name="样本", prices=pd.DataFrame({"date": dates, "close": 5.}),
                dividends=pd.DataFrame(), listing_date="2005-01-01",
                end_dates=[sessions[-1]], horizon_years=3,
            ).iloc[0]
            self.assertEqual(data.full_horizon, full)
            self.assertEqual(data.contribution_months, 36 if full else 33)
            self.assertEqual(pd.isna(data.xirr), not full)

    def test_repo_cash_conservation_and_calendar(self):
        sessions = pd.bdate_range("2022-01-03", "2024-12-31")
        def calc(dates):
            return compute_repo_rolling_xirr(
                sessions=sessions, repo_rates=pd.DataFrame({"date": dates, "rate_pct": 0.}),
                end_dates=[sessions[-1]], horizon_years=3,
            ).iloc[0]
        valid = calc(sessions)
        self.assertTrue(valid.full_horizon)
        self.assertEqual(valid.contribution_months, 36)
        self.assertAlmostEqual(valid.total_return, 0.)
        self.assertAlmostEqual(valid.xirr, 0.)
        for dates in [sessions[sessions.year == 2024], sessions.delete(45), sessions[:-1]]:
            result = calc(dates)
            self.assertFalse(result.full_horizon)
            self.assertTrue(pd.isna(result.xirr))

    def test_prior_rate_accrues_over_weekend(self):
        dates = pd.bdate_range("2024-01-01", "2024-12-31")
        rates = pd.DataFrame({"date": dates, "rate_pct": 0.})
        rates.loc[rates.date.eq("2024-01-05"), "rate_pct"] = 36.5
        row = compute_repo_rolling_xirr(
            sessions=dates, repo_rates=rates, end_dates=[dates[-1]], horizon_years=1,
        ).iloc[0]
        self.assertAlmostEqual(row.total_return, .003 / 12)

    def test_generated_bank_and_repo_windows_match_by_month(self):
        dates = pd.bdate_range("2022-01-03", "2024-12-31")
        ends = pd.Series(dates).groupby(dates.to_period("M")).max().tail(12)
        bank = run_rolling_windows(
            symbol="601398", name="样本", prices=pd.DataFrame({"date": dates, "close": 5.}),
            dividends=pd.DataFrame(), listing_date="2005-01-01", end_dates=ends, horizon_years=1,
        )
        repo = compute_repo_rolling_xirr(
            sessions=dates, repo_rates=pd.DataFrame({"date": dates, "rate_pct": 0.}),
            end_dates=ends, horizon_years=1,
        )
        row = compute_rolling_winrates(bank, {"GC001": repo}).iloc[0]
        self.assertEqual(row.beat_repo_windows, 12)
        self.assertEqual(row.beat_repo_rate, 0.)
        repo.loc[0, "start_date"] -= pd.DateOffset(months=1)
        row = compute_rolling_winrates(bank, {"GC001": repo}).iloc[0]
        self.assertEqual(row.beat_repo_windows, 11)
        self.assertTrue(pd.isna(row.beat_repo_rate))

    def test_winrates_require_separate_finite_unique_pairs(self):
        bank = pd.DataFrame({
            "end_date": pd.date_range("2024-01-31", periods=12, freq="ME"),
            "symbol": "601398", "name": "样本", "horizon_years": 3, "full_horizon": True,
            "xirr": .1,
        })
        valid = bank.assign(xirr=.2)
        incomplete = valid.copy()
        incomplete.loc[11, "full_horizon"] = False
        missing = valid.copy()
        missing.loc[11, "xirr"] = np.nan
        result = compute_rolling_winrates(
            bank, {"GC001": valid, "H00300": incomplete, "H00905": missing},
        ).iloc[0]
        self.assertEqual(result.beat_repo_windows, 12)
        self.assertEqual(result.beat_repo_rate, 0.)
        for metric in ["beat_csi300", "beat_csi500"]:
            self.assertEqual(result[metric + "_windows"], 11)
            self.assertTrue(pd.isna(result[metric + "_rate"]))
        with self.assertRaisesRegex(ValueError, "重复"):
            compute_rolling_winrates(bank, {"H00300": pd.concat([valid, valid.iloc[:1]])})
