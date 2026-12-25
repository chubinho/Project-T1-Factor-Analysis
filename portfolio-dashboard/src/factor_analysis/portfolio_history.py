"""Ретроспективный анализ общей сделки на соседних датах."""

import math
from datetime import date
from itertools import combinations

import numpy as np
import pandas as pd

from .model import make_model, metrics
from .portfolio import discount_factor
from .sprint3 import PAYMENT_TYPES, rate_at

NUMERIC = ["outstanding", "term_years", "annual_rate_pct", "contract_move_pp", "curve_move_pp"]
CATEGORICAL = ["payment_type", "rate_type"]
FEATURES = {
    "outstanding": "Остаток долга, ₽", "term_years": "Срок до погашения, годы",
    "annual_rate_pct": "Исходная ставка договора, %", "contract_move_pp": "Сдвиг договорной ставки, п.п.",
    "curve_move_pp": "Сдвиг кривой на срок до погашения, п.п.",
    "payment_type": "Тип графика", "rate_type": "Тип ставки",
}
CALENDAR_FEATURES = {"scheduled_rub": "Плановые платежи за период, ₽", "elapsed_days": "Длина перехода, дни"}
MIN_PERIODS = 2
MIN_CELL = 3
MIN_PERIOD_ROWS = 6


def history_rows(snapshots):
    rows = []
    for a, b in zip(snapshots, snapshots[1:]):
        if not a["complete"] or not b["complete"]:
            continue
        for key in sorted(a["deals"].keys() & b["deals"].keys()):
            before, after = a["deals"][key], b["deals"][key]
            if any(deal["status"] != "active" or deal["error"] or deal["warning"]
                   or deal["annual_rate"] is None for deal in (before, after)):
                continue
            term = (date.fromisoformat(before["maturity"]) - date.fromisoformat(a["date"])).days / 365
            if term <= 0:
                continue
            initial_rate, end_rate = (
                -math.log(discount_factor(snap["curve"], term)) / term
                if "discount_factors" in snap["curve"] else rate_at(snap["curve"]["tenors"], snap["curve"]["rates"], term)
                for snap in (a, b)
            )
            rows.append({"period_id": f'{a["date"]} / {b["date"]}', "date_a": a["date"], "date_b": b["date"],
                         "deal_id": key, "outstanding": before["outstanding"], "term_years": term,
                         "annual_rate_pct": 100 * before["annual_rate"],
                         "contract_move_pp": round(100 * (after["annual_rate"] - before["annual_rate"]), 8),
                         "curve_move_pp": round(100 * (end_rate - initial_rate), 8),
                         "payment_type": before["payment_type"], "rate_type": before["rate_type"],
                         "scheduled_rub": math.fsum(f["amount"] for f in before["flows"]
                                                    if f["payment_date"] <= b["date"]),
                         "elapsed_days": (date.fromisoformat(b["date"])-date.fromisoformat(a["date"])).days,
                         "target": after["pv"] - before["pv"]})
    return pd.DataFrame(rows)


def permutation_importance(model, test, features, seed):
    rng = np.random.default_rng(seed)
    baseline = metrics(test["target"], model.predict(test))["mae"]
    groups = list(test.groupby("period_id", sort=True).groups.values())
    results = []
    for feature in features:
        if all(test.loc[group, feature].nunique() < 2 for group in groups):
            results.append({"feature": feature, "mean": None, "std": None,
                            "reason": "Нет разброса внутри отложенных переходов."})
            continue
        changes = []
        sample = test.copy()
        for _ in range(8):
            for group in groups:
                sample.loc[group, feature] = rng.permutation(test.loc[group, feature].to_numpy())
            changes.append(metrics(test["target"], model.predict(sample))["mae"] - baseline)
        results.append({"feature": feature, "mean": float(np.mean(changes)), "std": float(np.std(changes)),
                        "reason": None})
    return sorted(results, key=lambda row: (row["mean"] is None, -(row["mean"] or 0)))


def binned_columns(train, test, numeric, categorical):
    result = pd.DataFrame(index=test.index)
    intervals = {}
    for feature in numeric:
        values = sorted(train[feature].unique())
        if len(values) <= 5:
            result[feature] = test[feature].where(test[feature].isin(values))
            continue
        bounds = np.unique(train[feature].quantile([0, .33, .67, 1]).to_numpy())
        result[feature] = pd.cut(test[feature], bounds, include_lowest=True, labels=False)
        intervals[feature] = {level: [float(lower), float(upper)]
                              for level, (lower, upper) in enumerate(zip(bounds, bounds[1:]))}
    for feature in categorical:
        result[feature] = test[feature].where(test[feature].isin(train[feature].unique()))
    return result, intervals


def numeric_response(cells, numeric, threshold, periods):
    candidates = []
    for feature in numeric:
        responses = []
        for period, group in cells.groupby("period_id", sort=True):
            bins = group.groupby(feature, observed=True).agg(
                n=("target", "size"), level=(f"{feature}_raw", "mean"), mean=("target", "mean"))
            bins = bins[bins["n"] >= MIN_CELL]
            if len(bins) < 3:
                continue
            x, y = bins["level"].to_numpy(), bins["mean"].to_numpy()
            spread = x[-1] - x[0]
            if spread <= 0:
                continue
            linear = y[0] + (y[-1] - y[0]) * (x - x[0]) / spread
            deviations = y - linear
            index = int(np.argmax(np.abs(deviations)))
            points = [{**row, "linear": float(predicted)} for row, predicted in
                      zip(bins.to_dict("records"), linear)]
            responses.append({"period": period, "deviation": float(deviations[index]), "points": points})
        signal = stability(responses, threshold, periods, "deviation")
        if signal and signal["score"] >= threshold:
            candidates.append({"feature": feature, **signal, "responses": responses})
    return sorted(candidates, key=lambda item: -item["score"])


