"""Acceptance checks on known nonlinear laws and an independent target."""
import unittest

import numpy as np
import pandas as pd

from factor_analysis.analysis import analyze
from factor_analysis.data import Config, DataError

LAWS = [
    ("threshold_or_local_regime", lambda x: 8.0 * (x >= 0)),
    ("saturation", lambda x: 8.0 * np.minimum(x, 0)),
    ("nonlinear_regimes", lambda x: np.where(x < 0, 3 * x, 12 * x)),
    ("u_shape", lambda x: 12.0 * x**2),
    ("inverted_u_shape", lambda x: -12.0 * x**2),
]


def experiment(law, interaction=False):
    rng = np.random.default_rng(42)
    rows = []
    for period in range(1, 7):
        x = np.linspace(-1, 1, 120)
        segment = np.where(np.arange(len(x)) % 2, "high", "low")
        if period == 6:
            # Evaluates a local change within the historical support.
            x = np.clip(x + .18, -1, 1)
        if interaction:
            y = np.where(segment == "high", 15 * x, -10 * x)
        else:
            y = law(x)
        rows.extend({"date": f"2026-{period:02}-01", "id": str(i), "driver": value,
                     "segment": segment[i], "unrelated": rng.uniform(-1, 1),
                     "metric": 100 + y[i]} for i, value in enumerate(x))
    return pd.DataFrame(rows)


def config():
    return Config(target="metric", target_definition="Known synthetic response",
                  units="units", row_definition="Object on a date", period="date", entity="id",
                  before="2026-05-01", after="2026-06-01", aggregation="sum",
                  data_kind="synthetic", trees=24, stability_runs=3)


class NonlinearityAcceptanceTests(unittest.TestCase):
    def test_known_shapes(self):
        for expected, law in LAWS:
            with self.subTest(expected=expected):
                report = analyze(experiment(law), config())
                response = next(item for item in report["dependencies"] if item["factor"] == "driver")
                self.assertIn(expected, response["candidates"])
                self.assertEqual(report["global_importance"][0]["factor"], "driver")
                scores = report["validation"]["temporal_folds"][-1]["scores"]
                self.assertLess(scores["nonlinear"]["mae"], scores["linear"]["mae"])
                delta = report["comparison"]
                self.assertAlmostEqual(delta["change"], sum(x["contribution"] for x in report["factors"])
                                       + delta["residual"])
                self.assertAlmostEqual(delta["predicted_change"], delta["contribution_sum"])
                if abs(delta["change"]) > 1:
                    self.assertLess(delta["absolute_residual_ratio"], 0.3)

    def test_categorical_interaction_and_small_sample(self):
        frame = experiment(None, interaction=True)
        report = analyze(frame, config())
        pair = report["global_interactions"][0]
        self.assertEqual(set(pair["factors"]), {"driver", "segment"})
        self.assertGreater(pair["nonadditive_rms"], 3)
        scores = report["validation"]["temporal_folds"][-1]["scores"]
        self.assertLess(scores["nonlinear"]["mae"], scores["linear"]["mae"] * .3)
        small = frame[frame["id"].astype(int) < 12]
        with self.assertRaisesRegex(DataError, "Недостаточно пар"):
            analyze(small, config())
