"""Lab 07 的离线精确样例。无网络，未引用别的 Lab、产品或研究目录。"""

from __future__ import annotations

import hashlib
import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

HERE = next(Path(__file__).resolve().parents[1].glob("07_*"))
sys.path.insert(0, str(HERE))

from aftermarket07 import quote_stress
from audit07 import industry_draws, transition
from economy07 import FIELDS, available
from events07 import reconcile
from experiment07 import historical_windows
from fundamentals07 import Observation, Reports, consensus, lookup, pair
from history07 import HEAD, TYPES, core_dates, read_pit
from outcomes07 import (
    BANDS,
    categories,
    compare_batches,
    describe,
    matched,
    rank_diagnostics,
    remaining_loss,
    sector_value,
)
from portable07 import DECISION, FUTURE, pack, reprice, unpack
from residual07 import ROUTES, Business, discounted, value
from returns07 import Paths, apply_exit, chain, distribution_factor, forward
from selection07 import (
    Prices,
    above,
    asof_industry,
    confirmed_shares,
    sector_on,
    share_events,
    shares_on,
    tradeable,
)
from signals07 import clean_return, contextual_rates, fiscal_period, ttm


class HistoryTests(unittest.TestCase):
    def test_historical_threshold(self):
        self.assertFalse(above(50, 1_000_000_000))
        self.assertTrue(above(50, 1_000_000_001))
        self.assertFalse(above("49.99", 1_000_000_000))
        for p, n in [(-10, 1), (10, -1), (10, 3.5), (float("inf"), 1)]:
            with self.assertRaises(ValueError):
                above(p, n)

    def test_share_change_must_be_both_visible_and_effective(self):
        e = pd.DataFrame(
            {
                "SECUCODE": ["600000.SH"] * 3,
                "END_DATE": ["2017-04-01", "2018-01-01", "2019-01-01"],
                "NOTICE_DATE": ["2017-04-02", "2018-01-03", "2018-12-28"],
                "TOTAL_SHARES": [1, 2, 3],
                "CHANGE_REASON": "测试",
            }
        )
        es = share_events(e)
        for day, n in [("2018-01-03", 1), ("2018-01-04", 2), ("2018-12-31", 2), ("2019-01-01", 3)]:
            self.assertEqual(shares_on(es, pd.Timestamp(day)).shares.iloc[0], n)

    def test_effective_sector(self):
        f = pd.DataFrame(
            {
                "code": ["s", "s"],
                "begin": pd.to_datetime(["2014-01-01", "2020-06-01"]),
                "end": pd.to_datetime(["2020-06-01", "2025-03-01"]),
                "sector": ["甲", "乙"],
            }
        )
        self.assertEqual(sector_on(f, pd.Timestamp("2019-05-10")).at["s"], "甲")
        self.assertEqual(sector_on(f, pd.Timestamp("2020-06-01")).at["s"], "乙")
        self.assertEqual(len(sector_on(f, pd.Timestamp("2013-03-01"))), 0)

    def test_regulatory_backup_is_historical_and_not_an_override(self):
        months = pd.to_datetime(["2017-08-31", "2017-09-30", "2017-08-31", "2017-01-01"])
        f = pd.DataFrame(
            {
                "ticker": ["a", "a", "b", "c"],
                "asof": months,
                "released": months,
                "industry": ["E48工程", "C26化工", "C32有色", "C27医药"],
                "code_name": ["A", "A", "B", "C"],
            }
        )
        panel = asof_industry(f, pd.Series({"b": "建筑装饰"}), pd.Timestamp("2017-09-07"))
        self.assertEqual(panel.at["a", "sector"], "建筑装饰")
        self.assertTrue(panel.at["a", "supplement"])
        self.assertEqual(panel.at["b", "sector"], "建筑装饰")
        self.assertFalse(panel.at["b", "supplement"])
        self.assertTrue(pd.isna(panel.at["c", "sector"]))

    def test_same_day_confirmation_needs_both_effective_shares_and_quoted_cap(self):
        day = pd.Timestamp("2016-09-07")
        df = pd.DataFrame(
            {"close": [5.0, 4.0, 5.0], "market_total": [550.0, 550.0, 550.0], "shares": 8e9, "source": "旧"},
            index=["a", "b", "c"],
        )
        e = pd.DataFrame(
            {
                "code": ["a", "b", "c"],
                "end": [day, day, day],
                "notice": [day, day, day + pd.Timedelta(days=1)],
                "shares": 11e9,
            }
        )
        confirmed_shares(df, e, day)
        np.testing.assert_allclose(df.shares, [11e9, 8e9, 8e9])

    def test_order_and_horizon(self):
        days = pd.bdate_range("2013-01-01", "2026-09-24")
        t = core_dates(days)
        self.assertTrue((t.signal < t.entry).all())
        self.assertTrue((t.entry < t.exit).all())
        self.assertTrue((t.exit.dt.year - t.entry.dt.year == t.years).all())
        self.assertTrue((t.exit.dt.month == t.entry.dt.month).all())
        self.assertEqual(len(t[(t.year >= 2015) & t.month.eq(9) & t.years.eq(5)]), 7)
        self.assertEqual(len(t[(t.year >= 2015) & t.month.eq(9) & t.years.eq(3)]), 9)

    def test_trade_status_and_price_limit(self):
        self.assertFalse(tradeable(11.0, 100.0, 11.0, "buy"))
        self.assertFalse(tradeable(9.0, 100.0, 9.0, "sell"))
        self.assertTrue(tradeable(10.99, 100.0, 11.0, "buy"))
        self.assertFalse(tradeable(10.0, 0.0, 11.0, "buy"))
        self.assertFalse(tradeable(np.nan, 1.0, 11.0, "buy"))

    def test_pit_digest(self):
        record = np.array([(8, 20210831, 202102, 12.0, 0)], dtype=TYPES).tobytes()
        header = HEAD.pack(b"QLPITD2\x00", 2, TYPES.itemsize, b"0" * 16, 1, hashlib.sha256(record).digest())
        self.assertEqual(read_pit(header + record)[0]["value"], 12)
        with self.assertRaises(ValueError):
            read_pit(header + record[:-1])

    def test_dated_versions_ignore_later_revisions(self):
        d = pd.Timestamp
        values = [(d("2017-01-01"), 5.0), (d("2018-09-01"), 7.0), (d("2020-01-01"), 100.0)]
        self.assertEqual(lookup(values, d("2018-09-01"))[0], 5)
        self.assertEqual(lookup(values, d("2018-09-03"))[0], 7)
        self.assertTrue(np.isnan(lookup(values, d("2016-12-31"))[0]))

    def test_asof_excludes_restated_portal_figure(self):
        d = pd.Timestamp
        data = pd.DataFrame(
            [
                {
                    "code": "s",
                    "period": d("2019-06-30"),
                    "group": "main",
                    "source": "em",
                    "notice": d("2019-08-20"),
                    "available": d("2021-08-30"),
                    "core": 200.0,
                }
            ]
        )
        pit = pd.DataFrame(
            [
                {
                    "code": "s",
                    "period": d("2019-06-30"),
                    "field": "profit_dedt",
                    "published": d("2019-08-21"),
                    "value": 130.0,
                }
            ]
        )
        store = Reports(data, pit)
        r = store.point("s", d("2019-06-30"), d("2019-09-05"))["core"]
        self.assertEqual(r.amount, 130.0)
        self.assertEqual(r.quality, "单源")
        later = store.point("s", d("2019-06-30"), d("2021-09-07"))["core"]
        self.assertTrue(np.isnan(later.amount))
        self.assertEqual(later.quality, "重大分歧")

    def test_consensus_rejects_conflicts(self):
        now = pd.Timestamp("2022-01-01")
        self.assertTrue(pair(0, 0))
        self.assertTrue(pair(-100, -101))
        self.assertFalse(pair(-100, -102))
        self.assertEqual(consensus([(3.0, now), (4.0, now), (4.0, now)]).amount, 4.0)
        self.assertTrue(np.isnan(consensus([(100.0, now), (104.0, now)]).amount))

    def test_annual_roe_and_ttm(self):
        r = {
            k: Observation(x, "一致", pd.Timestamp("2016-04-28"), 0.0)
            for k, x in {"roe": 12.0, "income": 15.0, "core": 10.0, "sales": 200.0}.items()
        }
        self.assertAlmostEqual(clean_return(r), 0.08)
        r["income"] = Observation(0.0, "一致", pd.Timestamp("2016-04-28"), 0.0)
        self.assertTrue(np.isnan(clean_return(r)))
        self.assertEqual(ttm(10.0, 100.0, 20.0), 90.0)
        self.assertEqual(fiscal_period(pd.Timestamp("2018-09-07")), pd.Timestamp("2018-06-30"))

    def test_funding_curve_uses_prior_day(self):
        rates = pd.DataFrame({"SOLAR_DATE": ["2021-09-06", "2021-09-07"], "EMM00166466": [2.8354, 9.0]})
        self.assertAlmostEqual(contextual_rates(rates, pd.Timestamp("2021-09-07"))[1], 0.028354)
        with self.assertRaises(ValueError):
            contextual_rates(rates, pd.Timestamp("2022-09-07"))

    def test_fiscal_publication_window(self):
        months = pd.period_range("2020-11", "2021-06", freq="M")
        months = months[months.month != 1]
        f = pd.DataFrame(
            {
                "field": "test",
                "series": "output",
                "period": months.astype(str),
                "published": (months + 1).to_timestamp().strftime("%Y-%m-%d"),
                "value": [1, 1, 1, 3, 4, 5, 1000],
            }
        )
        self.assertEqual(available(f, "2021-07-01").change.iloc[0], 3.0)
        with self.assertRaises(ValueError):
            available(f.iloc[:-2], "2021-07-01")


