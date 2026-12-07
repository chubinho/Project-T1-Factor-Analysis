import hashlib
import json
import platform
from dataclasses import asdict

import numpy as np
import pandas as pd
import sklearn
from sklearn.inspection import permutation_importance

from . import __version__
from .attribution import decompose
from .data import DataError, prepare, profile
from .dependencies import dependency_curves, global_interactions
from .model import make_model, metrics


def analyze(frame, config, provenance=None):
    original_profile = profile(frame)
    frame, history, before, after, factors, numeric, categorical, scope = prepare(frame, config)
    reducer = np.sum if config.aggregation == "sum" else np.mean
    historical_dates = pd.to_datetime(history[config.period], format="ISO8601", utc=True)
    folds = []
    last_model = None
    last_validation = None
    for date in sorted(historical_dates.unique())[1:]:
        train, validation = history.loc[historical_dates < date], history.loc[historical_dates == date]
        if len(train) < 4 or len(validation) < 2:
            continue
        scores = {}
        for kind in ("constant", "linear", "nonlinear"):
            estimator = make_model(numeric, categorical, config.seed, config.trees, kind)
            estimator.fit(train[factors], train[config.target])
            scores[kind] = metrics(validation[config.target], estimator.predict(validation[factors]))
            if kind == "nonlinear":
                last_model, last_validation = estimator, validation
        folds.append({"validation_period": pd.Timestamp(date).isoformat(),
                      "train_rows": len(train), "validation_rows": len(validation), "scores": scores})
    if not folds:
        raise DataError("Недостаточно истории для временной валидации.")
    importance = permutation_importance(last_model, last_validation[factors],
                                       last_validation[config.target], n_repeats=5,
                                       random_state=config.seed, scoring="neg_mean_absolute_error")
    global_importance = sorted([
        {"factor": name, "mae_increase_mean": float(importance.importances_mean[i]),
         "mae_increase_std": float(importance.importances_std[i])}
        for i, name in enumerate(factors)
    ], key=lambda item: item["mae_increase_mean"], reverse=True)
    model = make_model(numeric, categorical, config.seed, config.trees)
    model.fit(history[factors], history[config.target])
    x0, x1 = before[factors], after[factors]
    try:
        local, pairs, predicted0, predicted1, method = decompose(
            model.predict, x0, x1, config.permutations, config.seed,
            max_evaluation_cells=config.max_evaluation_cells)
    except ValueError as exc:
        raise DataError(str(exc)) from exc
    contributions = reducer(local, axis=0)
    actual0, actual1 = float(reducer(before[config.target])), float(reducer(after[config.target]))
    actual_change = actual1 - actual0
    predicted_change = float(reducer(predicted1) - reducer(predicted0))
    residual = actual_change - float(contributions.sum())
    rng = np.random.default_rng(config.seed)
    stability = []
    entities = sorted(history[config.entity].unique())
    for run in range(config.stability_runs):
        selected = rng.choice(entities, size=len(entities), replace=True)
        bootstrap = pd.concat([history.loc[history[config.entity] == entity] for entity in selected], ignore_index=True)
        leaf = (1, 2, 4)[run % 3]
        varied = make_model(numeric, categorical, config.seed + run + 1, config.trees, leaf=leaf)
        varied.fit(bootstrap[factors], bootstrap[config.target])
        phi, _, _, _, _ = decompose(varied.predict, x0, x1, config.permutations,
                                    config.seed, interactions=False,
                                    max_evaluation_cells=config.max_evaluation_cells)
        stability.append(reducer(phi, axis=0))
    stability = np.asarray(stability)
    scale = max(float(np.abs(contributions).sum()), 1e-12)
    spread_ratio = float(np.ptp(stability, axis=0).sum() / scale)
    factor_results = []
    for i, name in enumerate(factors):
        factor_results.append({"factor": name, "label": config.labels.get(name, name),
                               "contribution": float(contributions[i]),
                               "sensitivity_min": float(stability[:, i].min()),
                               "sensitivity_max": float(stability[:, i].max()),
                               "sign_agreement": float(np.mean(np.sign(stability[:, i]) == np.sign(contributions[i])))})
    factor_results.sort(key=lambda item: abs(item["contribution"]), reverse=True)
    interaction_results = sorted([
        {"factors": list(names), "transition_index": float(reducer(values)),
         "mean_absolute_local_index": float(np.abs(values).mean()), "add_to_total": False}
        for names, values in pairs.items()
    ], key=lambda item: item["mean_absolute_local_index"], reverse=True)
    rows = []
    for row, entity in enumerate(before.index):
        change = float(after.iloc[row][config.target] - before.iloc[row][config.target])
        rows.append({"entity": entity, "before": float(before.iloc[row][config.target]),
                     "after": float(after.iloc[row][config.target]), "change": change,
                     "contributions": {name: float(local[row, i]) for i, name in enumerate(factors)},
                     "residual": change - float(local[row].sum())})
    limitations = [
        "Модельная атрибуция описывает зависимости и не доказывает причинность.",
        "Смешанные состояния и PDP могут быть недопустимы при связанных признаках; допустимость не подтверждена.",
        "Пороговые значения качества — настройки прототипа, а не утверждённые критерии ТЗ.",
        "Диапазоны чувствительности не являются доверительными интервалами.",
        "Взаимодействия уже включены во вклады; их нельзя прибавлять повторно.",
    ]
    flags = []
    if config.data_kind == "synthetic":
        limitations.append("Синтетический опыт не подтверждает качество на реальных банковских данных.")
    if scope["entered"] or scope["exited"]:
        flags.append("changed_population")
        limitations.append("Сравниваются только общие объекты. Изменение всего портфеля здесь не разложено.")
    if abs(actual_change) < 1e-10:
        residual_ratio = None
        limitations.append("При нулевом изменении относительная доля остатка не определена.")
        if abs(residual) > 1e-8:
            flags.append("residual_at_zero_change")
    else:
        residual_ratio = abs(residual / actual_change)
        if residual_ratio > config.max_residual_ratio:
            flags.append("large_residual")
    if spread_ratio > config.max_stability_ratio:
        flags.append("unstable_contributions")
    r2 = folds[-1]["scores"]["nonlinear"]["r2"]
    if r2 is None or r2 < 0:
        flags.append("poor_temporal_prediction")
    if len(before) < 2 * config.min_pairs or len(history) < 2 * config.min_history_rows:
        flags.append("limited_sample")
    if len(folds) < 2:
        flags.append("limited_temporal_validation")
    shift = {}
    for name in factors:
        if name in numeric:
            lo, hi = history[name].min(), history[name].max()
            values = pd.concat([x0[name], x1[name]])
            shift[name] = {"outside_history_range": int(((values < lo) | (values > hi)).sum()),
                           "comparison_missing": int(values.isna().sum())}
        else:
            unseen = sorted((set(x0[name]) | set(x1[name])) - set(history[name]))
            shift[name] = {"unseen_categories": unseen}
        if shift[name].get("outside_history_range", 0) or shift[name].get("unseen_categories", []):
            flags.append("distribution_shift")
        if shift[name].get("comparison_missing", 0):
            flags.append("imputed_comparison_values")
    reference = history[factors].sample(n=min(len(history), 100), random_state=config.seed)
    curves = dependency_curves(model, reference, factors, numeric)
    important_factors = [item["factor"] for item in global_importance[:6]]
    global_pairs = global_interactions(model, reference.iloc[:40], important_factors, numeric)
    numeric_corr = history[numeric].corr().fillna(0) if numeric else pd.DataFrame()
    correlations = [{"factors": [a, b], "correlation": float(numeric_corr.loc[a, b])}
                    for i, a in enumerate(numeric) for b in numeric[i + 1:]
                    if abs(numeric_corr.loc[a, b]) > 0.8]
    if correlations:
        flags.append("correlated_factors")
    report = {
        "schema_version": "1.0", "config": asdict(config), "profile": original_profile,
        "provenance": provenance or {"source": "in_memory"}, "scope": scope,
        "comparison": {"before": actual0, "after": actual1, "change": actual_change,
                       "predicted_change": predicted_change, "contribution_sum": float(contributions.sum()),
                       "residual": residual, "absolute_residual_ratio": residual_ratio,
                       "balance_error": actual_change - float(contributions.sum()) - residual},
        "factors": factor_results, "local": rows, "global_importance": global_importance,
        "interactions": interaction_results, "global_interactions": global_pairs,
        "dependencies": curves, "validation": {"temporal_folds": folds,
                                               "comparison_before": metrics(before[config.target], predicted0),
                                               "comparison_after": metrics(after[config.target], predicted1)},
        "reliability": {"status": "limited" if flags else "diagnostics_passed",
                        "flags": sorted(set(flags)), "stability_spread_ratio": spread_ratio,
                        "stability_runs": config.stability_runs,
                        "sensitivity_method": "entity_cluster_bootstrap_and_leaf_variation",
                        "distribution_shift": shift, "strong_numeric_correlations": correlations,
                        "limitations": limitations},
        "method": method | {"model": "ExtraTreesRegressor", "history_periods": sorted(history[config.period].unique()),
                            "global_importance_definition": "MAE increase after permuting original column on latest temporal validation fold",
                            "interaction_definition": "weighted second difference over transition coalitions",
                            "global_interactions_scope": "top_six_by_global_importance",
                            "global_interaction_definition": "RMS of double-centered PDP surface; not a significance test",
                            "dependency_definition": "PDP over sampled history; shapes are heuristic candidates"},
        "versions": {"application": __version__, "python": platform.python_version(),
                     "numpy": np.__version__, "pandas": pd.__version__, "sklearn": sklearn.__version__},
    }
    serialized = json.dumps(report, ensure_ascii=False, sort_keys=True, allow_nan=False)
    report["analysis_id"] = hashlib.sha256(serialized.encode()).hexdigest()
    return report
