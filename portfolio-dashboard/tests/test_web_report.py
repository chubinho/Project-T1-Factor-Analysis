import json
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from factor_analysis.web_report import create_server


@pytest.fixture
def report_url():
    with create_server(port=0) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/report"
        finally:
            server.shutdown()
            thread.join()


def post(url, payload):
    return urlopen(Request(url, json.dumps(payload).encode(), {"Content-Type": "application/json"}), timeout=55)


def test_demo_returns_existing_dashboard(report_url):
    with post(report_url, {"mode": "demo"}) as response:
        assert response.headers["Cache-Control"] == "no-store"
        report = json.load(response)
    assert "html" not in report
    scenario = report["scenarios"]["2026-12-10"]["scopes"]["SYN-008"]["values"]["0"]
    assert scenario["0"] == pytest.approx(403154.43, abs=.005)
    assert scenario["200"] == pytest.approx(405444.40, abs=.005)
    assert scenario["200"] - scenario["0"] == pytest.approx(2289.96, abs=.005)
    assert len(report["comparisons"]) == len(report["dates"]) ** 2
    for pair in report["comparisons"]:
        assert abs(pair["components"]["residual"]) <= .01
    comparison = report["comparison"]
    assert comparison["pv_b"] - comparison["pv_a"] == pytest.approx(comparison["delta"])
    assert comparison["ranking"] and comparison["deals"]
    assert report["provenance"]["dashboard_revision"].startswith("57a341c")
    assert report["history"]["status"] == "ok"
    assert len(report["shifts"]) == report["history"]["snapshot_count"] == 9
    assert (comparison["date_a"], comparison["date_b"]) == ("2026-11-10", "2026-12-10")
    assert comparison["delta"] == pytest.approx(-4_099_179.23, abs=0.01)
    assert any(row["deal_id"] == "SYN-044" for row in comparison["deals"])
    assert all(any(value["bps"] == 0 for value in row["values"]) for row in report["shifts"])


def test_invalid_dataset_is_rejected(report_url):
    with pytest.raises(HTTPError) as err:
        post(report_url, {"mode": "postgres", "dataset": {}})
    assert err.value.code == 400


def test_database_mode_renders_data_with_mart_curves(report_url, monkeypatch):
    from factor_analysis import web_report
    from factor_analysis.shared_curves import alternative_demo

    raw = alternative_demo(2412)
    rows = [(item["as_of"], 10, 1, 1, tenor, 12.0)
            for item in raw["manifest"]["valuation_dates"] for tenor in (n / 4 for n in range(1, 20))]
    monkeypatch.setattr(web_report, "query_mart", lambda dates: rows)
    raw.pop("curves", None)
    with post(report_url, {"mode": "postgres", "dataset": raw}) as response:
        source = json.load(response)["provenance"]["curve_source"]
    assert "mart.v_irrbb_curve" in source


def test_universal_csv_uses_configured_target_and_returns_grounded_report(report_url, tmp_path):
    from factor_analysis.synthetic import generate

    data, config = generate(tmp_path, entities=60)
    csv = data.read_text(encoding="utf-8").replace(",NPV", ",custom_metric", 1)
    settings = json.loads(config.read_text(encoding="utf-8"))
    settings = {key: settings[key] for key in ("target_definition", "units", "row_definition",
                                               "before", "after", "aggregation", "data_kind")}
    settings["target"] = "custom_metric"
    with post(report_url, {"mode": "metric-csv", "dataset": {"csv": csv, "config": settings}}) as response:
        result = json.load(response)
    assert result["metric"] == "custom_metric"
    assert result["difference"]["change"] == pytest.approx(
        sum(item["contribution"] for item in result["factors"]) + result["difference"]["residual"]
    )
    assert result["provider"] == "template"
    assert "/comparison/change" in result["explanation"]
    assert "html" not in result