def stability(rows, threshold, periods, key):
    if not rows:
        return None
    effects = [row[key] for row in rows]
    mean = float(np.mean(effects))
    stable = (len(rows) >= MIN_PERIODS and len(rows) == periods
              and all(abs(effect) >= threshold and effect * mean > 0 for effect in effects))
    return {"score": abs(mean), "supported_periods": len(rows),
            "status": "Повторяется на отложенных срезах" if stable else "Кандидат, не подтверждён"}


def pair_responses(cells, features, threshold, periods):
    candidates = []
    for a, b in combinations(features, 2):
        responses = {}
        for period, group in cells.groupby("period_id", sort=True):
            by_pair = group.groupby([a, b], observed=True).agg(n=("target", "size"), mean=("target", "mean"))
            table = by_pair[by_pair["n"] >= MIN_CELL].to_dict("index")
            a_levels, b_levels = (sorted({key[index] for key in table}) for index in (0, 1))
            for (a0, a1) in combinations(a_levels, 2):
                for (b0, b1) in combinations(b_levels, 2):
                    keys = [(a0, b0), (a1, b0), (a0, b1), (a1, b1)]
                    if not all(key in table for key in keys):
                        continue
                    rows = [{"a": key[0], "b": key[1], **table[key]} for key in keys]
                    y00, y10, y01, y11 = (row["mean"] for row in rows)
                    change = math.fsum([y11, -y10, -y01, y00])
                    responses.setdefault((a0, a1, b0, b1), []).append(
                        {"period": period, "interaction": change, "cells": rows})
        supported = []
        for levels, rows in responses.items():
            signal = stability(rows, threshold, periods, "interaction")
            if signal["score"] >= threshold:
                supported.append({"feature_a": a, "feature_b": b, "levels": levels,
                                  **signal, "responses": rows})
        if supported:
            candidates.append(max(supported, key=lambda item: (item["supported_periods"], item["score"])))
    return sorted(candidates, key=lambda item: (item["supported_periods"] < periods, -item["score"]))


def analyze_history(frame, numeric=NUMERIC, categorical=CATEGORICAL, seed=1206):
    insufficient = {"status": "insufficient", "reason":
                    "Для обучения нужен хотя бы один ранний переход, разделяющий переход и два поздних "
                    "перехода с 6 и более пригодными общими сделками в каждом."}
    if frame.empty:
        return insufficient
    periods = (frame.groupby(["date_a", "date_b", "period_id"], sort=True)
               .size().rename("count").reset_index())
    periods = periods[periods["count"] >= MIN_PERIOD_ROWS]
    if len(periods) < 4:
        return insufficient
    test_periods = periods.tail(max(MIN_PERIODS, math.ceil(len(periods)*.2)))
    train_periods = periods[periods["date_b"] < test_periods.iloc[0]["date_a"]]
    if train_periods.empty:
        return insufficient
    train = frame[frame["period_id"].isin(train_periods["period_id"])].reset_index(drop=True)
    test = frame[frame["period_id"].isin(test_periods["period_id"])].reset_index(drop=True)
    linear = make_model(numeric, categorical, seed, kind="linear").fit(train, train["target"])
    forest = make_model(numeric, categorical, seed, trees=96, leaf=2).fit(train, train["target"])
    fit = {"linear": metrics(test["target"], linear.predict(test)),
           "nonlinear": metrics(test["target"], forest.predict(test))}
    if "scheduled_rub" in numeric:
        fit["schedule"] = metrics(test["target"], -test["scheduled_rub"])
    per_period = [{"period": period, "n": len(group),
                   "linear": metrics(group["target"], linear.predict(group)),
                   "nonlinear": metrics(group["target"], forest.predict(group))}
                  for period, group in test.groupby("period_id", sort=True)]
    threshold = max(.01, .02 * float(test["target"].std(ddof=0)))
    cells, intervals = binned_columns(train, test, numeric, categorical)
    cells["period_id"], cells["target"] = test["period_id"], test["target"]
    for feature in numeric:
        cells[f"{feature}_raw"] = test[feature]
    importance = permutation_importance(forest, test, [*numeric, *categorical], seed)
    nonlinear = numeric_response(cells, numeric, threshold, len(test_periods))
    pairs = pair_responses(cells, [*numeric, *categorical], threshold, len(test_periods))
    importances_by_period = {period: permutation_importance(forest, group.copy(), [*numeric, *categorical], seed)
                             for period, group in test.groupby("period_id", sort=True)}
    return {"status": "ok", "target": "Изменение PV будущих потоков общей сделки между соседними датами",
            "analysis": "Ретроспективный анализ", "unit": "RUB",
            "train": train_periods.to_dict("records"), "test": test_periods.to_dict("records"),
            "train_n": len(train), "test_n": len(test), "seed": seed,
            "fit": fit, "per_period": per_period, "importance": importance,
            "importance_per_period": importances_by_period,
            "nonlinear": nonlinear[:5], "interactions": pairs[:5], "min_cell": MIN_CELL,
            "candidates_threshold_rub": threshold, "admissible_pairs": math.comb(len(numeric) + len(categorical), 2),
            "payment_types": PAYMENT_TYPES, "feature_intervals": intervals}
