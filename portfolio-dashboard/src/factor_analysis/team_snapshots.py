"""Импорт локальных результатов Compose команд 1 и 2. Только чтение данных."""
import csv
import hashlib
import json
import math
import re
import shutil
import stat
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from uuid import UUID
from zipfile import ZipFile, BadZipFile

from .portfolio import TOLERANCE, discount_factor
from .portfolio_data import TEAM_CONVENTION, check, fields, iso, number, validate

CURVE_TENOR_TOLERANCE = 1e-5  # float32 в Parquet, decimal в CSV
CURVE_FACTOR_TOLERANCE = 1e-6
FLOW_TYPES = {"principal": "principal", "close": "principal", "interest": "interest",
              "prepayment": "prepayment", "subsidy": "subsidy"}


def safe_id(value, where):
    check(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,120}", value), where,
          "ожидается идентификатор без URL и пробелов")
    return value


def uuid_id(value, where):
    try:
        check(str(UUID(value)) == value, where, "ожидается UUID")
    except (ValueError, TypeError, AttributeError):
        raise ValueError(f"{where}: ожидается UUID") from None
    return value


def epoch_date(value, where):
    check(type(value) is int, where, "ожидаются секунды unix UTC (int)")
    try:
        stamp = datetime.fromtimestamp(value, timezone.utc)
    except (ValueError, OSError, OverflowError):
        raise ValueError(f"{where}: недопустимая дата") from None
    check(not (stamp.hour or stamp.minute or stamp.second), where, "ожидается полночь UTC")
    return stamp.date()


def read_parquet(path, required):
    try:
        import pyarrow.parquet as pq
    except ImportError:
        raise ValueError("Для импорта Parquet установите дополнительную зависимость: pip install '.[team]'") from None
    try:
        table = pq.ParquetFile(path).read()
    except (OSError, ValueError, RuntimeError) as exc:
        raise ValueError(f"{path}: не удалось прочитать Parquet ({type(exc).__name__})") from None
    missing = set(required.split()) - set(table.column_names)
    check(not missing, str(path), f"нет колонок: {', '.join(sorted(missing))}")
    return table.to_pylist()


def load_curve(path, metadata_path, day):
    rows = read_parquet(path, "bucket_id tenor_years scenario_code df")
    with Path(metadata_path).open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        required = {"curve_date", "currency", "tenor_years", "rate_percent_per_annum", "curve_id", "revision"}
        check(required <= set(reader.fieldnames or []), str(metadata_path), "нет обязательных колонок метаданных Team 2")
        meta = list(reader)
    where = str(metadata_path)
    check(bool(meta), where, "нет узлов кривой Team 2")
    check(all(row["curve_date"] == day.isoformat() and row["currency"] == "RUB" for row in meta),
          where, "дата/валюта кривой Team 2 расходится со срезом (нужны дата оценки и RUB)")
    identifiers = {(safe_id(row["curve_id"], where), safe_id(row["revision"], where)) for row in meta}
    check(len(identifiers) == 1, where, "смешаны ID/версии кривой")
    curve_id, revision = next(iter(identifiers))
    for row in rows:
        safe_id(row["scenario_code"], str(path))
    base = [row for row in rows if row["scenario_code"] == "base"]
    check(bool(base), str(path), "нет базового сценария base")
    for row in base:
        number(row["tenor_years"], .001, 100, str(path))
        check(type(row["bucket_id"]) is int and row["bucket_id"] > 0, str(path), "некорректный bucket_id")
    check(len({row["bucket_id"] for row in base}) == len(base), str(path), "дубликат bucket_id")
    base.sort(key=lambda row: row["tenor_years"])
    meta.sort(key=lambda row: float(row["tenor_years"]))
    check(len(base) == len(meta), where, "число базовых узлов Parquet и CSV различается")
    tenors, rates, factors, errors = [], [], [], []
    for actual, expected in zip(base, meta):
        term = actual["tenor_years"]
        external_term = float(expected["tenor_years"])
        rate = float(expected["rate_percent_per_annum"]) / 100
        number(external_term, .001, 100, where)
        number(rate, -1, 1, where)
        check(abs(term-external_term) <= CURVE_TENOR_TOLERANCE, where, "сроки узлов не совпадают")
        # Фактический DF из прогона хранится в процентах. CSV служит проверкой единиц и версии.
        factor = number(actual["df"], 1e-98, 1e102, str(path)) / 100
        expected_factor = math.exp(-rate * external_term)
        relative_error = abs(factor / expected_factor - 1)
        check(relative_error <= CURVE_FACTOR_TOLERANCE, where,
              "DF из прогона не соответствует exp(-rate_pct/100 * tenor) × 100; проверьте масштаб/версию")
        tenors.append(term)
        factors.append(factor)
        rates.append(rate)
        errors.append(relative_error)
    check(all(a < b for a, b in zip(tenors, tenors[1:])), where, "сроки узлов не уникальны")
    return {"as_of": day.isoformat(), "curve_id": curve_id, "curve_version": revision,
            "currency": "RUB", "scenario_id": "base", "tenors": tenors, "rates": rates,
            "discount_factors": factors}, {"curve_id": curve_id, "curve_version": revision,
                                         "base_nodes": len(base), "ignored_scenario_nodes": len(rows)-len(base),
                                         "df_scale": 100, "max_node_relative_error": max(errors),
                                         "version_source": "CSV команды 2; DF сверены по всем узлам"}