def test_alternative_demo_attributes_new_deals_and_repayments(report_url):
    with post(report_url, {"mode": "alternative", "market_bps": 37.5}) as response:
        result = json.load(response)
    comparison = result["comparison"]
    composition = comparison["composition"]
    repayment = composition["repayment"]
    assert result["provenance"]["synthetic"]
    assert comparison["counts"]["new"] > 0
    assert comparison["counts"]["exited"] > 0
    assert composition["a"]["weighted_rate"] > 0
    assert composition["b"]["weighted_years"] > 0
    assert sum(group["contribution"] for group in composition["new_groups"]) == pytest.approx(
        comparison["components"]["new"]
    )
    assert repayment["prepayment_observed"]
    assert sum(repayment[key] for key in ("scheduled_principal_pv", "prepayment_pv", "other_expired_pv")) == (
        pytest.approx(comparison["components"]["payments"])
    )
    assert repayment["closure_pv"] == comparison["components"]["exited"]
    assert sum(comparison["components"].values()) == pytest.approx(comparison["delta"], abs=0.01)
    shift = result["parallel_shift"]
    assert shift["market_bps"] == 37.5
    assert shift["pv_base"] == pytest.approx(comparison["pv_b"])
    assert shift["delta"] == pytest.approx(shift["pv_stress"] - shift["pv_base"])
    assert shift["delta"] < 0


def published_run(run_id, as_of, cards, payments, portfolio="portfolio-ab12"):
    return {
        "run_id": run_id,
        "as_of": as_of,
        "snapshot_id": "snap-" + as_of,
        "portfolio_id": portfolio,
        "revision": "revision-" + as_of,
        "deal_count": len(cards),
        "cards": cards,
        "payments": payments,
    }


def team_card(deal_id, balance, *, product="loans", maturity="2026-12-31", floating=False):
    return {
        "deal_id": deal_id, "discriminator": 2, "product": product, "currency_id": 643,
        "current_principal_amt": balance, "deal_dttm": "2025-01-01",
        "maturity_dttm": maturity, "rate_type_cd": 2 if floating else 1, "interest_rate": 0.1,
    }


def team_payment(deal, sequence, due, amount, event="principal"):
    return {
        "deal": deal, "sequence": sequence, "date": due, "event": event,
        "amount": str(amount), "currency": "643", "scenario": "base",
    }


def test_published_runs_join_dated_curves_and_do_not_assume_full_floating_rate(report_url, monkeypatch):
    from factor_analysis import web_report

    a, b = "2026-01-02", "2026-02-02"
    calls = []

    def curves(dates):
        calls.append([str(day) for day in dates])
        return [(day, 10, revision, revision, tenor, rate)
                for day, revision, rate in ((a, 1, 10), (b, 2, 12))
                for tenor in (n / 4 for n in range(1, 20))]

    monkeypatch.setattr(web_report, "query_mart", curves)
    first = published_run(
        "10000000-0000-0000-0000-000000000001", a,
        {"101": team_card("101", 100), "102": team_card("102", 90, maturity=b)},
        [team_payment("101", 0, b, 10), team_payment("101", 1, "2026-12-31", 90),
         team_payment("102", 0, b, 90, "close")],
    )
    second = published_run(
        "10000000-0000-0000-0000-000000000002", b,
        {"101": team_card("101", 90), "102": team_card("102", 0, maturity=b),
         "103": team_card("103", 50, product="floating", floating=True)},
        [team_payment("101", 0, "2026-12-31", 90),
         team_payment("102", 0, b, 0, "close"),
         team_payment("103", 0, "2026-12-31", 50)],
    )
    payload = {"mode": "team-runs", "dataset": {"runs": [second, first]}, "market_bps": 100}
    with post(report_url, payload) as response:
        result = json.load(response)
    assert calls == [[a, b]]
    assert result["provenance"]["curve_source"].startswith("mart.v_irrbb_curve")
    assert result["provenance"]["team_runs"][0]["run_id"] == first["run_id"]
    assert result["provenance"]["curves"][1]["version"] == "2"
    comparison = result["comparison"]
    assert comparison["complete"]
    assert comparison["counts"] == {"common": 1, "new": 1, "exited": 1, "excluded": 0}
    assert comparison["composition"]["b"]["weighted_rate"] is None
    assert comparison["composition"]["b"]["weighted_years"] > 0
    assert comparison["composition"]["new_groups"][0]["product"] == "floating"
    assert comparison["composition"]["repayment"]["prepayment_observed"] is False
    assert comparison["composition"]["repayment"]["closure_pv"] == comparison["components"]["exited"]
    assert abs(comparison["components"]["residual"]) <= 0.01

    with post(report_url, {"mode": "team-runs", "dataset": {"runs": [first]}}) as response:
        single = json.load(response)
    assert single["dates"] == [a]
    assert single["scenarios"][a]["portfolio"]["values"]["0"]["0"] > 0
    assert single["history"]["status"] == "insufficient"
    calls.pop()
    second["portfolio_id"] = "unrelated-portfolio"
    with pytest.raises(HTTPError) as err:
        post(report_url, payload)
    assert err.value.code == 400
    assert "одного портфеля" in json.load(err.value)["message"]
    assert calls == [[a, b]]


