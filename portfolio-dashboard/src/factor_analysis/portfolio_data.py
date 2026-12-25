"""Контракт демонабора и импорта локальных срезов портфеля."""

import hashlib
import json
import random
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .sprint3 import DAY_COUNTS, PAYMENT_TYPES, payment_dates, payment_schedule
from .workbook import round_money

CONVENTION = {"tenor_unit": "years", "rate_unit": "decimal", "compounding": "continuous",
              "day_count": "ACT/365", "interpolation": "linear_flat_edges", "flows": "strictly_future"}
TEAM_CONVENTION = {**CONVENTION, "interpolation": "linear_df_flat_edges", "df_unit": "factor"}
FLOW_TYPES = ("principal", "interest", "prepayment", "subsidy")


@dataclass
class Dataset:
    manifest: dict
    deals: dict
    flows: dict
    curves: dict

    @property
    def dates(self):
        return list(self.manifest["valuation_dates"])


def dataset_payload(dataset):
    """Serialize a validated dataset for upload or replay."""
    return {
        "manifest": {**dataset.manifest, "valuation_dates": [
            {"as_of": str(day), "complete": complete}
            for day, complete in dataset.manifest["valuation_dates"].items()
        ]},
        "deals": [deal for group in dataset.deals.values() for deal in group.values()],
        "flows": [flow for group in dataset.flows.values() for flow in group],
        "curves": list(dataset.curves.values()),
    }


def check(condition, location, message):
    if not condition:
        raise ValueError(f"{location}: {message}")


def iso(value, location):
    try:
        result = date.fromisoformat(value)
        if result.isoformat() == value:
            return result
    except (TypeError, ValueError):
        pass
    raise ValueError(f"{location}: нужна дата ISO YYYY-MM-DD")


def number(value, lower, upper, location):
    check(type(value) in (int, float) and lower <= value <= upper, location,
          f"нужно конечное число от {lower} до {upper}")
    return value


def identifier(value, location):
    check(isinstance(value, str) and value == value.strip() and 0 < len(value) <= 120
          and value.isprintable(), location, "нужна непустая строка без пробелов по краям")
    return value


def fields(row, required, location):
    check(isinstance(row, dict), location, "нужен объект JSON")
    missing = set(required.split()) - row.keys()
    check(not missing, location, f"пропущены поля: {', '.join(sorted(missing))}")


def records(raw, key, required, source):
    rows = raw[key]
    check(isinstance(rows, list), f"{source}/{key}", "нужен массив объектов")
    for index, row in enumerate(rows, 1):
        location = f"{source}/{key}, запись {index}"
        fields(row, required, location)
        yield row, location