def projection(root, kind, expected_run):
    required = "run_id batch_id task_id deal_id date type amount balance_after days"
    if kind == "pv_projection":
        required += " pv scenario_code"
    records = []
    paths = sorted((root / kind).rglob("*.parquet"))
    for path in paths:
        partitions = {part.split("=", 1)[0]: part.split("=", 1)[1]
                      for part in path.relative_to(root).parts if "=" in part}
        if "run_id" in partitions:
            check(partitions["run_id"] == expected_run, str(path), "другой run_id в пути")
        for row in read_parquet(path, required):
            check(row["run_id"] == expected_run, str(path), "другой run_id в строке")
            for key in ("batch_id", "task_id"):
                uuid_id(row[key], str(path))
                if key in partitions:
                    check(partitions[key] == row[key], str(path), f"{key} не совпадает с партицией")
            records.append(row)
    return records, len(paths)


def event_key(row, where, pv=False):
    check(type(row["deal_id"]) is int and row["deal_id"] > 0, where, "некорректный deal_id")
    day = iso(row["date"], where)
    check(row["type"] in FLOW_TYPES, where, "неподдержанный тип денежного потока")
    number(row["amount"], -1e12, 1e12, where)
    number(row["balance_after"], -1e12, 1e12, where)
    check(type(row["days"]) is int and (pv or row["days"] >= 0), where, "некорректное число дней")
    return str(row["deal_id"]), day, row["type"]


def unique_events(rows, where, as_of, pv=False):
    result = {}
    for row in rows:
        key = event_key(row, where, pv)
        if pv:
            number(row["pv"], -1e15, 1e15, where)
            check(row["days"] == (key[1]-as_of).days, where, "days PV не совпадает с датой оценки")
        check(key not in result, where, f"дубликат события {key}; нужен однозначный ключ")
        result[key] = row
    return result


def read_deals(root, day):
    path = root / "deals.parquet"
    rows = read_parquet(path, "report_dttm deal_report_dttm discriminator deal_id currency_id current_principal_amt "
                               "deal_dttm maturity_dttm rate_type_cd interest_rate day_convention_cd")
    result = {}
    for row in rows:
        check(type(row["deal_id"]) is int and row["deal_id"] > 0, str(path), "некорректный deal_id")
        key = str(row["deal_id"])
        where = f"{path.name}/deal {key}"
        check(key not in result, where, "дубликат сделки")
        check(epoch_date(row["report_dttm"], where) == day and epoch_date(row["deal_report_dttm"], where) == day,
              where, "report_dttm/deal_report_dttm не совпадает с датой")
        check(row["currency_id"] == 643, where, "ожидается currency_id=643 (RUB)")
        check(row["rate_type_cd"] == 1, where, "в проверенном контракте подтверждён только код фиксированной ставки 1")
        rate = number(row["interest_rate"], 0, 1, where)
        start, maturity = (epoch_date(row[name], where) for name in ("deal_dttm", "maturity_dttm"))
        check(start <= day and start <= maturity, where, "несогласованные даты сделки")
        status = row.get("status", "active")
        check(status in ("active", "closed"), where, "неизвестный статус сделки")
        result[key] = {"as_of": day.isoformat(), "deal_id": key, "status": status, "currency": "RUB",
                       "outstanding": number(row["current_principal_amt"], 0, 1e12, where),
                       "rate_type": "fixed", "annual_rate": rate, "start_date": start.isoformat(),
                       "maturity": maturity.isoformat(),
                       "payment_type": "RGM" if row["discriminator"] == 2 else "external",
                       "team_rgm": row["discriminator"] == 2 and row["day_convention_cd"] == 3 and status == "active"}
    return result


