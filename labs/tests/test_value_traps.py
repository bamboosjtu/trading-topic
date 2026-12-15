"""Lab 08 的时点、预警、配权与风险分母测试。完全离线。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

LAB = next(Path(__file__).resolve().parents[1].glob("08_*"))
sys.path.insert(0, str(LAB))
from accounts08 import (
    charges,
    consensus,
    select_version,
    shares_at_period,
    visible_records,
)
from bank08 import find_values
from base08 import bank_period, previous
from book08 import decide, equal, peer_weights
from cycles08 import added_values, stock_growth, window
from derive08 import add_lines, bank_join, divide, leave_one_out, trailing
from diagnostics08 import cash_attribution, draw_controls, follow
from evidence08 import decode, encode, read_inputs, when_scored
from measure08 import batch_stats, label, paired
from property08 import current_window, developer_credit
from risk08 import ensure_visible, risk_flags, warning
from study08 import run

day = pd.Timestamp("2021-09-07")
q = pd.Timestamp("2021-06-30")


class ClockTests(unittest.TestCase):
    def test_bank_period_is_known_before_rebalance(self):
        self.assertEqual(bank_period(day), q)
        self.assertEqual(bank_period(pd.Timestamp("2021-11-05")), q)
        self.assertEqual(bank_period(pd.Timestamp("2021-05-11")), pd.Timestamp("2020-12-31"))

    def test_same_day_and_future_revision_are_not_observations(self):
        history = pd.DataFrame(
            {
                "code": "a",
                "period": q,
                "field": "bps",
                "value": [1, 4, 8, 9],
                "published": pd.to_datetime(["2021-08-21", "2021-08-31", "2021-09-07", "2022-03-31"]),
            }
        )
        req = pd.DataFrame({"code": ["a", "a"], "signal": [day, pd.Timestamp("2021-07-01")], "period": q})
        res = select_version(history, req, "bps")
        self.assertEqual(res.value.iloc[0], 4)
        self.assertTrue(pd.isna(res.value.iloc[1]))
        with self.assertRaises(ValueError):
            select_version(pd.concat([history, history.iloc[[1]].assign(value=99)]), req, "bps")

    def test_separate_notices_do_not_unlock_newer_filing(self):
        r = pd.DataFrame({"code": ["a", "b"], "signal": day, "period": q})
        d = pd.DataFrame(
            {
                "code": ["a", "b"],
                "period": q,
                "source": "sn",
                "group": "income",
                "notice": pd.Timestamp("2021-08-12"),
                "available": [day, day - pd.Timedelta(days=1)],
                "available_ext": pd.NaT,
                "impairment": 8.0,
                "interest": 5.0,
                "operating_profit": 9.0,
            }
        )
        vals, stamp = visible_records(d, r, "income", "sn")
        self.assertTrue(vals.iloc[0].isna().all())
        self.assertTrue(pd.isna(stamp.iloc[0]))
        self.assertEqual(vals.interest.iat[1], 5.0)

    def test_historical_share_count_both_dates(self):
        events = pd.DataFrame(
            {
                "code": "a",
                "end": pd.to_datetime(["2020-12-31", "2021-06-30", "2021-08-21"]),
                "notice": pd.to_datetime(["2021-03-01", "2021-09-07", "2021-08-03"]),
                "shares": [800, 900, 950],
            }
        )
        req = pd.DataFrame({"code": ["a"], "period": q, "signal": day})
        self.assertEqual(shares_at_period(events, req).shares.iat[0], 800)

    def test_macro_uses_only_six_prior_releases(self):
        x = pd.DataFrame(
            {
                "period": pd.period_range("2021-02", periods=7, freq="M").astype(str),
                "field": "a",
                "value": [1, 1, 1, 4, 4, 4, 99],
                "published": pd.date_range("2021-03-07", periods=7, freq="MS") - pd.Timedelta(days=25),
            }
        )
        x.loc[6, "published"] = day
        x.loc[5, "published"] = day - pd.Timedelta(days=1)
        x.loc[4, "published"] = day - pd.Timedelta(days=25)
        levels = window(x, day)
        self.assertEqual(levels["a"][0:2], (4.0, 3.0))
        with self.assertRaises(ValueError):
            window(x.iloc[1:], day)

    def test_bank_disclosure_cutoff(self):
        a = pd.DataFrame({"code": ["x"], "signal": day, "model": "银行"})
        b = pd.DataFrame(
            {
                "code": ["x", "x"],
                "period": [q, q - pd.DateOffset(years=1)],
                "released": [day, day - pd.DateOffset(years=1)],
                "npl": [1.8, 1.6],
                "capital": [13.0, 14.0],
                "cover": [135.0, 150.0],
            }
        )
        x = bank_join(a, b)
        self.assertTrue(pd.isna(x.npl.iat[0]))
        self.assertTrue(pd.isna(x.capital_change.iat[0]))

    def test_property_pulse_only_with_observed_release(self):
        f = pd.DataFrame(
            {
                "published": pd.to_datetime(["2021-06-01", "2021-07-01", "2021-08-15", "2021-09-07"]),
                "period": ["2021-05", "2021-06", "2021-07", "2021-08"],
                "url": "source",
                "inventory": [-2, -1, 0.3, 2],
                "credit": [3, -1, -4.5, -9],
            }
        )
        x = current_window(f, day)
        self.assertTrue(x["flag"])
        self.assertFalse(x["two"])
        self.assertFalse(x["mean_flag"])
        self.assertEqual(x["month_key"], "2021-07")


class FinancialTests(unittest.TestCase):
    def test_pair_conflict_missing_and_zero(self):
        raw = [
            [100.0, 101.0, np.nan],
            [0.0, 0.1, np.nan],
            [90.0, np.nan, 77.0],
            [np.nan, 1.0, np.nan],
            [np.nan, np.nan, np.nan],
            [100.0, 103.0, 103.01],
            [0.0, 0.0, 0.0],
        ]
        strict, n, gap, ok = consensus(raw)
        self.assertEqual(n.tolist(), [2, 2, 2, 1, 0, 3, 3])
        self.assertEqual(ok.tolist(), [True, False, False, False, False, True, True])
        self.assertTrue(np.isinf(gap[1]))
        self.assertTrue(np.isnan(strict[3]))
        self.assertEqual(strict[5], 103.0)
        broad = consensus(raw, True)[0]
        self.assertEqual(broad[3], 1.0)
        self.assertTrue(np.isnan(broad[2]))

    def test_impairment_signed_and_no_double_count(self):
        self.assertEqual(charges({"ASSEIMPALOSSPROFIT": -5.0, "CREDITIMPLOSSEPROFIT": 2.0}, "sn"), 3.0)
        self.assertEqual(
            charges({"ASSET_IMPAIRMENT_LOSS": 4.0, "ASSET_IMPAIRMENT_INCOME": -4.0}, "em"), 4.0
        )
        self.assertTrue(np.isnan(charges({"ASSEIMPALOSSPROFIT": 2.0, "ASSEIMPALOSS": 4.0}, "sn")))
        self.assertTrue(np.isnan(charges({}, "em")))

    def test_no_false_profit_or_zero_if_unknown(self):
        self.assertEqual(trailing(9, 11, 4), 16)
        self.assertTrue(np.isnan(trailing(9, np.nan, 4)))
        s = add_lines(pd.Series([np.nan, 4.0]), pd.Series([np.nan, 5.0]))
        self.assertTrue(pd.isna(s.iloc[0]))
        self.assertEqual(s.iloc[1], 9.0)
        self.assertTrue(divide(s, pd.Series([0, -5])).isna().all())

    def test_table_standards_are_not_actual_bank_values(self):
        rows = [
            (
                9,
                "不良贷款率 ≤5 1.73 1.74\n拨备覆盖率 ≥150 151.45 150.44\n核心一级资本充足率 ≥7.5 8.98 9.05\n一级资本充足率 10.21 11.22\n资本充足率 ≥10.5 13.44 12.35",
            )
        ]
        a = find_values(rows)
        self.assertEqual([a["npl"], a["cover"], a["capital"]], [1.73, 151.45, 13.44])
        self.assertEqual(a["npl_page"], 9)

    def test_official_column_choice(self):
        body = "<html><table><tr><td>商品房待售面积（万平方米）</td><td>100</td><td>0.3</td></tr><tr><td>其中：国内贷款</td><td>810</td><td>−4.5</td></tr></table></html>".encode()
        self.assertEqual(stock_growth(body), 0.3)
        self.assertEqual(developer_credit(body), -4.5)
        sale = "<html><table><tr><td>汽车（万辆）</td><td>300</td><td>3.1</td><td>1000</td><td>7.5</td></tr></table></html>".encode()
        self.assertEqual(added_values(sale, "output")["汽车产量"], 3.1)

    def test_industry_leaves_out_own_firm_and_requires_three_peers(self):
        x = pd.DataFrame(
            {
                "signal": day,
                "sector": ["a"] * 4 + ["b"],
                "asset_gap": [200, 3, 4, 8, 100],
                "sales_growth": 1.0,
                "margin_change": 0.0,
            }
        )
        a = leave_one_out(x)
        self.assertEqual(a.peer_asset_gap.iat[0], 4.0)
        self.assertEqual(a.peer_asset_gap.iat[1], 8.0)
        self.assertTrue(pd.isna(a.peer_asset_gap.iat[4]))
        self.assertTrue(leave_one_out(x.iloc[:3]).peer_asset_gap.isna().all())


class RuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        a, b, _ = read_inputs()
        cls.row = a[a.sector == "汽车"].iloc[[0]].reset_index(drop=True)
        cls.decisions = when_scored(a, b)

    def test_no_future_fields(self):
        with self.assertRaises(ValueError):
            risk_flags(self.row.assign(terminal=1.5))
        with self.assertRaises(ValueError):
            ensure_visible(self.row.assign(macro_asof=self.row.signal))
        with self.assertRaises(ValueError):
            ensure_visible(self.row.assign(interest_end=self.row.signal))
        with self.assertRaises(ValueError):
            ensure_visible(pd.concat([self.row, self.row]))

    def test_multiple_reasons_count_once(self):
        x = self.row.assign(normal=0.20, recent=0.10, core_growth=-0.33, margin_change=-0.03)
        s = risk_flags(x)
        self.assertTrue(s.E.iat[0])
        self.assertEqual(s.why.iat[0].count("E·"), 2)
        self.assertEqual(s.score.iat[0], sum(bool(s[k].iat[0]) for k in "AEDI"))
        self.assertTrue(warning(s, 1).iat[0])

    def test_boundary_roe_deterioration(self):
        x = self.row.assign(normal=0.08, recent=0.06, core_growth=0.0, margin_change=0.0)
        self.assertTrue(risk_flags(x).E.iat[0])
        self.assertFalse(risk_flags(x.assign(recent=0.06002)).E.iat[0])

    def test_minimum_of_two_dimensions(self):
        x = pd.DataFrame({"A": [True, True], "D": False, "E": [False, True], "I": False})
        self.assertEqual(warning(x).to_list(), [False, True])
        self.assertFalse(warning(x, omit="E").any())
        with self.assertRaises(ValueError):
            warning(x, 0)

    def test_bank_avoids_industrial_leverage_and_inventory(self):
        row = self.row.assign(
            model="银行",
            sector="银行",
            capital=15.0,
            capital_change=0.0,
            npl=1.0,
            npl_change=0.0,
            cover=300.0,
            cover_change=1.0,
            deposits_assets=0.8,
            deposit_change=0.0,
            loan_deposit=0.75,
            funding_change=0.0,
            inv_change=0.4,
            cash_margin=-0.9,
            funds_to_short=0.1,
            net_debt=5.0,
            interest_cover=0.1,
            loss_burden=1.0,
            burden_change=0.4,
        )
        result = risk_flags(row)
        self.assertFalse(result.A.iat[0] or result.D.iat[0])
        s = risk_flags(row.assign(npl=1.7, cover=145.0, capital=11.0))
        self.assertTrue(s.A.iat[0] and s.D.iat[0])

    def test_pledged_cash_risk_and_weak_receipts(self):
        x = self.row.assign(
            inv_change=0.08, cash_margin=-0.10, core_margin=0.05, short_gap=0.20, funds_to_short=0.9
        )
        s = risk_flags(x)
        self.assertTrue(s.A.iat[0] and s.D.iat[0])
        self.assertIn("积压且回款弱", s.why.iat[0])

    def test_property_stock_sales_and_funds_jointly(self):
        x = self.row.assign(
            model="地产", sector="房地产", peer_count=0, demand=-8.0, supply=1.0, price=-1.0
        )
        self.assertTrue(risk_flags(x).I.iat[0])
        self.assertFalse(risk_flags(x.assign(supply=-1.0)).I.iat[0])

    def test_deepest_discount_is_subset_and_pb_does_not_need_margin(self):
        rows = self.decisions[self.decisions.signal.eq(day)].iloc[:4].copy()
        rows = rows.assign(
            margin=[0.20, 0.30, 0.5, -0.5], sector="钢铁", pb=[0.91, 0.6, 0.72, 0.11], score=[1, 0, 2, 1]
        )
        x, y = decide(rows, 20), decide(rows, 30)
        self.assertEqual(int(x.weights.loc["base"].gt(0).sum()), 3)
        self.assertEqual(int(y.weights.loc["base"].gt(0).sum()), 2)
        self.assertEqual(int(x.weights.loc["keep"].gt(0).sum()), 2)
        self.assertGreater(x.weights.loc["pb", rows.code.iloc[3]], 0)
        self.assertEqual(x.weights.loc["keep", rows.code.iloc[3]], 0)


class PortfolioTests(unittest.TestCase):
    def test_empty_universe_and_unmatched_quota(self):
        np.testing.assert_array_equal(equal([False, False]), [0, 0])
        with self.assertRaises(ValueError):
            peer_weights(["A", "B"], [1, 1], ["x", "y"], [True, True], [False, True])
        with self.assertRaises(ValueError):
            peer_weights(["A", "B"], [1, 0], ["x", "y"], [True, True])

    def test_industry_counts_and_deterministic_ties(self):
        ids = ["z", "a", "e", "f", "g"]
        w = peer_weights(
            ["A", "A", "B", "B", "B"], [0.2, 0.2, 0.6, 0.5, 0.4], ids, [True, False, True, True, False]
        )
        np.testing.assert_allclose(w, [0, 1 / 3, 0, 1 / 3, 1 / 3])
        mixed = peer_weights(
            ["A", "A", "B", "B", "B"],
            [1] * 5,
            ids,
            [True, False, True, True, False],
            [False, False, True, False, False],
            False,
        )
        np.testing.assert_allclose(mixed, [0, 0, 2 / 3, 0, 0])

    @classmethod
    def setUpClass(cls):
        cls.sample = previous("horizons")
        cls.block = (
            cls.sample[(cls.sample.signal == day) & cls.sample.years.eq(3)].head(2).reset_index(drop=True)
        )

    def test_persistent_means_all_last_months_under_par(self):
        z = self.block.assign(
            terminal=[0.70, 0.69],
            peak12=[0.999, 1.0],
            peak24=[1.1, 1.2],
            unknown=False,
            follow12=True,
            follow24=False,
            recovered12=True,
            recovered24=np.nan,
        )
        a = label(z)
        self.assertEqual(a.risk.to_list(), [True, False])
        self.assertFalse(a.risk24.any())
        self.assertFalse(a.risk50.any())
        self.assertTrue(a.loss.all())

    def test_wrong_date_or_unresolved_exit_must_fail(self):
        with self.assertRaises(ValueError):
            label(self.block.assign(entry=day))
        with self.assertRaises(ValueError):
            label(self.block.assign(terminal=0.0, unknown=False))
        with self.assertRaises(ValueError):
            label(pd.concat([self.block, self.block]))

    def test_annualise_portfolio_with_cash(self):
        g = label(self.block).assign(
            model="制造",
            terminal=[0.25, 1.75],
            risk=[True, False],
            loss=[True, False],
            loss_amount=[0.75, 0.0],
        )
        w = pd.DataFrame(
            [[0.5, 0.5], [0.0, 1.0], [0.0, 0.5], [0.0, 0.0]],
            index=["base", "keep", "cash", "none"],
            columns=g.code.to_numpy(),
        )
        stats = batch_stats(w, g, 3).set_index("rule")
        self.assertAlmostEqual(stats.at["base", "annual"], 0)
        self.assertAlmostEqual(stats.at["cash", "total"], 0.375)
        self.assertAlmostEqual(stats.at["none", "annual"], 0)
        self.assertAlmostEqual(stats.at["none", "cash_share"], 1)
        self.assertTrue(pd.isna(stats.at["none", "active_risk"]))
        self.assertAlmostEqual(stats.at["base", "loss_amount"], 0.375)
        self.assertAlmostEqual(stats.at["base", "risk"], 0.5)
        with self.assertRaises(ValueError):
            batch_stats(w, g.iloc[::-1], 3)

    def test_correlated_draws_identical_when_no_room_to_choose(self):
        x = pd.DataFrame(
            {
                "cut": 20,
                "years": 3,
                "signal": day,
                "code": ["b", "a"],
                "sector": ["银行", "汽车"],
                "base": True,
                "keep": [True, False],
                "terminal": [1.2, 0.3],
                "loss": [False, True],
                "risk": [False, True],
                "loss_amount": [0.0, 0.7],
            }
        )
        s = draw_controls(x, draws=500)
        pd.testing.assert_frame_equal(s, draw_controls(x.iloc[::-1], draws=500))
        self.assertTrue(s[s["mode"] == "sector"].tie.eq(1).all())
        self.assertTrue(s[s["mode"] == "count"].beat.between(0.4, 0.6).all())

    def test_no_investing_with_survivors_earned_zero(self):
        x = pd.DataFrame(
            {
                "cut": 30,
                "years": 3,
                "signal": day,
                "terminal": [0.45, 1.80, 1.2],
                "keep": [False, False, True],
                "base": True,
            }
        )
        row = cash_attribution(x).iloc[0]
        self.assertAlmostEqual(row.avoided, 0.55 / 3)
        self.assertAlmostEqual(row.missed, 0.8 / 3)
        self.assertAlmostEqual(row.net, -0.25 / 3)

    def test_no_credit_for_incomplete_followup(self):
        x = pd.DataFrame(
            {
                "cut": 20,
                "years": 3,
                "signal": day,
                "base": True,
                "keep": True,
                "pb": True,
                "pb_clean": True,
                "risk": True,
                "loss": True,
                "recovered12": [False, None],
                "recovered24": [None, None],
                "follow12": [True, False],
                "follow24": [False, False],
                "unknown": False,
                "recovery": pd.NaT,
            }
        )
        out = follow(x)
        early = out[(out.months == 12) & (out.rule == "base")].iloc[0]
        late = out[out.months == 24].iloc[0]
        self.assertEqual((early.complete, early.unrecovered, early.short), (1, 1, 1))
        self.assertEqual((late.complete, late.unrecovered), (0, 0))
        self.assertTrue(pd.isna(late.rate))

    def test_binary_input_preserves_time_and_stock_code(self):
        f = pd.DataFrame({"code": ["000001.SZ"], "signal": day, "risk_value": [0.02]})
        g = decode(encode(f))
        self.assertEqual(g.signal.iat[0], day)
        self.assertEqual(g.code.iat[0], "000001.SZ")
        with self.assertRaises(ValueError):
            encode(f.assign(risk_value=np.inf))


class IntegratedReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = run(draws=256)

    def test_deterministic_offline_research(self):
        s = self.r["summary"].query("month==9").set_index(["rule", "cut", "years"])
        for c, h, n, cases in [(20, 3, 115, 6), (30, 3, 95, 0), (20, 5, 70, 5), (30, 5, 57, 0)]:
            q = s.loc[("keep", c, h)]
            self.assertEqual((q.positions, q.cases), (n, cases))
            self.assertEqual(s.loc[("pb", c, h)].positions, n)
            self.assertEqual(s.loc[("pb_clean", c, h)].positions, n)
        self.assertAlmostEqual(s.loc[("keep", 20, 3)].risk, 0.029205, places=5)
        self.assertLess(s.loc[("keep", 20, 3)].annual, s.loc[("base", 20, 3)].annual)
        self.assertEqual(s.loc[("pb_clean", 30, 5)].overlap, 54)
        self.assertTrue(
            pd.isna(
                self.r["hit"].query("month==9 and years==5 and cut==30 and method=='keep'").recall.iat[0]
            )
        )

    def test_cohort_means_not_pooled(self):
        info = self.r["positions"]
        g = info[(info.cut == 20) & info.signal.dt.month.eq(9) & info.years.eq(5) & info.keep]
        s = self.r["summary"].query("month==9 and cut==20 and years==5 and rule=='keep'").iloc[0]
        self.assertAlmostEqual(s.risk, g.groupby("signal").risk.mean().mean())
        self.assertNotAlmostEqual(s.risk, g.risk.mean())
        self.assertTrue((g[g.risk].signal.dt.year == 2021).all())

    def test_all_return_windows_and_prior_periods(self):
        x = self.r["positions"]
        self.assertFalse(x[x.signal.dt.year > 2021].years.eq(5).any())
        self.assertFalse(x[x.signal.dt.month.eq(11)].exit.dt.year.eq(2026).any())
        self.assertTrue((x["asof"] < x.signal).all())
        self.assertEqual(
            self.r["summary"].query("month==9 and cut==20 and rule=='base' and years==3").positions.iat[0],
            155,
        )
        self.assertFalse(x[~x.keep & x.base].score.lt(2).any())
        self.assertEqual(len(self.r["bridge"]), 24)

    def test_cash_inclusion_and_matched_years(self):
        a = paired(self.r["batches"])
        self.assertEqual(len(a), 92)
        self.assertAlmostEqual(
            a.query("month==9 and cut==30 and years==3").risk.mean(), -0.017397055, places=7
        )
        self.assertTrue(len(paired(self.r["batches"], "rest_keep", "rest", "active")) < len(a))

    def test_no_independent_issuer_comparison_when_sector_ties(self):
        s = self.r["simulation"].query("cut==20 and years==5 and metric=='risk' and mode=='sector'")
        self.assertEqual(s.tie.iat[0], 1.0)
        self.assertTrue(
            (
                self.r["tracking"]
                .query("rule=='keep' and kind=='risk' and years==5 and months==24")
                .complete
                == 0
            ).all()
        )
