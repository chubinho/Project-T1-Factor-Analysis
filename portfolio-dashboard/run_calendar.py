"""Сборка по двум архивам из Downloads с возможностью переопределить пути."""
import argparse
from pathlib import Path
import sys
import webbrowser

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
from factor_analysis.cli import main


def run():
    downloads = Path.home() / "Downloads"
    parser = argparse.ArgumentParser(description="Собрать историю по кривым команды 2 и сверку Compose")
    parser.add_argument("--curves", type=Path, default=downloads/"RUB_BASE_CURVES_35_DATES.zip")
    parser.add_argument("--control", type=Path, help="ZIP с контрольными прогонами A и B")
    parser.add_argument("--out", type=Path, default=ROOT/"output/calendar")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--size", type=int, default=40)
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args()
    command = ["portfolio", "--curve-history", str(args.curves), "--book-size", str(args.size),
               "--book-seed", str(args.seed), "--out", str(args.out)]
    control = args.control or downloads/"T1_TWO_SNAPSHOTS_CHECK.zip"
    if args.control or control.is_file():
        command += ["--team-archive", str(control), "--team-kind", "synthetic-control",
                    "--team-run-index", "compose_two_dates.json"]
        for side, day in (("A", "2026-11-20"), ("B", "2026-12-09")):
            command += ["--team-snapshot", day, "compose_"+side, f"base_curve_RUB_{day}.csv"]
    else:
        print("Контрольный ZIP не найден. Собираю только модельную историю.", file=sys.stderr)
    code = main(command)
    if not code and args.open:
        webbrowser.open((args.out/"index.html").resolve().as_uri())
    return code


if __name__ == "__main__":
    sys.exit(run())
