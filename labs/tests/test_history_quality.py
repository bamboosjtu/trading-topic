import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from notebook_cells import LABS, code_cell


class HistoryQualityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.ns = dict(pd=pd, np=np, Path=Path, DATA_DIR=self.directory, display=lambda *_: None)

    def test_industry_history_checks_raw_quotes_before_writing(self):
        import json
        path = next(LABS.glob("02_*/2-*.ipynb"))
        source = next("".join(cell["source"]) for cell in json.loads(path.read_text("utf8"))["cells"]
                      if "expected_series = {" in "".join(cell["source"]))
        gate = compile(source[source.index("expected_series = {"):], str(path), "exec")
        dates = pd.bdate_range("2021-01-04", "2026-07-29")
        names = [f"行业{i}" for i in range(10)]
        specs = [("sh000300", "沪深300"), ("sh000905", "中证500")]
        codes = [str(801000 + n) for n in range(10)]
        self.ns.update(
            START_DATE=pd.Timestamp("2021-01-01"), END_DATE=dates[-1], benchmark_specs=specs,
            top10=pd.DataFrame({"industry_code": codes, "industry_name": names}),
        )
        frames = [pd.DataFrame({
            "date": dates, "series_code": code, "series_name": name, "close": 10.,
            "series_type": "industry" if code in codes else "benchmark",
        }) for code, name in list(zip(codes, names)) + [(c[2:], n) for c, n in specs]]
        self.ns["histories"] = frames
        exec(gate, self.ns)
        files = {path: path.read_bytes() for path in self.directory.iterdir()}
        self.assertEqual(len(files), 2)
        for invalid in [np.nan, 0., np.inf]:
            frames[0].loc[100, "close"] = invalid
            with self.assertRaisesRegex(ValueError, "801000"):
                exec(gate, self.ns)
        frames[0].loc[100, "close"] = 10.
        self.ns["histories"] = frames[1:]
        with self.assertRaisesRegex(ValueError, "缺少"):
            exec(gate, self.ns)
        self.ns["histories"] = [frames[0].drop(index=range(10, 160)), *frames[1:]]
        with self.assertRaisesRegex(ValueError, "共同收益日"):
            exec(gate, self.ns)
        for path, before in files.items():
            self.assertEqual(path.read_bytes(), before)

    def test_rotation_needs_all_eleven_secondary_series_and_overlap(self):
        gate = code_cell(next(LABS.glob("03_*/*.ipynb")), "primary_quality = (")
        dates = pd.bdate_range("2009-12-01", periods=1005)
        specs = {f"{n:06}": f"行业{n}" for n in range(11)}
        primary = pd.concat([pd.DataFrame({
            "date": dates, "series_code": code, "series_name": name,
            "series_type": "sector", "close": 10.,
        }) for code, name in specs.items()], ignore_index=True)
        self.ns.update(primary_daily=primary, backup_daily=primary, SERIES_SPECS=specs, DAILY_END=dates[-1])
        exec(gate, self.ns)
        self.assertEqual(len(self.ns["quality"]), 11)
        for skip in (6, 1005):
            self.ns["backup_daily"] = primary.iloc[skip:]
            with self.assertRaisesRegex(ValueError, "000000"):
                exec(gate, self.ns)
        other_dates = primary.copy()
        other_dates.loc[:1004, "date"] += pd.Timedelta(days=3000)
        self.ns["backup_daily"] = other_dates
        with self.assertRaisesRegex(ValueError, "000000"):
            exec(gate, self.ns)
        self.assertFalse(list(self.directory.iterdir()))
