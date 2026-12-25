"""Дисконтирование, сравнение дат и сценарные расчёты портфеля."""

import math
from bisect import bisect_right
from collections import defaultdict
from datetime import date, timedelta

from .portfolio_data import rebuild_schedule
from .sprint3 import rate_at

TOLERANCE = 0.01
LEVELS = (-200, -100, 0, 100, 200)
COMPONENTS = {
    "new": "Новые сделки", "exited": "Выбывшие сделки", "payments": "Прошедшие платежи",
    "time": "Ход времени по оставшимся потокам",
    "curve": "Обновление кривой", "flows": "Изменение прогнозных потоков", "residual": "Остаток",
}


def future_flows(rows, day):
    cutoff = day.isoformat()
    return sorted((row for row in rows if row["payment_date"] > cutoff and not row.get("is_placeholder")),
                  key=lambda row: (row["payment_date"], row["flow_type"], row["flow_id"]))


def dated_cashflows(rows, day):
    return [((date.fromisoformat(row["payment_date"]) - day).days / 365, row["amount"])
            for row in rows]


def discount_factor(curve, term, market_bps=0):
    tenors, rates = curve["tenors"], curve["rates"]
    shift = market_bps / 10_000
    if "discount_factors" not in curve:
        return math.exp(-(rate_at(tenors, rates, term) + shift) * term)
    factors = curve["discount_factors"]
    def node(index):
        return factors[index] * math.exp(-shift * tenors[index])
    if term <= tenors[0]:
        return node(0)
    if term >= tenors[-1]:
        return node(-1)
    right = bisect_right(tenors, term)
    left = right - 1
    weight = (term - tenors[left]) / (tenors[right] - tenors[left])
    return node(left) + weight * (node(right) - node(left))


def discounted(rows, curve, market_bps=0):
    return math.fsum(amount * discount_factor(curve, term, market_bps) for term, amount in rows)


def value(rows, day, curve):
    return discounted(dated_cashflows(future_flows(rows, day), day), curve)


def snapshot(dataset, day):
    curve = dataset.curves[day]
    deals = {}
    for key, deal in dataset.deals[day].items():
        rows = dataset.flows.get((day, key), [])
        future = future_flows(rows, day)
        warning = None
        if any(row.get("is_placeholder") and row["payment_date"] > day.isoformat() for row in rows):
            warning = "Заглушка досрочного погашения исключена. Фактическая выплата не подтверждена."
        error = deal.get("input_issue")
        pv = None
        if error:
            pass
        elif deal["status"] == "closed":
            pv = 0.0
        elif future:
            pv = discounted(dated_cashflows(future, day), curve)
        else:
            error = "Нет пригодных будущих потоков активной сделки."
        deals[key] = {**deal, "pv": pv, "flows": future, "error": error, "warning": warning}
    return {"date": day.isoformat(), "complete": dataset.manifest["valuation_dates"][day],
            "curve": curve, "deals": deals}


def common_contributions(before, after, start, end, curve_a, curve_b):
    remaining = future_flows(before["flows"], end)
    old_remaining = value(remaining, start, curve_a)
    moved = value(before["flows"], end, curve_a)
    discounted = value(before["flows"], end, curve_b)
    return {"payments": old_remaining - before["pv"], "time": moved - old_remaining,
            "curve": discounted - moved, "flows": after["pv"] - discounted}


def schedule_comparison(before, after, start, end):
    expired = [row for row in before["flows"] if start.isoformat() < row["payment_date"] <= end.isoformat()]
    passed = {kind: math.fsum(row["amount"] for row in expired if row["flow_type"] == kind)
              for kind in ("principal", "interest", "prepayment", "subsidy")}
    def amounts(rows):
        values = defaultdict(list)
        for row in rows:
            values[row["payment_date"], row.get("source_type", row["flow_type"])].append(row["amount"])
        return {key: math.fsum(group) for key, group in values.items()}
    old, new = amounts(future_flows(before["flows"], end)), amounts(after["flows"])
    differences = [new.get(key, 0) - old.get(key, 0) for key in old.keys() | new.keys()]
    return {"from": start.isoformat(), "to": end.isoformat(), "passed": passed,
            "passed_events": len(expired), "old_remaining_events": len(future_flows(before["flows"], end)),
            "new_remaining_events": len(after["flows"]),
            "changed_keys": sum(abs(diff) > 1e-6 for diff in differences)
                            + sum(key not in old and abs(new[key]) <= 1e-6 for key in new)
                            + sum(key not in new and abs(old[key]) <= 1e-6 for key in old),
            "max_amount_difference": max(map(abs, differences), default=0.0)}


def compare(a, b):
    from .portfolio_metrics import repayment_pv

    day_a, day_b = date.fromisoformat(a["date"]), date.fromisoformat(b["date"])
    if day_a > day_b:
        reverse = compare(b, a)
        details = [{**row, "pv_a": row["pv_b"], "pv_b": row["pv_a"],
                    "status": {"new": "exited", "exited": "new"}.get(row["status"], row["status"]),
                    "contribution": -row["contribution"] if row["contribution"] is not None else None,
                    "factors": {key: -amount for key, amount in row["factors"].items()}}
                   for row in reverse["deals"]]
        for row in details:
            if "repayment_pv" in row:
                row["repayment_pv"] = {key: (value if type(value) is bool else -value)
                                       for key, value in row["repayment_pv"].items()}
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
            factors = common_contributions(before, after, day_a, day_b, a["curve"], b["curve"])
        elif active_a and after and after["status"] == "closed":
            status = "exited"
        elif active_b and before is None and a["complete"]:
            status, pv_a = "new", 0.0
        elif active_b and before:
            reason = "В срезе A сделка закрыта, в B активна. Переоткрытие не подтверждено."
        else:
            reason = "Нет подтверждения появления или выбытия между срезами."
        contribution = pv_b - pv_a if status != "excluded" else None
        row = {"deal_id": key, "status": status, "pv_a": pv_a, "pv_b": pv_b,
               "contribution": contribution, "factors": factors, "reason": reason}
        if status == "common":
            row["repayment_pv"] = repayment_pv(before, day_a, day_b, a["curve"])
            row["schedule_comparison"] = schedule_comparison(before, after, day_a, day_b)
        details.append(row)
    return summarize(a, b, details, attribution_order=[a["date"], b["date"]])


