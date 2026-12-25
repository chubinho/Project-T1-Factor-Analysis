"""Generate the shared two-date React fixture with the actual team-runs calculator."""

import json
from pathlib import Path
from unittest.mock import patch

from factor_analysis import web_report

FIXTURE = (Path(__file__).resolve().parents[2] / "portfolio-curves/metabase/frontend/test/__support__"
           / "server-mocks/factor-report.json")


def contract():
    runs = []
    for index, day, snapshot in [(2, "2026-02-02", "snap-b"), (1, "2026-01-02", "snap-a")]:
        runs.append({
            "run_id": f"10000000-0000-0000-0000-00000000000{index}", "portfolio_id": "loans",
            "snapshot_id": snapshot, "as_of": day, "revision": "revision-" + day, "deal_count": 1,
            "cards": {"101": {
                "deal_id": "101", "current_principal_amt": 100, "interest_rate": 0.1, "currency_id": 643,
                "discriminator": 2, "rate_type_cd": 1, "deal_dttm": "2025-01-01",
                "maturity_dttm": "2026-12-31", "product": "loan",
            }},
            "payments": [{"deal": "101", "sequence": 0, "date": "2026-12-31", "event": "principal",
                          "amount": "100", "currency": "643", "scenario": "base"}],
        })
    request = {"mode": "team-runs", "dataset": {"runs": runs}}
    rows = [(run["as_of"], 10, revision, revision, node / 4, 10 + revision)
            for revision, run in enumerate(reversed(runs), 1) for node in range(1, 20)]
    with patch.object(web_report, "query_mart", return_value=rows):
        response = web_report.report(request)
    return json.loads(json.dumps({"request": request, "response": response}, allow_nan=False))


def test_react_contract():
    expected = json.loads(FIXTURE.read_text(encoding="utf-8"))
    actual = contract()
    assert expected["request"] == actual["request"]
    # Compare JSON types and keys, allowing platform differences in floating-point values.
    def shape(value):
        if isinstance(value, dict):
            return {key: shape(item) for key, item in value.items()}
        if isinstance(value, list):
            return [shape(item) for item in value]
        if type(value) in (float, int):
            return round(value, 7)
        return value

    assert shape(expected["response"]) == shape(actual["response"])


if __name__ == "__main__":
    FIXTURE.write_text(json.dumps(contract(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
