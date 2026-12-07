"""Сборка автономного HTML и проверяемых выгрузок портфеля."""

import csv
import json
from itertools import product
from pathlib import Path

from .portfolio import COMPONENTS, LEVELS, compare, scenarios, snapshot
from .portfolio_data import demo_raw, load_dataset, validate
from .portfolio_history import FEATURES, analyze_history, history_rows
from .report import write_json

METHODS = {
    "valuation": "PV будущих потоков, ACT/365, непрерывное дисконтирование, линейная интерполяция",
    "comparison": "Состав и последовательные вклады: дата → кривая → прогноз потоков",
    "scenarios": "Фиксированная дата. Раздельные шоки кривой и договорной ставки, сетка в б.п.",
    "history": "Ridge и Extra Trees, временной holdout, перестановка исходных признаков внутри перехода",
}
FILES = ("index.html", "manifest.json", "comparison.csv", "deals.csv", "scenarios.json", "history.json",
         "history_observations.csv")


def cash_csv(value):
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r", "\n")):
        return "'" + value
    return value


def save_csv(path, rows, columns):
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        writer.writerows([cash_csv(row.get(column)) for column in columns] for row in rows)


def explanation(comparison):
    if comparison["delta"] is None:
        return "Общей оценённой части для сравнения нет."
    included = [key for key, amount in comparison["components"].items() if key != "residual" and amount]
    if not included:
        return "Оценённые сделки дают нулевое изменение."
    return "Наибольший вклад по модулю: " + COMPONENTS[max(
        included, key=lambda key: abs(comparison["components"][key]))] + "."


def build_portfolio_dashboard(out, dataset_path=None):
    directory = Path(out)
    if dataset_path and Path(dataset_path).resolve() in {(directory / name).resolve() for name in FILES}:
        raise ValueError("Путь выгрузки совпадает с исходным файлом.")
    dataset = load_dataset(dataset_path) if dataset_path else validate(demo_raw(), "Встроенный набор")
    dates = [day.isoformat() for day in dataset.dates]
    snapshots = {day.isoformat(): snapshot(dataset, day) for day in dataset.dates}
    comparisons = {}
    for a, b in product(dates, repeat=2):
        result = compare(snapshots[a], snapshots[b])
        comparisons[f"{a}/{b}"] = {**result, "explanation": explanation(result)}
    scenario_data = {day: scenarios(snap) for day, snap in snapshots.items()}
    for day, result in scenario_data.items():
        result.update(date=day, curve_version=snapshots[day]["curve"]["curve_version"],
                      curve_id=snapshots[day]["curve"]["curve_id"])
    history = history_rows(list(snapshots.values()))
    diagnostics = analyze_history(history)
    metadata = {**dataset.manifest, "valuation_dates": [{"as_of": i.isoformat(), "complete": complete}
                                                        for i, complete in dataset.manifest["valuation_dates"].items()],
                "curve_versions": {day: {"curve_id": snap["curve"]["curve_id"],
                                         "curve_version": snap["curve"]["curve_version"]}
                                   for day, snap in snapshots.items()},
                "methods": METHODS, "history_level": "deal/adjacent_periods", "history_target_unit": "RUB"}
    default_a, default_b = dates[max(0, len(dates) - 2)], dates[-1]
    result = comparisons[f"{default_a}/{default_b}"]
    payload = {"manifest": metadata, "dates": dates, "default_a": default_a, "default_b": default_b,
               "snapshots": snapshots, "comparisons": comparisons, "scenarios": scenario_data,
               "history": diagnostics, "levels": LEVELS, "components": COMPONENTS, "features": FEATURES}
    directory.mkdir(parents=True, exist_ok=True)
    identity = {"dataset_id": metadata["dataset_id"], "source": metadata["source"],
                "currency": metadata["currency"]}
    prefix = {**identity, **{key: result[key] for key in ("date_a", "date_b", "curve_a", "curve_b")},
              "method": METHODS["comparison"], "complete": result["complete"]}
    components = [{"component": key, "amount": amount, **prefix} for key, amount in result["components"].items()]
    totals = [{"component": key, "amount": result[key], **prefix} for key in ("pv_a", "pv_b", "delta")]
    save_csv(directory / "comparison.csv", totals + components, [*prefix, "component", "amount"])
    deals = [{**prefix, **row, **row["factors"]} for row in result["deals"]]
    save_csv(directory / "deals.csv", deals, [*prefix, "deal_id", "status", "pv_a", "pv_b", "contribution",
                                             "time", "curve", "flows", "reason"])
    write_json(directory / "scenarios.json", {"manifest": metadata, "levels_bps": LEVELS, "dates": scenario_data,
                                             "interaction": "V11 - V10 - V01 + V00"})
    write_json(directory / "history.json", {"manifest": metadata, "analysis": diagnostics})
    write_json(directory / "manifest.json", metadata)
    frame_rows = [{**identity, **row, "level": "deal", "target_unit": "RUB",
                   "curve_a": metadata["curve_versions"][row["date_a"]]["curve_version"],
                   "curve_b": metadata["curve_versions"][row["date_b"]]["curve_version"]}
                  for row in history.to_dict("records")]
    save_csv(directory / "history_observations.csv", frame_rows,
             [*identity, "period_id", "date_a", "date_b", "deal_id", "level", "target_unit",
              "curve_a", "curve_b", *FEATURES, "target"])
    template = Path(__file__).with_name("portfolio_dashboard.html").read_text(encoding="utf-8")
    data = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    data = data.replace("<", "\\u003c").replace("&", "\\u0026")
    page = directory / "index.html"
    page.write_text(template.replace("__PORTFOLIO_PAYLOAD__", data, 1), encoding="utf-8")
    return page