class ValueTests(unittest.TestCase):
    def test_model_units_and_price_independence(self):
        delta = {key: 0.0 for m in FIELDS.values() for key in m}
        bank = Business(10.0, 0.1, 0.1, 0.02, 1.0, 7.0, 0.0, 0.0, False, 0.0, ROUTES["银行"])
        lo = value(bank, delta, 0.03, "悲观")[0]["value"]
        mid = value(bank, delta, 0.03)[0]["value"]
        hi = value(bank, delta, 0.03, "乐观")[0]["value"]
        self.assertTrue(lo < mid < hi)
        self.assertAlmostEqual(
            value(Business(1.0, 0.1, 0.1, 0.02, 1.0, 7.0, 0.0, 0.0, False, 0.0, ROUTES["银行"]), delta, 0.03)[
                0
            ]["value"]
            * 10,
            mid,
        )
        self.assertTrue(value(bank, delta, 0.03, shift=0.01)[0]["value"] < mid)
        self.assertNotIn("price", Business.__dataclass_fields__)

    def test_clean_surplus_identity(self):
        p = discounted(10.0, [0.18] * 10, 0.08, 0.02 / 0.18, 0.18, 0.02)
        self.assertAlmostEqual(p.ddm, 10 * (0.18 - 0.02) / (0.08 - 0.02))
        self.assertAlmostEqual(p.value, p.ddm)
        self.assertAlmostEqual(discounted(10.0, [0.08] * 10, 0.08, 0.3, 0.08, 0.02).value, 10.0)

    def test_safety_margin_boundaries(self):
        m = pd.Series([-0.31, -0.3, 0.0, 0.1, 0.2, 0.3, 0.4, 0.5])
        self.assertEqual(list(categories(m)), list(BANDS))