def test_calendar_generates_upstream_deals_on_team_two_curve_dates(report_url, monkeypatch):
    from datetime import date, timedelta

    from factor_analysis import web_report

    dates = [date(2026, 11, 1) + timedelta(days=index * 3) for index in range(8)]
    rows = [(day, index, 2, index, tenor, 9.0 + index / 10)
            for index, day in enumerate(dates, 1) for tenor in (n / 4 for n in range(1, 20))]
    monkeypatch.setattr(web_report, "query_mart", lambda: rows)

    with post(report_url, {"mode": "calendar", "market_bps": 50}) as response:
        result = json.load(response)
    assert result["provenance"]["synthetic"]
    assert result["provenance"]["curve_source"] == web_report.CURVE_SOURCE
    assert [point["date"] for point in result["provenance"]["curves"]] == list(map(str, dates))
    assert {point["version"] for point in result["provenance"]["curves"]} == {"2"}
    assert result["comparison"]["date_a"] == str(dates[0])
    assert result["comparison"]["date_b"] == str(dates[-1])
    assert result["history"]["snapshot_count"] == len(dates)
    assert any(row["deal_id"].startswith("SIM-") for row in result["comparison"]["deals"])
    assert abs(result["comparison"]["components"]["residual"]) <= 0.01


def test_portfolio_assistant_only_returns_verified_grounded_explanations(report_url, monkeypatch):
    from factor_analysis import web_report

    request = {
        "question": "Что случилось с PV?",
        "facts": [{"id": "change", "text": "PV снизился", "source": "comparison"}],
        "history": [],
    }
    ask_url = report_url.removesuffix("/report") + "/ask"
    monkeypatch.delenv("MAI_API_KEY", raising=False)
    with pytest.raises(HTTPError) as err:
        post(ask_url, request)
    assert err.value.code == 503

    class FakeProvider:
        verified = False

        def __init__(self, key, **options):
            assert key == "fixture-key"
            assert options["timeout"] == 40

        def explain(self, question, facts, history):
            assert question == request["question"]
            assert facts == request["facts"]
            return {"blocks": [{"text": "Стоимость снизилась.", "refs": ["change"]}]}

        def verify(self, blocks, evidence):
            assert set(evidence) == {"change"}
            return self.verified

    monkeypatch.setenv("MAI_API_KEY", "fixture-key")
    monkeypatch.setattr(web_report, "MAIProvider", FakeProvider)
    with pytest.raises(HTTPError) as error:
        post(ask_url, request)
    assert error.value.code == 422

    FakeProvider.verified = True
    with post(ask_url, request) as response:
        assert json.load(response) == {"blocks": [{"text": "Стоимость снизилась.", "refs": ["change"]}]}
    with post(report_url, {"mode": "alternative"}) as response:
        assert json.load(response)["assistant_available"]
