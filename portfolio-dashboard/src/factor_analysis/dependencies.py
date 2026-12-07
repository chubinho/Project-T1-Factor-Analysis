import numpy as np


def describe_shape(x, y):
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    if len(x) < 5 or np.ptp(x) == 0 or np.ptp(y) < 1e-10:
        return {"linear_deviation_ratio": 0.0, "candidates": ["flat_or_insufficient_range"]}
    line = np.polyval(np.polyfit(x, y, 1), x)
    deviation = float(np.sqrt(np.mean((y - line) ** 2)) / np.ptp(y))
    slopes = np.diff(y) / np.diff(x)
    slope_scale = float(np.max(np.abs(slopes)))
    tol = slope_scale * 0.15
    middle = len(slopes) // 2
    left, right = np.median(slopes[:middle]), np.median(slopes[middle:])
    candidates = []
    if left < -tol and right > tol:
        candidates.append("u_shape")
    elif left > tol and right < -tol:
        candidates.append("inverted_u_shape")
    if abs(left) > slope_scale * 0.02 and abs(right) < abs(left) * 0.25:
        candidates.append("saturation")
    median_slope = float(np.median(np.abs(slopes)))
    if slope_scale > 4 * max(median_slope, 1e-10):
        candidates.append("threshold_or_local_regime")
    q20, q80 = np.quantile(np.abs(slopes), [0.2, 0.8])
    if (deviation > 0.12 or (deviation > 0.05 and q80 > 1.75 * max(q20, 1e-10))) and not candidates:
        candidates.append("nonlinear_regimes")
    if not candidates:
        candidates.append("approximately_linear")
    return {"linear_deviation_ratio": deviation, "candidates": candidates,
            "heuristic_only": True}


def dependency_curves(model, reference, factors, numeric):
    curves = []
    for name in factors:
        s = reference[name].dropna()
        if s.empty:
            curves.append({"factor": name, "grid": [], "predicted_mean": [],
                           "type": "numeric" if name in numeric else "categorical",
                           "candidates": ["flat_or_insufficient_range"],
                           "linear_deviation_ratio": 0.0, "unavailable": True})
            continue
        grid = (np.unique(np.quantile(s, np.linspace(0.02, 0.98, 21))).tolist()
                if name in numeric else sorted(s.unique().tolist())[:20])
        values = []
        for value in grid:
            state = reference.copy()
            state[name] = value
            values.append(float(model.predict(state).mean()))
        item = {"factor": name, "grid": grid, "predicted_mean": values,
                "category_levels_omitted": max(0, s.nunique() - len(grid)) if name not in numeric else 0,
                "type": "numeric" if name in numeric else "categorical"}
        if name in numeric:
            item.update(describe_shape(grid, values))
        curves.append(item)
    return curves


def global_interactions(model, reference, factors, numeric):
    results = []
    for i, first in enumerate(factors):
        for second in factors[i + 1:]:
            grids = []
            for name in (first, second):
                s = reference[name].dropna()
                grids.append(np.unique(np.quantile(s, [0.1, 0.3, 0.5, 0.7, 0.9])).tolist()
                             if name in numeric else sorted(s.unique().tolist())[:5])
            if not all(grids):
                continue
            surface = np.zeros((len(grids[0]), len(grids[1])))
            for a, x in enumerate(grids[0]):
                for b, y in enumerate(grids[1]):
                    state = reference.copy()
                    state[first], state[second] = x, y
                    surface[a, b] = model.predict(state).mean()
            centered = surface - surface.mean(axis=0) - surface.mean(axis=1)[:, None] + surface.mean()
            results.append({"factors": [first, second], "grid": grids,
                            "nonadditive_rms": float(np.sqrt(np.mean(centered ** 2))),
                            "surface": surface.tolist(), "diagnostic_only": True})
    return sorted(results, key=lambda item: item["nonadditive_rms"], reverse=True)