def price_fixture(symbol="000001.SZ", price=10.0, days=None):
    days = pd.bdate_range("2015-01-01", "2021-09-30") if days is None else days
    ones = np.ones((1, len(days)))
    q = {
        "codes": [symbol],
        "days": days,
        "close": ones * price,
        "volume": ones,
        "factor": ones.copy(),
        "up_limit": ones * 20,
        "down_limit": ones,
    }
    b = {
        "codes": [symbol],
        "days": days,
        "close": ones * price,
        "volume": ones,
        "factor": ones.copy(),
        "active": ones.copy(),
        "previous": ones * price,
    }
    return q, b


class PathTests(unittest.TestCase):
    def test_history_merges_preserve_percentage_field_names(self):
        q, b = price_fixture()
        m = Prices(q, b)
        plan = core_dates(m.days)
        plan = plan[(plan.year == 2015) & (plan.month == 9) & (plan.years == 3)]
        s = pd.DataFrame(
            {
                "code": ["000001.SZ"],
                "signal": plan.signal.iloc[0],
                "entered": True,
                "buy_price": 10.0,
                "known_cap": 600.0,
                "market_total": 600.0,
                "cap": 600.0,
                "conflict": False,
                "method_gap": 0.0,
                "price_gap": 0.0,
            }
        )
        signs = s[["code", "signal"]].assign(sector="银行", model="银行", status="常态")
        signs["固定10%"] = 0.45
        index = pd.DataFrame(1.0, columns=["H00300", "H00985", "000300"], index=m.days)
        basic = pd.DataFrame({"code": ["000001.SZ"], "delist_date": [pd.NaT]})
        result, _ = historical_windows(
            s, signs, plan, m, index, pd.DataFrame(columns=["code"]), basic, pd.DataFrame(columns=["code"])
        )
        self.assertEqual(result.at[0, "固定10%"], 0.45)

    def test_otc_uses_only_prior_recent_trades_and_never_marks_future(self):
        q, b = price_fixture("300104.SZ")
        paths = Paths(Prices(q, b), pd.DataFrame(columns=["code"]), {})
        s = apply_exit(paths.raw("300104.SZ"), 15)
        otc = pd.DataFrame(
            {"code": "300104.SZ", "date": [paths.days[35], paths.days[160]], "close": [2.0, 9.0]}
        )
        mark, stamp = quote_stress(s, 0, 40, paths.days, "300104.SZ", otc)
        self.assertEqual(mark, 0.2)
        self.assertEqual(stamp, paths.days[35])
        mark, _ = quote_stress(s, 0, 145, paths.days, "300104.SZ", otc)
        self.assertTrue(np.isnan(mark))
        self.assertEqual(s.total[145], 0)

    def test_distribution_and_no_double_count(self):
        q, b = price_fixture()
        for d in (q, b):
            d["close"][:, 30:] = 5.0
            d["factor"][:, 30:] = 2.0
        record = pd.DataFrame(
            [{"code": "000001.SZ", "date": q["days"][30], "cash": 1.0, "stock": 0.8, "verified": True}]
        )
        ledger = Paths(Prices(q, b), record, {})
        r = ledger.get("000001.SZ")
        self.assertAlmostEqual(distribution_factor(5, 1, 0.8), 2.0)
        self.assertEqual(r.total[30], 10.0)
        self.assertEqual(r.paid.sum(), 1)
        self.assertEqual(r.total[-1], r.quoted[-1])
        self.assertAlmostEqual(r.total[-1] / r.total[30], 1)

    def test_multiple_same_day_announcements(self):
        a = pd.DataFrame([{"code": "s", "date": "2021-03-01", "cash_sn": 0.5, "stock_sn": 0.0}])
        b = pd.DataFrame(
            {
                "SECUCODE": ["s", "s"],
                "EX_DIVIDEND_DATE": "2021-03-01",
                "ASSIGN_PROGRESS": "实施分配",
                "REPORT_DATE": ["2020-09-30", "2020-12-31"],
                "PRETAX_BONUS_RMB": [1.0, 4.0],
                "BONUS_IT_RATIO": 0.0,
            }
        )
        r = reconcile(a, b)
        self.assertAlmostEqual(r.cash.iloc[0], 0.5)
        self.assertTrue(r.verified.iloc[0])
        with self.assertRaises(ValueError):
            reconcile(a, pd.concat([b, b.iloc[:1]]))

    def test_missing_special_dividend_and_later_provider_correction(self):
        sina = pd.DataFrame([{"code": "601088.SH", "date": "2017-07-10", "cash_sn": 0.46, "stock_sn": 0.0}])
        east = pd.DataFrame(
            [
                {
                    "SECUCODE": "601088.SH",
                    "EX_DIVIDEND_DATE": "2017-07-10",
                    "ASSIGN_PROGRESS": "实施分配",
                    "REPORT_DATE": "2016-12-31",
                    "PRETAX_BONUS_RMB": 4.6,
                    "BONUS_IT_RATIO": 0.0,
                }
            ]
        )
        for x in [4.6, 29.7]:
            r = reconcile(sina, east.assign(PRETAX_BONUS_RMB=x))
            self.assertAlmostEqual(r.cash.iat[0], 2.97)
            self.assertTrue(r.verified.iat[0] and r.filing.iat[0].startswith("https://"))
        with self.assertRaisesRegex(ValueError, "重新核实"):
            reconcile(sina, east.assign(PRETAX_BONUS_RMB=30.0))

    def test_precision_drift_and_forfeited_rights_are_separate(self):
        q, b = price_fixture()
        dates = q["days"]
        i = dates.get_loc("2017-04-14")
        for m in (q, b):
            m["close"][:, i:] = 6.0
            m["factor"][:, i:] = 1.25
        q["factor"][:, i - 10 :] *= 1.0005
        b["previous"][:, i] = 8.0
        b["previous"][:, i + 1 :] = 6.0
        ledger = Paths(Prices(q, b), pd.DataFrame(columns=["code"]), {}, {"000001.SZ": [dates[i + 2]]})
        story = ledger.get("000001.SZ")
        self.assertAlmostEqual(story.total[i - 1], 10.0)
        self.assertGreater(story.quoted[i - 1], 10.0)
        r = ledger.assess(
            "000001.SZ",
            dates[dates.to_period("M") == "2015-09"][5],
            dates[dates.to_period("M") == "2018-09"][5],
        )
        self.assertEqual(r["placements"], 1)
        self.assertAlmostEqual(r["terminal"], 0.75)
        self.assertAlmostEqual(r["no_rights"], 0.6)
        self.assertAlmostEqual(r["no_rights_peak"], 0.6)

    def test_successor_keeps_predecessor_units(self):
        q, b = price_fixture()
        q2, b2 = price_fixture("000002.SZ", 20.0)
        for src in [q2, b2]:
            src["close"][:, 50:] = 25.0
        empty = pd.DataFrame(columns=["code", "date"])
        a = Paths(Prices(q, b), empty, {}).raw("000001.SZ")
        other = Paths(Prices(q2, b2), empty, {}).raw("000002.SZ")
        joined = chain(a, other, 40, 0.6)
        self.assertEqual(joined.total[39], 10.0)
        self.assertEqual(joined.total[40], 12.0)
        self.assertEqual(joined.total[51], 15.0)

    def test_delist_and_cash_option_are_not_the_same(self):
        q, b = price_fixture()
        a = Paths(Prices(q, b), pd.DataFrame(columns=["code"]), {})
        low = apply_exit(a.raw("000001.SZ"), 5)
        self.assertEqual(low.total[-1], 0)
        self.assertEqual(low.last_value[-1], 10)
        self.assertTrue(low.unclear[-1])
        cash = apply_exit(a.raw("000001.SZ"), 5, 3.54)
        self.assertAlmostEqual(cash.total[-1], 3.54)
        self.assertFalse(cash.unclear[-1])

    def test_suspension_and_follow_up(self):
        q, b = price_fixture()
        dates = q["days"]
        start = dates[(dates.year == 2015) & (dates.month == 9)][5]
        finish = dates[(dates.year == 2018) & (dates.month == 9)][5]
        i = dates.get_loc(finish)
        for a in [q, b]:
            a["close"][:, i - 275 : i + 100] = 6.0
            a["volume"] = a["volume"].copy()
            a["volume"][:, i : i + 4] = 0
        b["active"][:, i : i + 4] = 0
        paths = Paths(Prices(q, b), pd.DataFrame(columns=["code"]), {})
        m = paths.assess("000001.SZ", start, finish)
        self.assertTrue(m["stale"])
        self.assertAlmostEqual(m["terminal"], 0.6)
        self.assertLess(m["peak12"], 1.0)
        self.assertTrue(m["recovered12"])
        self.assertEqual(m["executable_day"], dates[i + 4])
        self.assertAlmostEqual(m["drawdown"], -0.4)

    def test_never_fill_future(self):
        a = forward(np.array([np.nan, 2.0, 0.0, np.nan, 4.0]))
        self.assertTrue(np.isnan(a[0]))
        np.testing.assert_allclose(a[1:], [2.0, 2.0, 2.0, 4.0])

    def test_right_censoring(self):
        q, b = price_fixture()
        dates = q["days"]
        s = dates[(dates.year == 2018) & (dates.month == 9)][5]
        f = dates[(dates.year == 2021) & (dates.month == 9)][5]
        for a in (q, b):
            a["close"][:, -60:] = 7.0
        path = Paths(Prices(q, b), pd.DataFrame(columns=["code"]), {})
        out = path.assess("000001.SZ", s, f)
        self.assertFalse(out["follow12"])
        self.assertTrue(np.isnan(out["recovered24"]))


