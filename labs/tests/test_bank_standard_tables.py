import shutil
import json
import sys
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import Mock, patch

import pandas as pd

from notebook_cells import LABS, code_cell


LAB = next(LABS.glob("01_*"))
DATASET, SINGLE, COMPARE, ROLLING = sorted(LAB.glob("*.ipynb"))


class StandardTableTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ns = {}
        lab = self.root / "labs" / LAB.name
        lab.mkdir(parents=True)
        (lab.parent / "pyproject.toml").touch()
        shutil.copy(LAB / "standard_tables.py", lab)
        shutil.copy(LAB / "bank_backtest.py", lab)
        self.enterContext(patch.object(sys, "path", sys.path.copy()))
        with chdir(lab):
            exec(code_cell(DATASET, "WORKING_DIR = "), self.ns)
        for marker in ("def sanitize_error", "def normalize_symbol", "class PriceBundle", "def validate_dividends"):
            exec(code_cell(DATASET, marker), self.ns)
        info = pd.DataFrame({
            "symbol": ["601398", "000001"], "name": ["工商银行", "平安银行"],
            "exchange": ["SSE", "SZSE"], "list_date": [pd.Timestamp("2005-01-01")] * 2,
            "manual_verified": True, "f10_is_bank": True, "manual_review_as_of": "2026-07-24",
        })
        info.to_csv(self.root / "security_info.csv", index=False)
        self.ns.update(DATA_DIR=self.root, PRICE_DIR=self.root, DIVIDEND_DIR=self.root,
                       security_info=info, display=lambda *_: None)
        def history(symbol, source, adjustment):
            return pd.DataFrame({
                "date": pd.bdate_range("2026-06-01", periods=24), "symbol": symbol,
                "open": 10., "high": 11., "low": 9., "close": 10., "volume": 100,
                "amount": 1000., "adjustment": adjustment, "source": source,
            })
        self.ns.update(
            fetch_tencent_history=lambda sym, *args, adjustment: history(sym, "腾讯", adjustment),
            fetch_sina_history=lambda sym, *args, adjustment: history(sym, "新浪", adjustment),
            call_akshare=lambda *args, **kwargs: pd.DataFrame({
                "公告日期": ["2026-06-01"], "股权登记日": ["2026-06-09"],
                "除权除息日": ["2026-06-10"], "派息": [3.], "进度": ["实施"],
            }),
        )

    def collect(self):
        for marker in ("def price_paths", "dividend_errors = {}"):
            exec(code_cell(DATASET, marker), self.ns)

    def quality(self):
        exec(code_cell(DATASET, "def check_cached_tables"), self.ns)
        return self.ns["quality_report"].set_index("symbol")

    def test_persists_real_bundle_and_dividend_contracts_and_preserves_codes(self):
        self.collect()
        self.assertFalse(self.quality()["BLOCKED_DATA_QUALITY"].any())
        for symbol in ["601398", "000001"]:
            for kind, source in [("raw", "腾讯"), ("qfq", "腾讯"), ("sina_raw", "新浪")]:
                frame = pd.read_parquet(self.root / f"{symbol}_daily_{kind}.parquet")
                self.assertEqual(len(frame), 24)
                self.assertEqual(set(frame["source"]), {source})
            dividends = pd.read_parquet(self.root / f"{symbol}_dividend.parquet")
            self.assertEqual(dividends["cash_dividend_per_share"].tolist(), [0.3])
            self.assertEqual(dividends["source"].tolist(), ["新浪财经"])
        from standard_tables import qualified_securities
        self.ns["qualified_securities"] = qualified_securities
        for symbol in ["601398", "000001"]:
            self.ns["SYMBOL"] = symbol
            exec(code_cell(SINGLE, "symbol_info = selected"), self.ns)
            self.assertEqual(self.ns["symbol_info"]["symbol"], symbol)
            self.assertEqual(set(self.ns["prices"]["symbol"]), {symbol})

        exec(code_cell(SINGLE, "from bank_backtest import simulate_bank_dca"), self.ns)
        result = self.ns["simulate_bank_dca"](
            symbol="000001", name="平安银行", prices=self.ns["prices"], dividends=self.ns["dividends"],
            listing_date="2005-01-01", as_of_date="2026-07-24", horizon_years=10,
        )
        self.ns.update(output_10y=result, NAME="平安银行", CHART_DIR=self.root)
        with patch.object(self.ns["plt"], "show"):
            exec(code_cell(SINGLE, "# 图3：月度投入流水"), self.ns)
            exec(code_cell(SINGLE, "# 图5：分红贡献"), self.ns)
        self.ns["plt"].close("all")
        self.assertEqual(set(self.ns["buys"]["trade_type"]), {"monthly_contribution"})
        self.assertEqual(self.ns["cumulative_dividend"].iloc[-1], result.summary["total_dividend"])
        self.assertAlmostEqual(self.ns["cumulative_buy_cost"].iloc[-1], result.transactions["buy_amount"].sum())

    def test_missing_and_broken_cache_and_successful_empty_dividends(self):
        self.ns["call_akshare"] = lambda *args, **kwargs: pd.DataFrame()
        self.collect()
        path = self.root / "000001_dividend.parquet"
        frame = pd.read_parquet(path)
        self.assertTrue(frame.empty)
        self.assertEqual(frame.attrs["route"]["selected_source"], "stock_fhps_detail_em")
        quality = self.quality()
        self.assertFalse(quality.at["000001", "BLOCKED_DATA_QUALITY"])
        self.assertIn("无已实施", quality.at["000001", "issues"])
        path.unlink()
        (self.root / "601398_daily_raw.parquet").write_bytes(b"damaged")
        self.assertTrue(self.quality()["BLOCKED_DATA_QUALITY"].all())

    def test_empty_directory_is_blocked_when_both_data_fetches_fail(self):
        self.ns["fetch_tencent_history"] = self.ns["fetch_sina_history"] = lambda *a, **kw: pd.DataFrame()
        self.ns["fetch_dividends"] = Mock(side_effect=OSError())
        self.collect()
        self.assertTrue(self.quality()["BLOCKED_DATA_QUALITY"].all())

    def test_malformed_dividend_response_is_not_a_successful_empty_snapshot(self):
        self.ns["call_akshare"] = lambda *args, **kwargs: pd.DataFrame({"unknown": [1]})
        self.collect()
        self.assertFalse((self.root / "000001_dividend.parquet").exists())
        self.assertTrue(self.quality()["BLOCKED_DATA_QUALITY"].all())

    def test_cross_provider_gap_survives_cached_rerun_and_reaches_all_consumers(self):
        self.collect()
        path = self.root / "601398_daily_sina_raw.parquet"
        frame = pd.read_parquet(path).head(3).copy()
        frame.loc[0, "close"] = 10.5
        frame.to_parquet(path, index=False)
        self.collect()
        quality = self.quality()
        self.assertIn("双源", quality.at["601398", "issues"])
        from standard_tables import qualified_securities
        self.ns.update(qualified_securities=qualified_securities, SYMBOL="601398", AS_OF_DATE="2026-07-24",
                       market_sessions=pd.bdate_range("2026-06-01", "2026-07-31"))
        with self.assertRaisesRegex(ValueError, "质量门禁"):
            exec(code_cell(SINGLE, "symbol_info = selected"), self.ns)
        for notebook in [COMPARE, ROLLING]:
            exec(code_cell(notebook, "security_info = qualified_securities"), self.ns)
            self.assertEqual(self.ns["bank_universe"]["symbol"].tolist(), ["000001"])

    def test_window_needs_independent_last_session_and_uses_manifest_cutoff(self):
        from standard_tables import snapshot_dates, expected_session
        sessions = pd.bdate_range("2023-07-28", "2026-08-04")
        pd.DataFrame({"date": sessions, "is_open": 1}).to_csv(self.root / "trading_calendar.csv", index=False)
        (self.root / "run_manifest.json").write_text(json.dumps({"as_of_date": "20260724"}), encoding="utf-8")
        cutoff, calendar = snapshot_dates(self.root)
        self.assertEqual(cutoff, "2026-07-24")
        for notebook in [SINGLE, COMPARE, ROLLING]:
            exec(code_cell(notebook, "from bank_backtest import simulate_bank_dca"), self.ns)
            for requested, last_price, complete in [
                (cutoff, cutoff, True), ("2026-07-31", cutoff, False),
                ("2026-08-02", "2026-07-31", True),
            ]:
                with self.subTest(notebook=notebook.name, requested=requested):
                    result = self.ns["simulate_bank_dca"](
                        symbol="601398", name="工商银行",
                        prices=pd.DataFrame({"date": sessions[sessions <= last_price], "close": 10.}),
                        dividends=pd.DataFrame(), listing_date="2005-01-01", horizon_years=3,
                        as_of_date=requested, expected_end_date=expected_session(requested, calendar),
                    )
                    self.assertEqual(result.summary["full_horizon"], complete)
                    self.assertEqual(pd.isna(result.summary["xirr"]), not complete)
                    self.assertEqual(pd.isna(result.summary["total_return"]), not complete)