def summarize(a, b, details, attribution_order):
    from .portfolio_metrics import composition

    details.sort(key=lambda row: -(abs(row["contribution"]) if row["contribution"] is not None else -1))
    included = [row for row in details if row["contribution"] is not None]
    pv_a = math.fsum(row["pv_a"] for row in included) if included else None
    pv_b = math.fsum(row["pv_b"] for row in included) if included else None
    delta = pv_b - pv_a if included else None
    components = {key: math.fsum(row["contribution"] for row in included if row["status"] == key)
                  for key in ("new", "exited")}
    components.update({key: math.fsum(row["factors"][key] for row in included if key in row["factors"])
                       for key in ("payments", "time", "curve", "flows")})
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
    ranking = sorted(({"factor": key, "amount": amount} for key, amount in components.items()
                      if key != "residual" and delta is not None), key=lambda item: -abs(item["amount"]))
    return {"date_a": a["date"], "date_b": b["date"], "pv_a": pv_a, "pv_b": pv_b, "delta": delta,
            "relative_delta": delta / abs(pv_a) if pv_a else None, "counts": counts, "components": components,
            "complete": complete, "warnings": list(dict.fromkeys(warnings)), "deals": details, "ranking": ranking,
            "curve_a": a["curve"]["curve_version"], "curve_b": b["curve"]["curve_version"],
            "attribution_order": attribution_order, "tolerance_rub": TOLERANCE,
            "composition": composition(a, b, details, attribution_order)}


def shifted_cashflows(deal, shift_bps):
    if deal.get("team_rgm"):
        return rgm_cashflows(deal, deal["annual_rate"] + shift_bps / 10_000)
    schedule = rebuild_schedule(deal, deal["annual_rate"] + shift_bps / 10_000)
    return [{"payment_date": row["payment_date"], "amount": row["payment"]} for row in schedule]


def rgm_cashflows(deal, rate):
    groups = defaultdict(list)
    for row in deal["flows"]:
        groups[row["payment_date"]].append(row)
    opening = deal["outstanding"]
    previous_days, previous_date = 0, None
    result = []
    for day, rows in sorted(groups.items()):
        interest = [row for row in rows if row["flow_type"] == "interest"]
        principal = [row for row in rows if row["flow_type"] == "principal"]
        if len(interest) != 1 or len(principal) != 1 or len(rows) != 2:
            raise ValueError("RGM: нужны один процентный и один основной поток на дату.")
        payment = principal[0]["amount"]
        days = interest[0].get("accrual_days")
        if type(days) is not int or days <= previous_days or principal[0].get("accrual_days") != days:
            raise ValueError("RGM: некорректные накопленные дни начисления.")
        if previous_date and days - previous_days != (date.fromisoformat(day) - previous_date).days:
            raise ValueError("RGM: накопленные дни расходятся с датами графика.")
        if previous_date is None:
            anchor = date.fromisoformat(day) - timedelta(days=days)
            if not date.fromisoformat(deal["start_date"]) <= anchor <= date.fromisoformat(deal["as_of"]):
                raise ValueError("RGM: начало первого процентного периода вне допустимого интервала.")
        if payment < 0 or payment > opening + TOLERANCE:
            raise ValueError("RGM: погашение превышает остаток.")
        predicted = round(opening * rate * (days - previous_days) / 365, 6)
        opening -= payment
        if any(not math.isclose(row.get("balance_after", math.inf), opening, abs_tol=1e-6, rel_tol=0) for row in rows):
            raise ValueError("RGM: остаток после платежа не воспроизводится.")
        result.extend([{"payment_date": day, "flow_type": "interest", "amount": predicted},
                       {"payment_date": day, "flow_type": "principal", "amount": payment}])
        previous_days, previous_date = days, date.fromisoformat(day)
    if abs(opening) > 1e-6 or previous_date != date.fromisoformat(deal["maturity"]):
        raise ValueError("RGM: график не погашает весь остаток.")
    return result


def rebuild_issue(deal):
    if deal.get("annual_rate") is None:
        return "Неизвестна полная договорная ставка."
    if deal.get("team_rgm"):
        if deal["warning"]:
            return deal["warning"]
        try:
            predicted = rgm_cashflows(deal, deal["annual_rate"])
        except ValueError as exc:
            return str(exc)
        actual = {(row["payment_date"], row["flow_type"]): row["amount"] for row in deal["flows"]}
        if any(not math.isclose(row["amount"], actual[row["payment_date"], row["flow_type"]],
                                abs_tol=1e-6, rel_tol=0) for row in predicted):
            return "RGM: исходные проценты не воспроизводятся по ACT/365."
        return None
    if "rebuild" not in deal and "calendar" not in deal:
        return "Готовые потоки: пересчёт договорной ставки недоступен."
    expected, actual = defaultdict(list), defaultdict(list)
    for row in rebuild_schedule(deal, deal["annual_rate"]):
        for kind in ("principal", "interest", "prepayment"):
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
        grid = {market: {shift: discounted(rows, curve, market)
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
