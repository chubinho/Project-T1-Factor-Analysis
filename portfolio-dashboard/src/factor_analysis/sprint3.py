"""Учебный расчёт денежных потоков и локальный дашборд третьего спринта."""

import csv
import hashlib
import json
import math
import random
from bisect import bisect_left
from calendar import monthrange
from datetime import date
from decimal import Decimal
from pathlib import Path

from .report import write_json
from .scenarios import scenario_summary
from .workbook import read_workbook, round_money

PAYMENT_TYPES = {"ANN": "Аннуитетный", "RGM": "Дифференцированный", "SIMPLE": "Тело в конце срока"}
DAY_COUNTS = {"ACT/365": 365, "ACT/360": 360}
SCENARIOS = {
    "parallel_up": (36, "Параллельный рост"),
    "parallel_down": (39, "Параллельное снижение"),
    "steepener": (42, "Увеличение наклона"),
    "flattener": (45, "Уменьшение наклона"),
    "short_up": (48, "Рост коротких ставок"),
    "short_down": (51, "Снижение коротких ставок"),
}
FLOW_FIELDS = ("principal", "interest", "prepayment", "subsidy")


def read_irrbb(path):
    sheet = read_workbook(path).get("IRRBB")
    if sheet is None:
        raise ValueError("В книге кривых нужен лист IRRBB.")
    columns = "BCDEFGHIJKLMNOPQRST"

    def numbers(row):
        values = [sheet.get(f"{col}{row}", {}).get("value") for col in columns]
        if any(not isinstance(value, (int, float)) or not math.isfinite(value) for value in values):
            raise ValueError(f"IRRBB!B{row}:T{row}: нужны сохранённые числовые значения Excel.")
        return values

    tenors = numbers(25)
    if tenors[0] <= 0 or any(b <= a for a, b in zip(tenors, tenors[1:])):
        raise ValueError("Сроки кривой должны быть положительными и строго возрастать.")
    base = numbers(30)
    floors = numbers(29)
    scenarios = {key: {"label": label, "rates": numbers(row), "kind": "irrbb"}
                 for key, (row, label) in SCENARIOS.items()}
    for key, shift_row in zip(scenarios, range(35, 51, 3)):
        shifts = numbers(shift_row)
        for rate, stress, shift, floor in zip(base, scenarios[key]["rates"], shifts, floors):
            expected = max(rate + shift, min(rate, floor)) if shift < 0 else rate + shift
            if not math.isclose(stress, expected, rel_tol=0, abs_tol=1e-9):
                raise ValueError(f"Ставки {key} расходятся со сдвигами в книге.")
    return {"source": Path(path).name, "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest(),
            "tenors": tenors, "base": base, "scenarios": scenarios, "market_date": None}


def generate_deals(config):
    if not isinstance(config, dict):
        raise ValueError("Настройки генератора должны быть объектом JSON.")
    amount_min, amount_max = config["amount_rub"]
    rate_min, rate_max = config["annual_rate_pct"]
    count, seed = config["count"], config["seed"]
    if type(count) is not int or not 1 <= count <= 200 or type(seed) is not int:
        raise ValueError("Нужны целые count от 1 до 200 и seed.")
    if any(type(amount) is not int for amount in (amount_min, amount_max)) or not 100 <= amount_min <= amount_max <= 10**10:
        raise ValueError("Задайте целый диапазон сумм от 100 до 10 млрд руб.")
    if any(type(rate) not in {int, float} for rate in (rate_min, rate_max)) or not 0 <= rate_min <= rate_max <= 100:
        raise ValueError("Задайте диапазон годовых ставок в пределах 0–100%.")
    if not isinstance(config["valuation_date"], str):
        raise ValueError("Дата оценки должна быть строкой ГГГГ-ММ-ДД.")
    valuation = date.fromisoformat(config["valuation_date"])
    if not 1900 <= valuation.year <= 9950:
        raise ValueError("Укажите дату оценки между 1900 и 9950 годом.")
    weight_groups = {}
    for name, supported in (("term_months", None), ("payment_types", PAYMENT_TYPES),
                            ("rate_types", {"fixed", "floating"}), ("day_counts", DAY_COUNTS)):
        weights = config[name]
        if not isinstance(weights, dict) or not weights:
            raise ValueError(f"{name}: нужна непустая карта весов.")
        keys = list(weights)
        if name == "term_months":
            valid = all(key.isdecimal() and 1 <= int(key) <= 360 for key in keys)
        else:
            valid = set(keys) <= set(supported)
        if not valid:
            raise ValueError(f"{name}: есть неподдерживаемый вариант.")
        values = list(weights.values())
        if any(type(v) not in {int, float} or not math.isfinite(v) or v < 0 for v in values) or not sum(values):
            raise ValueError(f"{name}: нужны конечные неотрицательные веса с положительной суммой.")
        if not math.isfinite(sum(values)):
            raise ValueError(f"{name}: сумма весов вне диапазона.")
        weight_groups[name] = (keys, values)

    rng = random.Random(seed)
    deals = []
    for i in range(1, count + 1):
        choices = {name: rng.choices(keys, weights=weights)[0] for name, (keys, weights) in weight_groups.items()}
        deals.append({"deal_id": f"SYN-{i:03d}", "currency": "RUB", "valuation_date": valuation.isoformat(),
                      "amount": rng.randint(amount_min, amount_max), "term_months": int(choices["term_months"]),
                      "payment_type": choices["payment_types"], "rate_type": choices["rate_types"],
                      "day_count": choices["day_counts"], "annual_rate_pct": round(rng.uniform(rate_min, rate_max), 4)})
    return deals


