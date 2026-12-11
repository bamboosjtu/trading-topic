import ast
import json
import math
import unittest

import numpy as np
import pandas as pd

from notebook_cells import LABS


class RotationCostTests(unittest.TestCase):
    def setUp(self):
        path = next(LABS.glob("03_*/*.ipynb"))
        cells = json.loads(path.read_text(encoding="utf-8"))["cells"]
        source = next("".join(c["source"]) for c in cells if "def build_strategy(" in "".join(c["source"]))
        tree = ast.parse(source)
        tree.body = [node for node in tree.body if isinstance(node, ast.FunctionDef)]
        self.ns = {"np": np, "pd": pd, "math": math}
        exec(compile(tree, str(path), "exec"), self.ns)

    def test_drift_of_unchanged_selection_requires_trades(self):
        index = pd.period_range("2020-01", periods=5, freq="M")
        closes = pd.DataFrame({"A": [1, 1, 2, 2, 2], "B": [1, 1, 1, 1, 1]}, index=index)
        self.ns.update(monthly_close=closes, sector_returns=closes.pct_change(),
                       SECTOR_NAMES=["A", "B"], MONTHLY_START=index[0], MONTHLY_END=index[-1])
        result = self.ns["build_strategy"](1, 2)
        self.assertEqual(result.loc[index[2], "turnover"], 1)
        self.assertAlmostEqual(result.loc[index[3], "turnover"], 1 / 6)
        self.assertEqual(result.loc[index[4], "turnover"], 0)

    def test_initial_capital_counts_as_a_peak_in_each_period(self):
        metrics = self.ns["performance_metrics"]
        self.assertAlmostEqual(metrics(pd.Series([-.2, .1]))["max_drawdown"], -.2)
        self.assertAlmostEqual(metrics(pd.Series([.25, -.2, .1]))["max_drawdown"], -.2)
        self.assertEqual(metrics(pd.Series([.1, .2]))["max_drawdown"], 0)
