import unittest
from datetime import date
from math import fsum

from factor_analysis.portfolio_metrics import analyze
from factor_analysis.portfolio import scenarios, snapshot
from factor_analysis.portfolio_data import demo_raw, validate
from factor_analysis.shared_curves import alternative_demo, with_mart_curves


class SharedIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.raw = alternative_demo(2412)
        self.dataset = validate(self.raw, "test")
        self.a, self.b = self.dataset.dates

    def test_principal_is_repaid_once_per_deal_and_snapshot(self):
        for raw in (self.raw, alternative_demo(73), demo_raw()):
            data = validate(raw, "test")
            for day, deals in data.deals.items():
                for key, deal in deals.items():
                    returned = fsum(f["amount"] for f in data.flows.get((day, key), [])
                                    if f["flow_type"] in ("principal", "prepayment")
                                    and f["payment_date"] > day.isoformat())
                    self.assertAlmostEqual(returned, deal["outstanding"], places=2,
                                           msg=f"{day} {key}")

    def test_prepayment_reduces_the_remaining_schedule_and_preserves_rate_shocks(self):
        a, b = [snapshot(self.dataset, day) for day in (self.a, self.b)]
        before, after = [side["deals"]["SYN-002"] for side in (a, b)]
        paid = [f for f in before["flows"] if f["payment_date"] == b["date"]]
        self.assertTrue(any(f["flow_type"] == "prepayment" and f["amount"] > 0 for f in paid))
        self.assertAlmostEqual(before["outstanding"] - fsum(f["amount"] for f in paid
                               if f["flow_type"] != "interest"), after["outstanding"], places=2)
        def remaining(deal):
            return [(f["payment_date"], f["flow_type"], f["amount"])
                    for f in deal["flows"] if f["payment_date"] > b["date"]]
        self.assertEqual(remaining(before), remaining(after))
        scope = scenarios(a)["scopes"]["SYN-002"]
        self.assertTrue(scope["eligible"])
        self.assertGreater(scope["values"][0][100], before["pv"])

    def test_missing_deal_does_not_confirm_a_closure_in_either_direction(self):
        del self.dataset.deals[self.b]["SYN-001"]
        for a, b in ((self.a, self.b), (self.b, self.a)):
            comparison = analyze(self.dataset, a, b)["comparison"]
            repayment = comparison["composition"]["repayment"]
            self.assertEqual(repayment["unconfirmed_closures"], 1)
            self.assertEqual(repayment["closure_pv"], 0)
            self.assertEqual(comparison["counts"]["excluded"], 1)
            self.assertFalse(comparison["complete"])

    def test_zero_placeholder_is_not_evidence_of_prepayment(self):
        day = self.a
        self.dataset.flows[day, "SYN-002"] = [
            {**flow, "amount": 0} if flow["flow_type"] == "prepayment" else flow
            for flow in self.dataset.flows[day, "SYN-002"]
        ]
        repayment = analyze(self.dataset, day, self.b)["comparison"]["composition"]["repayment"]
        self.assertFalse(repayment["prepayment_observed"])
        self.assertEqual(repayment["prepayment_pv"], 0)

    def test_all_demo_pairs_reconcile_without_residual(self):
        for dataset in (self.dataset, validate(demo_raw(), "test")):
            for a in dataset.dates:
                for b in dataset.dates:
                    comparison = analyze(dataset, a, b)["comparison"]
                    components = comparison["components"]
                    total = fsum(v for key, v in components.items() if key != "residual")
                    self.assertLessEqual(abs(total - (comparison["pv_b"] - comparison["pv_a"])),
                                         comparison["tolerance_rub"], msg=f"{a} {b}")

    def test_composition_and_repayments_reconcile_both_ways(self):
        for a, b, sign in ((self.a, self.b, 1), (self.b, self.a, -1)):
            c = analyze(self.dataset, a, b, 75.5)["comparison"]
            x = c["composition"]
            r = x["repayment"]
            self.assertTrue(r["prepayment_observed"])
            self.assertEqual(r["unconfirmed_closures"], 0)
            self.assertLess(sign * r["prepayment_pv"], 0)
            self.assertAlmostEqual(fsum(r[key] for key in
                ("scheduled_principal_pv", "prepayment_pv", "other_expired_pv")),
                c["components"]["payments"], places=6)
            self.assertAlmostEqual(r["closure_pv"], c["components"]["exited" if sign == 1 else "new"])
            self.assertAlmostEqual(fsum(g["contribution"] for g in x["new_groups"]),
                                   c["components"]["new" if sign == 1 else "exited"])
            self.assertAlmostEqual(fsum(v for key, v in c["components"].items() if key != "residual"),
                                   c["delta"], places=2)
            active = [d for d in self.dataset.deals[a].values() if d["status"] == "active"]
            weights = sum(d["outstanding"] for d in active)
            self.assertAlmostEqual(x["a"]["weighted_rate"],
                                   sum(d["outstanding"] * d["annual_rate"] for d in active) / weights)
            self.assertAlmostEqual(x["a"]["weighted_years"], sum(
                d["outstanding"] * (date.fromisoformat(d["maturity"]) - a).days / 365
                for d in active) / weights)
        self.assertLess(analyze(self.dataset, self.a, self.b, 75.5)["parallel_shift"]["delta"], 0)
        self.assertEqual(analyze(self.dataset, self.a, self.b, 0)["parallel_shift"]["delta"], 0)

    def test_mart_units_and_snapshot_coverage(self):
        points = [(day, i, 1, i, n / 4, 12.5)
                  for i, day in enumerate((self.a, self.b), 1) for n in range(1, 20)]
        result = with_mart_curves(self.raw, points)
        self.assertEqual(result.curves[self.a]["rates"], [0.125] * 19)
        self.assertEqual(result.curves[self.b]["curve_run_id"], "2")
        self.assertTrue(analyze(result, self.a, self.b)["comparison"]["complete"])
        with self.assertRaises(ValueError):
            with_mart_curves(self.raw, points[:-1])
