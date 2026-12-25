"""Read-only preflight for the actual valuation dates inside the calculator pod."""

import argparse
from datetime import date

from .shared_curves import mart_curve_records
from .web_report import ServiceUnavailable, query_mart


def check_dates(dates):
    if not 2 <= len(dates) <= 9 or len(set(dates)) != len(dates):
        raise ValueError("Укажите от двух до девяти разных дат.")
    curves = mart_curve_records([day.isoformat() for day in dates], query_mart(dates))
    for curve in curves:
        terms = curve["tenors"]
        if (not all(0.001 <= term <= 100 for term in terms)
                or not all(a < b for a, b in zip(terms, terms[1:]))
                or not all(-1 <= rate <= 1 for rate in curve["rates"])):
            raise ValueError(f"{curve['as_of']} — проверьте сроки и ставки в витрине.")
    return curves


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dates", nargs="+", type=date.fromisoformat)
    args = parser.parse_args()
    try:
        curves = check_dates(args.dates)
    except ServiceUnavailable:
        parser.exit(1, "Проверьте DATABASE_DSN, сеть и права чтения mart.v_irrbb_curve.\n")
    except (OverflowError, TypeError):
        parser.exit(1, "Некорректные сроки или ставки в витрине.\n")
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    for curve in curves:
        print(f"{curve['as_of']}  RUB  19 узлов  версия {curve['curve_version']}")


if __name__ == "__main__":
    main()