def validate(raw, source):
    fields(raw, "manifest deals flows curves", source)
    manifest = raw["manifest"]
    where = f"{source}/manifest"
    fields(manifest, "dataset_id schema_version source currency valuation_dates convention", where)
    identifier(manifest["dataset_id"], f"{where}/dataset_id")
    check(manifest["source"] in ("synthetic", "external"), f"{where}/source", "synthetic или external")
    check(type(manifest["schema_version"]) is int and manifest["schema_version"] == 1
          and manifest["currency"] == "RUB", where, "поддерживаются schema_version=1 и RUB")
    check(manifest["convention"] in (CONVENTION, TEAM_CONVENTION), f"{where}/convention",
          "ожидается ACT/365 с линейной интерполяцией ставки или DF и отсечением будущих потоков")
    if manifest["source"] == "synthetic":
        fields(manifest, "generator_version seed", where)
        identifier(manifest["generator_version"], f"{where}/generator_version")
        check(type(manifest["seed"]) is int, f"{where}/seed", "нужно целое число")
    dates = {}
    check(isinstance(manifest["valuation_dates"], list) and manifest["valuation_dates"],
          f"{where}/valuation_dates", "нужен хотя бы один срез")
    for item in manifest["valuation_dates"]:
        fields(item, "as_of complete", f"{where}/valuation_dates")
        day = iso(item["as_of"], f"{where}/as_of")
        check(day not in dates and type(item["complete"]) is bool, f"{where}/{day}",
              "дата должна быть уникальной, complete — true или false")
        dates[day] = item["complete"]
    deals = {day: {} for day in sorted(dates)}
    flows = defaultdict(list)
    curves = {}
    for row, where in records(raw, "deals",
                               "as_of deal_id status currency outstanding rate_type annual_rate maturity payment_type",
                               source):
        day = iso(row["as_of"], f"{where}/as_of")
        key = identifier(row["deal_id"], f"{where}/deal_id")
        where += f" ({day}, {key})"
        check(day in dates, where, "as_of отсутствует в манифесте")
        check(key not in deals[day], where, "дубликат ключа (as_of, deal_id)")
        check(row["currency"] == "RUB", f"{where}/currency", "поддерживается RUB")
        check(row["status"] in ("active", "closed"), f"{where}/status", "active или closed")
        check(row["rate_type"] in ("fixed", "floating"), f"{where}/rate_type", "fixed или floating")
        check(row["payment_type"] in (*PAYMENT_TYPES, "external"), f"{where}/payment_type",
              "ANN, RGM, SIMPLE или external")
        maturity = iso(row["maturity"], f"{where}/maturity")
        number(row["outstanding"], 0, 10**12, f"{where}/outstanding")
        if row["annual_rate"] is not None:
            number(row["annual_rate"], 0, 1, f"{where}/annual_rate")
        if "calendar" in row:
            check(source == "Календарь", where, "поле calendar зарезервировано для встроенного генератора")
        if "rebuild" in row:
            rebuild = row["rebuild"]
            fields(rebuild, "day_count term_months", f"{where}/rebuild")
            term = rebuild["term_months"]
            check(row["status"] == "active" and row["rate_type"] == "fixed" and row["annual_rate"] is not None
                  and row["payment_type"] in PAYMENT_TYPES and rebuild["day_count"] in tuple(DAY_COUNTS)
                  and type(term) is int and 1 <= term <= 360 and day.year <= 9950,
                  f"{where}/rebuild", "нужен активный фиксированный договор с ANN/RGM/SIMPLE, базой дней и сроком 1–360")
            if "first_prepayment_share" in rebuild:
                check(row["payment_type"] == "RGM" and term > 1, where,
                      "досрочное погашение моделируется для RGM с двумя и более платежами")
                number(rebuild["first_prepayment_share"], 0, 1, f"{where}/first_prepayment_share")
            check(payment_dates(day, term)[-1] == maturity, f"{where}/rebuild", "срок расходится с maturity")
        if row["status"] == "closed":
            check(row["outstanding"] == 0, f"{where}/outstanding", "закрытая сделка должна иметь нулевой остаток")
        deals[day][key] = row
    seen = set()
    for row, where in records(raw, "flows", "as_of deal_id flow_id payment_date flow_type amount currency", source):
        day = iso(row["as_of"], f"{where}/as_of")
        deal_id = identifier(row["deal_id"], f"{where}/deal_id")
        flow_id = identifier(row["flow_id"], f"{where}/flow_id")
        where += f" ({day}, {deal_id}, {flow_id})"
        check(deal_id in deals.get(day, {}), where, "нет сделки с таким (as_of, deal_id)")
        key = day, deal_id, flow_id
        check(key not in seen, where, "дубликат ключа (as_of, deal_id, flow_id)")
        seen.add(key)
        check(row["currency"] == "RUB", f"{where}/currency", "поддерживается RUB")
        check(row["flow_type"] in FLOW_TYPES, f"{where}/flow_type", f"ожидаются {', '.join(FLOW_TYPES)}")
        due = iso(row["payment_date"], f"{where}/payment_date")
        number(row["amount"], -10**12, 10**12, f"{where}/amount")
        if "is_placeholder" in row:
            check(type(row["is_placeholder"]) is bool and row["flow_type"] == "prepayment",
                  f"{where}/is_placeholder", "логическое поле поддерживается только для досрочного погашения")
        if due > day:
            check((due - day).days <= 36525, f"{where}/payment_date", "горизонт потоков не более 100 лет")
            check(deals[day][deal_id]["status"] == "active", where, "у закрытой сделки есть будущий поток")
        flows[day, deal_id].append(row)
    for row, where in records(raw, "curves", "as_of curve_id curve_version currency scenario_id tenors rates", source):
        day = iso(row["as_of"], f"{where}/as_of")
        identifier(row["curve_id"], f"{where}/curve_id")
        identifier(row["curve_version"], f"{where}/curve_version")
        check(day in dates and day not in curves, where, "нужна одна базовая кривая на дату из манифеста")
        check(row["currency"] == "RUB" and row["scenario_id"] == "base", where, "ожидается RUB/base")
        tenors, rates = row["tenors"], row["rates"]
        check(isinstance(tenors, list) and isinstance(rates, list) and len(tenors) == len(rates) > 0,
              where, "tenors и rates должны быть непустыми массивами одинаковой длины")
        for index, (term, rate) in enumerate(zip(tenors, rates)):
            number(term, 0.001, 100, f"{where}/tenors[{index}]")
            number(rate, -1, 1, f"{where}/rates[{index}]")
        check(all(a < b for a, b in zip(tenors, tenors[1:])), where, "сроки должны строго возрастать")
        if manifest["convention"] == TEAM_CONVENTION:
            factors = row.get("discount_factors")
            check(isinstance(factors, list) and len(factors) == len(tenors), where,
                  "DF должны соответствовать узлам кривой")
            for index, factor in enumerate(factors):
                number(factor, 1e-100, 1e100, f"{where}/discount_factors[{index}]")
        else:
            check("discount_factors" not in row, where, "для DF нужна конвенция linear_df_flat_edges")
        curves[day] = row
    check(set(curves) == set(dates), f"{source}/curves",
          f"нет базовой кривой для: {', '.join(str(day) for day in sorted(dates.keys() - curves.keys()))}")
    return Dataset({**manifest, "valuation_dates": dict(sorted(dates.items()))}, deals, dict(flows), curves)