class AggregationTests(unittest.TestCase):
    def test_three_year_loss_can_recover_and_fall_below_cost_again(self):
        rows = []
        for code, last in [("a", 1.15), ("b", 0.92), ("c", 0.35)]:
            for n in (3, 5):
                rows.append(
                    {
                        "code": code,
                        "signal": pd.Timestamp("2017-09-07"),
                        "month": 9,
                        "years": n,
                        "exit": pd.Timestamp(2017 + n, 9, 8),
                        "margin": 0.4,
                        "status": "常态",
                        "peak12": 0.92,
                        "unknown": False,
                        "terminal": 0.60 if n == 3 else last,
                        "recovery": pd.Timestamp("2021-05-05") if n == 3 and code in ("a", "b") else pd.NaT,
                    }
                )
        result = transition(pd.DataFrame(rows))
        line = result[(result.rule == "至少30%") & (result.kind == "三年亏损")].iloc[0]
        self.assertEqual((line.n, line.gained, line.loss, line.severe, line.temporary), (3, 1, 2, 1, 1))

    def test_empty_followup_is_not_recovery_or_chronic_loss(self):
        a = pd.DataFrame(
            {
                "years": [3, 3],
                "month": 9,
                "status": "常态",
                "margin": [0.4, 0.5],
                "terminal": [0.65, 0.95],
                "peak12": [0.9, 1.2],
                "unknown": [True, False],
                "follow12": [False, True],
                "follow24": [False, False],
                "recovered12": [np.nan, True],
                "recovered24": [np.nan, np.nan],
            }
        )
        t = remaining_loss(a)
        short = t.query("rule=='至少30%' and kind=='亏损' and months==12").iloc[0]
        self.assertEqual(short.complete, 1)
        self.assertEqual(short.incomplete, 1)
        self.assertEqual(short.fraction, 1.0)
        long = t.query("rule=='至少30%' and kind=='亏损' and months==24").iloc[0]
        self.assertTrue(np.isnan(long.fraction))

    def test_sector_matched_draws_are_reproducible_and_preserve_counts(self):
        x = pd.DataFrame(
            {
                "code": ["a", "b", "c", "d"],
                "sector": ["银行", "银行", "医药", "医药"],
                "status": "常态",
                "month": 9,
                "signal": pd.Timestamp("2018-09-07"),
                "years": 3,
                "margin": [0.4, 0.1, 0.5, -0.2],
                "terminal": [1.4, 0.5, 1.9, 0.6],
                "peak12": [1.6, 0.6, 1.95, 0.9],
            }
        )
        stats = industry_draws(x, draws=1000)
        pd.testing.assert_frame_equal(stats, industry_draws(x.iloc[::-1], draws=1000))
        self.assertTrue(0.65 < stats.win.iloc[0] < 0.85)
        same = industry_draws(x.assign(margin=0.3), draws=300)
        np.testing.assert_allclose(same.tie, 1.0)

    def test_portfolio_not_average_of_constituent_cagrs(self):
        f = pd.DataFrame(
            {
                "years": 3,
                "signal": "2015-09-09",
                "terminal": [0.5, 1.5],
                "peak12": [0.8, 1.6],
                "peak24": [1.1, 1.6],
                "unknown": False,
                "option": False,
                "quoted": 1.0,
                "last_mark": 1.0,
                "otc": np.nan,
                "other": 1.0,
                "drawdown": -0.3,
                "model": "制造",
                "csi_total": 1.0,
            }
        )
        s = describe(f)
        self.assertAlmostEqual(s["annual"], 0)
        self.assertEqual(s["loss"], 0.5)
        self.assertEqual(s["persistent"], 0.5)
        self.assertAlmostEqual(s["shortfall"], 0.25)
        self.assertAlmostEqual(s["severe_amount"], 0.25)
        self.assertEqual(s["persist24"], 0)
        self.assertLess(s["net10bp"], 0)

    def test_match_sector_not_overweight_number_of_stocks(self):
        frame = pd.DataFrame({"sector": ["银行"] * 3 + ["消费"]})
        keep, weights = matched(frame, frame.iloc[[0, 3]])
        np.testing.assert_allclose(weights, [1 / 6, 1 / 6, 1 / 6, 0.5])
        self.assertEqual(len(keep), 4)

    def test_low_pb_keeps_industry_counts_and_breaks_ties_by_code(self):
        f = pd.DataFrame(
            {
                "code": ["d", "b", "a", "c", "e"],
                "pb": [0.3, 0.2, 0.2, 1.8, 1.4],
                "sector": ["银行"] * 3 + ["医药"] * 2,
            }
        )
        for pool in (f, f.iloc[::-1]):
            result = sector_value(pool, f.iloc[[0, 3]])
            self.assertEqual(set(result.code), {"a", "e"})
            self.assertEqual(len(sector_value(pool, f.iloc[:0])), 0)

    def test_partial_correlation_cannot_identify_an_exact_pb_ranking(self):
        f = pd.DataFrame(
            {
                "sector": ["a"] * 4 + ["b"] * 4,
                "pb": np.arange(1, 9),
                "margin": -np.arange(1, 9),
                "terminal": [0.5, 1, 0.8, 1.7, 2.0, 0.4, 0.3, 0.6],
                "peak12": 0.91,
            }
        )
        result = rank_diagnostics(f)
        self.assertAlmostEqual(result["pb_overlap"], 1.0)
        self.assertTrue(np.isnan(result["partial_ic"]))
        # 给市净率之外的有序信息，剔除行业与市净率后两组排序仍一致。
        result = rank_diagnostics(f.assign(margin=f.terminal))
        self.assertAlmostEqual(result["partial_ic"], 1.0)

    def test_identical_portfolios_do_not_win_on_roundoff(self):
        by = pd.DataFrame(
            {
                "month": 9,
                "years": 3,
                "signal": pd.Timestamp("2017-09-07"),
                "n": 3,
                "rule": ["至少30%", "同行等量低PB"],
                "annual": [0.1 + 1e-15, 0.1],
                "loss": 0.0,
                "persistent": 0.0,
                "quoted": 0.1,
                "last_mark": 0.1,
                "net10bp": 0.09,
                "other": 0.1,
            }
        )
        summary = compare_batches(by)
        self.assertEqual(summary.wins.iat[0], 0)
        self.assertEqual(summary.ties.iat[0], 1)

    def test_pack_derived_data_only(self):
        f = pd.DataFrame(
            {
                "code": ["000001.SZ", "600000.SH"],
                "signal": pd.to_datetime(["2015-09-05", "2021-09-03"]),
                "n": [1, 2],
                "terminal": [1.25, 0.0],
            }
        )
        g = unpack(pack(f))
        np.testing.assert_allclose(g.terminal, f.terminal)
        self.assertEqual(g.signal.to_list(), f.signal.to_list())
        self.assertEqual(f.code.to_list(), g.code.to_list())