def reconcile(cf, reported, deals, curve, day):
    calculated, references, legacy, mismatches = defaultdict(list), defaultdict(list), defaultdict(list), set()
    differences = []
    normalized = []
    for key, row in cf.items():
        deal_id, due, kind = key
        if deal_id not in deals:
            continue
        if due <= day:
            continue
        flow = {"as_of": day.isoformat(), "deal_id": deal_id, "flow_id": f"{due}/{kind}",
                "payment_date": due.isoformat(), "flow_type": FLOW_TYPES[kind], "source_type": kind,
                "amount": row["amount"], "currency": "RUB", "accrual_days": row["days"],
                "balance_after": row["balance_after"]}
        if kind == "prepayment":
            # В переданном контракте факт досрочного погашения не подтверждается.
            flow["is_placeholder"] = True
        normalized.append(flow)
        if flow.get("is_placeholder"):
            continue
        term = (due-day).days/365
        value = row["amount"] * discount_factor(curve, term)
        legacy_value = row["amount"] * discount_factor({k: v for k, v in curve.items() if k != "discount_factors"}, term)
        calculated[deal_id].append(value)
        legacy[deal_id].append(legacy_value)
        if key in reported:
            ref = reported[key]
            diff = value - ref["pv"]
            differences.append(diff)
            if (abs(diff) > TOLERANCE or abs(row["amount"]-ref["amount"]) > 1e-6
                    or abs(row["balance_after"]-ref["balance_after"]) > 1e-6
                    or row["batch_id"] != ref["batch_id"]):
                mismatches.add(deal_id)
    cf_future = {key for key in cf if key[1] > day and key[2] != "prepayment"}
    pv_future = {key for key in reported if key[1] > day}
    missing = cf_future - pv_future
    extra = pv_future - cf_future
    # Контрольные PV могут отсутствовать целиком; при частичном покрытии исключаем несовпадающие сделки.
    if reported:
        mismatches.update(key[0] for key in missing | extra)
    for key in pv_future:
        references[key[0]].append(reported[key]["pv"])
    per_deal = {}
    for key in sorted(deals):
        actual = math.fsum(calculated[key]) if calculated[key] else (0.0 if deals[key]["status"] == "closed" else None)
        ref = math.fsum(references[key]) if references[key] else None
        diff = actual - ref if actual is not None and ref is not None else None
        if diff is not None and abs(diff) > TOLERANCE:
            mismatches.add(key)
        per_deal[key] = {"computed_pv": actual, "reference_pv": ref, "difference": diff,
                         "legacy_rate_pv": math.fsum(legacy[key]) if calculated[key] else None}
    computed = math.fsum(v for rows in calculated.values() for v in rows)
    reference = math.fsum(row["pv"] for key, row in reported.items() if key[1] > day) if reported else None
    diff = computed-reference if reference is not None else None
    issues = {"missing_reference_events": len(missing), "unexpected_reference_events": len(extra),
              "unknown_deal_ids": sorted(({key[0] for key in cf} | {key[0] for key in reported}) - deals.keys()),
              "mismatched_deals": sorted(mismatches),
              "unvalued_deals": sorted(key for key, row in per_deal.items() if row["computed_pv"] is None)}
    check_ok = (reference is not None and not any(issues.values())
                and len(pv_future) == len(reported) and abs(diff) <= TOLERANCE)
    for key in mismatches & deals.keys():
        deals[key]["input_issue"] = "Потоки/PV не прошли сверку с базовым результатом команды 1."
    return normalized, {**issues, "pass": check_ok, "tolerance_rub": TOLERANCE,
                        "computed_pv": computed, "reference_pv": reference, "difference": diff,
                        "legacy_rate_pv": math.fsum(v for rows in legacy.values() for v in rows),
                        "max_event_error": max(map(abs, differences), default=None),
                        "per_deal": per_deal, "past_cf_events": len(cf)-sum(key[1] > day for key in cf),
                        "past_pv_events": len(reported)-len(pv_future)}


