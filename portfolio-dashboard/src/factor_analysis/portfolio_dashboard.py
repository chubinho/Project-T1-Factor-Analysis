"""Сборка автономного HTML и проверяемых выгрузок портфеля."""

import base64
import csv
import gzip
import json
import math
from itertools import product
from pathlib import Path

from .portfolio import COMPONENTS, LEVELS, compare, scenarios, snapshot
from .portfolio_data import demo_raw, load_dataset, validate
from .curve_history import build_history, curve_attribution
from .portfolio_history import CALENDAR_FEATURES, NUMERIC, FEATURES, analyze_history, history_rows
from .report import write_json
from .team_snapshots import load_team_archive, load_team_snapshots

METHODS = {
    "valuation": "PV будущих потоков, ACT/365, непрерывное дисконтирование, линейная интерполяция",
    "comparison": "Состав и последовательные вклады: прошедшие платежи → ход времени → кривая → прогноз потоков",
    "scenarios": "Фиксированная дата. Раздельные шоки кривой и договорной ставки, сетка в б.п.",
    "history": "Ridge и Extra Trees, временной holdout, перестановка исходных признаков внутри перехода",
}
FILES = ("index.html", "manifest.json", "comparison.csv", "comparison.json", "deals.csv", "scenarios.json",
         "history.json", "history_observations.csv")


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


def build_portfolio_dashboard(out, dataset_path=None, team_specs=None, team_kind="unspecified", team_run_index=None,
                              team_archive=None, curve_history=None, book_size=40, book_seed=42):
    directory = Path(out)
    if dataset_path and Path(dataset_path).resolve() in {(directory / name).resolve() for name in FILES}:
        raise ValueError("Путь выгрузки совпадает с исходным файлом.")
    control = None
    if curve_history:
        if dataset_path:
            raise ValueError("Для истории кривых используйте отдельную сборку без --dataset.")
        outputs = {(root / name).resolve() for name in FILES for root in (directory, directory/"control")}
        inputs = [curve_history, team_archive, team_run_index]
        if team_specs and not team_archive:
            inputs += [csv_path for _, _, csv_path in team_specs]
            if any(directory.resolve().is_relative_to(Path(root).resolve()) for _,root,_ in team_specs):
                raise ValueError("Сохраните отчёт вне папок срезов.")
        if any(Path(item).resolve() in outputs for item in inputs if item):
            raise ValueError("Путь результата совпадает с исходным файлом.")
        dataset = build_history(curve_history, book_size, book_seed)
        if team_specs:
            if team_archive:
                control = load_team_archive(team_archive, team_specs, team_kind, team_run_index)
            else:
                control = load_team_snapshots(team_specs, team_kind, team_run_index)
            matched = []
            for day, curve in dataset.curves.items():
                if day not in control.curves:
                    continue
                actual = control.curves[day]
                if (any(actual[k] != curve[k] for k in ("curve_id","curve_version"))
                        or len(actual["rates"]) != len(curve["rates"])
                        or any(not math.isclose(x, y, rel_tol=1e-6, abs_tol=1e-9)
                               for k in ("rates", "tenors", "discount_factors")
                               for x, y in zip(actual[k], curve[k]))):
                    raise ValueError(f"{day} — кривая не совпала с контрольным прогоном")
                matched.append(str(day))
            dataset.manifest["curve_history"]["matched_dates"] = matched
    elif team_specs:
        if dataset_path:
            raise ValueError("Выберите JSON или срезы команд.")
        outputs = {(directory / name).resolve() for name in FILES}
        if team_archive:
            if Path(team_archive).resolve() in outputs:
                raise ValueError("Путь архива совпадает с выходным файлом.")
            dataset = load_team_archive(team_archive, team_specs, team_kind, team_run_index)
        else:
            for _, root, metadata in team_specs:
                if directory.resolve().is_relative_to(Path(root).resolve()) or Path(metadata).resolve() in outputs:
                    raise ValueError("Каталог результата должен находиться вне исходных выгрузок команд.")
            if team_run_index and Path(team_run_index).resolve() in outputs:
                raise ValueError("Путь индекса прогонов совпадает с выходным файлом.")
            dataset = load_team_snapshots(team_specs, team_kind, team_run_index)
    else:
        dataset = load_dataset(dataset_path) if dataset_path else validate(demo_raw(), "Встроенный набор")
    if dataset_path and ("curve_history" in dataset.manifest or "team_import" in dataset.manifest):
        raise ValueError("Для аудита команд и истории кривых нужен исходный набор, а не произвольный JSON.")
    if control:
        render_portfolio(directory/"control", control, paired_control=True)
    return render_portfolio(directory, dataset, control is not None)


