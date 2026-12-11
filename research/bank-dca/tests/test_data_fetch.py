import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd

from bank_dca_research.data_fetch import fetch_dividends


class DividendSourceTests(unittest.TestCase):
    def test_saved_sina_table_has_implemented_ex_date_and_per_share_amount(self):
        fixture = Path(__file__).parent / "fixtures" / "sina_601398_dividend.html"
        response = SimpleNamespace(text=fixture.read_text(encoding="utf-8"))
        with patch("bank_dca_research.data_fetch.request_with_retry", return_value=response):
            rows = fetch_dividends("601398")
        self.assertEqual(rows["code"].tolist(), ["601398"])
        self.assertEqual(rows["date"].tolist(), [pd.Timestamp("2026-05-13")])
        self.assertAlmostEqual(rows.iloc[0]["cash_dividend_per_share"], 0.1689)
        self.assertEqual(rows.iloc[0]["bonus_share_ratio"], 0)