def read_snapshot(day, directory, metadata):
    root = Path(directory)
    path = root/"status.json"
    status = json.loads(path.read_text(encoding="utf-8"))
    fields(status, "run_id snapshot_id portfolio_id report_dttm total_deals total_batches results_ready state", str(path))
    run = uuid_id(status["run_id"], str(path))
    portfolio = safe_id(status["portfolio_id"], str(path))
    snap_id = safe_id(status["snapshot_id"], str(path))
    check(status["report_dttm"] == day.isoformat(), str(path), "дата прогона не совпадает с параметром")
    check(status["results_ready"] is True and status["state"] == "succeeded", str(path), "прогон ещё не завершён")
    for name in ("total_deals", "total_batches"):
        check(type(status[name]) is int and status[name] >= 0, str(path), f"некорректный {name}")
    curve, curve_info = load_curve(root/"curves.parquet", metadata, day)
    deals = read_deals(root, day)
    cash, cf_files = projection(root, "cf_projection", run)
    projected, pv_files = projection(root, "pv_projection", run)
    for row in projected:
        safe_id(row["scenario_code"], "pv_projection/scenario_code")
    base = [row for row in projected if row["scenario_code"] == "base"]
    cf = unique_events(cash, "cf_projection", day)
    pv = unique_events(base, "pv_projection/base", day, pv=True)
    flows, audit = reconcile(cf, pv, deals, curve, day)
    cf_batches = {row["batch_id"] for row in cash}
    pv_batches = {row["batch_id"] for row in base}
    problems = []
    if len(deals) != status["total_deals"]:
        problems.append("Число сделок в deals.parquet расходится со статусом прогона.")
    if len(cf_batches) != status["total_batches"] or cf_batches != pv_batches:
        problems.append("Покрытие батчей CF/PV расходится со статусом.")
    if audit["unknown_deal_ids"]:
        problems.append("Обнаружены потоки с отсутствующими ID сделок.")
    if audit["unvalued_deals"]:
        problems.append("У части активных сделок нет будущих потоков.")
    if not audit["pass"]:
        problems.append("Контроль базовых PV не пройден или недоступен.")
    if any(flow.get("is_placeholder") for flow in flows):
        problems.append("Досрочные погашения без подтверждения исключены.")
    complete = not problems
    summary = {"as_of": day.isoformat(), "run_id": run, "snapshot_id": snap_id, "portfolio_id": portfolio,
               "expected_deals": status["total_deals"], "loaded_deals": len(deals),
               "expected_batches": status["total_batches"], "cf_batches": len(cf_batches),
               "base_pv_batches": len(pv_batches), "cf_files": cf_files, "pv_files": pv_files,
               "cf_events": len(cash), "base_pv_events": len(base),
               "ignored_pv_scenario_rows": len(projected)-len(base), "complete": complete,
               "problems": problems, **curve_info, **audit}
    return list(deals.values()), flows, curve, summary


def verify_run_index(audits, path):
    index = json.loads(Path(path).read_text(encoding="utf-8"))
    check(isinstance(index, list), "--team-run-index", "ожидается список прогонов")
    records = {}
    for row in index:
        fields(row, "date run_id snapshot_id portfolio_id curve_id curve_revision", "--team-run-index")
        run = uuid_id(row["run_id"], "--team-run-index")
        check(run not in records, "--team-run-index", "дублируется run_id")
        records[run] = row
    for audit in audits:
        reference = records.get(audit["run_id"])
        check(reference is not None, "--team-run-index", "не найдены метаданные данного прогона")
        for key, expected in (("date", audit["as_of"]), ("snapshot_id", audit["snapshot_id"]),
                              ("portfolio_id", audit["portfolio_id"]), ("curve_id", audit["curve_id"]),
                              ("curve_revision", audit["curve_version"])):
            check(str(reference[key]) == expected, "--team-run-index", f"{key} расходится с выбранным прогоном")
        audit["run_index_verified"] = True
        audit["version_source"] += "; сверена привязка run_id к ID/версии в индексе прогонов"


