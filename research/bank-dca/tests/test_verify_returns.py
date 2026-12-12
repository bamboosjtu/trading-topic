import hashlib
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

from bank_dca_research import verify_returns as verify
from bank_dca_research.analysis import simulate_fixed_sample
from bank_dca_research.data_fetch import STOCKS


class FixedSampleVerificationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.data = Path(directory.name)
        self.enterContext(patch.object(verify, "DATA_DIR", self.data))
        self.enterContext(redirect_stdout(StringIO()))
        dates = pd.date_range("2020-02-01", "2026-07-01", freq="MS")
        dates = pd.DatetimeIndex(["2020-01-02", *dates, "2026-07-20"])
        self.stocks = pd.DataFrame([
            (code, day, 10.) for code in STOCKS for day in dates
        ], columns=["code", "date", "close"])
        self.indices = pd.DataFrame([
            (code, day, 100. + i if code.startswith("H") else 100.)
            for code in ["H00300", "000300", "H00905", "000905"] for i, day in enumerate(dates)
        ], columns=["code", "date", "close"])
        self.repo = pd.DataFrame({"date": dates, "rate_pct": 2.})
        pd.DataFrame([
            (code, "2021-03-01", 0.5, 0.) for code in STOCKS
        ], columns=["code", "date", "cash_dividend_per_share", "bonus_share_ratio"]).to_csv(
            self.data / "dividends.csv", index=False
        )
        for frame, name in [(self.stocks, "stock_prices"), (self.indices, "csi_indices"), (self.repo, "repo_204001")]:
            frame.to_csv(self.data / f"{name}.csv", index=False)

        digests = {
            p.name: hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            for p in self.data.glob("*.csv")
        }
        (self.data / "manifest.json").write_text(json.dumps({"sha256_lf": digests}), encoding="utf-8")

    def test_same_date_same_rows_revised_close_rejected(self):
        self.stocks.loc[0, "close"] += 0.1
        self.stocks.to_csv(self.data / "stock_prices.csv", index=False)
        with self.assertRaisesRegex(ValueError, "stock_prices.csv.*SHA-256"):
            verify.main()
        self.assertEqual(self.result()["status"], "failed")

    def test_unpriced_internal_event_blocks_verification(self):
        path = self.data / "dividends.csv"
        rows = pd.read_csv(path)
        rows.loc[0, "date"] = "2021-03-02"
        rows.to_csv(path, index=False)
        with self.assertRaisesRegex(ValueError, "601398.*2021-03-02"):
            verify.main()
        self.assertEqual(self.result()["status"], "failed")

    def result(self):
        return json.loads((self.data / "verification.json").read_text(encoding="utf-8"))

    def test_complete_sample_and_missing_bank_month_replace_pass_with_failure(self):
        verify.main()
        result = self.result()
        self.assertEqual(result["status"], "passed")
        self.assertEqual([row["periods"] for row in result["checks"]], [79] * 9)
        self.assertEqual(result["repo"]["periods"], 79)
        keep = self.stocks["code"].ne("601398") | self.stocks["date"].ne("2022-04-01")
        self.stocks[keep].to_csv(self.data / "stock_prices.csv", index=False)
        with self.assertRaisesRegex(ValueError, "601398.*2022-04"):
            verify.main()
        self.assertEqual(self.result()["status"], "failed")

    def test_price_and_total_return_indices_and_repo_checked_independently(self):
        for code in self.indices["code"].unique():
            with self.subTest(code=code):
                mask = self.indices["code"].ne(code) | self.indices["date"].ne("2020-01-02")
                self.indices[mask].to_csv(self.data / "csi_indices.csv", index=False)
                with self.assertRaisesRegex(ValueError, code):
                    verify.main()
        self.indices.to_csv(self.data / "csi_indices.csv", index=False)
        self.repo.iloc[:-1].to_csv(self.data / "repo_204001.csv", index=False)
        with self.assertRaisesRegex(ValueError, "204001.*2026-07-20"):
            verify.main()

    def test_each_bank_requires_the_final_observation(self):
        for code in STOCKS:
            with self.subTest(code=code):
                keep = self.stocks["code"].ne(code) | self.stocks["date"].ne("2026-07-20")
                self.stocks[keep].to_csv(self.data / "stock_prices.csv", index=False)
                with self.assertRaisesRegex(ValueError, f"{code}.*2026-07-20"):
                    verify.main()

    def test_nonfinite_level_and_nonfinite_result(self):
        level = pd.Series(100., index=self.repo["date"])
        broken = level.copy()
        broken.iloc[5] = np.inf
        with self.assertRaisesRegex(ValueError, "样本A.*净值"):
            simulate_fixed_sample(broken, "样本A")
        with patch("bank_dca_research.analysis.calc_xirr", return_value=np.nan):
            with self.assertRaisesRegex(ValueError, "样本B.*非有限"):
                simulate_fixed_sample(level, "样本B")