def dashboard_payload(dataset, *, all_pairs=True):
    """Calculate the native report and shared CLI exports without rendering a page."""
    curve_history = dataset.manifest.get("curve_history")
    team_specs = dataset.manifest.get("team_import")
    methods = dict(METHODS)
    if curve_history:
        methods["valuation"] = "Команда 2 · RUB base · DF = exp(−r × t), линейная интерполяция DF, ACT/365, плоские края"
        methods["scenarios"] = "Параллельный сдвиг узлов и пересчёт оставшегося графика с начала открытого периода"
    elif dataset.manifest.get("team_runs") or dataset.manifest.get("curve_source"):
        methods["valuation"] = "Команда 2 · RUB base · линейная интерполяция DF, ACT/365, плоские края"
        methods["scenarios"] = "Параллельный сдвиг узлов кривой при заданных потоках"
    elif team_specs:
        methods["valuation"] = "PV будущих потоков, ACT/365, линейная интерполяция DF/100 из базового прогона, края постоянны"
        methods["scenarios"] = "Сдвиг узловых непрерывных ставок через DF; договор: фиксированный RGM, вся длина процентного периода"
    dates = [day.isoformat() for day in dataset.dates]
    snapshots = {day.isoformat(): snapshot(dataset, day) for day in dataset.dates}
    comparisons = {}
    default_a = dates[0] if curve_history else dates[max(0, len(dates) - 2)]
    default_b = dates[-1]
    pairs = product(dates, repeat=2) if all_pairs else [(default_a, default_b)]
    for a, b in pairs:
        result = compare(snapshots[a], snapshots[b])
        if curve_history or (dataset.manifest.get("team_runs") and
                             snapshots[a]["curve"]["tenors"] == snapshots[b]["curve"]["tenors"]):
            result["node_effects"] = curve_attribution(snapshots[a], snapshots[b], result)
        comparisons[f"{a}/{b}"] = {**result, "explanation": explanation(result)}
    scenario_data = {day: scenarios(snap) for day, snap in snapshots.items()}
    for day, result in scenario_data.items():
        result.update(date=day, curve_version=snapshots[day]["curve"]["curve_version"],
                      curve_id=snapshots[day]["curve"]["curve_id"])
    history = history_rows(list(snapshots.values()))
    features = {**FEATURES, **CALENDAR_FEATURES} if curve_history else FEATURES
    diagnostics = analyze_history(history, [*NUMERIC, *CALENDAR_FEATURES] if curve_history else NUMERIC)
    diagnostics.update(snapshot_count=len(dates),
                       observed_transitions=int(history["period_id"].nunique()) if not history.empty else 0)
    metadata = {**dataset.manifest, "valuation_dates": [{"as_of": i.isoformat(), "complete": complete}
                                                        for i, complete in dataset.manifest["valuation_dates"].items()],
                "curve_versions": {day: {"curve_id": snap["curve"]["curve_id"],
                                         "curve_version": snap["curve"]["curve_version"]}
                                   for day, snap in snapshots.items()},
                "methods": methods, "history_level": "deal/adjacent_periods", "history_target_unit": "RUB"}
    payload = {"manifest": metadata, "dates": dates, "default_a": default_a, "default_b": default_b,
               "snapshots": snapshots, "comparisons": comparisons, "scenarios": scenario_data,
               "history": diagnostics, "levels": LEVELS, "components": COMPONENTS, "features": features}
    return payload, history