def load_team_snapshots(specs, kind="unspecified", run_index=None):
    check(len(specs) >= 2, "--team-snapshot", "нужно минимум два датированных среза")
    check(kind in ("synthetic-control", "unspecified"), "--team-kind", "неизвестный тип набора")
    deals, flows, curves, audits = [], [], [], []
    for raw_date, directory, metadata in specs:
        day = iso(raw_date, "--team-snapshot")
        ds, cf, curve, audit = read_snapshot(day, directory, Path(metadata))
        deals.extend(ds)
        flows.extend(cf)
        curves.append(curve)
        audits.append(audit)
    check(len({x["as_of"] for x in audits}) == len(audits), "--team-snapshot", "дублируются даты")
    check(len({x["run_id"] for x in audits}) == len(audits), "--team-snapshot", "повторён run_id")
    check(len({x["portfolio_id"] for x in audits}) == 1, "--team-snapshot", "разные portfolio_id в срезах")
    if run_index:
        verify_run_index(audits, run_index)
    else:
        for audit in audits:
            audit["run_index_verified"] = False
            audit["version_source"] += "; отдельной привязки run_id к версии не передано"
    audits.sort(key=lambda item: item["as_of"])
    dataset_id = hashlib.sha256("/".join(x["run_id"] for x in audits).encode()).hexdigest()[:12]
    manifest = {"dataset_id": f"team-snapshots-{dataset_id}", "schema_version": 1, "source": "external",
                "dataset_kind": kind, "currency": "RUB", "convention": TEAM_CONVENTION,
                "valuation_dates": [{"as_of": a["as_of"], "complete": a["complete"]} for a in audits],
                "team_import": audits}
    return validate({"manifest": manifest, "deals": deals, "flows": flows, "curves": curves}, "Team1/Team2")


def archive_name(name):
    name = str(name)
    path = PurePosixPath(name)
    check(bool(path.parts) and not path.is_absolute() and ".." not in path.parts
          and "\\" not in name and ":" not in name and all(part != "." for part in name.split("/")),
          "ZIP", "недопустимый относительный путь")
    return path


def load_team_archive(path, specs, kind, run_index=None):
    """Проверяем все имена до извлечения; читаем только файлы явно выбранных срезов."""
    roots = {archive_name(root) for _, root, _ in specs}
    selected = {archive_name(metadata) for _, _, metadata in specs}
    if run_index:
        selected.add(archive_name(run_index))
    with TemporaryDirectory(prefix="t1-team-") as tmp:
        target = Path(tmp)
        try:
            with ZipFile(path) as archive:
                entries = {}
                for info in archive.infolist():
                    name = archive_name(info.filename)
                    check(name not in entries and not stat.S_ISLNK(info.external_attr >> 16),
                          "ZIP", "дублирующийся путь или символическая ссылка")
                    entries[name] = info
                check(set(selected) <= entries.keys(), "ZIP", "нет одного из выбранных файлов метаданных")
                for name, info in entries.items():
                    if info.is_dir():
                        continue
                    needed = name in selected
                    for root in roots:
                        if name.is_relative_to(root):
                            relative = name.relative_to(root)
                            needed |= str(relative) in ("deals.parquet", "curves.parquet", "status.json")
                            needed |= (bool(relative.parts) and relative.parts[0] in ("pv_projection", "cf_projection")
                                       and name.suffix == ".parquet")
                    if not needed:
                        continue
                    check(name.suffix.lower() in (".csv", ".json", ".parquet"), "ZIP", "разрешены только файлы данных")
                    destination = target / name
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(info) as source, destination.open("wb") as output:
                        shutil.copyfileobj(source, output)
        except BadZipFile:
            raise ValueError("ZIP: повреждённый архив") from None
        result = load_team_snapshots([(day, target/archive_name(root), target/archive_name(metadata))
                                      for day, root, metadata in specs], kind,
                                     target/archive_name(run_index) if run_index else None)
    with Path(path).open("rb") as file:
        result.manifest["archive_sha256"] = hashlib.file_digest(file, "sha256").hexdigest()
    return result