def payment_dates(start, count):
    dates = []
    for offset in range(1, count + 1):
        year, month = divmod(start.year * 12 + start.month - 1 + offset, 12)
        dates.append(date(year, month + 1, min(start.day, monthrange(year, month + 1)[1])))
    return dates


def payment_schedule(deal, payment_type, day_count, floating_reset_pp, *, remaining=None, principal_step=None):
    start = date.fromisoformat(deal["valuation_date"])
    dates = payment_dates(start, deal["term_months"])
    if remaining is not None:
        dates = remaining
    periods = [(end - begin).days for begin, end in zip([start, *dates[:-1]], dates)]
    annual_rate = Decimal(str(deal["annual_rate_pct"]))
    reset_pp = Decimal(str(floating_reset_pp))
    denominator = Decimal(DAY_COUNTS[day_count] * 100)
    balance = initial = round_money(deal["amount"])
    equal_principal = round_money(initial / len(dates)) if principal_step is None else round_money(principal_step)
    floating = deal["rate_type"] == "floating"
    rows = []
    level_payment = Decimal(0)
    for index, (due, days) in enumerate(zip(dates, periods)):
        rate = max(Decimal(0), annual_rate + reset_pp) if floating and index >= 3 else annual_rate
        interest = round_money(balance * rate * days / denominator)
        if index == len(dates) - 1:
            principal = balance
        elif payment_type == "SIMPLE":
            principal = Decimal(0)
        elif payment_type == "RGM":
            principal = min(equal_principal, balance)
        else:
            if index == 0 or (floating and index == 3):
                factor = Decimal(1)
                annuity_factor = Decimal(0)
                for remaining_days in periods[index:]:
                    factor /= 1 + rate * remaining_days / denominator
                    annuity_factor += factor
                level_payment = round_money(balance / annuity_factor)
            principal = max(Decimal(0), min(level_payment - interest, balance))
        balance -= principal
        rows.append({"payment_date": due.isoformat(), "days": days, "rate_pct": float(rate),
                     "principal": float(principal), "interest": float(interest), "closing": float(balance),
                     "prepayment": 0.0, "subsidy": 0.0, "payment": float(principal + interest)})
    return rows


def import_team1(path, valuation_date):
    source = {}
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"deal_id", "currency", "payment_date", "principal", "interest"}
        allowed = required | {"prepayment", "subsidy"}
        fields = reader.fieldnames or []
        if not required <= set(fields) <= allowed or len(fields) != len(set(fields)):
            raise ValueError("CSV команды 1: ожидаются уникальные поля deal_id, currency, payment_date, principal, interest и опциональные prepayment, subsidy.")
        for line, record in enumerate(reader, 2):
            if None in record or any(value is None for value in record.values()):
                raise ValueError(f"CSV команды 1, строка {line}: число полей отличается от заголовка.")
            deal_id = record["deal_id"].strip()
            due = date.fromisoformat(record["payment_date"])
            if not deal_id or record["currency"] != "RUB" or due <= valuation_date:
                raise ValueError(f"CSV команды 1, строка {line}: нужны ID, RUB и дата платежа позже даты оценки.")
            amounts = {key: Decimal(record.get(key) or "0") for key in FLOW_FIELDS}
            if any(not amounts[k].is_finite() or not 0 <= amounts[k] <= 10**12 or
                   amounts[k] != round_money(amounts[k]) for k in amounts):
                raise ValueError(f"CSV команды 1, строка {line}: ожидаются неотрицательные суммы с точностью до копеек.")
            if not record["principal"] or not record["interest"]:
                raise ValueError(f"CSV команды 1, строка {line}: заполните principal и interest, включая нулевые значения.")
            row = {key: float(value) for key, value in amounts.items()}
            row.update(payment_date=due.isoformat(), payment=float(sum(amounts.values())))
            payments = source.setdefault(deal_id, {})
            if due in payments:
                raise ValueError(f"CSV команды 1, строка {line}: повтор платежа по сделке и дате.")
            payments[due] = row
    if not source:
        raise ValueError("CSV команды 1 не содержит платежей.")
    return {key: [rows[due] for due in sorted(rows)] for key, rows in source.items()}