def render_portfolio(directory, dataset, control=False, *, paired_control=False):
    payload, history = dashboard_payload(dataset)
    metadata, features = payload["manifest"], payload["features"]
    curve_history = metadata.get("curve_history")
    methods = metadata["methods"]
    default_a, default_b = payload["default_a"], payload["default_b"]
    result = payload["comparisons"][f"{default_a}/{default_b}"]
    scenario_data, diagnostics = payload["scenarios"], payload["history"]
    directory.mkdir(parents=True, exist_ok=True)
    identity = {"dataset_id": metadata["dataset_id"], "source": metadata["source"],
                "currency": metadata["currency"]}
    prefix = {**identity, **{key: result[key] for key in ("date_a", "date_b", "curve_a", "curve_b")},
              "curve_id_a": metadata["curve_versions"][default_a]["curve_id"],
              "curve_id_b": metadata["curve_versions"][default_b]["curve_id"],
              "method": methods["comparison"], "complete": result["complete"]}
    components = [{"component": key, "amount": amount, **prefix} for key, amount in result["components"].items()]
    totals = [{"component": key, "amount": result[key], **prefix} for key in ("pv_a", "pv_b", "delta")]
    save_csv(directory / "comparison.csv", totals + components, [*prefix, "component", "amount"])
    write_json(directory / "comparison.json", {"manifest": metadata, "comparison": result})
    deals = [{**prefix, **row, **row["factors"]} for row in result["deals"]]
    save_csv(directory / "deals.csv", deals, [*prefix, "deal_id", "status", "pv_a", "pv_b", "contribution",
                                             "payments", "time", "curve", "flows", "reason"])
    write_json(directory / "scenarios.json", {"manifest": metadata, "levels_bps": LEVELS, "dates": scenario_data,
                                             "interaction": "V11 - V10 - V01 + V00"})
    write_json(directory / "history.json", {"manifest": metadata, "analysis": diagnostics,
                                            "local_ranking": {"date_a": default_a, "date_b": default_b,
                                                              "ranking": result["ranking"]}})
    write_json(directory / "manifest.json", metadata)
    frame_rows = [{**identity, **row, "level": "deal", "target_unit": "RUB",
                   "curve_a": metadata["curve_versions"][row["date_a"]]["curve_version"],
                   "curve_b": metadata["curve_versions"][row["date_b"]]["curve_version"]}
                  for row in history.to_dict("records")]
    save_csv(directory / "history_observations.csv", frame_rows,
             [*identity, "period_id", "date_a", "date_b", "deal_id", "level", "target_unit",
              "curve_a", "curve_b", *features, "target"])
    template = Path(__file__).with_name("portfolio_dashboard.html").read_text(encoding="utf-8")
    template = template.replace("// __CHARTS__", Path(__file__).with_name("portfolio_charts.js").read_text(encoding="utf-8"))
    for marker, asset in (("/* __DEAL_CSS__ */", "portfolio_deals.css"), ("// __DEAL_JS__", "portfolio_deals.js")):
        template = template.replace(marker, Path(__file__).with_name(asset).read_text(encoding="utf-8"))
    data = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    data = data.replace("<", "\\u003c").replace("&", "\\u0026")
    if curve_history:
        compressed = gzip.compress(data.encode(), compresslevel=5, mtime=0)
        data = json.dumps(base64.b64encode(compressed).decode())
        if control:
            template = template.replace("<!--CONTROL-->", '<a class="control-link" id="open-control" href="control/index.html">Сверка с Compose →</a>')
    if paired_control:
        template = template.replace("<!--CONTROL-->", '<a class="control-link" id="return-main" href="../index.html">← В основной дашборд</a>')
        template = template.replace("<title>T1 · Факторный анализ портфеля</title>", "<title>T1 · Сверка с Compose</title>")
    page = directory / "index.html"
    page.write_text(template.replace("__PORTFOLIO_PAYLOAD__", data, 1), encoding="utf-8")
    return page
