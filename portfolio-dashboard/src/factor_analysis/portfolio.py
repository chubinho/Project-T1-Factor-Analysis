"""Дисконтирование, сравнение дат и сценарные расчёты портфеля."""

import math
from collections import defaultdict
from datetime import date

from .portfolio_data import rebuild_schedule
from .sprint3 import discounted_cashflows

TOLERANCE = 0.01
LEVELS = (-200, -100, 0, 100, 200)
COMPONENTS = {
    "new": "Новые сделки", "exited": "Выбывшие сделки", "time": "Перенос даты оценки",
    "curve": "Обновление кривой", "flows": "Изменение прогнозных потоков", "residual": "Остаток",
}


def future_flows(rows, day):
    cutoff = day.isoformat()
    return sorted((row for row in rows if row["payment_date"] > cutoff and not row.get("is_placeholder")),
                  key=lambda row: (row["payment_date"], row["flow_type"], row["flow_id"]))


def dated_cashflows(rows, day):
    return [((date.fromisoformat(row["payment_date"]) - day).days / 365, row["amount"])
            for row in rows]


def value(rows, day, curve):
    return discounted_cashflows(dated_cashflows(future_flows(rows, day), day),
                                curve["tenors"], curve["rates"])


def snapshot(dataset, day):
    curve = dataset.curves[day]
    deals = {}
    for key, deal in dataset.deals[day].items():
        rows = dataset.flows.get((day, key), [])
        future = future_flows(rows, day)
        warning = None
        if any(row.get("is_placeholder") and row["payment_date"] > day.isoformat() for row in rows):
            warning = "Заглушка досрочного погашения исключена. Фактическая выплата не подтверждена."
        error = None
        pv = None
        if deal["status"] == "closed":
            pv = 0.0
        elif future:
            pv = discounted_cashflows(dated_cashflows(future, day), curve["tenors"], curve["rates"])
        else:
            error = "Нет пригодных будущих потоков активной сделки."
        deals[key] = {**deal, "pv": pv, "flows": future, "error": error, "warning": warning}
    return {"date": day.isoformat(), "complete": dataset.manifest["valuation_dates"][day],
            "curve": curve, "deals": deals}


def common_contributions(before, after, end, curve_a, curve_b):
    moved = value(before["flows"], end, curve_a)
    discounted = value(before["flows"], end, curve_b)
    return {"time": moved - before["pv"], "curve": discounted - moved, "flows": after["pv"] - discounted}


def compare(a, b):
    day_a, day_b = date.fromisoformat(a["date"]), date.fromisoformat(b["date"])
    if day_a > day_b:
        reverse = compare(b, a)
        details = [{**row, "pv_a": row["pv_b"], "pv_b": row["pv_a"],
                    "status": {"new": "exited", "exited": "new"}.get(row["status"], row["status"]),
                    "contribution": -row["contribution"] if row["contribution"] is not None else None,
                    "factors": {key: -amount for key, amount in row["factors"].items()}}
                   for row in reverse["deals"]]
        return summarize(a, b, details, attribution_order=reverse["attribution_order"])
    details = []
    for key in sorted(a["deals"].keys() | b["deals"].keys()):
        before, after = a["deals"].get(key), b["deals"].get(key)
        pv_a, pv_b = (before["pv"] if before else None), (after["pv"] if after else None)
        active_a, active_b = (side is not None and side["status"] == "active" for side in (before, after))
        if not active_a and not active_b:
            continue
        status, reason, factors = "excluded", None, {}
        if any(side and side["error"] for side in (before, after)):
            reason = "На одном из срезов отсутствует оценка активной сделки."
        elif active_a and active_b:
            status = "common"
            factors = common_contributions(before, after, day_b, a["curve"], b["curve"])
        elif active_a and after and after["status"] == "closed":
            status = "exited"
        elif active_b and before is None and a["complete"]:
            status, pv_a = "new", 0.0
        elif active_b and before:
            reason = "В срезе A сделка закрыта, в B активна. Переоткрытие не подтверждено."
        else:
            reason = "Нет подтверждения появления или выбытия между срезами."
        contribution = pv_b - pv_a if status != "excluded" else None
        details.append({"deal_id": key, "status": status, "pv_a": pv_a, "pv_b": pv_b,
                        "contribution": contribution, "factors": factors, "reason": reason})
    return summarize(a, b, details, attribution_order=[a["date"], b["date"]])


