import os
import shutil
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
import pandas as pd

from notebook_cells import LABS, code_cell


LAB = next(LABS.glob("02_*"))
sys.path.insert(0, str(LAB))
from classification_snapshot import historical_selection, refresh_directory, validate_market_snapshot


class IndustrySnapshotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lab = Path(tmp.name)
        shutil.copytree(LAB / "snapshots", self.lab / "snapshots")
        self.target = date(2026, 7, 30)
        self.now = pd.Timestamp("2026-07-30 16:00", tz="Asia/Shanghai")

    def test_both_notebooks_replay_archived_top_ten_without_live_classification(self):
        import json
        from contextlib import chdir, redirect_stdout
        from io import StringIO
        import akshare

        ns = {}
        with chdir(LAB), patch.dict(os.environ, LAB02_REFRESH_DATE=""), redirect_stdout(StringIO()), \
                patch.object(akshare, "index_realtime_sw", side_effect=AssertionError("历史模式调用实时接口")):
            cells = json.loads(next(LAB.glob("1-*.ipynb")).read_text(encoding="utf-8"))["cells"]
            for cell in cells:
                if cell["cell_type"] == "code":
                    exec("".join(cell["source"]), ns)
        ns.update(LAB_DIR=self.lab, DATA_DIR=self.lab)
        exec(code_cell(next(LAB.glob("2-*.ipynb")), "top10, top10_share = historical_selection"), ns)
        pd.testing.assert_frame_equal(ns["fixed_top10"], ns["top10"])
        self.assertEqual(ns["top10"]["industry_code"].tolist(), [
            "801080", "801780", "801730", "801790", "801150",
            "801890", "801770", "801050", "801030", "801120",
        ])
        self.assertEqual(ns["top10_share"], 0.6681)

    def test_stale_quotes_block_writes_and_leave_historical_selection_intact(self):
        frozen, _ = historical_selection(self.lab)
        path = refresh_directory(self.lab, self.target, self.now)
        self.assertEqual(path.parent, self.lab / "data" / "refresh" / "2026-07-30")
        clock = Mock(wraps=pd)
        clock.Timestamp.now.return_value = self.now
        quotes = pd.DataFrame({
            "symbol": ["000001"], "quote_name": ["平安银行"], "quote_time": ["20260729153000"],
            "price": [12.], "last_close": [10.], "mcap_current_yi": [123.],
        })
        scope = {
            "REFRESH_DATE": str(self.target), "target": self.target, "DATA_DIR": path, "pd": clock,
            "validate_market_snapshot": validate_market_snapshot,
            "stock_classification": pd.DataFrame({
                "symbol": ["000001"], "name": ["平安银行"], "included_date": ["2026-07-01"],
                "industry_code": ["801780"], "industry_name": ["银行"],
            }),
            "np": np, "Path": Path, "sw_industries": ["801780"], "duplicate_symbols": [],
            "display": lambda *_: None, "SNAPSHOT_DATE": pd.Timestamp(self.target),
        }
        notebook = next(LAB.glob("1-*.ipynb"))
        exec(code_cell(notebook, "def safe_to_parquet"), scope)
        scope["tencent_quote"] = lambda codes: quotes.copy()
        collect = code_cell(notebook, "quotes = tencent_quote")
        with self.assertRaisesRegex(ValueError, "腾讯行情时间"):
            exec(collect, scope)
        self.assertEqual(list(path.iterdir()), [])
        quotes["quote_time"] = "20260730150001"
        exec(collect, scope)
        refreshed = pd.read_parquet(path / "stock_industry_classification.parquet")
        self.assertEqual(refreshed["mcap_asof_yi"].tolist(), [123.])
        self.assertEqual(pd.read_parquet(path / "tencent_quote_snapshot.parquet")["quote_time"].iloc[0], "20260730150001")
        pd.testing.assert_frame_equal(historical_selection(self.lab)[0], frozen)

    def test_refresh_requires_same_day_membership_and_closing_quotes(self):
        included = pd.Series(["2026-06-01"])
        quotes = pd.Series(["20260730150001"])
        validate_market_snapshot(self.target, included, quotes, self.now)
        for times in [pd.Series(["20260730145959"]), pd.Series([""]), pd.Series(["20260731150000"])]:
            with self.assertRaisesRegex(ValueError, "腾讯行情时间"):
                validate_market_snapshot(self.target, included, times, self.now)
        with self.assertRaisesRegex(ValueError, "成分计入日期"):
            validate_market_snapshot(self.target, pd.Series(["2026-07-31"]), quotes, self.now)
        with self.assertRaisesRegex(ValueError, "目标日"):
            refresh_directory(self.lab, date(2026, 7, 29), self.now)
