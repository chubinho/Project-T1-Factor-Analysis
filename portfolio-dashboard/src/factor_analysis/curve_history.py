"""Базовые узлы команды 2 и перенос синтетических договоров по их графикам."""

import csv
import hashlib
import io
import json
import math
import random
import stat
from collections import defaultdict
from datetime import timedelta
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from .portfolio_data import TEAM_CONVENTION, check, iso, validate
from .sprint3 import payment_schedule
from .team_snapshots import archive_name


def read_curves(path):
    try:
        with ZipFile(path) as archive:
            members = set()
            for item in archive.infolist():
                key = str(archive_name(item.filename))
                check(key not in members and not stat.S_ISLNK(item.external_attr >> 16)
                      and not item.flag_bits & 1 and item.file_size <= 16_000_000, "ZIP", "недопустимая запись")
                members.add(key)
            check({"manifest.json", "SHA256SUMS.txt"} <= members, "ZIP", "нужны манифест и контрольные суммы")
            checksums = {}
            for line in archive.read("SHA256SUMS.txt").decode("utf-8-sig").splitlines():
                digest, name = line.split(maxsplit=1)
                check(name in members and name not in checksums, "ZIP", "ошибка списка SHA256")
                checksums[name] = digest

            def verified(name):
                check(name in checksums, "ZIP", "нет контрольной суммы")
                content = archive.read(name)
                check(hashlib.sha256(content).hexdigest() == checksums[name], name, "не совпадает SHA256")
                return content.decode("utf-8-sig")

            meta = json.loads(verified("manifest.json"))
            check(isinstance(meta, dict) and isinstance(meta.get("csv_file"), str)
                  and meta["csv_file"].endswith(".csv"), "ZIP", "не задан CSV кривых")
            source = verified(meta["csv_file"])
    except (BadZipFile, RuntimeError) as err:
        raise ValueError("Не удалось прочитать ZIP кривых") from err
    units = dict(currency="RUB", scenario="base", rate_unit="percent_per_annum", tenor_unit="years")
    check(all(meta.get(k) == v for k, v in units.items()), "manifest", "ожидаются RUB, base, проценты годовых, годы")
    groups = defaultdict(list)
    reader = csv.DictReader(io.StringIO(source))
    check(reader.fieldnames and len(set(reader.fieldnames)) == len(reader.fieldnames), "CSV", "повтор столбца")
    for n, row in enumerate(reader, 2):
        check(None not in row and None not in row.values(), f"CSV {n}", "неверная длина строки")
        day = iso(row["curve_date"], f"CSV {n}")
        check(row["currency_code"] == "RUB" and row["scenario"] == "base"
              and row["rate_unit"] == units["rate_unit"], f"CSV {n}", "неверная валюта, сценарий или единицы")
        groups[day].append(row)
    dates = sorted(groups)
    check(isinstance(meta.get("dates"), list) and all(isinstance(item, dict) for item in meta["dates"]),
          "manifest", "нет списка дат")
    index = {x["curve_date"]: x for x in meta["dates"]}
    check(2 <= len(dates) == meta["dates_count"] == len(index) == len(meta["dates"])
          and set(index) == set(map(str, dates)) and str(dates[0]) == meta["first_date"]
          and str(dates[-1]) == meta["last_date"] and sum(map(len, groups.values())) == meta["data_rows"],
          "manifest", "покрытие дат или строк не совпало")
    curves = []
    reference = None
    for day in dates:
        rows = sorted(groups[day], key=lambda r: int(r["bucket_no"]))
        expected = index[str(day)]
        check(len(rows) == meta["points_per_date"] == expected["points"] >= 2
              and [int(r["bucket_no"]) for r in rows] == list(range(1, len(rows)+1)), day, "пропуск или повтор узла")
        for key, field in (("curve_id","curve_id"), ("curve_revision","revision"), ("curve_run_id","curve_run_id")):
            check(all(r[key] == str(expected[field]) and r[key].isdigit() and int(r[key]) > 0 for r in rows),
                  day, f"расхождение {key}")
        terms = [float(r["tenor_years"]) for r in rows]
        rates = [float(r["rate_percent_per_annum"])/100 for r in rows]
        check(all(0 < x <= 100 for x in terms) and all(a < b for a,b in zip(terms, terms[1:]))
              and all(-1 <= x <= 1 for x in rates), day, "неверные сроки или ставки")
        for r in rows:
            signature = (terms, r["source"], r["curve_code"], r["methodology_code"],
                         r["methodology_version"], r["engine_version"])
            reference = reference or signature
            check(signature == reference, day, "изменилась сетка сроков или методика")
        curves.append(dict(as_of=str(day), currency="RUB", scenario_id="base",
                           curve_id=rows[0]["curve_id"], curve_version=rows[0]["curve_revision"],
                           curve_run_id=rows[0]["curve_run_id"], tenors=terms, rates=rates,
                           discount_factors=[math.exp(-t*r) for t,r in zip(terms, rates)]))
    return dates, curves, checksums[meta["csv_file"]]


