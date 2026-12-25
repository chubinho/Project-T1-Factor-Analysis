from datetime import date

import pytest

from factor_analysis import check_curves


def test_preflight_validates_the_requested_dates(monkeypatch):
    dates = [date(2026, 1, 2), date(2026, 2, 2)]
    rows = [(day, 1, 2, 3, n / 2, 10) for day in dates for n in range(1, 20)]
    monkeypatch.setattr(check_curves, "query_mart", lambda requested: rows)
    assert [curve["as_of"] for curve in check_curves.check_dates(dates)] == ["2026-01-02", "2026-02-02"]
    with pytest.raises(ValueError, match="разных дат"):
        check_curves.check_dates([dates[0], dates[0]])
    rows[-1] = rows[-2]
    with pytest.raises(ValueError, match="сроки и ставки"):
        check_curves.check_dates(dates)
    rows.pop()
    with pytest.raises(ValueError, match="19 узлами"):
        check_curves.check_dates(dates)


def test_preflight_reports_unavailable_database(monkeypatch, capsys):
    monkeypatch.delenv("DATABASE_DSN", raising=False)
    monkeypatch.setattr("sys.argv", ["check_curves", "2026-01-02", "2026-02-02"])
    with pytest.raises(SystemExit) as failure:
        check_curves.main()
    assert failure.value.code == 1
    assert "DATABASE_DSN" in capsys.readouterr().err
