import argparse
import json
import os
import sys
from pathlib import Path

import pandas as pd

from .analysis import analyze
from .data import Config, DataError, load_csv, profile
from .explanation import OllamaProvider, TemplateProvider, explain
from .mai_provider import MAIProvider
from .portfolio_dashboard import build_portfolio_dashboard
from .report import save_report, verify_report, write_json
from .sprint3 import build_dashboard
from .synthetic import generate
from .workbook import export_cashflows, inspect_annuity


def provider(args):
    if args.llm == "ollama":
        if not args.model:
            raise DataError("Для Ollama укажите --model с уже установленной моделью.")
        return OllamaProvider(args.model, args.ollama_url)
    if args.llm == "mai":
        return MAIProvider(os.getenv("MAI_API_KEY"), model=args.model or "qwen3.8-flash-next",
                           ca_file=os.getenv("MAI_CA_FILE") or None)
    return TemplateProvider()


def protect_inputs(directory, paths, names):
    targets = {(Path(directory) / name).resolve() for name in names}
    if targets & {Path(p).resolve() for p in paths}:
        raise DataError("Путь результата совпадает с исходным файлом.")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Универсальный факторный анализ готовой метрики")
    sub = parser.add_subparsers(dest="command", required=True)
    demo = sub.add_parser("demo", help="Синтетический пример полного расчёта")
    demo.add_argument("--out", default="output/demo")
    demo.add_argument("--entities", type=int, default=180)
    run = sub.add_parser("analyze", help="Анализ CSV с готовым target")
    run.add_argument("csv")
    run.add_argument("--config", required=True)
    run.add_argument("--out", default="output/analysis")
    for command in [demo, run]:
        command.add_argument("--llm", choices=["template", "ollama", "mai"], default="template")
        command.add_argument("--model")
        command.add_argument("--ollama-url", default="http://localhost:11434")
    answer = sub.add_parser("explain", help="Ответ по сохранённому проверяемому отчёту")
    answer.add_argument("report")
    answer.add_argument("--question", default="")
    answer.add_argument("--llm", choices=["template", "ollama", "mai"], default="template")
    answer.add_argument("--model")
    answer.add_argument("--ollama-url", default="http://localhost:11434")
    inspect = sub.add_parser("inspect-annuity", help="Проверить предоставленный образец XLSX и выгрузить потоки")
    inspect.add_argument("xlsx")
    inspect.add_argument("--out", default="output/annuity")
    prof = sub.add_parser("profile", help="Профиль CSV без обучения")
    prof.add_argument("csv")
    sprint = sub.add_parser("sprint3", help="Собрать дашборд сделок по кривым IRRBB")
    sprint.add_argument("--curves", required=True, help="XLSX с листом IRRBB")
    sprint.add_argument("--config", required=True, help="JSON с настройками генератора")
    sprint.add_argument("--team1", help="CSV с полученными денежными потоками")
    sprint.add_argument("--team1-example", help="CSV с учебным примером импорта")
    sprint.add_argument("--out", default="output/sprint3")
    portfolio = sub.add_parser("portfolio", help="Собрать автономный дашборд факторного анализа портфеля")
    portfolio_input = portfolio.add_mutually_exclusive_group()
    portfolio_input.add_argument("--dataset", help="JSON со срезами, потоками и базовыми кривыми")
    portfolio_input.add_argument("--team-snapshot", action="append", nargs=3,
                                 metavar=("DATE", "COMPOSE_DIR", "CURVE_CSV"),
                                 help="Дата, папка прогона Team 1, CSV метаданных кривой Team 2; повторить для каждой даты")
    portfolio.add_argument("--team-kind", choices=("synthetic-control", "unspecified"), default="unspecified",
                           help="Тип наблюдений, подтверждённый пользователем")
    portfolio.add_argument("--team-run-index", help="JSON индекса прогонов для сверки ID и версии кривой")
    portfolio.add_argument("--team-archive", help="ZIP с локальными данными; пути --team-snapshot относительны к архиву")
    portfolio.add_argument("--curve-history", help="ZIP команды 2 с базовыми кривыми и манифестом")
    portfolio.add_argument("--book-size", type=int, default=40)
    portfolio.add_argument("--book-seed", type=int, default=42)
    portfolio.add_argument("--out", default="output/portfolio")
    args = parser.parse_args(argv)
    try:
        if args.command == "portfolio":
            if (args.team_run_index or args.team_archive) and not args.team_snapshot:
                raise ValueError("--team-run-index/--team-archive используются вместе с --team-snapshot")
            path = build_portfolio_dashboard(args.out, args.dataset, args.team_snapshot, args.team_kind,
                                             args.team_run_index, args.team_archive, args.curve_history,
                                             args.book_size, args.book_seed)
            print(f"Дашборд портфеля: {path.resolve()}")
            return 0
        if args.command == "sprint3":
            path = build_dashboard(args.curves, args.config, args.out, args.team1, args.team1_example)
            print(f"Дашборд: {path.resolve()}")
            return 0
        if args.command == "profile":
            print(json.dumps(profile(pd.read_csv(args.csv)), ensure_ascii=False, indent=2, allow_nan=False))
            return 0
        if args.command == "inspect-annuity":
            protect_inputs(args.out, [args.xlsx], ["workbook_audit.json", "cashflows.csv"])
            result = inspect_annuity(args.xlsx)
            directory = Path(args.out)
            directory.mkdir(parents=True, exist_ok=True)
            write_json(directory / "workbook_audit.json", result)
            export_cashflows(result, directory / "cashflows.csv")
            print(f"Платежей: {len(result['cashflows'])}; проверки: {'пройдены' if result['checks_passed'] else 'есть ошибки'}.")
            print(f"Аудит: {(directory / 'workbook_audit.json').resolve()}")
            print("Это будущие потоки одного договора; история NPV в книге отсутствует.")
            return 0 if result["checks_passed"] else 1
        if args.command == "explain":
            report = json.loads(Path(args.report).read_text(encoding="utf-8"))
            verify_report(report)
            result = explain(report, args.question, provider(args))
            print(result["text"])
            if result["validation"] == "fallback":
                print(f"LLM недоступна или ответ отклонён ({result['provider_error']}); использован шаблон.", file=sys.stderr)
            return 0
        selected_provider = provider(args)
        if args.command == "demo":
            if args.entities < 40:
                raise DataError("Для демонстрации нужно минимум 40 объектов.")
            data_path, config_path = generate(Path(args.out) / "input", args.entities)
        else:
            data_path, config_path = Path(args.csv), Path(args.config)
        protect_inputs(args.out, [data_path, config_path], ["report.json", "explanation.json", "explanation.md", "report.html"])
        config = Config.load(config_path)
        frame, provenance = load_csv(data_path, config)
        report = analyze(frame, config, provenance)
        explanation = explain(report, provider=selected_provider)
        result_path = save_report(report, explanation, args.out)
        print(f"Отчёт: {result_path.resolve()}")
        print(f"Статус диагностики: {report['reliability']['status']}")
        print(f"Изменение: {report['comparison']['change']:.6f}; остаток: {report['comparison']['residual']:.6f}.")
        print(f"Объяснение: {explanation['provider']} / {explanation['validation']}.")
        return 0
    except (DataError, ValueError, OSError, KeyError, pd.errors.ParserError, ArithmeticError) as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