class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from run_history import read_bundle

        payload, cls.lock = read_bundle()
        cls.economic = unpack(payload["economic"])
        cls.inputs = unpack(payload["features"])
        cls.results = unpack(payload["horizons"])

    def test_separate_decisions_and_future_wealth(self):
        from run_history import read_bundle

        decisions, _ = read_bundle(decisions_only=True)
        self.assertNotIn("horizons", decisions)
        self.assertIn("features", decisions)
        self.assertEqual(set(DECISION) & set(FUTURE), {"code", "signal"})
        self.assertEqual(len(self.inputs), self.lock["decisions"])
        self.assertEqual(len(self.results), self.lock["positions"])
        self.assertEqual(set(self.inputs.columns), set(DECISION))
        self.assertEqual(set(self.results.columns), set(FUTURE))
        sample = self.inputs[self.inputs.status == "常态"].tail(1)
        with self.assertRaisesRegex(ValueError, "未来字段"):
            reprice(sample.assign(terminal=2.0), self.economic)
        with self.assertRaisesRegex(ValueError, "超前披露"):
            reprice(sample.assign(last_disclosure=sample.signal), self.economic)

    def test_reprice_and_follow_selected_histories(self):
        # 三个不同的真实输入覆盖盈利、到期后修复和五年仍未到期的情形。
        grid = [
            ("601633.SH", "2018-09-07", 0.4119200107, 9.5060572091),
            ("600016.SH", "2019-09-06", 0.5691507559, 0.6946561433),
            ("000002.SZ", "2023-09-07", 0.5139327843, 0.2350826743),
        ]
        key = ["code", "signal"]
        check = pd.DataFrame(grid, columns=key + ["expected_margin", "expected_wealth"])
        check["signal"] = pd.to_datetime(check.signal)
        sample = check[key].merge(self.inputs, on=key, validate="one_to_one")
        decision = reprice(sample, self.economic)
        combined = check.merge(decision, on=key, validate="one_to_one")
        full = combined.merge(self.results, on=key, validate="one_to_many")
        three = full[full.years == 3]
        self.assertEqual(len(three), 3)
        np.testing.assert_allclose(three.margin, three.expected_margin, atol=1e-8, rtol=0)
        np.testing.assert_allclose(three.terminal, three.expected_wealth, atol=1e-8, rtol=0)
        self.assertEqual(set(full.loc[full.years == 5, "code"]), {"600016.SH", "601633.SH"})
        recovered = three.set_index("code").recovery
        self.assertEqual(recovered["600016.SH"], pd.Timestamp("2025-06-03"))
        self.assertTrue(pd.isna(recovered["000002.SZ"]))