def load_dataset(path):
    path = Path(path)
    try:
        data = path.read_bytes()
        raw = json.loads(data)
    except (UnicodeError, ValueError) as exc:
        raise ValueError(f"{path}: некорректный JSON ({exc})") from exc
    dataset = validate(raw, str(path))
    dataset.manifest.update(input_file=path.name, input_sha256=hashlib.sha256(data).hexdigest())
    return dataset


def rebuild_schedule(deal, annual_rate):
    if "calendar" in deal:
        calendar = deal["calendar"]
        initial, paid = calendar["initial"], calendar["paid"]
        if annual_rate == deal["annual_rate"]:
            return payment_schedule(initial, deal["payment_type"], "ACT/365", 0)[paid:]
        start = date.fromisoformat(initial["valuation_date"])
        dates = payment_dates(start, initial["term_months"])
        anchor = dates[paid-1] if paid else start
        config = {**initial, "valuation_date": str(anchor), "amount": deal["outstanding"],
                  "annual_rate_pct": annual_rate*100}
        step = round_money(initial["amount"])/len(dates)
        return payment_schedule(config, deal["payment_type"], "ACT/365", 0,
                                remaining=dates[paid:], principal_step=step)
    setup = deal["rebuild"]
    raw = {"valuation_date": deal["as_of"], "term_months": setup["term_months"],
           "annual_rate_pct": annual_rate * 100, "amount": deal["outstanding"], "rate_type": "fixed"}
    rows = payment_schedule(raw, deal["payment_type"], setup["day_count"], 0)
    share = setup.get("first_prepayment_share", 0)
    if not share:
        return rows
    # Re-amortize the reduced balance on the original dates, also for contract shocks.
    first = rows[0]
    extra = round_money(first["closing"] * share)
    first["prepayment"] = float(extra)
    first["payment"] = float(round_money(first["payment"]) + extra)
    first["closing"] = float(round_money(first["closing"]) - extra)
    remaining = [date.fromisoformat(row["payment_date"]) for row in rows[1:]]
    tail = {**raw, "valuation_date": first["payment_date"], "amount": first["closing"],
            "term_months": len(remaining)}
    return [first, *payment_schedule(tail, deal["payment_type"], setup["day_count"], 0,
                                     remaining=remaining)]