def synthetic_book(dates, count, seed):
    """Каждый договор создаётся один раз. Первые два доходят до погашения в окне."""
    rng = random.Random(seed)
    for i in range(count):
        start = dates[0] - timedelta(days=rng.randrange(1, 28))
        months = rng.randint(6, 48)
        if i < 2:
            months = 1
            start = dates[0] - timedelta(days=19 - 12*i)
        elif i >= count - max(1, count//8):
            start = dates[rng.randrange(1, len(dates))]
        yield {"id": f"SIM-{i+1:03}", "start": str(start), "months": months,
               "amount": rng.randrange(100, 5001)*1000, "rate": rng.randint(500,1800)/10000,
               "type": ("ANN","RGM","SIMPLE","ANN","ANN")[i % 5]}


def build_history(path, count=40, seed=42):
    _, curves, digest = read_curves(path)
    return build_calendar(curves, count, seed, f"curve-path-{digest[:12]}", {"csv_sha256": digest})


def build_calendar(curves, count, seed, source_id, provenance):
    """Apply the upstream calendar to a single dated series of base curves."""
    check(1 <= count <= 250, "Размер", "от 1 до 250 договоров для автономного отчёта")
    dates = [iso(curve["as_of"], "Дата кривой") for curve in curves]
    check(len(dates) >= 2 and all(a < b for a, b in zip(dates, dates[1:])),
          "Кривые", "нужно не менее двух разных дат по возрастанию")
    terms = curves[0]["tenors"]
    check(all(curve["tenors"] == terms for curve in curves), "Кривые", "сетка сроков меняется между датами")
    manifest = dict(dataset_id=f"{source_id}-{count}-{seed}", schema_version=1,
                    source="synthetic", generator_version="calendar-v1", seed=seed, currency="RUB",
                    convention=TEAM_CONVENTION, curve_history={**provenance, "points": len(terms),
                    "count": count, "origin": "Команда 2 · RUB base", "states": "Синтетические договоры команды 3"},
                    valuation_dates=[dict(as_of=str(d), complete=True) for d in dates])
    deals, flows = [], []
    for loan in synthetic_book(dates, count, seed):
        config = dict(valuation_date=loan["start"], term_months=loan["months"], annual_rate_pct=loan["rate"]*100,
                      amount=loan["amount"], rate_type="fixed")
        schedule = payment_schedule(config, loan["type"], "ACT/365", 0)
        for day in dates:
            current = str(day)
            if current < loan["start"]:
                continue
            future = [p for p in schedule if p["payment_date"] > current]
            paid = len(schedule)-len(future)
            opening = schedule[paid-1]["closing"] if paid else loan["amount"]
            deal = dict(as_of=current, deal_id=loan["id"], status="active" if future else "closed",
                        currency="RUB", outstanding=opening, annual_rate=loan["rate"], rate_type="fixed",
                        payment_type=loan["type"], maturity=schedule[-1]["payment_date"])
            if future:
                deal["calendar"] = dict(initial=config, paid=paid)
            deals.append(deal)
            for payment in future:
                due = payment["payment_date"]
                for kind in ("principal","interest"):
                    if payment[kind]:
                        flows.append(dict(as_of=current, deal_id=loan["id"], currency="RUB", payment_date=due,
                                          flow_type=kind, amount=payment[kind], flow_id=f"{due}/{kind}"))
    return validate(dict(manifest=manifest, deals=deals, flows=flows, curves=curves), "Календарь")


def curve_attribution(a, b, comparison):
    """Распределение эффекта кривой с теми же весами, что и при линейной интерполяции DF."""
    from bisect import bisect_right
    sign = 1
    if a["date"] > b["date"]:
        a, b = b, a
        sign = -1
    terms = a["curve"]["tenors"]
    weights = [0.0]*len(terms)
    end = iso(b["date"], "B")
    for item in comparison["deals"]:
        if item["status"] != "common":
            continue
        for flow in a["deals"][item["deal_id"]]["flows"]:
            t = (iso(flow["payment_date"], "платёж") - end).days / 365
            if t <= 0:
                continue
            right = bisect_right(terms, t)
            if right == 0 or right == len(terms):
                weights[0 if right == 0 else -1] += flow["amount"]
            else:
                share = (t-terms[right-1]) / (terms[right]-terms[right-1])
                weights[right] += flow["amount"]*share
                weights[right-1] += flow["amount"]*(1-share)
    effects = [sign*w*(y-x) for w,x,y in zip(weights, a["curve"]["discount_factors"],
                                              b["curve"]["discount_factors"])]
    check(abs(math.fsum(effects)-comparison["components"]["curve"]) <= .01, "Кривая", "нарушен баланс узлов")
    return effects