def summarize(a, b, details, attribution_order):
    details.sort(key=lambda row: -(abs(row["contribution"]) if row["contribution"] is not None else -1))
    included = [row for row in details if row["contribution"] is not None]
    pv_a = math.fsum(row["pv_a"] for row in included) if included else None
    pv_b = math.fsum(row["pv_b"] for row in included) if included else None
    delta = pv_b - pv_a if included else None
    components = {key: math.fsum(row["contribution"] for row in included if row["status"] == key)
                  for key in ("new", "exited")}
    components.update({key: math.fsum(row["factors"][key] for row in included if key in row["factors"])
                       for key in ("time", "curve", "flows")})
    components["residual"] = delta - math.fsum(components.values()) if included else None
    counts = {key: sum(row["status"] == key for row in details) for key in ("common", "new", "exited", "excluded")}
    warnings = []
    has_placeholders = False
    for side in (a, b):
        if not side["complete"]:
            warnings.append(f'{side["date"]}: источник пометил срез как неполный.')
        if any(row["warning"] for row in side["deals"].values()):
            has_placeholders = True
            warnings.append(f'{side["date"]}: заглушки досрочного погашения исключены из оценки.')
    if counts["excluded"]:
        warnings.append(f'Исключено сделок: {counts["excluded"]}. Причины указаны в таблице.')
    if attribution_order[0] != a["date"]:
        warnings.append("Для обратного перехода показаны вклады прямого перехода с обратным знаком.")
    complete = a["complete"] and b["complete"] and not counts["excluded"] and not has_placeholders
    if not details and complete:
        pv_a = pv_b = delta = components["residual"] = 0.0
    return {"date_a": a["date"], "date_b": b["date"], "pv_a": pv_a, "pv_b": pv_b, "delta": delta,
            "relative_delta": delta / abs(pv_a) if pv_a else None, "counts": counts, "components": components,
            "complete": complete, "warnings": list(dict.fromkeys(warnings)), "deals": details,
            "curve_a": a["curve"]["curve_version"], "curve_b": b["curve"]["curve_version"],
            "attribution_order": attribution_order, "tolerance_rub": TOLERANCE}


def shifted_cashflows(deal, shift_bps):
    schedule = rebuild_schedule(deal, deal["annual_rate"] + shift_bps / 10_000)
    return [{"payment_date": row["payment_date"], "amount": row["payment"]} for row in schedule]


def rebuild_issue(deal):
    if "rebuild" not in deal:
        return "Готовые потоки: пересчёт договорной ставки недоступен."
    expected, actual = defaultdict(list), defaultdict(list)
    for row in rebuild_schedule(deal, deal["annual_rate"]):
        for kind in ("principal", "interest"):
            expected[row["payment_date"], kind].append(row[kind])
    for row in deal["flows"]:
        actual[row["payment_date"], row["flow_type"]].append(row["amount"])
    if any(not math.isclose(math.fsum(expected[key]), math.fsum(actual[key]), abs_tol=0.005, rel_tol=0)
           for key in expected.keys() | actual.keys()):
        return "Исходные потоки расходятся с генератором по дате, типу или сумме."
    if deal["warning"]:
        return deal["warning"]
    return None


def scenarios(snap):
    day = date.fromisoformat(snap["date"])
    curve = snap["curve"]
    scopes = {}
    missing = {}
    for key, deal in snap["deals"].items():
        if deal["status"] != "active":
            continue
        if deal["error"]:
            missing[key] = deal["error"]
            continue
        issue = rebuild_issue(deal)
        amounts = {0: dated_cashflows(deal["flows"], day)}
        if not issue:
            for shift in LEVELS:
                if shift and 0 <= deal["annual_rate"] + shift / 10_000 <= 1:
                    amounts[shift] = dated_cashflows(shifted_cashflows(deal, shift), day)
        grid = {market: {shift: discounted_cashflows(rows, curve["tenors"],
                                                     [rate + market / 10_000 for rate in curve["rates"]])
                         for shift, rows in amounts.items()} for market in LEVELS}
        scopes[key] = {"values": grid, "eligible": not issue, "reason": issue}
    warnings = [f'{key}: {deal["warning"]}' for key, deal in snap["deals"].items() if deal["warning"]]
    coverage_complete = snap["complete"] and not missing and not warnings
    if not scopes:
        return {"scopes": {}, "excluded": missing, "coverage_complete": coverage_complete,
                "warnings": warnings, "portfolio": None}
    eligible = [scope for scope in scopes.values() if scope["eligible"]]
    levels = set.intersection(*(set(scope["values"][0]) for scope in eligible)) if eligible else {0}
    aggregate = {market: {shift: math.fsum(scope["values"][market][shift if scope["eligible"] else 0]
                                           for scope in scopes.values())
                          for shift in sorted(levels)} for market in LEVELS}
    return {"scopes": scopes, "excluded": missing, "coverage_complete": coverage_complete,
            "warnings": warnings, "portfolio": {"values": aggregate, "eligible": bool(eligible),
                "eligible_count": len(eligible), "valued_count": len(scopes),
                "reason": None if eligible else "У оценённых сделок нет доступного пересчёта потока."}}


def scenario_result(scope, market_bps, contract_bps):
    grid = scope["values"]
    if market_bps not in grid or contract_bps not in grid[market_bps]:
        raise ValueError("Этот уровень сценария недоступен для выбранных сделок.")
    v00, v10, v01, v11 = grid[0][0], grid[market_bps][0], grid[0][contract_bps], grid[market_bps][contract_bps]
    return {"v00": v00, "v10": v10, "v01": v01, "v11": v11, "delta": v11 - v00,
            "market_effect": v10 - v00, "contract_effect": v01 - v00,
            "interaction": math.fsum([v11, -v10, -v01, v00])}
