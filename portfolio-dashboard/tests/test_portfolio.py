import csv
import json
import math
import tempfile
import unittest
from datetime import date
from pathlib import Path

import pandas as pd

from factor_analysis.portfolio import compare, scenario_result, scenarios, snapshot, value
from factor_analysis.portfolio_dashboard import build_portfolio_dashboard
from factor_analysis.portfolio_data import demo_raw, load_dataset, validate
from factor_analysis.portfolio_history import analyze_history, history_rows

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "portfolio"


class PortfolioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dataset = validate(demo_raw(), "demo")
        cls.snapshots = [snapshot(cls.dataset, day) for day in cls.dataset.dates]

    def test_control_cashflow_and_signed_amounts(self):
        day = date(2026, 1, 1)
        rows = [
            {"payment_date": "2027-01-01", "flow_id": "1", "flow_type": "principal", "amount": 1000},
            {"payment_date": "2027-01-01", "flow_id": "2", "flow_type": "subsidy", "amount": -15},
            {"payment_date": "2026-01-01", "flow_id": "3", "flow_type": "interest", "amount": 5},
            {"payment_date": "2027-01-01", "flow_id": "4", "flow_type": "prepayment",
             "amount": 10, "is_placeholder": True},
        ]
        curve = {"tenors": [0.5, 1.5], "rates": [.05, .09]}
        self.assertAlmostEqual(value(rows, day, curve), 985 * math.exp(-.07), places=10)

    def test_comparison_balances_and_reverse_keeps_signs(self):
        a, b = self.snapshots[-2:]
        result = compare(a, b)
        self.assertTrue(result["complete"])
        self.assertGreater(result["counts"]["new"], 0)
        self.assertGreater(result["counts"]["exited"], 0)
        self.assertGreater(result["components"]["new"], 0)
        self.assertLess(result["components"]["exited"], 0)
        self.assertLessEqual(abs(result["components"]["residual"]), .01)
        self.assertAlmostEqual(result["delta"], sum(result["components"].values()), places=6)
        self.assertAlmostEqual(result["pv_a"], sum(deal["pv"] for deal in a["deals"].values()), places=6)
        self.assertAlmostEqual(result["pv_b"], sum(deal["pv"] for deal in b["deals"].values()), places=6)
        self.assertAlmostEqual(compare(b, a)["delta"], -result["delta"], places=6)
        first = next(row for row in result["deals"] if row["status"] == "common")
        self.assertAlmostEqual(first["contribution"], sum(first["factors"].values()), places=6)
        self.assertEqual(compare(a, a)["delta"], 0)
        self.assertTrue(all(amount == 0 for amount in compare(a, a)["components"].values()))

    def test_small_known_composition(self):
        a = {"date": "2026-08-10", "complete": True, "curve": {"curve_version": "a", "tenors": [1], "rates": [0]}}
        b = {"date": "2026-09-10", "complete": True, "curve": {"curve_version": "b", "tenors": [1], "rates": [0]}}

        def deal(pv, status="active"):
            return {"status": status, "pv": pv, "flows": [], "error": None, "warning": None}

        a["deals"] = {"shared": deal(1000), "old": deal(300)}
        b["deals"] = {"shared": deal(930), "old": deal(0, "closed"), "new": deal(280)}
        result = compare(a, b)
        self.assertEqual((result["pv_a"], result["pv_b"], result["delta"]), (1300, 1210, -90))
        self.assertEqual(result["components"]["new"], 280)
        self.assertEqual(result["components"]["exited"], -300)
        self.assertEqual(sum(result["deals"][-1]["factors"].values()), -70)

    def test_incomplete_and_missing_flows_are_visible(self):
        dataset = load_dataset(EXAMPLES / "incomplete.json")
        a, b = [snapshot(dataset, day) for day in dataset.dates]
        result = compare(a, b)
        self.assertFalse(result["complete"])
        self.assertGreater(result["counts"]["excluded"], 0)
        missing = next(row for row in result["deals"] if row["deal_id"] == "SYN-002")
        self.assertEqual(missing["status"], "excluded")
        self.assertIsNone(missing["pv_a"])
        self.assertTrue(a["deals"]["SYN-003"]["warning"])
        self.assertFalse(any(row["flow_type"] == "prepayment" for row in a["deals"]["SYN-003"]["flows"]))
        raw = demo_raw(small=True)
        raw["flows"] = [row for row in raw["flows"] if row["deal_id"] != "SYN-003"]
        broken = validate(raw, "no-flows.json")
        a, b = [snapshot(broken, day) for day in broken.dates]
        self.assertIsNone(a["deals"]["SYN-003"]["pv"])
        self.assertIn("SYN-003", scenarios(b)["excluded"])
        self.assertEqual(compare(a, b)["counts"]["excluded"], 1)

    def test_missing_active_at_end_is_not_inferred_closed(self):
        raw = demo_raw(small=True)
        raw["deals"] = [row for row in raw["deals"] if not
                        (row["deal_id"] == "SYN-001" and row["status"] == "closed")]
        data = validate(raw, "no-exit.json")
        result = compare(*(snapshot(data, day) for day in data.dates))
        self.assertEqual(result["counts"]["exited"], 0)
        self.assertEqual(result["counts"]["excluded"], 1)

    def test_placeholder_limits_coverage_even_with_complete_source(self):
        raw = demo_raw(small=True)
        source = raw["flows"][0]
        raw["flows"].append({**source, "flow_id": "placeholder", "flow_type": "prepayment",
                             "is_placeholder": True, "amount": 10_000})
        dataset = validate(raw, "placeholder.json")
        a, b = [snapshot(dataset, day) for day in dataset.dates]
        result = compare(a, b)
        self.assertEqual(result["counts"]["excluded"], 0)
        self.assertFalse(result["complete"])
        self.assertIsNotNone(result["delta"])
        self.assertFalse(scenarios(a)["coverage_complete"])
        self.assertTrue(scenarios(b)["coverage_complete"])

    def test_bad_import_has_context(self):
        for table, field, invalid in (("deals", "status", "missing"), ("curves", "rates", [float("nan")] * 5),
                                      ("flows", "currency", "EUR"), ("flows", "payment_date", "20260810"),
                                      ("flows", "flow_type", "unknown")):
            with self.subTest(field=field):
                raw = demo_raw(small=True)
                raw[table][0][field] = invalid
                with self.assertRaisesRegex(ValueError, "broken.json/" + table + ".*" + field):
                    validate(raw, "broken.json")
        raw = demo_raw(small=True)
        raw["flows"].append(raw["flows"][0])
        with self.assertRaisesRegex(ValueError, "dupe.json/flows.*дубликат"):
            validate(raw, "dupe.json")

    def test_joint_shocks_and_unsupported_rebuild(self):
        snap = self.snapshots[-1]
        scenario = scenarios(snap)
        deal_id = next(iter(scenario["scopes"]))
        scope = scenario["scopes"][deal_id]
        zero = scenario_result(scope, 0, 0)
        self.assertEqual(snap["deals"][deal_id]["pv"], zero["v00"])
        self.assertEqual(zero["delta"], 0)
        day = self.dataset.dates[-1]
        curve = snap["curve"]
        shifted = dict(curve, rates=[rate + .01 for rate in curve["rates"]])
        joint = scenario_result(scope, 100, 100)
        self.assertAlmostEqual(value(snap["deals"][deal_id]["flows"], day, shifted), joint["v10"], places=8)
        self.assertAlmostEqual(joint["interaction"], joint["v11"] - joint["v10"] - joint["v01"] + joint["v00"])
        self.assertNotEqual(joint["interaction"], 0)
        self.assertAlmostEqual(joint["delta"], joint["market_effect"] + joint["contract_effect"] + joint["interaction"])
        imported = load_dataset(EXAMPLES / "example.json")
        scope = scenarios(snapshot(imported, imported.dates[-1]))["scopes"]["SYN-002"]
        self.assertFalse(scope["eligible"])
        self.assertLess(scenario_result(scope, 100, 0)["delta"], 0)
        with self.assertRaisesRegex(ValueError, "недоступен"):
            scenario_result(scope, 100, 100)

    def test_history_target_time_split_and_reproducibility(self):
        frame = history_rows(self.snapshots)
        sample = frame.iloc[0]
        a, b = self.snapshots[:2]
        deal = sample["deal_id"]
        self.assertEqual(sample["target"], b["deals"][deal]["pv"] - a["deals"][deal]["pv"])
        report = analyze_history(frame)
        self.assertEqual(report["status"], "ok")
        self.assertLess(max(item["date_b"] for item in report["train"]), min(item["date_a"] for item in report["test"]))
        self.assertEqual(report["admissible_pairs"], 21)
        self.assertEqual(report, analyze_history(frame))

    def test_known_signal_and_irrelevant_category(self):
        rows = []
        for month in range(1, 7):
            a, b = f"2026-{month:02d}-10", f"2026-{month + 1:02d}-10"
            for x in range(3):
                for z in range(2):
                    for noise in ("a", "b"):
                        for _ in range(4):
                            rows.append({"period_id": a, "date_a": a, "date_b": b, "x": x, "z": z, "noise": noise,
                                         "target": 100 + x*x + 2*z + 3*x*z})
        frame = pd.DataFrame(rows)
        exact = frame.groupby(["z", "x"])["target"].mean()
        self.assertEqual(exact[0, 2] - 2*exact[0, 1] + exact[0, 0], 2)
        self.assertEqual(exact[1, 1] - exact[1, 0] - exact[0, 1] + exact[0, 0], 3)
        report = analyze_history(frame, ["x", "z"], ["noise"])
        self.assertEqual([item["feature"] for item in report["nonlinear"]], ["x"])
        self.assertAlmostEqual(report["nonlinear"][0]["score"], 1.0, delta=.01)
        pair = report["interactions"][0]
        self.assertEqual((pair["feature_a"], pair["feature_b"]), ("x", "z"))
        self.assertTrue(all(abs(item["interaction"] - 6) < .01 for item in pair["responses"]))
        self.assertFalse(any("noise" in (item["feature_a"], item["feature_b"]) for item in report["interactions"]))
        importance = {item["feature"]: item["mean"] for item in report["importance"]}
        self.assertAlmostEqual(importance["noise"], 0, delta=.01)

    def test_exports_match_embedded_results_and_no_history_is_explicit(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            page = build_portfolio_dashboard(directory, EXAMPLES / "example.json")
            payload = json.loads(page.read_text().split('id="data">', 1)[1].split("</script>", 1)[0])
            self.assertEqual(payload["history"]["status"], "insufficient")
            self.assertEqual(payload["manifest"]["source"], "synthetic")
            dates = payload["dates"]
            compare_result = payload["comparisons"]["/".join(dates)]
            with (directory / "comparison.csv").open(newline="", encoding="utf-8-sig") as file:
                rows = {row["component"]: row for row in csv.DictReader(file)}
            self.assertEqual(float(rows["delta"]["amount"]), compare_result["delta"])
            self.assertEqual(rows["delta"]["curve_a"], compare_result["curve_a"])
            scenario = json.loads((directory / "scenarios.json").read_text())
            self.assertEqual(scenario["dates"], payload["scenarios"])
            self.assertIn("input_sha256", scenario["manifest"])

    def test_input_cannot_be_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "manifest.json"
            source.write_text("protected")
            with self.assertRaisesRegex(ValueError, "совпадает с исходным"):
                build_portfolio_dashboard(tmp, source)
            self.assertEqual(source.read_text(), "protected")
