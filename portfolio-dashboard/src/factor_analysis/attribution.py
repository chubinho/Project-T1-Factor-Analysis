from math import comb

import numpy as np
import pandas as pd


def decompose(predict, before, after, permutations=96, seed=42, interactions=True,
              max_evaluation_cells=2000000):
    factors = list(before.columns)
    if list(after.columns) != factors or len(after) != len(before) or not len(before):
        raise ValueError("Состояния должны иметь одинаковые непустые размеры и факторы.")
    if permutations < 1:
        raise ValueError("Нужно хотя бы одно перестановочное испытание.")
    p, n = len(factors), len(before)
    if not p:
        raise ValueError("Нужен хотя бы один фактор.")
    rng = np.random.default_rng(seed)
    exact = p <= 8
    orders = [rng.permutation(p).tolist() for _ in range(permutations)] if not exact else []
    masks = set(range(1 << p)) if exact else {0, (1 << p) - 1}
    for order in orders:
        mask = 0
        for i in order:
            mask |= 1 << i
            masks.add(mask)
    pair_contexts = {}
    if interactions and p >= 2:
        for i in range(p):
            for j in range(i + 1, p):
                others = [k for k in range(p) if k not in (i, j)]
                if exact:
                    contexts = [(mask, 1 / ((p - 1) * comb(p - 2, mask.bit_count())))
                                for mask in range(1 << p) if not mask & ((1 << i) | (1 << j))]
                else:
                    contexts = []
                    for _ in range(permutations):
                        size = int(rng.integers(p - 1))
                        chosen = rng.choice(others, size=size, replace=False)
                        contexts.append((sum(1 << int(k) for k in chosen), 1 / permutations))
                pair_contexts[i, j] = contexts
                for mask, _ in contexts:
                    masks.update([mask, mask | (1 << i), mask | (1 << j), mask | (1 << i) | (1 << j)])
    if len(masks) * n * p > max_evaluation_cells:
        raise ValueError("Превышен бюджет смешанных состояний. Уменьшите число факторов/перестановок или настройте бюджет.")
    values = {}
    ordered_masks = sorted(masks)
    chunk = max(1, 50000 // (n * p))
    for start in range(0, len(ordered_masks), chunk):
        batch_masks = ordered_masks[start:start + chunk]
        states = []
        for mask in batch_masks:
            state = before.reset_index(drop=True).copy()
            for i, name in enumerate(factors):
                if mask & (1 << i):
                    state[name] = after[name].to_numpy()
            states.append(state)
        predicted = np.asarray(predict(pd.concat(states, ignore_index=True)), dtype=float)
        if predicted.shape != (len(states) * n,) or not np.isfinite(predicted).all():
            raise ValueError("Предиктор вернул неверные размеры или нечисловые значения.")
        for k, mask in enumerate(batch_masks):
            values[mask] = predicted[k * n:(k + 1) * n]
    contributions = np.zeros((n, p))
    if exact:
        for i in range(p):
            for mask in ordered_masks:
                if not mask & (1 << i):
                    weight = 1 / (p * comb(p - 1, mask.bit_count()))
                    contributions[:, i] += weight * (values[mask | (1 << i)] - values[mask])
    else:
        for order in orders:
            mask = 0
            for i in order:
                new = mask | (1 << i)
                contributions[:, i] += (values[new] - values[mask]) / permutations
                mask = new
    pair_values = {}
    for (i, j), contexts in pair_contexts.items():
        interaction = np.zeros(n)
        for mask, weight in contexts:
            interaction += weight * (values[mask | (1 << i) | (1 << j)] -
                                      values[mask | (1 << i)] - values[mask | (1 << j)] + values[mask])
        pair_values[factors[i], factors[j]] = interaction
    difference = values[(1 << p) - 1] - values[0]
    if not np.allclose(contributions.sum(axis=1), difference, rtol=1e-9, atol=1e-9):
        raise ArithmeticError("Не выполнен баланс модельных вкладов.")
    return contributions, pair_values, values[0], values[(1 << p) - 1], {
        "method": "exact_transition_shapley" if exact else "permutation_transition_shapley",
        "coalitions": len(masks), "permutations": 0 if exact else permutations,
        "interactions_included_in_contributions": True,
    }