def rate_at(tenors, rates, years):
    right = bisect_left(tenors, years)
    if right == 0:
        return rates[0]
    if right == len(tenors):
        return rates[-1]
    fraction = (years - tenors[right - 1]) / (tenors[right] - tenors[right - 1])
    return rates[right - 1] + fraction * (rates[right] - rates[right - 1])


def discounted_cashflows(dated, tenors, rates):
    return math.fsum(amount * math.exp(-rate_at(tenors, rates, years) * years)
                     for years, amount in dated)


def value_cashflows(rows, curve, valuation_date):
    dated = [((date.fromisoformat(row["payment_date"]) - valuation_date).days / 365, row["payment"])
             for row in rows]
    if not dated or any(years <= 0 for years, _ in dated):
        raise ValueError("Для оценки нужны будущие потоки.")

    def present_value(rates):
        return discounted_cashflows(dated, curve["tenors"], [rate / 100 for rate in rates])

    base = present_value(curve["base"])
    stress = {key: present_value(item["rates"]) for key, item in curve["scenarios"].items()}
    summaries = scenario_summary(base, stress)
    return {"pv_base": base, "pv_stress": stress, "dpv": summaries["dnpv"],
            "worst_irrbb_dpv": min(summaries["dnpv"][key] for key in SCENARIOS),
            "total_interest": float(sum(Decimal(str(row["interest"])) for row in rows)),
            "rows": rows}


def build_dashboard(curve_path, config_path, out, team1_path=None, team1_example_path=None):
    config = json.loads(Path(config_path).read_text(encoding="utf-8"))
    deals = generate_deals(config)
    valuation = date.fromisoformat(config["valuation_date"])
    curve = read_irrbb(curve_path)
    key_shock = config.get("key_rate_shock_pp")
    if key_shock is not None:
        if type(key_shock) not in {int, float} or not math.isfinite(key_shock) or abs(key_shock) > 30:
            raise ValueError("Учебный шок ключевой ставки задаётся в пределах ±30 п.п.")
        curve["scenarios"]["key_rate_demo"] = {
            "label": "Ключевая ставка · учебный шок", "kind": "synthetic", "key_rate_shock_pp": key_shock,
            "rates": [rate + key_shock for rate in curve["base"]],
        }
    reset = config.get("floating_reset_pp", 0.5)
    if type(reset) not in {int, float} or not math.isfinite(reset) or abs(reset) > 30:
        raise ValueError("Учебный пересмотр плавающей ставки задаётся в пределах ±30 п.п.")
    results = []
    for deal in deals:
        variants = {}
        for payment_type in PAYMENT_TYPES:
            for day_count in DAY_COUNTS:
                rows = payment_schedule(deal, payment_type, day_count, reset)
                variants[f"{payment_type}|{day_count}"] = value_cashflows(rows, curve, valuation)
        results.append({**deal, "origin": "synthetic", "variants": variants})

    sources = ((team1_path, "team1"), (team1_example_path, "example"))
    for source, origin in sources:
        if source is None:
            continue
        for deal_id, rows in import_team1(source, valuation).items():
            results.append({"deal_id": deal_id, "currency": "RUB", "valuation_date": valuation.isoformat(),
                            "origin": origin, "variants": {"imported": value_cashflows(rows, curve, valuation)}})

    directory = Path(out)
    targets = [directory / name for name in ("index.html", "deals.csv", "analysis.json")]
    inputs = {Path(item).resolve() for item in (curve_path, config_path, team1_path, team1_example_path)
              if item is not None}
    if inputs & {target.resolve() for target in targets}:
        raise ValueError("Путь выгрузки совпадает с исходным файлом.")
    directory.mkdir(parents=True, exist_ok=True)
    metadata = {key: config[key] for key in ("valuation_date", "count", "seed")}
    payload = {"curve": curve, "deals": results, "config": metadata, "floating_reset_pp": reset,
               "payment_types": PAYMENT_TYPES, "day_counts": DAY_COUNTS}
    json_for_html = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    json_for_html = json_for_html.replace("<", "\\u003c").replace("&", "\\u0026")
    template = Path(__file__).with_name("sprint3_dashboard.html").read_text(encoding="utf-8")
    targets[0].write_text(template.replace("__SPRINT3_PAYLOAD__", json_for_html, 1), encoding="utf-8")
    with targets[1].open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(deals[0]))
        writer.writeheader()
        writer.writerows(deals)
    write_json(targets[2], payload)
    return targets[0]