def demo_raw(seed=1206, small=False, *, prepayment_share=0):
    rng = random.Random(seed)
    dates = [date(2026, 8, 10), date(2026, 9, 10)] if small else payment_dates(date(2026, 3, 10), 9)
    manifest = {"dataset_id": "t1-portfolio-example-v1" if small else "t1-portfolio-demo-v1",
                "source": "synthetic", "schema_version": 1, "generator_version": "portfolio-v1",
                "seed": seed, "currency": "RUB", "convention": CONVENTION,
                "valuation_dates": [{"as_of": day.isoformat(), "complete": True} for day in dates]}
    deals, flows, curves = [], [], []
    count = 4 if small else 51
    for index in range(count):
        join = index % 4 if not small and index >= 35 else 0
        if small and index == 3:
            join = 1
        if not small and index == count - 1:
            join = len(dates) - 1
        close = len(dates) - 1 if index == 0 else None
        if not small and 1 <= index <= 6:
            close = 2 + index
        term = rng.randint(8, 27) if not small else 4 + index
        term = max(term, len(dates) - join + 2)
        maturity = payment_dates(dates[join], term)[-1].isoformat()
        balance = rng.randrange(300_000, 3_000_000, 1000)
        rate = rng.uniform(.085, .19)
        payment_type = ("ANN", "RGM", "SIMPLE")[index % 3]
        for offset in range(join, len(dates)):
            as_of = dates[offset].isoformat()
            closed = close is not None and offset >= close
            if offset > join and (index + offset) % 4 == 0:
                rate = min(.24, max(.05, rate + rng.uniform(-.021, .025)))
            deal = {"as_of": as_of, "deal_id": f"SYN-{index + 1:03d}", "status": "closed" if closed else "active",
                    "currency": "RUB", "outstanding": 0 if closed else balance, "rate_type": "fixed",
                    "annual_rate": rate, "maturity": maturity, "payment_type": payment_type}
            deals.append(deal)
            if closed:
                continue
            deal["rebuild"] = {"day_count": "ACT/365", "term_months": term - (offset - join)}
            if prepayment_share and payment_type == "RGM" and offset == join:
                deal["rebuild"]["first_prepayment_share"] = prepayment_share
            rows = rebuild_schedule(deal, rate)
            for payment in rows:
                for kind in ("principal", "interest", "prepayment"):
                    if payment[kind]:
                        due = payment["payment_date"]
                        flows.append({"as_of": as_of, "deal_id": deal["deal_id"], "flow_id": f"{due}/{kind}",
                                      "payment_date": due, "flow_type": kind, "amount": payment[kind], "currency": "RUB"})
            balance = rows[0]["closing"]
    for index, day in enumerate(dates):
        base = .126 + (.002, -.003, .005, .006, -.007, -.006, .004, .001, -.003)[index]
        slope = (0, .003, -.002, -.004, .004, .002, -.003, .005, -.002)[index]
        curves.append({"as_of": day.isoformat(), "curve_id": "RUB-DEMO", "curve_version": f"demo-v1/{day}",
                       "currency": "RUB", "scenario_id": "base", "tenors": [.25, .5, 1, 2, 5],
                       "rates": [round(base + x + slope * weight, 8)
                                 for x, weight in zip((.004, .001, 0, -.006, -.014), (1, .6, .2, -.3, -1))]})
    return {"manifest": manifest, "deals": deals, "flows": flows, "curves": curves}
